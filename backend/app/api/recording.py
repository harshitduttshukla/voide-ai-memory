"""Recording control and macOS audio permission endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.api.schemas import StartRecordingRequest

router = APIRouter(prefix="/api/recording", tags=["recording"])


@router.get("/status")
async def get_recording_status(request: Request) -> dict:
    return await request.app.state.container.capture_manager.get_status()


@router.post("/start")
async def start_recording(payload: StartRecordingRequest, request: Request) -> dict:
    manager = request.app.state.container.capture_manager
    try:
        return await manager.start(mic=payload.mic, system=payload.system)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/pause")
async def pause_recording(request: Request) -> dict:
    return await request.app.state.container.capture_manager.pause()


@router.post("/resume")
async def resume_recording(request: Request) -> dict:
    try:
        return await request.app.state.container.capture_manager.resume()
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/stop")
async def stop_recording(request: Request) -> dict:
    return await request.app.state.container.capture_manager.stop()


@router.post("/permissions/{target}")
async def request_audio_permission(target: str, request: Request) -> dict:
    if target not in {"mic", "system"}:
        raise HTTPException(status_code=400, detail="target must be 'mic' or 'system'")
    return await request.app.state.container.capture_manager.helper.request_permission(target)
