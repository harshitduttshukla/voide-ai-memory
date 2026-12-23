"""Settings, privacy controls, and local system health endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.api.schemas import PrivateModeRequest, SettingsUpdateRequest
from app.services.monitor import collect_system_metrics
from app.services.settings_service import ALLOWED_WHISPER_MODELS

router = APIRouter(prefix="/api", tags=["settings"])


@router.get("/settings")
async def get_settings(request: Request) -> dict:
    container = request.app.state.container
    return {
        "settings": container.settings_service.get_all(),
        "whisper_presets": ALLOWED_WHISPER_MODELS,
    }


@router.put("/settings")
async def update_settings(payload: SettingsUpdateRequest, request: Request) -> dict:
    container = request.app.state.container
    try:
        updated = container.settings_service.update(payload.updates)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if "private_mode" in payload.updates:
        await container.capture_manager.set_private_mode(bool(updated["private_mode"]))
    elif "capture_mic" in payload.updates or "capture_system" in payload.updates:
        await container.capture_manager.apply_source_settings(
            mic=bool(updated["capture_mic"]),
            system=bool(updated["capture_system"]),
        )
    return {
        "settings": updated,
        "whisper_presets": ALLOWED_WHISPER_MODELS,
    }


@router.post("/privacy/private-mode")
async def toggle_private_mode(payload: PrivateModeRequest, request: Request) -> dict:
    return await request.app.state.container.capture_manager.set_private_mode(payload.enabled)


@router.get("/health")
async def get_system_health(request: Request) -> dict:
    container = request.app.state.container
    ollama = await container.llm_client.check_health()
    queue_stats = container.job_worker.get_queue_stats()
    system = await collect_system_metrics(container.config)
    recording = await container.capture_manager.get_status()
    return {
        "status": "ok",
        "ollama": ollama,
        "queue": queue_stats,
        "context_processor": {
            "last_run_at": container.context_processor.last_run_at,
            "last_latency_sec": container.context_processor.last_latency_sec,
            "last_error": container.context_processor.last_error,
        },
        "daily_summary": {
            "last_error": container.daily_summary_service.last_error,
        },
        "recording": recording,
        "system": system,
    }
