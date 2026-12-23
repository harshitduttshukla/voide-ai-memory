"""SQLite-backed asynchronous transcription queue with crash recovery and safe audio deletion."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

from app.config import AppConfig
from app.db.engine import DatabaseManager
from app.db.models import Transcript, TranscriptionJob, utcnow
from app.services.redaction import redact_text
from app.services.settings_service import SettingsService
from app.services.transcriber import MLXWhisperTranscriber, TranscriberBackend

logger = logging.getLogger("voide.queue")


class TranscriptionQueueWorker:
    """Processes pending transcription jobs sequentially with strict post-commit WAV deletion."""

    def __init__(
        self,
        db: DatabaseManager,
        config: AppConfig,
        settings_service: SettingsService,
        transcriber: TranscriberBackend | None = None,
        on_transcript_saved: Callable[[int], Awaitable[None]] | None = None,
    ) -> None:
        self.db = db
        self.config = config
        self.settings_service = settings_service
        self.transcriber: TranscriberBackend = transcriber or MLXWhisperTranscriber()
        self.on_transcript_saved = on_transcript_saved

        self._wakeup = asyncio.Event()
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._is_busy = False
        self._last_latency_sec: float | None = None
        self._last_rtf: float | None = None
        self._last_error: str | None = None

    def notify(self, _job_id: int | None = None) -> None:
        """Wake worker immediately when a new job is enqueued."""
        self._wakeup.set()

    def recover_on_startup(self) -> dict[str, int]:
        """Recover unfinished jobs and clean up already-committed temp audio after crashes."""
        reset_count = 0
        recovered_completed = 0
        cleaned_audio = 0
        missing_failed = 0
        now = utcnow()

        with self.db.session() as sess:
            # 1) Jobs stuck in 'processing' at crash time
            stuck = (
                sess.query(TranscriptionJob)
                .filter(TranscriptionJob.status == "processing")
                .all()
            )
            for job in stuck:
                existing_tx = (
                    sess.query(Transcript)
                    .filter(Transcript.job_id == job.id)
                    .one_or_none()
                )
                audio_file = Path(job.temporary_audio_path)
                if existing_tx is not None:
                    job.status = "completed"
                    job.completed_at = job.completed_at or now
                    recovered_completed += 1
                    if audio_file.exists():
                        audio_file.unlink(missing_ok=True)
                        job.audio_deleted_at = now
                        cleaned_audio += 1
                elif audio_file.exists():
                    job.status = "pending"
                    reset_count += 1
                else:
                    job.status = "failed"
                    job.error_message = "Temporary audio file missing after unexpected restart."
                    missing_failed += 1

            # 2) Completed jobs whose temp audio still exists on disk (crash before unlink)
            completed_with_files = (
                sess.query(TranscriptionJob)
                .filter(
                    TranscriptionJob.status == "completed",
                    TranscriptionJob.audio_deleted_at.is_(None),
                )
                .all()
            )
            for job in completed_with_files:
                audio_file = Path(job.temporary_audio_path)
                if audio_file.exists():
                    audio_file.unlink(missing_ok=True)
                    cleaned_audio += 1
                job.audio_deleted_at = now

        return {
            "reset_to_pending": reset_count,
            "recovered_completed": recovered_completed,
            "cleaned_audio_files": cleaned_audio,
            "missing_audio_failed": missing_failed,
        }

    async def start(self) -> None:
        self.recover_on_startup()
        if self._task and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._worker_loop(), name="voide-transcription-worker")
        self._wakeup.set()

    async def stop(self) -> None:
        self._stop_event.set()
        self._wakeup.set()
        if self._task and not self._task.done():
            try:
                await asyncio.wait_for(self._task, timeout=5.0)
            except asyncio.TimeoutError:
                self._task.cancel()
                try:
                    await self._task
                except asyncio.CancelledError:
                    pass
        self._task = None

    async def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            processed = await self.process_next_job()
            if not processed:
                self._wakeup.clear()
                try:
                    await asyncio.wait_for(self._wakeup.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    pass

    def _claim_next_pending_job(self) -> int | None:
        with self.db.session() as sess:
            job = (
                sess.query(TranscriptionJob)
                .filter(TranscriptionJob.status == "pending")
                .order_by(TranscriptionJob.start_time.asc(), TranscriptionJob.id.asc())
                .first()
            )
            if job is None:
                return None
            job.status = "processing"
            return job.id

    async def process_next_job(self) -> bool:
        """Process a single pending job in chronological order. Returns True if a job ran."""
        job_id = self._claim_next_pending_job()
        if job_id is None:
            return False

        self._is_busy = True
        try:
            await self._execute_job(job_id)
            return True
        finally:
            self._is_busy = False

    async def _execute_job(self, job_id: int) -> None:
        with self.db.session() as sess:
            job = sess.get(TranscriptionJob, job_id)
            if job is None:
                return
            audio_path = Path(job.temporary_audio_path)
            session_id = job.session_id
            audio_source = job.audio_source
            start_time = job.start_time
            end_time = job.end_time

        if not audio_path.exists():
            self._handle_failure(job_id, f"Temporary audio missing: {audio_path}", retryable=False)
            return

        settings = self.settings_service.get_all()
        model_name = str(settings["whisper_model"])
        language_mode = str(settings["language_mode"])
        offline_only = bool(settings.get("offline_only", False))
        do_redact = bool(settings.get("redact_sensitive_info", False))

        try:
            result = await asyncio.to_thread(
                self.transcriber.transcribe,
                audio_path,
                model_name,
                language_mode,
                offline_only,
            )
        except Exception as exc:
            logger.exception("Transcription failed for job %s: %s", job_id, exc)
            self._handle_failure(job_id, str(exc), retryable=True)
            return

        # Validate transcription payload
        if not isinstance(result.text, str):
            self._handle_failure(job_id, "Invalid transcription result type.", retryable=True)
            return

        self._last_latency_sec = round(result.latency_sec, 4)
        if result.duration_sec > 0:
            self._last_rtf = round(result.latency_sec / result.duration_sec, 4)
        self._last_error = None

        text_clean = result.text.strip()
        if do_redact and text_clean:
            text_clean = redact_text(text_clean)

        saved_transcript_id: int | None = None
        now = utcnow()

        # Atomic DB commit BEFORE deleting temporary audio file
        try:
            with self.db.session() as sess:
                db_job = sess.get(TranscriptionJob, job_id)
                if db_job is None:
                    return

                if text_clean:
                    existing_tx = (
                        sess.query(Transcript)
                        .filter(Transcript.job_id == job_id)
                        .one_or_none()
                    )
                    if existing_tx is None:
                        tx = Transcript(
                            job_id=job_id,
                            session_id=session_id,
                            audio_source=audio_source,
                            original_text=text_clean,
                            language=result.language or "unknown",
                            confidence=result.confidence,
                            processing_status="transcribed",
                            start_time=start_time,
                            end_time=end_time,
                            created_at=now,
                        )
                        sess.add(tx)
                        sess.flush()
                        saved_transcript_id = tx.id
                    else:
                        saved_transcript_id = existing_tx.id
                else:
                    db_job.error_message = "No intelligible speech detected in segment."

                db_job.status = "completed"
                db_job.completed_at = now
        except Exception as exc:
            logger.exception("Database commit failed for job %s: %s", job_id, exc)
            self._handle_failure(job_id, f"Database commit failed: {exc}", retryable=True)
            return

        # Confirm persisted in SQLite before touching audio file
        if self._confirm_job_committed(job_id, expect_transcript=bool(text_clean)):
            if audio_path.exists():
                audio_path.unlink(missing_ok=True)
            with self.db.session() as sess:
                db_job = sess.get(TranscriptionJob, job_id)
                if db_job is not None:
                    db_job.audio_deleted_at = utcnow()

        if saved_transcript_id is not None and self.on_transcript_saved is not None:
            try:
                await self.on_transcript_saved(saved_transcript_id)
            except Exception as exc:
                logger.warning("Post-transcript hook failed for transcript %s: %s", saved_transcript_id, exc)

    def _confirm_job_committed(self, job_id: int, expect_transcript: bool) -> bool:
        with self.db.session() as sess:
            job = sess.get(TranscriptionJob, job_id)
            if job is None or job.status != "completed":
                return False
            if expect_transcript:
                tx = sess.query(Transcript).filter(Transcript.job_id == job_id).one_or_none()
                return tx is not None
            return True

    def _handle_failure(self, job_id: int, error_message: str, retryable: bool) -> None:
        self._last_error = error_message
        with self.db.session() as sess:
            job = sess.get(TranscriptionJob, job_id)
            if job is None:
                return
            job.retry_count += 1
            job.error_message = error_message[:1000]
            if retryable and job.retry_count < self.config.max_retries:
                job.status = "pending"
            else:
                job.status = "failed"

    def retry_failed_job(self, job_id: int) -> bool:
        with self.db.session() as sess:
            job = sess.get(TranscriptionJob, job_id)
            if job is None or job.status != "failed":
                return False
            if not Path(job.temporary_audio_path).exists():
                job.error_message = "Cannot retry: temporary audio file no longer exists."
                return False
            job.status = "pending"
            job.retry_count = 0
            job.error_message = None
            job.discard_notified_at = None
        self.notify(job_id)
        return True

    def check_expired_failed_audio(self) -> list[dict[str, Any]]:
        """Identify failed audio files past retention limit and mark notification timestamp."""
        retention_hours = int(self.settings_service.get("failed_audio_retention_hours", 72))
        cutoff = utcnow() - timedelta(hours=retention_hours)
        now = utcnow()
        expiring: list[dict[str, Any]] = []

        with self.db.session() as sess:
            jobs = (
                sess.query(TranscriptionJob)
                .filter(
                    TranscriptionJob.status == "failed",
                    TranscriptionJob.audio_deleted_at.is_(None),
                    TranscriptionJob.created_at <= cutoff,
                )
                .all()
            )
            for job in jobs:
                p = Path(job.temporary_audio_path)
                if not p.exists():
                    job.audio_deleted_at = now
                    continue
                if job.discard_notified_at is None:
                    job.discard_notified_at = now
                expiring.append(
                    {
                        "job_id": job.id,
                        "audio_path": job.temporary_audio_path,
                        "created_at": job.created_at.isoformat(),
                        "notified_at": job.discard_notified_at.isoformat(),
                        "error_message": job.error_message,
                    }
                )
        return expiring

    def discard_failed_job_audio(self, job_id: int) -> bool:
        """Explicitly discard an unrecoverable failed recording after user acknowledgement."""
        with self.db.session() as sess:
            job = sess.get(TranscriptionJob, job_id)
            if job is None or job.status != "failed":
                return False
            p = Path(job.temporary_audio_path)
            if p.exists():
                p.unlink(missing_ok=True)
            job.audio_deleted_at = utcnow()
            return True

    def get_queue_stats(self) -> dict[str, Any]:
        with self.db.session() as sess:
            pending = sess.query(TranscriptionJob).filter(TranscriptionJob.status == "pending").count()
            processing = sess.query(TranscriptionJob).filter(TranscriptionJob.status == "processing").count()
            completed = sess.query(TranscriptionJob).filter(TranscriptionJob.status == "completed").count()
            failed = sess.query(TranscriptionJob).filter(TranscriptionJob.status == "failed").count()
        expiring = self.check_expired_failed_audio()
        return {
            "pending": pending,
            "processing": processing,
            "completed": completed,
            "failed": failed,
            "is_busy": self._is_busy,
            "last_latency_sec": self._last_latency_sec,
            "last_rtf": self._last_rtf,
            "last_error": self._last_error,
            "expiring_failed_audio": expiring,
        }
