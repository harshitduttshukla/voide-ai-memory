"""Transcripts and transcription job queue endpoints."""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request

from app.db.models import Transcript, TranscriptionJob
from app.services.daily_summary import local_day_bounds_utc

router = APIRouter(prefix="/api", tags=["transcripts"])


@router.get("/transcripts")
async def list_transcripts(
    request: Request,
    date_str: Optional[str] = Query(default=None, alias="date"),
    audio_source: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict:
    db = request.app.state.container.db
    with db.session() as sess:
        q = sess.query(Transcript)
        if date_str:
            start_utc, end_utc = local_day_bounds_utc(date.fromisoformat(date_str))
            q = q.filter(Transcript.start_time >= start_utc, Transcript.start_time <= end_utc)
        if audio_source:
            q = q.filter(Transcript.audio_source == audio_source)
        total = q.count()
        rows = (
            q.order_by(Transcript.start_time.desc(), Transcript.id.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        items = [
            {
                "id": r.id,
                "job_id": r.job_id,
                "session_id": r.session_id,
                "audio_source": r.audio_source,
                "original_text": r.original_text,
                "language": r.language,
                "confidence": r.confidence,
                "processing_status": r.processing_status,
                "context_processed_at": r.context_processed_at.isoformat() if r.context_processed_at else None,
                "start_time": r.start_time.isoformat(),
                "end_time": r.end_time.isoformat(),
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    return {"items": items, "total": total}


@router.delete("/transcripts/{transcript_id}")
async def delete_transcript(transcript_id: int, request: Request) -> dict:
    container = request.app.state.container
    with container.db.session() as sess:
        row = sess.get(Transcript, transcript_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Transcript not found")
        sess.delete(row)
    container.vector_service.delete_transcript_embedding(transcript_id)
    return {"deleted": True, "transcript_id": transcript_id}


@router.get("/jobs")
async def list_jobs(
    request: Request,
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict:
    container = request.app.state.container
    stats = container.job_worker.get_queue_stats()
    with container.db.session() as sess:
        q = sess.query(TranscriptionJob)
        if status:
            q = q.filter(TranscriptionJob.status == status)
        rows = q.order_by(TranscriptionJob.created_at.desc(), TranscriptionJob.id.desc()).limit(limit).all()
        items = [
            {
                "id": j.id,
                "session_id": j.session_id,
                "audio_source": j.audio_source,
                "status": j.status,
                "retry_count": j.retry_count,
                "error_message": j.error_message,
                "start_time": j.start_time.isoformat(),
                "end_time": j.end_time.isoformat(),
                "created_at": j.created_at.isoformat(),
                "completed_at": j.completed_at.isoformat() if j.completed_at else None,
                "audio_deleted_at": j.audio_deleted_at.isoformat() if j.audio_deleted_at else None,
            }
            for j in rows
        ]
    return {"stats": stats, "items": items}


@router.post("/jobs/{job_id}/retry")
async def retry_job(job_id: int, request: Request) -> dict:
    ok = request.app.state.container.job_worker.retry_failed_job(job_id)
    if not ok:
        raise HTTPException(status_code=400, detail="Job cannot be retried or audio missing.")
    return {"retried": True, "job_id": job_id}


@router.delete("/jobs/{job_id}/audio")
async def discard_failed_audio(job_id: int, request: Request) -> dict:
    ok = request.app.state.container.job_worker.discard_failed_job_audio(job_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Failed job not found")
    return {"discarded": True, "job_id": job_id}
