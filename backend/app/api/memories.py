"""Memory events timeline, linking, and on-demand context processing endpoints."""

from __future__ import annotations

import json
from datetime import date
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request

from app.db.models import MemoryEvent, MemoryEventLink
from app.services.daily_summary import local_day_bounds_utc
from app.services.llm_client import InvalidLLMResponseError, LLMUnavailableError

router = APIRouter(prefix="/api/memories", tags=["memories"])


@router.get("")
async def list_memory_events(
    request: Request,
    date_str: Optional[str] = Query(default=None, alias="date"),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    important_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict:
    db = request.app.state.container.db
    with db.session() as sess:
        q = sess.query(MemoryEvent)
        if date_str:
            s_utc, e_utc = local_day_bounds_utc(date.fromisoformat(date_str))
            q = q.filter(MemoryEvent.end_time >= s_utc, MemoryEvent.start_time <= e_utc)
        else:
            if start_date:
                s_utc, _ = local_day_bounds_utc(date.fromisoformat(start_date))
                q = q.filter(MemoryEvent.end_time >= s_utc)
            if end_date:
                _, e_utc = local_day_bounds_utc(date.fromisoformat(end_date))
                q = q.filter(MemoryEvent.start_time <= e_utc)
        if category:
            q = q.filter(MemoryEvent.category == category)
        if important_only:
            q = q.filter(MemoryEvent.is_important.is_(True))

        total = q.count()
        rows = (
            q.order_by(MemoryEvent.start_time.desc(), MemoryEvent.id.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        event_ids = [r.id for r in rows]

        links_map: dict[int, list[dict]] = {eid: [] for eid in event_ids}
        if event_ids:
            links = (
                sess.query(MemoryEventLink)
                .filter(
                    (MemoryEventLink.source_event_id.in_(event_ids))
                    | (MemoryEventLink.target_event_id.in_(event_ids))
                )
                .all()
            )
            linked_target_ids = {
                lk.target_event_id if lk.source_event_id in links_map else lk.source_event_id
                for lk in links
            }
            target_titles = {}
            if linked_target_ids:
                for te in sess.query(MemoryEvent).filter(MemoryEvent.id.in_(list(linked_target_ids))).all():
                    target_titles[te.id] = {
                        "id": te.id,
                        "title": te.title,
                        "category": te.category,
                        "start_time": te.start_time.isoformat(),
                    }
            for lk in links:
                if lk.source_event_id in links_map and lk.target_event_id in target_titles:
                    links_map[lk.source_event_id].append(
                        {
                            **target_titles[lk.target_event_id],
                            "similarity_score": lk.similarity_score,
                            "relationship_type": lk.relationship_type,
                        }
                    )
                if lk.target_event_id in links_map and lk.source_event_id in target_titles:
                    links_map[lk.target_event_id].append(
                        {
                            **target_titles[lk.source_event_id],
                            "similarity_score": lk.similarity_score,
                            "relationship_type": lk.relationship_type,
                        }
                    )

        items = []
        for ev in rows:
            txs = sorted(ev.transcripts, key=lambda t: t.start_time)
            items.append(
                {
                    "id": ev.id,
                    "category": ev.category,
                    "title": ev.title,
                    "summary": ev.summary,
                    "detailed_notes": ev.detailed_notes,
                    "start_time": ev.start_time.isoformat(),
                    "end_time": ev.end_time.isoformat(),
                    "keywords": json.loads(ev.keywords) if ev.keywords else [],
                    "structured_data": json.loads(ev.structured_data) if ev.structured_data else {},
                    "is_important": ev.is_important,
                    "created_at": ev.created_at.isoformat(),
                    "updated_at": ev.updated_at.isoformat(),
                    "linked_events": links_map.get(ev.id, []),
                    "transcripts": [
                        {
                            "id": t.id,
                            "audio_source": t.audio_source,
                            "original_text": t.original_text,
                            "language": t.language,
                            "confidence": t.confidence,
                            "start_time": t.start_time.isoformat(),
                            "end_time": t.end_time.isoformat(),
                        }
                        for t in txs
                    ],
                }
            )
    return {"items": items, "total": total}


@router.post("/process-now")
async def process_context_now(request: Request) -> dict:
    processor = request.app.state.container.context_processor
    try:
        return await processor.process_pending_transcripts()
    except LLMUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except InvalidLLMResponseError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.delete("/{event_id}")
async def delete_memory_event(event_id: int, request: Request) -> dict:
    container = request.app.state.container
    with container.db.session() as sess:
        row = sess.get(MemoryEvent, event_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Memory event not found")
        sess.delete(row)
    container.vector_service.delete_memory_event_embedding(event_id)
    return {"deleted": True, "event_id": event_id}
