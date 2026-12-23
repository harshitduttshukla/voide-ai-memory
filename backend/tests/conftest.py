"""Shared pytest fixtures for Voide backend tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.config import AppConfig
from app.db.engine import DatabaseManager
from app.db.migrations import run_migrations
from app.services.audio_helper import EventCallback, PacketCallback
from app.services.settings_service import SettingsService


class MockAudioHelper:
    """In-memory mock of NativeAudioHelper for headless macOS testing."""

    def __init__(self) -> None:
        self.is_running = False
        self.paused = False
        self.mic = True
        self.system = False
        self.on_packet: PacketCallback | None = None
        self.on_event: EventCallback | None = None
        self.commands: list[str] = []

    async def get_status(self) -> dict[str, Any]:
        return {
            "helper_available": True,
            "mic_permission": "authorized",
            "system_audio_permission": "authorized",
            "default_input_device": "Mock MacBook Mic",
            "input_devices": [{"id": "mock-mic", "name": "Mock MacBook Mic", "is_default": True}],
        }

    async def request_permission(self, target: str) -> dict[str, Any]:
        return await self.get_status()

    async def start(
        self,
        mic: bool,
        system: bool,
        on_packet: PacketCallback,
        on_event: EventCallback,
    ) -> None:
        self.is_running = True
        self.paused = False
        self.mic = mic
        self.system = system
        self.on_packet = on_packet
        self.on_event = on_event
        self.commands.append(f"START mic={mic} system={system}")

    async def pause(self) -> None:
        self.paused = True
        self.commands.append("PAUSE")

    async def resume(self) -> None:
        self.paused = False
        self.commands.append("RESUME")

    async def set_sources(self, mic: bool, system: bool) -> None:
        self.mic = mic
        self.system = system
        self.commands.append(f"SET_SOURCES mic={mic} system={system}")

    async def stop(self) -> None:
        self.is_running = False
        self.paused = False
        self.commands.append("STOP")


@pytest.fixture
def test_config(tmp_path: Path) -> AppConfig:
    cfg = AppConfig(
        data_dir=tmp_path / "data",
        ollama_base_url="http://127.0.0.1:11434",
        offline_only=True,
    )
    cfg.ensure_directories()
    return cfg


@pytest.fixture
def test_db(test_config: AppConfig) -> DatabaseManager:
    run_migrations(test_config.db_path, embedding_dim=test_config.embedding_dim)
    db = DatabaseManager(test_config.db_path, embedding_dim=test_config.embedding_dim)
    yield db
    db.dispose()


@pytest.fixture
def settings_service(test_db: DatabaseManager, test_config: AppConfig) -> SettingsService:
    return SettingsService(test_db, test_config)
