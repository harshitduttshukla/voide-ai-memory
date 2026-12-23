"""Phase 2 tests: persistent SQLite job queue, crash recovery, safe audio deletion, and redaction."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest

from app.db.models import RecordingSession, Transcript, TranscriptionJob
from app.services.capture_manager import write_wav_file
from app.services.job_queue import TranscriptionQueueWorker
from app.services.transcriber import TranscriptionResult


class FakeTranscriber:
    def __init__(self, fail_for_names: set[str] | None = None, text_by_name: dict[str, str] | None = None) -> None:
        self.fail_for_names = fail_for_names or set()
        self.text_by_name = text_by_name or {}
        self.calls: list[tuple[str, str, str]] = []

    def transcribe(
        self,
        audio_path: Path,
        model_name: str,
        language_mode: str = "auto",
        offline_only: bool = False,
    ) -> TranscriptionResult:
        self.calls.append((audio_path.name, model_name, language_mode))
        if audio_path.name in self.fail_for_names:
            raise RuntimeError("Simulated Whisper failure")
        text = self.text_by_name.get(audio_path.name, f"Transcribed {audio_path.stem}")
        return TranscriptionResult(
            text=text,
            language="en",
            confidence=0.92,
            duration_sec=1.5,
            latency_sec=0.12,
            segments=[{"avg_logprob": -0.08, "no_speech_prob": 0.01}],
        )


def _create_dummy_wav(path: Path) -> None:
    pcm = np.zeros(16000, dtype=np.int16).tobytes()
    write_wav_file(path, pcm)


@pytest.mark.asyncio
async def test_queue_chronological_order_and_post_commit_deletion(
    test_db, test_config, settings_service
) -> None:
    t0 = datetime(2026, 12, 15, 10, 0, 0, tzinfo=timezone.utc)
    wav1 = test_config.tmp_audio_dir / "chunk_later.wav"
    wav2 = test_config.tmp_audio_dir / "chunk_earlier.wav"
    _create_dummy_wav(wav1)
    _create_dummy_wav(wav2)

    with test_db.session() as sess:
        s = RecordingSession(started_at=t0, status="active", audio_sources="mic", created_at=t0)
        sess.add(s)
        sess.flush()
        # Insert later timestamp first to prove worker orders by start_time ASC
        j1 = TranscriptionJob(
            session_id=s.id,
            temporary_audio_path=str(wav1),
            audio_source="mic",
            start_time=t0 + timedelta(seconds=30),
            end_time=t0 + timedelta(seconds=35),
            status="pending",
            created_at=t0,
        )
        j2 = TranscriptionJob(
            session_id=s.id,
            temporary_audio_path=str(wav2),
            audio_source="mic",
            start_time=t0,
            end_time=t0 + timedelta(seconds=5),
            status="pending",
            created_at=t0,
        )
        sess.add_all([j1, j2])

    transcriber = FakeTranscriber(
        text_by_name={
            "chunk_earlier.wav": "First spoken sentence.",
            "chunk_later.wav": "Second spoken sentence.",
        }
    )
    worker = TranscriptionQueueWorker(test_db, test_config, settings_service, transcriber=transcriber)

    assert await worker.process_next_job() is True
    assert await worker.process_next_job() is True
    assert await worker.process_next_job() is False

    # Chronological execution order verified
    assert [c[0] for c in transcriber.calls] == ["chunk_earlier.wav", "chunk_later.wav"]

    # Audio deleted ONLY after DB commit
    assert not wav1.exists()
    assert not wav2.exists()

    with test_db.session() as sess:
        txs = sess.query(Transcript).order_by(Transcript.start_time.asc()).all()
        assert len(txs) == 2
        assert txs[0].original_text == "First spoken sentence."
        assert txs[0].start_time.replace(tzinfo=timezone.utc) == t0
        assert txs[1].original_text == "Second spoken sentence."
        jobs = sess.query(TranscriptionJob).all()
        assert all(j.status == "completed" and j.audio_deleted_at is not None for j in jobs)


@pytest.mark.asyncio
async def test_failed_job_retains_audio_and_notifies_before_discard(
    test_db, test_config, settings_service
) -> None:
    old_time = datetime(2026, 12, 10, 8, 0, 0, tzinfo=timezone.utc)
    wav_fail = test_config.tmp_audio_dir / "broken.wav"
    _create_dummy_wav(wav_fail)

    with test_db.session() as sess:
        s = RecordingSession(started_at=old_time, status="stopped", audio_sources="mic", created_at=old_time)
        sess.add(s)
        sess.flush()
        job = TranscriptionJob(
            session_id=s.id,
            temporary_audio_path=str(wav_fail),
            audio_source="mic",
            start_time=old_time,
            end_time=old_time + timedelta(seconds=2),
            status="pending",
            created_at=old_time,
        )
        sess.add(job)
        sess.flush()
        job_id = job.id

    transcriber = FakeTranscriber(fail_for_names={"broken.wav"})
    worker = TranscriptionQueueWorker(test_db, test_config, settings_service, transcriber=transcriber)

    # Exhaust max_retries (default 3)
    for _ in range(test_config.max_retries):
        await worker.process_next_job()

    with test_db.session() as sess:
        j = sess.get(TranscriptionJob, job_id)
        assert j is not None
        assert j.status == "failed"
        assert j.retry_count == test_config.max_retries
        assert j.audio_deleted_at is None
    # Audio must NEVER be deleted on failure
    assert wav_fail.exists()

    # Expiring failed audio emits notification without deleting silently
    stats = worker.get_queue_stats()
    assert len(stats["expiring_failed_audio"]) == 1
    assert wav_fail.exists()

    # Manual discard after notification removes file
    assert worker.discard_failed_job_audio(job_id) is True
    assert not wav_fail.exists()


@pytest.mark.asyncio
async def test_startup_crash_recovery_resets_stuck_jobs_and_cleans_leftover_completed_audio(
    test_db, test_config, settings_service
) -> None:
    t0 = datetime(2026, 12, 15, 11, 0, 0, tzinfo=timezone.utc)
    wav_stuck = test_config.tmp_audio_dir / "stuck.wav"
    wav_leftover = test_config.tmp_audio_dir / "leftover_completed.wav"
    _create_dummy_wav(wav_stuck)
    _create_dummy_wav(wav_leftover)

    with test_db.session() as sess:
        s = RecordingSession(started_at=t0, status="active", audio_sources="mic", created_at=t0)
        sess.add(s)
        sess.flush()
        j_stuck = TranscriptionJob(
            session_id=s.id,
            temporary_audio_path=str(wav_stuck),
            audio_source="mic",
            start_time=t0,
            end_time=t0 + timedelta(seconds=3),
            status="processing",  # Simulated crash mid-processing
            created_at=t0,
        )
        j_done = TranscriptionJob(
            session_id=s.id,
            temporary_audio_path=str(wav_leftover),
            audio_source="mic",
            start_time=t0 + timedelta(seconds=10),
            end_time=t0 + timedelta(seconds=12),
            status="completed",  # Simulated crash before file unlink
            completed_at=t0,
            audio_deleted_at=None,
            created_at=t0,
        )
        sess.add_all([j_stuck, j_done])
        sess.flush()
        sess.add(
            Transcript(
                job_id=j_done.id,
                session_id=s.id,
                audio_source="mic",
                original_text="Already saved before crash.",
                language="en",
                start_time=j_done.start_time,
                end_time=j_done.end_time,
                created_at=t0,
            )
        )

    worker = TranscriptionQueueWorker(test_db, test_config, settings_service, transcriber=FakeTranscriber())
    summary = worker.recover_on_startup()
    assert summary["reset_to_pending"] == 1
    assert summary["cleaned_audio_files"] == 1
    assert not wav_leftover.exists()
    assert wav_stuck.exists()

    # Now process recovered job
    assert await worker.process_next_job() is True
    assert not wav_stuck.exists()


@pytest.mark.asyncio
async def test_optional_sensitive_info_redaction(
    test_db, test_config, settings_service
) -> None:
    settings_service.update({"redact_sensitive_info": True})
    t0 = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)
    wav_pii = test_config.tmp_audio_dir / "pii.wav"
    _create_dummy_wav(wav_pii)

    with test_db.session() as sess:
        s = RecordingSession(started_at=t0, status="active", audio_sources="mic", created_at=t0)
        sess.add(s)
        sess.flush()
        sess.add(
            TranscriptionJob(
                session_id=s.id,
                temporary_audio_path=str(wav_pii),
                audio_source="mic",
                start_time=t0,
                end_time=t0 + timedelta(seconds=4),
                status="pending",
                created_at=t0,
            )
        )

    transcriber = FakeTranscriber(
        text_by_name={"pii.wav": "My email is alice@example.com and key is sk-AbCdEfGhIjKlMnOpQrStUv."}
    )
    worker = TranscriptionQueueWorker(test_db, test_config, settings_service, transcriber=transcriber)
    assert await worker.process_next_job() is True

    with test_db.session() as sess:
        tx = sess.query(Transcript).one()
        assert "alice@example.com" not in tx.original_text
        assert "sk-AbCdEfGhIjKlMnOpQrStUv" not in tx.original_text
        assert "[REDACTED_EMAIL]" in tx.original_text
        assert "[REDACTED_KEY]" in tx.original_text
