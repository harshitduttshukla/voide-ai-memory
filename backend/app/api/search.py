"""Semantic search, keyword search, and Ask My Memory Q&A endpoints."""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request

from app.api.schemas import AskMemoryRequest
from app.services.daily_summary import local_day_bounds_utc
from app.services.llm_client import LLMUnavailableError

router = APIRouter(prefix="/api", tags=["search"])


def _parse_date_range(start_date: Optional[str], end_date: Optional[str]):
    start_utc = None
    end_utc = None
    if start_date:
        start_utc, _ = local_day_bounds_utc(date.fromisoformat(start_date))
    if end_date:
        _, end_utc = local_day_bounds_utc(date.fromisoformat(end_date))
    return start_utc, end_utc


@router.get("/search")
async def search_memories(
    request: Request,
    q: str = Query(default="", min_length=1),
    mode: str = Query(default="hybrid"),  # hybrid | semantic | keyword
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    limit: int = Query(default=15, ge=1, le=100),
) -> dict:
    if mode not in {"hybrid", "semantic", "keyword"}:
        raise HTTPException(status_code=400, detail="mode must be hybrid, semantic, or keyword")

    start_utc, end_utc = _parse_date_range(start_date, end_date)
    vec_service = request.app.state.container.vector_service

    if mode == "semantic":
        return vec_service.semantic_search(q, start_time=start_utc, end_time=end_utc, limit=limit)
    if mode == "keyword":
        return vec_service.keyword_search(q, start_time=start_utc, end_time=end_utc, limit=limit)

    sem = vec_service.semantic_search(q, start_time=start_utc, end_time=end_utc, limit=limit)
    kw = vec_service.keyword_search(q, start_time=start_utc, end_time=end_utc, limit=limit)

    ev_map: dict[int, dict] = {}
    for item in sem["memory_events"] + kw["memory_events"]:
        eid = item["id"]
        if eid not in ev_map or item["score"] > ev_map[eid]["score"]:
            ev_map[eid] = item

    tx_map: dict[int, dict] = {}
    for item in sem["transcripts"] + kw["transcripts"]:
        tid = item["id"]
        if tid not in tx_map or item["score"] > tx_map[tid]["score"]:
            tx_map[tid] = item

    return {
        "memory_events": sorted(ev_map.values(), key=lambda x: x["score"], reverse=True)[:limit],
        "transcripts": sorted(tx_map.values(), key=lambda x: x["score"], reverse=True)[:limit],
    }


@router.post("/ask")
async def ask_my_memory(payload: AskMemoryRequest, request: Request) -> dict:
    start_utc, end_utc = _parse_date_range(payload.start_date, payload.end_date)
    qa_service = request.app.state.container.qa_service
    try:
        return await qa_service.ask(
            payload.question,
            start_time=start_utc,
            end_time=end_utc,
        )
    except LLMUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
