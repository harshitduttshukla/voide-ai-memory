"""Phase 4 tests: FastAPI REST endpoints, dashboard static serving, and localhost security."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import MockAudioHelper
from tests.test_phase2_queue_transcription import FakeTranscriber
from tests.test_phase3_llm_context_summary import FakeLLM


class DeterministicEmbedder:
    """Offline deterministic 384-d bag-of-topics embedder for fast unit/integration tests."""

    TOPICS = [
        ("docker", ["docker", "container", "containers", "compose", "image", "images", "volume"]),
        ("python", ["python", "fastapi", "sqlite", "alembic", "async", "pytest"]),
        ("cooking", ["pasta", "sauce", "recipe", "garlic", "tomato", "kitchen"]),
        ("finance", ["expense", "coffee", "rupees", "budget", "invoice", "client"]),
        ("meeting", ["client", "roadmap", "deadline", "sprint", "sync"]),
    ]

    def _encode(self, text: str) -> list[float]:
        import math

        vec = [0.0] * 384
        low = text.lower()
        for idx, (_topic, words) in enumerate(self.TOPICS):
            score = sum(1.0 for w in words if w in low)
            vec[idx] = score
        # Add mild character n-gram hash signal into dims 10..60 for general phrases
        for word in low.split():
            h = sum(ord(c) for c in word) % 50
            vec[10 + h] += 0.25
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_passages(self, texts: list[str], model_name: str, offline_only: bool = False) -> list[list[float]]:
        return [self._encode(t) for t in texts]

    def embed_query(self, text: str, model_name: str, offline_only: bool = False) -> list[float]:
        return self._encode(text)


def test_api_recording_settings_health_and_host_security(test_config) -> None:
    app = create_app(
        test_config,
        helper=MockAudioHelper(),
        transcriber=FakeTranscriber(),
        llm=FakeLLM(),
        embedder=DeterministicEmbedder(),
        start_background_workers=False,
    )
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        hdata = health.json()
        assert hdata["status"] == "ok"
        assert hdata["system"]["telemetry_disabled"] is True

        rec = client.post("/api/recording/start", json={"mic": True, "system": False})
        assert rec.status_code == 200
        assert rec.json()["state"] == "recording"

        paused = client.post("/api/recording/pause")
        assert paused.status_code == 200
        assert paused.json()["state"] == "paused"

        resumed = client.post("/api/recording/resume")
        assert resumed.status_code == 200
        assert resumed.json()["state"] == "recording"

        priv = client.post("/api/privacy/private-mode", json={"enabled": True})
        assert priv.status_code == 200
        assert priv.json()["state"] == "private_mode"

        # Recording start must fail while private mode is enabled
        denied = client.post("/api/recording/start", json={"mic": True})
        assert denied.status_code == 403

        # Settings update
        upd = client.put("/api/settings", json={"updates": {"silence_threshold_sec": 4.5, "private_mode": False}})
        assert upd.status_code == 200
        assert upd.json()["settings"]["silence_threshold_sec"] == 4.5
        assert upd.json()["settings"]["private_mode"] is False

        # Non-local Host header rejected by TrustedHostMiddleware
        bad_host = client.get("/api/health", headers={"Host": "evil.example.com"})
        assert bad_host.status_code == 400
