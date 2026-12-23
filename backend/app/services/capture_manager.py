"""Audio Capture Manager coordinating recording sessions, VAD, WAV chunking, and alerts."""

from __future__ import annotations

import asyncio
import logging
import shutil
import uuid
import wave
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.exc import IntegrityError

from app.config import AppConfig
from app.db.engine import DatabaseManager
from app.db.models import RecordingSession, TranscriptionJob, utcnow
from app.services.audio_helper import AudioPacket, HelperEvent, NativeAudioHelper
from app.services.settings_service import SettingsService
from app.services.vad import SAMPLE_RATE, SileroVADScorer, SpeechSegment, VADConfig, VoiceActivitySegmenter

logger = logging.getLogger("voide.capture")


def write_wav_file(path: Path, pcm_bytes: bytes, sample_rate: int = SAMPLE_RATE) -> None:
    """Write 16 kHz mono 16-bit PCM bytes to a WAV file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)


class CaptureManager:
    """Controls local mic/system audio capture, VAD segmentation, and job creation."""

    def __init__(
        self,
        db: DatabaseManager,
        config: AppConfig,
        settings_service: SettingsService,
        on_job_enqueued: Callable[[int], None] | None = None,
        on_system_wake: Callable[[], None] | None = None,
        helper: NativeAudioHelper | None = None,
        vad_scorer_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.db = db
        self.config = config
        self.settings_service = settings_service
        self.on_job_enqueued = on_job_enqueued
        self.on_system_wake = on_system_wake
        self.helper = helper or NativeAudioHelper(config.audio_helper_path)
        self._vad_scorer_factory = vad_scorer_factory

        self.state: str = "stopped"  # stopped | recording | paused | private_mode
        self.active_session_id: int | None = None
        self.active_device_name: str | None = None
        self.alerts: list[dict[str, Any]] = []
        self._segmenters: dict[str, VoiceActivitySegmenter] = {}
        self._lock = asyncio.Lock()
        self._last_capture_settings: dict[str, Any] = {}

    def _build_vad_config(self, settings: dict[str, Any]) -> VADConfig:
        return VADConfig(
            silence_threshold_sec=float(settings["silence_threshold_sec"]),
            min_speech_ms=int(settings["min_speech_ms"]),
            pre_roll_ms=int(settings["pre_roll_ms"]),
            post_roll_ms=int(settings["post_roll_ms"]),
            max_chunk_sec=float(settings["max_chunk_sec"]),
            threshold=float(settings["vad_threshold"]),
        )

    def _get_segmenter(self, source: str) -> VoiceActivitySegmenter:
        settings = self.settings_service.get_all()
        vad_cfg = self._build_vad_config(settings)
        if source not in self._segmenters:
            scorer = (
                self._vad_scorer_factory()
                if self._vad_scorer_factory is not None
                else SileroVADScorer()
            )
            self._segmenters[source] = VoiceActivitySegmenter(
                audio_source=source,
                config=vad_cfg,
                scorer=scorer,
            )
        else:
            self._segmenters[source].update_config(vad_cfg)
        return self._segmenters[source]

    def _record_alert(self, level: str, code: str, message: str) -> None:
        entry = {
            "level": level,
            "code": code,
            "message": message,
            "timestamp": utcnow().isoformat(),
        }
        # Avoid spamming identical consecutive alerts
        if not any(a["code"] == code and a["message"] == message for a in self.alerts[-5:]):
            self.alerts.append(entry)
            if len(self.alerts) > 25:
                self.alerts = self.alerts[-25:]

    def clear_alert(self, code: str) -> None:
        self.alerts = [a for a in self.alerts if a["code"] != code]

    async def start(self, mic: bool | None = None, system: bool | None = None) -> dict[str, Any]:
        async with self._lock:
            settings = self.settings_service.get_all()
            if settings.get("private_mode"):
                self.state = "private_mode"
                raise PermissionError("Private mode is enabled. Disable private mode before recording.")

            use_mic = settings["capture_mic"] if mic is None else mic
            use_system = settings["capture_system"] if system is None else system
            if not use_mic and not use_system:
                raise ValueError("Enable at least one audio source (microphone or system audio).")

            sources_label = (
                "mic+system"
                if (use_mic and use_system)
                else ("mic" if use_mic else "system")
            )

            now = utcnow()
            with self.db.session() as sess:
                session_row = RecordingSession(
                    started_at=now,
                    status="active",
                    audio_sources=sources_label,
                    created_at=now,
                )
                sess.add(session_row)
                sess.flush()
                self.active_session_id = session_row.id

            self._last_capture_settings = {"mic": use_mic, "system": use_system}
            if use_mic:
                self._get_segmenter("mic")
            if use_system:
                self._get_segmenter("system")

            await self.helper.start(
                mic=use_mic,
                system=use_system,
                on_packet=self.handle_audio_packet,
                on_event=self.handle_helper_event,
            )
            self.state = "recording"
            self.clear_alert("helper_error")
            return await self.get_status()

    async def pause(self) -> dict[str, Any]:
        async with self._lock:
            if self.state != "recording":
                return await self.get_status()
            await self.helper.pause()
            self._flush_all_segmenters()
            self.state = "paused"
            if self.active_session_id is not None:
                with self.db.session() as sess:
                    row = sess.get(RecordingSession, self.active_session_id)
                    if row:
                        row.status = "paused"
            return await self.get_status()

    async def resume(self) -> dict[str, Any]:
        async with self._lock:
            settings = self.settings_service.get_all()
            if settings.get("private_mode"):
                raise PermissionError("Cannot resume while Private Mode is enabled.")
            if self.state != "paused":
                return await self.get_status()
            await self.helper.resume()
            self.state = "recording"
            if self.active_session_id is not None:
                with self.db.session() as sess:
                    row = sess.get(RecordingSession, self.active_session_id)
                    if row:
                        row.status = "active"
            return await self.get_status()

    async def stop(self, private_mode: bool = False) -> dict[str, Any]:
        async with self._lock:
            await self.helper.stop()
            if private_mode:
                for seg in self._segmenters.values():
                    seg.discard()
            else:
                self._flush_all_segmenters()

            now = utcnow()
            if self.active_session_id is not None:
                with self.db.session() as sess:
                    row = sess.get(RecordingSession, self.active_session_id)
                    if row:
                        row.ended_at = now
                        row.status = "private_stopped" if private_mode else "stopped"
            self.active_session_id = None
            self.state = "private_mode" if private_mode else "stopped"
            return await self.get_status()

    async def set_private_mode(self, enabled: bool) -> dict[str, Any]:
        self.settings_service.update({"private_mode": enabled})
        if enabled:
            return await self.stop(private_mode=True)
        if self.state == "private_mode":
            self.state = "stopped"
        return await self.get_status()

    async def apply_source_settings(self, mic: bool, system: bool) -> None:
        self._last_capture_settings = {"mic": mic, "system": system}
        if self.state in {"recording", "paused"} and self.helper.is_running:
            if mic:
                self._get_segmenter("mic")
            if system:
                self._get_segmenter("system")
            await self.helper.set_sources(mic=mic, system=system)

    async def handle_audio_packet(self, packet: AudioPacket) -> None:
        """Process incoming 16kHz mono PCM packets through VAD when actively recording."""
        if self.state != "recording" or self.active_session_id is None:
            return
        if self.settings_service.get("private_mode", False):
            return

        segmenter = self._get_segmenter(packet.source)
        segments = segmenter.feed(packet.pcm_bytes, timestamp=packet.timestamp)
        for seg in segments:
            self._enqueue_segment(seg)

    async def handle_helper_event(self, event: HelperEvent) -> None:
        etype = event.event_type
        payload = event.payload
        if etype == "source_started":
            if payload.get("source") == "mic" and payload.get("device"):
                self.active_device_name = str(payload["device"])
        elif etype == "device_changed":
            devices = payload.get("devices") or []
            default_dev = next((d for d in devices if d.get("is_default")), None)
            if default_dev:
                self.active_device_name = str(default_dev.get("name"))
            self._record_alert("info", "device_changed", f"Audio input switched to {self.active_device_name or 'new device'}.")
        elif etype == "device_disconnected":
            self.active_device_name = None
            self._record_alert("warning", "device_disconnected", "Audio input device disconnected.")
        elif etype == "permission_denied":
            src = payload.get("source", "audio")
            self._record_alert(
                "error",
                f"permission_denied_{src}",
                f"macOS {src} permission denied. Grant access in System Settings > Privacy & Security.",
            )
        elif etype == "system_sleep":
            self._flush_all_segmenters()
            self._record_alert("info", "system_sleep", "Mac entering sleep; capture paused safely.")
        elif etype == "system_wake":
            self._record_alert("info", "system_wake", "Mac woke from sleep.")
            if self.on_system_wake is not None:
                self.on_system_wake()
        elif etype == "error":
            self._record_alert("error", "helper_error", str(payload.get("message", "Audio capture error")))

    def _flush_all_segmenters(self) -> None:
        if self.active_session_id is None:
            for seg in self._segmenters.values():
                seg.discard()
            return
        for seg in self._segmenters.values():
            finalized = seg.flush()
            if finalized is not None:
                self._enqueue_segment(finalized)

    def _enqueue_segment(self, segment: SpeechSegment) -> int | None:
        if self.active_session_id is None:
            return None

        # Disk space check
        self.config.ensure_directories()
        usage = shutil.disk_usage(self.config.data_dir)
        free_mb = usage.free / (1024 * 1024)
        if free_mb < self.config.min_free_disk_mb:
            self._record_alert(
                "error",
                "insufficient_disk_space",
                f"Low disk space ({free_mb:.0f} MB free). Skipping new chunk capture.",
            )
            return None

        # Queue backpressure check
        with self.db.session() as sess:
            active_count = (
                sess.query(TranscriptionJob)
                .filter(TranscriptionJob.status.in_(["pending", "processing"]))
                .count()
            )
            if active_count >= self.config.max_pending_jobs:
                self._record_alert(
                    "warning",
                    "queue_overload",
                    f"Transcription queue overloaded ({active_count} pending/processing jobs).",
                )
                return None

            session_dir = self.config.tmp_audio_dir / f"session_{self.active_session_id}"
            wav_name = f"{segment.audio_source}_{int(segment.start_time.timestamp() * 1000)}_{uuid.uuid4().hex[:8]}.wav"
            wav_path = session_dir / wav_name
            write_wav_file(wav_path, segment.pcm_bytes, sample_rate=SAMPLE_RATE)

            job = TranscriptionJob(
                session_id=self.active_session_id,
                temporary_audio_path=str(wav_path),
                audio_source=segment.audio_source,
                start_time=segment.start_time,
                end_time=segment.end_time,
                status="pending",
                retry_count=0,
                created_at=utcnow(),
            )
            try:
                sess.add(job)
                sess.flush()
                job_id = job.id
            except IntegrityError:
                sess.rollback()
                wav_path.unlink(missing_ok=True)
                return None

        if self.on_job_enqueued is not None:
            self.on_job_enqueued(job_id)
        return job_id

    async def get_status(self) -> dict[str, Any]:
        helper_status = await self.helper.get_status()
        settings = self.settings_service.get_all()
        if settings.get("private_mode"):
            effective_state = "private_mode"
        else:
            effective_state = self.state

        return {
            "state": effective_state,
            "active_session_id": self.active_session_id,
            "private_mode": bool(settings.get("private_mode")),
            "capture_mic": bool(settings.get("capture_mic")),
            "capture_system": bool(settings.get("capture_system")),
            "active_device_name": self.active_device_name or helper_status.get("default_input_device"),
            "permissions": {
                "mic": helper_status.get("mic_permission", "unknown"),
                "system_audio": helper_status.get("system_audio_permission", "unknown"),
                "helper_available": helper_status.get("helper_available", False),
            },
            "input_devices": helper_status.get("input_devices", []),
            "is_speaking": {
                src: seg.is_speaking for src, seg in self._segmenters.items()
            },
            "alerts": list(self.alerts),
        }
