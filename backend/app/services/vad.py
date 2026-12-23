"""Silero VAD speech/silence segmentation for 16 kHz mono PCM streams."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

import numpy as np
import torch

SAMPLE_RATE = 16000
VAD_WINDOW_SAMPLES = 512  # 32 ms at 16 kHz (required by Silero VAD v5/v6)
FRAME_DURATION_MS = 32


@dataclass(frozen=True)
class VADConfig:
    silence_threshold_sec: float = 3.0
    min_speech_ms: int = 500
    pre_roll_ms: int = 500
    post_roll_ms: int = 500
    max_chunk_sec: float = 60.0
    threshold: float = 0.5


@dataclass(frozen=True)
class SpeechSegment:
    audio_source: str
    pcm_bytes: bytes
    start_time: datetime
    end_time: datetime
    speech_ms: int
    total_ms: int


class SileroVADScorer:
    """Wrapper around Silero VAD ONNX model for low-overhead Apple Silicon CPU inference."""

    def __init__(self) -> None:
        from silero_vad import load_silero_vad

        self._model = load_silero_vad(onnx=True)

    def score(self, frame_int16: np.ndarray) -> float:
        audio_float = frame_int16.astype(np.float32) / 32768.0
        tensor = torch.from_numpy(audio_float)
        with torch.no_grad():
            prob = self._model(tensor, SAMPLE_RATE).item()
        return float(prob)

    def reset(self) -> None:
        if hasattr(self._model, "reset_states"):
            self._model.reset_states()


class VoiceActivitySegmenter:
    """Stateful VAD segmenter handling pre-roll, post-roll, silence threshold, and max-chunk splits."""

    def __init__(
        self,
        audio_source: str,
        config: VADConfig,
        scorer: SileroVADScorer | Callable[[np.ndarray], float] | None = None,
    ) -> None:
        self.audio_source = audio_source
        self.config = config
        if scorer is None:
            self._scorer_obj: SileroVADScorer | None = SileroVADScorer()
            self._score_fn = self._scorer_obj.score
        elif isinstance(scorer, SileroVADScorer):
            self._scorer_obj = scorer
            self._score_fn = scorer.score
        else:
            self._scorer_obj = None
            self._score_fn = scorer

        self._pcm_remainder = bytearray()
        self._pre_roll_frames = max(0, round(config.pre_roll_ms / FRAME_DURATION_MS))
        self._post_roll_frames = max(0, round(config.post_roll_ms / FRAME_DURATION_MS))
        self._silence_frames_limit = max(
            1, round((config.silence_threshold_sec * 1000.0) / FRAME_DURATION_MS)
        )
        self._max_frames = max(
            1, int((config.max_chunk_sec * 1000.0) / FRAME_DURATION_MS)
        )

        self._pre_roll: deque[tuple[bytes, datetime]] = deque(maxlen=self._pre_roll_frames)
        self._active_frames: list[tuple[bytes, datetime, bool]] = []
        self._in_speech = False
        self._speech_frames_count = 0
        self._trailing_silence_frames = 0
        self._chunk_start_time: datetime | None = None

    def update_config(self, config: VADConfig) -> None:
        self.config = config
        self._pre_roll_frames = max(0, round(config.pre_roll_ms / FRAME_DURATION_MS))
        self._post_roll_frames = max(0, round(config.post_roll_ms / FRAME_DURATION_MS))
        self._silence_frames_limit = max(
            1, round((config.silence_threshold_sec * 1000.0) / FRAME_DURATION_MS)
        )
        self._max_frames = max(
            1, int((config.max_chunk_sec * 1000.0) / FRAME_DURATION_MS)
        )
        old_pre = list(self._pre_roll)
        self._pre_roll = deque(old_pre[-self._pre_roll_frames :] if self._pre_roll_frames else [], maxlen=self._pre_roll_frames)

    @property
    def is_speaking(self) -> bool:
        return self._in_speech

    def feed(self, pcm_bytes: bytes, timestamp: datetime | None = None) -> list[SpeechSegment]:
        """Feed arbitrary-length 16 kHz mono int16 PCM bytes and emit completed segments."""
        if not pcm_bytes:
            return []
        base_ts = (timestamp or datetime.now(timezone.utc)).astimezone(timezone.utc)
        self._pcm_remainder.extend(pcm_bytes)

        frame_bytes_len = VAD_WINDOW_SAMPLES * 2
        segments: list[SpeechSegment] = []
        offset_frames = 0

        while len(self._pcm_remainder) >= frame_bytes_len:
            raw_frame = bytes(self._pcm_remainder[:frame_bytes_len])
            del self._pcm_remainder[:frame_bytes_len]

            frame_ts = base_ts + timedelta(milliseconds=offset_frames * FRAME_DURATION_MS)
            offset_frames += 1

            arr = np.frombuffer(raw_frame, dtype=np.int16)
            prob = self._score_fn(arr)
            is_speech = prob >= self.config.threshold

            seg = self._process_frame(raw_frame, frame_ts, is_speech)
            if seg is not None:
                segments.append(seg)

        return segments

    def _process_frame(
        self, frame_bytes: bytes, frame_ts: datetime, is_speech: bool
    ) -> SpeechSegment | None:
        if not self._in_speech:
            if is_speech:
                self._in_speech = True
                self._active_frames = [(b, ts, False) for b, ts in self._pre_roll]
                self._pre_roll.clear()
                self._active_frames.append((frame_bytes, frame_ts, True))
                self._chunk_start_time = self._active_frames[0][1]
                self._speech_frames_count = 1
                self._trailing_silence_frames = 0
            else:
                if self._pre_roll_frames > 0:
                    self._pre_roll.append((frame_bytes, frame_ts))
            return None

        # Currently inside active speech collection
        self._active_frames.append((frame_bytes, frame_ts, is_speech))
        if is_speech:
            self._speech_frames_count += 1
            self._trailing_silence_frames = 0
        else:
            self._trailing_silence_frames += 1

        # Case 1: Silence exceeded threshold -> finalize with configured post-roll
        if self._trailing_silence_frames >= self._silence_frames_limit:
            trim_excess = max(0, self._trailing_silence_frames - self._post_roll_frames)
            if trim_excess > 0 and trim_excess < len(self._active_frames):
                kept_frames = self._active_frames[:-trim_excess]
            else:
                kept_frames = self._active_frames
            segment = self._finalize_frames(kept_frames)
            self._reset_active_state()
            return segment

        # Case 2: Continuous speech reached max chunk duration -> split cleanly without losing words
        if len(self._active_frames) >= self._max_frames:
            segment = self._finalize_frames(self._active_frames)
            # Keep active state continuous for the next sample boundary
            self._active_frames = []
            self._speech_frames_count = 0
            self._trailing_silence_frames = 0
            self._chunk_start_time = frame_ts + timedelta(milliseconds=FRAME_DURATION_MS)
            return segment

        return None

    def flush(self) -> SpeechSegment | None:
        """Finalize any in-progress speech segment (e.g., on manual pause/stop)."""
        if not self._in_speech or not self._active_frames:
            self._reset_active_state()
            return None
        segment = self._finalize_frames(self._active_frames)
        self._reset_active_state()
        return segment

    def discard(self) -> None:
        """Immediately discard all buffered volatile audio (e.g., Private Mode)."""
        self._pcm_remainder.clear()
        self._pre_roll.clear()
        self._reset_active_state()

    def _finalize_frames(
        self, frames: list[tuple[bytes, datetime, bool]]
    ) -> SpeechSegment | None:
        if not frames:
            return None
        speech_ms = self._speech_frames_count * FRAME_DURATION_MS
        if speech_ms < self.config.min_speech_ms:
            return None

        start_time = frames[0][1]
        end_time = frames[-1][1] + timedelta(milliseconds=FRAME_DURATION_MS)
        pcm = b"".join(f[0] for f in frames)
        total_ms = len(frames) * FRAME_DURATION_MS
        return SpeechSegment(
            audio_source=self.audio_source,
            pcm_bytes=pcm,
            start_time=start_time,
            end_time=end_time,
            speech_ms=speech_ms,
            total_ms=total_ms,
        )

    def _reset_active_state(self) -> None:
        self._in_speech = False
        self._active_frames = []
        self._speech_frames_count = 0
        self._trailing_silence_frames = 0
        self._chunk_start_time = None
        if self._scorer_obj is not None:
            self._scorer_obj.reset()
