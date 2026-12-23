"""Phase 1 tests: VAD segmentation, audio capture controls, and private mode."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from app.db.models import RecordingSession, TranscriptionJob
from app.services.audio_helper import AudioPacket
from app.services.capture_manager import CaptureManager
from app.services.vad import FRAME_DURATION_MS, SAMPLE_RATE, VADConfig, VAD_WINDOW_SAMPLES, VoiceActivitySegmenter
from tests.conftest import MockAudioHelper


def make_pcm_frames(num_frames: int, amplitude: int) -> bytes:
    """Create deterministic 16kHz mono int16 PCM frames with given amplitude."""
    sample = np.full(num_frames * VAD_WINDOW_SAMPLES, amplitude, dtype=np.int16)
    return sample.tobytes()


def amplitude_scorer(frame: np.ndarray) -> float:
    return 0.9 if float(np.max(np.abs(frame))) > 1000 else 0.05


def test_vad_captures_speech_with_preroll_postroll_and_ignores_short_noise() -> None:
    cfg = VADConfig(
        silence_threshold_sec=3.0,
        min_speech_ms=500,
        pre_roll_ms=500,
        post_roll_ms=500,
        max_chunk_sec=60.0,
        threshold=0.5,
    )
    seg = VoiceActivitySegmenter("mic", cfg, scorer=amplitude_scorer)
    t0 = datetime(2026, 12, 15, 8, 0, 0, tzinfo=timezone.utc)

    # 1) Short noise burst (5 frames = 160ms < 500ms) followed by 3.2s silence -> should NOT emit
    noise = make_pcm_frames(5, 5000)
    silence = make_pcm_frames(100, 0)  # 3200ms
    out = seg.feed(noise + silence, timestamp=t0)
    assert out == []

    # 2) 1s silence (pre-roll source) + 1s speech (32 frames = 1024ms) + 3.1s silence (97 frames)
    t1 = t0 + timedelta(seconds=10)
    pre_silence = make_pcm_frames(32, 0)
    speech = make_pcm_frames(32, 8000)
    trailing_silence = make_pcm_frames(97, 0)
    out2 = seg.feed(pre_silence + speech + trailing_silence, timestamp=t1)
    assert len(out2) == 1
    chunk = out2[0]
    assert chunk.audio_source == "mic"
    assert chunk.speech_ms == 32 * FRAME_DURATION_MS
    # Pre-roll (~500ms) + speech (1024ms) + post-roll (~500ms)
    assert 1900 <= chunk.total_ms <= 2150
    assert chunk.start_time < t1 + timedelta(milliseconds=32 * FRAME_DURATION_MS)


def test_vad_splits_continuous_speech_at_max_chunk_without_dropping_samples() -> None:
    cfg = VADConfig(
        silence_threshold_sec=3.0,
        min_speech_ms=500,
        pre_roll_ms=256,
        post_roll_ms=256,
        max_chunk_sec=5.0,  # 156 frames = 4992ms
        threshold=0.5,
    )
    seg = VoiceActivitySegmenter("mic", cfg, scorer=amplitude_scorer)
    t0 = datetime(2026, 12, 15, 8, 5, 0, tzinfo=timezone.utc)

    # Feed 250 continuous speech frames (~8.0 seconds) -> must split at ~5s and flush rest
    continuous_speech = make_pcm_frames(250, 9000)
    segments = seg.feed(continuous_speech, timestamp=t0)
    assert len(segments) == 1
    flushed = seg.flush()
    assert flushed is not None

    total_bytes = len(segments[0].pcm_bytes) + len(flushed.pcm_bytes)
    assert total_bytes == len(continuous_speech)
    assert segments[0].end_time == flushed.start_time


@pytest.mark.asyncio
async def test_capture_manager_lifecycle_pause_resume_private_mode(
    test_db, test_config, settings_service
) -> None:
    helper = MockAudioHelper()
    enqueued: list[int] = []
    manager = CaptureManager(
        db=test_db,
        config=test_config,
        settings_service=settings_service,
        on_job_enqueued=enqueued.append,
        helper=helper,
        vad_scorer_factory=lambda: amplitude_scorer,
    )

    status = await manager.start(mic=True, system=False)
    assert status["state"] == "recording"
    assert helper.is_running is True
    session_id = status["active_session_id"]
    assert session_id is not None

    # Feed speech + silence -> creates a pending job + WAV file
    t0 = datetime(2026, 12, 15, 9, 0, 0, tzinfo=timezone.utc)
    pcm = make_pcm_frames(20, 8000) + make_pcm_frames(100, 0)
    await manager.handle_audio_packet(AudioPacket("mic", t0, pcm))
    assert len(enqueued) == 1

    with test_db.session() as sess:
        jobs = sess.query(TranscriptionJob).all()
        assert len(jobs) == 1
        assert jobs[0].status == "pending"
        assert jobs[0].audio_source == "mic"

    # Pause: incoming audio must NOT be captured/queued
    paused_status = await manager.pause()
    assert paused_status["state"] == "paused"
    assert helper.paused is True
    await manager.handle_audio_packet(AudioPacket("mic", t0 + timedelta(seconds=10), pcm))
    assert len(enqueued) == 1

    # Resume and feed system audio -> separate source tracked cleanly
    resumed_status = await manager.resume()
    assert resumed_status["state"] == "recording"
    await manager.handle_audio_packet(AudioPacket("system", t0 + timedelta(seconds=20), pcm))
    assert len(enqueued) == 2

    # Private mode stops immediately and rejects starting new capture
    priv_status = await manager.set_private_mode(True)
    assert priv_status["state"] == "private_mode"
    assert priv_status["private_mode"] is True
    assert helper.is_running is False

    with pytest.raises(PermissionError):
        await manager.start()

    with test_db.session() as sess:
        srow = sess.get(RecordingSession, session_id)
        assert srow is not None
        assert srow.status == "private_stopped"
        assert srow.ended_at is not None
