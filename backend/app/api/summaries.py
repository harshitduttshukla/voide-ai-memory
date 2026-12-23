"""Daily summaries API endpoints."""

from __future__ import annotations

import json
from datetime import date

from fastapi import APIRouter, HTTPException, Query, Request

from app.api.schemas import GenerateSummaryRequest
from app.db.models import DailySummary
from app.services.llm_client import InvalidLLMResponseError, LLMUnavailableError

router = APIRouter(prefix="/api/summaries", tags=["summaries"])


def _serialize_summary(row: DailySummary) -> dict:
    return {
        "id": row.id,
        "date": row.date,
        "overview": row.overview,
        "learning_summary": row.learning_summary,
        "important_events": json.loads(row.important_events) if row.important_events else [],
        "action_items": json.loads(row.action_items) if row.action_items else [],
        "decisions": json.loads(row.decisions) if row.decisions else [],
        "possible_expenses": json.loads(row.possible_expenses) if row.possible_expenses else [],
        "detailed_summary": row.detailed_summary,
        "transcript_refs": json.loads(row.transcript_refs) if row.transcript_refs else [],
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }


@router.get("")
async def list_daily_summaries(
    request: Request,
    limit: int = Query(default=30, ge=1, le=365),
) -> dict:
    db = request.app.state.container.db
    with db.session() as sess:
        rows = (
            sess.query(DailySummary)
            .order_by(DailySummary.date.desc())
            .limit(limit)
            .all()
        )
        return {"items": [_serialize_summary(r) for r in rows]}


@router.get("/{date_str}")
async def get_daily_summary(date_str: str, request: Request) -> dict:
    date.fromisoformat(date_str)
    db = request.app.state.container.db
    with db.session() as sess:
        row = sess.query(DailySummary).filter(DailySummary.date == date_str).one_or_none()
        return {"summary": _serialize_summary(row) if row is not None else None}


@router.post("/{date_str}/generate")
async def generate_daily_summary(
    date_str: str,
    request: Request,
    payload: GenerateSummaryRequest | None = None,
) -> dict:
    try:
        date.fromisoformat(date_str)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid date format; expected YYYY-MM-DD") from exc

    force = True if payload is None else payload.force
    service = request.app.state.container.daily_summary_service
    try:
        result = await service.generate_for_date(date_str, force=force)
    except LLMUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except InvalidLLMResponseError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    with request.app.state.container.db.session() as sess:
        row = sess.query(DailySummary).filter(DailySummary.date == date_str).one_or_none()
        return {
            **result,
            "summary": _serialize_summary(row) if row is not None else None,
        }
