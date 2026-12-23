"""Application configuration and telemetry safeguards."""

from __future__ import annotations

import os
from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Disable external telemetry at process startup before importing ML libraries.
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("DO_NOT_TRACK", "1")
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class AppConfig(BaseSettings):
    """Runtime configuration loaded from environment variables or defaults."""

    model_config = SettingsConfigDict(
        env_prefix="VOIDE_",
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = Field(default="127.0.0.1")
    port: int = Field(default=8765)
    data_dir: Path = Field(default_factory=lambda: PROJECT_ROOT / "data")
    audio_helper_path: Path = Field(
        default_factory=lambda: PROJECT_ROOT / "native" / "bin" / "voide-audio-helper"
    )

    # Transcription
    whisper_model: str = Field(default="mlx-community/whisper-small-mlx")
    language_mode: str = Field(default="auto")  # auto | en | hi | hinglish

    # Local LLM
    ollama_base_url: str = Field(default="http://127.0.0.1:11434")
    ollama_model: str = Field(default="qwen3:4b")

    # Embeddings
    embedding_model: str = Field(default="intfloat/multilingual-e5-small")
    embedding_dim: int = Field(default=384)

    # VAD & Audio Chunking
    sample_rate: int = Field(default=16000)
    silence_threshold_sec: float = Field(default=3.0)
    min_speech_ms: int = Field(default=500)
    pre_roll_ms: int = Field(default=500)
    post_roll_ms: int = Field(default=500)
    max_chunk_sec: float = Field(default=60.0)
    vad_threshold: float = Field(default=0.5)

    # Queue & Reliability
    max_pending_jobs: int = Field(default=50)
    max_retries: int = Field(default=3)
    min_free_disk_mb: int = Field(default=500)
    failed_audio_retention_hours: int = Field(default=72)

    # Context & Summaries
    context_interval_min: int = Field(default=30)
    daily_summary_time: str = Field(default="23:59")
    similarity_threshold: float = Field(default=0.78)

    # Privacy & Input Sources
    capture_mic: bool = Field(default=True)
    capture_system: bool = Field(default=False)
    private_mode: bool = Field(default=False)
    redact_sensitive_info: bool = Field(default=False)
    offline_only: bool = Field(default=False)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "voide.db"

    @property
    def tmp_audio_dir(self) -> Path:
        return self.data_dir / "tmp_audio"

    def ensure_directories(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.tmp_audio_dir.mkdir(parents=True, exist_ok=True)
