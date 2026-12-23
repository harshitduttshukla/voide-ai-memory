"""Local speech-to-text transcription using MLX Whisper optimized for Apple Silicon."""

from __future__ import annotations

import math
import os
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    language: str
    confidence: float | None
    duration_sec: float
    latency_sec: float
    segments: list[dict[str, Any]]


class TranscriberBackend(Protocol):
    def transcribe(
        self,
        audio_path: Path,
        model_name: str,
        language_mode: str = "auto",
        offline_only: bool = False,
    ) -> TranscriptionResult: ...


def get_wav_duration_seconds(audio_path: Path) -> float:
    with wave.open(str(audio_path), "rb") as wf:
        frames = wf.getnframes()
        rate = wf.getframerate()
        return frames / float(rate) if rate > 0 else 0.0


def _compute_confidence(segments: list[dict[str, Any]]) -> float | None:
    if not segments:
        return None
    probs: list[float] = []
    for seg in segments:
        avg_logprob = seg.get("avg_logprob")
        no_speech = seg.get("no_speech_prob", 0.0)
        if avg_logprob is not None:
            # Convert Whisper logprob to bounded [0, 1] confidence heuristic
            p = math.exp(max(-5.0, min(0.0, float(avg_logprob))))
            p *= max(0.0, min(1.0, 1.0 - float(no_speech) * 0.5))
            probs.append(round(p, 4))
    if not probs:
        return None
    return round(sum(probs) / len(probs), 4)


class MLXWhisperTranscriber:
    """Lazy-loading MLX Whisper transcriber optimized for Apple Silicon."""

    def transcribe(
        self,
        audio_path: Path,
        model_name: str,
        language_mode: str = "auto",
        offline_only: bool = False,
    ) -> TranscriptionResult:
        if not audio_path.exists():
            raise FileNotFoundError(f"Audio file missing: {audio_path}")

        duration_sec = get_wav_duration_seconds(audio_path)
        if duration_sec <= 0.0:
            raise ValueError(f"Audio file has zero duration: {audio_path}")

        if offline_only:
            os.environ["HF_HUB_OFFLINE"] = "1"
        else:
            os.environ.pop("HF_HUB_OFFLINE", None)

        try:
            import mlx_whisper
        except Exception as exc:
            raise RuntimeError(
                f"MLX Whisper unavailable on this runtime: {exc}"
            ) from exc

        kwargs: dict[str, Any] = {
            "path_or_hf_repo": model_name,
            "task": "transcribe",
            "verbose": False,
        }
        mode = language_mode.lower()
        if mode == "en":
            kwargs["language"] = "en"
        elif mode == "hi":
            kwargs["language"] = "hi"
        elif mode == "hinglish":
            kwargs["language"] = None
            kwargs["initial_prompt"] = (
                "Casual bilingual speech mixing English and Hindi (Hinglish)."
            )
        else:
            kwargs["language"] = None

        t_start = time.perf_counter()
        raw = mlx_whisper.transcribe(str(audio_path), **kwargs)
        latency = time.perf_counter() - t_start

        if not isinstance(raw, dict) or "text" not in raw:
            raise RuntimeError("Invalid transcription payload returned by MLX Whisper.")

        segments = list(raw.get("segments") or [])
        text = str(raw.get("text") or "").strip()
        language = str(raw.get("language") or ("en" if mode == "en" else "unknown"))
        confidence = _compute_confidence(segments)

        return TranscriptionResult(
            text=text,
            language=language,
            confidence=confidence,
            duration_sec=duration_sec,
            latency_sec=latency,
            segments=segments,
        )
