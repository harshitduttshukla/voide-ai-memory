"""Runtime settings persistence backed by SQLite settings table."""

from __future__ import annotations

import json
import re
from typing import Any

from app.config import AppConfig
from app.db.engine import DatabaseManager
from app.db.models import Setting, utcnow

ALLOWED_WHISPER_MODELS = {
    "tiny": "mlx-community/whisper-tiny-mlx",
    "base": "mlx-community/whisper-base-mlx",
    "small": "mlx-community/whisper-small-mlx",
    "medium": "mlx-community/whisper-medium-mlx",
    "large-v3-turbo": "mlx-community/whisper-large-v3-turbo",
}

CONFIGURABLE_KEYS = {
    "whisper_model",
    "language_mode",
    "ollama_model",
    "embedding_model",
    "silence_threshold_sec",
    "min_speech_ms",
    "pre_roll_ms",
    "post_roll_ms",
    "max_chunk_sec",
    "vad_threshold",
    "context_interval_min",
    "daily_summary_time",
    "failed_audio_retention_hours",
    "similarity_threshold",
    "capture_mic",
    "capture_system",
    "private_mode",
    "redact_sensitive_info",
    "offline_only",
}


class SettingsService:
    """Loads defaults from AppConfig and persists overrides in SQLite."""

    def __init__(self, db: DatabaseManager, config: AppConfig) -> None:
        self.db = db
        self.config = config

    def defaults(self) -> dict[str, Any]:
        return {
            "whisper_model": self.config.whisper_model,
            "language_mode": self.config.language_mode,
            "ollama_model": self.config.ollama_model,
            "embedding_model": self.config.embedding_model,
            "silence_threshold_sec": self.config.silence_threshold_sec,
            "min_speech_ms": self.config.min_speech_ms,
            "pre_roll_ms": self.config.pre_roll_ms,
            "post_roll_ms": self.config.post_roll_ms,
            "max_chunk_sec": self.config.max_chunk_sec,
            "vad_threshold": self.config.vad_threshold,
            "context_interval_min": self.config.context_interval_min,
            "daily_summary_time": self.config.daily_summary_time,
            "failed_audio_retention_hours": self.config.failed_audio_retention_hours,
            "similarity_threshold": self.config.similarity_threshold,
            "capture_mic": self.config.capture_mic,
            "capture_system": self.config.capture_system,
            "private_mode": self.config.private_mode,
            "redact_sensitive_info": self.config.redact_sensitive_info,
            "offline_only": self.config.offline_only,
        }

    def get_all(self) -> dict[str, Any]:
        merged = self.defaults()
        with self.db.session() as sess:
            rows = sess.query(Setting).all()
            for row in rows:
                if row.key in CONFIGURABLE_KEYS:
                    try:
                        merged[row.key] = json.loads(row.value)
                    except json.JSONDecodeError:
                        merged[row.key] = row.value
        return merged

    def get(self, key: str, default: Any = None) -> Any:
        all_settings = self.get_all()
        return all_settings.get(key, default)

    def update(self, updates: dict[str, Any]) -> dict[str, Any]:
        validated = self._validate_updates(updates)
        now = utcnow()
        with self.db.session() as sess:
            for key, value in validated.items():
                existing = sess.get(Setting, key)
                serialized = json.dumps(value)
                if existing is None:
                    sess.add(Setting(key=key, value=serialized, updated_at=now))
                else:
                    existing.value = serialized
                    existing.updated_at = now
        return self.get_all()

    def _validate_updates(self, updates: dict[str, Any]) -> dict[str, Any]:
        cleaned: dict[str, Any] = {}
        for key, value in updates.items():
            if key not in CONFIGURABLE_KEYS:
                raise ValueError(f"Unknown setting key: {key}")
            if key == "whisper_model":
                val = str(value).strip()
                cleaned[key] = ALLOWED_WHISPER_MODELS.get(val, val)
            elif key == "language_mode":
                val = str(value).lower()
                if val not in {"auto", "en", "hi", "hinglish"}:
                    raise ValueError("language_mode must be auto, en, hi, or hinglish")
                cleaned[key] = val
            elif key == "silence_threshold_sec":
                num = float(value)
                if not 0.5 <= num <= 30.0:
                    raise ValueError("silence_threshold_sec must be between 0.5 and 30.0")
                cleaned[key] = num
            elif key == "min_speech_ms":
                num_i = int(value)
                if not 100 <= num_i <= 10000:
                    raise ValueError("min_speech_ms must be between 100 and 10000")
                cleaned[key] = num_i
            elif key in {"pre_roll_ms", "post_roll_ms"}:
                num_i = int(value)
                if not 0 <= num_i <= 5000:
                    raise ValueError(f"{key} must be between 0 and 5000")
                cleaned[key] = num_i
            elif key == "max_chunk_sec":
                num = float(value)
                if not 5.0 <= num <= 300.0:
                    raise ValueError("max_chunk_sec must be between 5.0 and 300.0")
                cleaned[key] = num
            elif key == "vad_threshold":
                num = float(value)
                if not 0.1 <= num <= 0.95:
                    raise ValueError("vad_threshold must be between 0.1 and 0.95")
                cleaned[key] = num
            elif key == "context_interval_min":
                num_i = int(value)
                if not 1 <= num_i <= 240:
                    raise ValueError("context_interval_min must be between 1 and 240")
                cleaned[key] = num_i
            elif key == "daily_summary_time":
                val = str(value).strip()
                if not re.match(r"^(?:[01]\d|2[0-3]):[0-5]\d$", val):
                    raise ValueError("daily_summary_time must match HH:MM (24-hour)")
                cleaned[key] = val
            elif key == "failed_audio_retention_hours":
                num_i = int(value)
                if not 1 <= num_i <= 720:
                    raise ValueError("failed_audio_retention_hours must be between 1 and 720")
                cleaned[key] = num_i
            elif key == "similarity_threshold":
                num = float(value)
                if not 0.3 <= num <= 0.99:
                    raise ValueError("similarity_threshold must be between 0.3 and 0.99")
                cleaned[key] = num
            elif key in {
                "capture_mic",
                "capture_system",
                "private_mode",
                "redact_sensitive_info",
                "offline_only",
            }:
                cleaned[key] = bool(value)
            else:
                cleaned[key] = str(value).strip()
        return cleaned
