"""Local multilingual embeddings, sqlite-vec vector search, FTS5 keyword search, and semantic linking."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any, Protocol

import numpy as np
import sqlite_vec

from app.db.engine import DatabaseManager
from app.db.models import MemoryEvent, MemoryEventLink, Transcript, utcnow
from app.services.settings_service import SettingsService

logger = logging.getLogger("voide.embeddings")

_FTS_TOKEN_RE = re.compile(r"[A-Za-z0-9_\u0900-\u097F]+")


class EmbedderBackend(Protocol):
    def embed_passages(self, texts: list[str], model_name: str, offline_only: bool = False) -> list[list[float]]: ...

    def embed_query(self, text: str, model_name: str, offline_only: bool = False) -> list[float]: ...


def _normalize_vec(vec: np.ndarray) -> list[float]:
    norm = float(np.linalg.norm(vec))
    if norm > 0.0:
        vec = vec / norm
    return [float(x) for x in vec.tolist()]


class FastEmbedBackend:
    """Lazy-loading ONNX embedding engine powered by fastembed."""

    def __init__(self) -> None:
        self._model_name: str | None = None
        self._model: Any = None

    def _get_model(self, model_name: str, offline_only: bool) -> Any:
        if self._model is not None and self._model_name == model_name:
            return self._model
        from fastembed import TextEmbedding

        self._model = TextEmbedding(
            model_name=model_name,
            local_files_only=offline_only,
        )
        self._model_name = model_name
        return self._model

    def embed_passages(
        self, texts: list[str], model_name: str, offline_only: bool = False
    ) -> list[list[float]]:
        if not texts:
            return []
        model = self._get_model(model_name, offline_only)
        use_e5 = "e5" in model_name.lower()
        prepared = [f"passage: {t}" if use_e5 else t for t in texts]
        vectors = list(model.embed(prepared))
        return [_normalize_vec(np.asarray(v, dtype=np.float32)) for v in vectors]

    def embed_query(
        self, text: str, model_name: str, offline_only: bool = False
    ) -> list[float]:
        model = self._get_model(model_name, offline_only)
        use_e5 = "e5" in model_name.lower()
        prepared = f"query: {text}" if use_e5 else text
        vectors = list(model.embed([prepared]))
        return _normalize_vec(np.asarray(vectors[0], dtype=np.float32))


def _sanitize_fts_query(query: str) -> str:
    tokens = _FTS_TOKEN_RE.findall(query)
    if not tokens:
        return ""
    return " OR ".join(f'"{tok}"' for tok in tokens[:12])


class MemoryVectorService:
    """Manages sqlite-vec embeddings, semantic linking, and hybrid search."""

    def __init__(
        self,
        db: DatabaseManager,
        settings_service: SettingsService,
        embedder: EmbedderBackend | None = None,
    ) -> None:
        self.db = db
        self.settings_service = settings_service
        self.embedder: EmbedderBackend = embedder or FastEmbedBackend()

    def _model_cfg(self) -> tuple[str, bool]:
        settings = self.settings_service.get_all()
        return (
            str(settings.get("embedding_model", "intfloat/multilingual-e5-small")),
            bool(settings.get("offline_only", False)),
        )

    def index_transcripts_batch(self, transcript_ids: list[int]) -> int:
        if not transcript_ids:
            return 0
        with self.db.session() as sess:
            rows = (
                sess.query(Transcript)
                .filter(Transcript.id.in_(transcript_ids))
                .order_by(Transcript.id.asc())
                .all()
            )
            items = [(r.id, r.original_text) for r in rows if r.original_text.strip()]

        if not items:
            return 0

        model_name, offline_only = self._model_cfg()
        vectors = self.embedder.embed_passages(
            [text for _, text in items],
            model_name=model_name,
            offline_only=offline_only,
        )
        with self.db.raw_connection() as conn:
            for (tid, _), vec in zip(items, vectors):
                blob = sqlite_vec.serialize_float32(vec)
                conn.execute("DELETE FROM vec_transcripts WHERE transcript_id = ?", (tid,))
                conn.execute(
                    "INSERT INTO vec_transcripts(transcript_id, embedding) VALUES (?, ?)",
                    (tid, blob),
                )
        return len(items)

    def index_transcript(self, transcript_id: int) -> None:
        self.index_transcripts_batch([transcript_id])

    def index_memory_event_and_link(self, event_id: int) -> list[dict[str, Any]]:
        """Embed a memory event, store in sqlite-vec, and link related historical events."""
        with self.db.session() as sess:
            ev = sess.get(MemoryEvent, event_id)
            if ev is None:
                return []
            keywords = json.loads(ev.keywords) if ev.keywords else []
            kw_text = ", ".join(str(k) for k in keywords)
            doc_text = f"{ev.category}: {ev.title}. {ev.summary} {ev.detailed_notes} {kw_text}".strip()

        model_name, offline_only = self._model_cfg()
        vec = self.embedder.embed_passages(
            [doc_text], model_name=model_name, offline_only=offline_only
        )[0]
        blob = sqlite_vec.serialize_float32(vec)

        threshold = float(self.settings_service.get("similarity_threshold", 0.78))
        candidates: list[tuple[int, float]] = []

        with self.db.raw_connection() as conn:
            conn.execute("DELETE FROM vec_memory_events WHERE memory_event_id = ?", (event_id,))
            conn.execute(
                "INSERT INTO vec_memory_events(memory_event_id, embedding) VALUES (?, ?)",
                (event_id, blob),
            )
            rows = conn.execute(
                """
                SELECT memory_event_id, distance
                FROM vec_memory_events
                WHERE embedding MATCH ? AND k = 12
                ORDER BY distance ASC
                """,
                (blob,),
            ).fetchall()
            for neighbor_id, distance in rows:
                if int(neighbor_id) == event_id:
                    continue
                similarity = max(0.0, min(1.0, 1.0 - float(distance)))
                if similarity >= threshold:
                    candidates.append((int(neighbor_id), round(similarity, 4)))

        created_links: list[dict[str, Any]] = []
        now = utcnow()
        if candidates:
            with self.db.session() as sess:
                for target_id, score in candidates:
                    target_exists = sess.get(MemoryEvent, target_id)
                    if target_exists is None:
                        continue
                    existing = (
                        sess.query(MemoryEventLink)
                        .filter(
                            MemoryEventLink.source_event_id == event_id,
                            MemoryEventLink.target_event_id == target_id,
                        )
                        .one_or_none()
                    )
                    if existing is None:
                        sess.add(
                            MemoryEventLink(
                                source_event_id=event_id,
                                target_event_id=target_id,
                                similarity_score=score,
                                relationship_type="related_topic",
                                created_at=now,
                            )
                        )
                    created_links.append(
                        {
                            "target_event_id": target_id,
                            "title": target_exists.title,
                            "similarity_score": score,
                        }
                    )
        return created_links

    def delete_transcript_embedding(self, transcript_id: int) -> None:
        with self.db.raw_connection() as conn:
            conn.execute("DELETE FROM vec_transcripts WHERE transcript_id = ?", (transcript_id,))

    def delete_memory_event_embedding(self, event_id: int) -> None:
        with self.db.raw_connection() as conn:
            conn.execute("DELETE FROM vec_memory_events WHERE memory_event_id = ?", (event_id,))

    def semantic_search(
        self,
        query: str,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        limit: int = 15,
    ) -> dict[str, list[dict[str, Any]]]:
        if not query.strip():
            return {"memory_events": [], "transcripts": []}

        model_name, offline_only = self._model_cfg()
        q_vec = self.embedder.embed_query(query, model_name=model_name, offline_only=offline_only)
        q_blob = sqlite_vec.serialize_float32(q_vec)

        event_hits: list[tuple[int, float]] = []
        tx_hits: list[tuple[int, float]] = []

        with self.db.raw_connection() as conn:
            ev_rows = conn.execute(
                """
                SELECT memory_event_id, distance
                FROM vec_memory_events
                WHERE embedding MATCH ? AND k = ?
                ORDER BY distance ASC
                """,
                (q_blob, max(limit * 3, 20)),
            ).fetchall()
            event_hits = [(int(r[0]), round(max(0.0, 1.0 - float(r[1])), 4)) for r in ev_rows]

            tx_rows = conn.execute(
                """
                SELECT transcript_id, distance
                FROM vec_transcripts
                WHERE embedding MATCH ? AND k = ?
                ORDER BY distance ASC
                """,
                (q_blob, max(limit * 3, 20)),
            ).fetchall()
            tx_hits = [(int(r[0]), round(max(0.0, 1.0 - float(r[1])), 4)) for r in tx_rows]

        return self._hydrate_hits(event_hits, tx_hits, start_time, end_time, limit)

    def keyword_search(
        self,
        query: str,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        limit: int = 20,
    ) -> dict[str, list[dict[str, Any]]]:
        fts_query = _sanitize_fts_query(query)
        like_pattern = f"%{query.strip()}%"
        matched_events: list[dict[str, Any]] = []
        matched_txs: list[dict[str, Any]] = []

        with self.db.session() as sess:
            ev_q = sess.query(MemoryEvent).filter(
                (MemoryEvent.title.ilike(like_pattern))
                | (MemoryEvent.summary.ilike(like_pattern))
                | (MemoryEvent.detailed_notes.ilike(like_pattern))
                | (MemoryEvent.keywords.ilike(like_pattern))
            )
            if start_time is not None:
                ev_q = ev_q.filter(MemoryEvent.end_time >= start_time)
            if end_time is not None:
                ev_q = ev_q.filter(MemoryEvent.start_time <= end_time)
            for ev in ev_q.order_by(MemoryEvent.start_time.desc()).limit(limit).all():
                matched_events.append(self._serialize_event(ev, score=1.0))

        if fts_query:
            with self.db.raw_connection() as conn:
                rows = conn.execute(
                    """
                    SELECT rowid, bm25(transcripts_fts) as rank
                    FROM transcripts_fts
                    WHERE transcripts_fts MATCH ?
                    ORDER BY rank ASC
                    LIMIT ?
                    """,
                    (fts_query, limit * 2),
                ).fetchall()
                tx_scores = [(int(r[0]), round(1.0 / (1.0 + abs(float(r[1]))), 4)) for r in rows]
        else:
            tx_scores = []

        if tx_scores:
            hydrated = self._hydrate_hits([], tx_scores, start_time, end_time, limit)
            matched_txs = hydrated["transcripts"]

        return {"memory_events": matched_events, "transcripts": matched_txs}

    def _hydrate_hits(
        self,
        event_hits: list[tuple[int, float]],
        tx_hits: list[tuple[int, float]],
        start_time: datetime | None,
        end_time: datetime | None,
        limit: int,
    ) -> dict[str, list[dict[str, Any]]]:
        events_out: list[dict[str, Any]] = []
        txs_out: list[dict[str, Any]] = []

        with self.db.session() as sess:
            if event_hits:
                score_map = dict(event_hits)
                q = sess.query(MemoryEvent).filter(MemoryEvent.id.in_(list(score_map.keys())))
                if start_time is not None:
                    q = q.filter(MemoryEvent.end_time >= start_time)
                if end_time is not None:
                    q = q.filter(MemoryEvent.start_time <= end_time)
                rows = q.all()
                rows.sort(key=lambda r: score_map.get(r.id, 0.0), reverse=True)
                for ev in rows[:limit]:
                    events_out.append(self._serialize_event(ev, score=score_map.get(ev.id, 0.0)))

            if tx_hits:
                score_map_tx = dict(tx_hits)
                q_tx = sess.query(Transcript).filter(Transcript.id.in_(list(score_map_tx.keys())))
                if start_time is not None:
                    q_tx = q_tx.filter(Transcript.end_time >= start_time)
                if end_time is not None:
                    q_tx = q_tx.filter(Transcript.start_time <= end_time)
                tx_rows = q_tx.all()
                tx_rows.sort(key=lambda r: score_map_tx.get(r.id, 0.0), reverse=True)
                for tx in tx_rows[:limit]:
                    txs_out.append(
                        {
                            "id": tx.id,
                            "audio_source": tx.audio_source,
                            "original_text": tx.original_text,
                            "language": tx.language,
                            "confidence": tx.confidence,
                            "start_time": tx.start_time.isoformat(),
                            "end_time": tx.end_time.isoformat(),
                            "score": score_map_tx.get(tx.id, 0.0),
                        }
                    )

        return {"memory_events": events_out, "transcripts": txs_out}

    @staticmethod
    def _serialize_event(ev: MemoryEvent, score: float) -> dict[str, Any]:
        return {
            "id": ev.id,
            "category": ev.category,
            "title": ev.title,
            "summary": ev.summary,
            "detailed_notes": ev.detailed_notes,
            "start_time": ev.start_time.isoformat(),
            "end_time": ev.end_time.isoformat(),
            "keywords": json.loads(ev.keywords) if ev.keywords else [],
            "is_important": ev.is_important,
            "score": score,
        }
