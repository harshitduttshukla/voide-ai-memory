"""Phase 5 tests: sqlite-vec embeddings, semantic linking, embedding deletion, and Ask My Memory."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.db.models import MemoryEvent, MemoryEventLink
from app.main import create_app
from app.services.context_processor import ContextProcessor
from app.services.embeddings import MemoryVectorService
from app.services.qa_service import AskMemoryService
from tests.conftest import MockAudioHelper
from tests.test_phase2_queue_transcription import FakeTranscriber
from tests.test_phase3_llm_context_summary import FakeLLM, _seed_transcript
from tests.test_phase4_api_endpoints import DeterministicEmbedder


@pytest.mark.asyncio
async def test_semantic_memory_linking_docker_example_without_merging(
    test_db, settings_service
) -> None:
    embedder = DeterministicEmbedder()
    vec_service = MemoryVectorService(test_db, settings_service, embedder=embedder)
    settings_service.update({"similarity_threshold": 0.75})

    local_now = datetime.now().astimezone()
    morning_utc = local_now.replace(hour=9, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    afternoon_utc = local_now.replace(hour=13, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    evening_utc = local_now.replace(hour=19, minute=0, second=0, microsecond=0).astimezone(timezone.utc)

    t1 = _seed_transcript(test_db, "Learned Docker images and containers basics.", morning_utc)
    t2 = _seed_transcript(test_db, "Cooked fresh Italian pasta sauce with garlic.", afternoon_utc)
    t3 = _seed_transcript(test_db, "Learned Docker Compose multi-container volumes.", evening_utc)

    llm = FakeLLM(
        structured_responses=[
            {
                "events": [
                    {
                        "category": "Learning",
                        "title": "Learned Docker images and containers",
                        "summary": "Studied Docker container lifecycle and image layers.",
                        "detailed_notes": "Docker images and containers overview.",
                        "transcript_ids": [t1],
                        "keywords": ["docker", "images", "containers"],
                        "is_important": True,
                    }
                ],
                "ignored_transcript_ids": [],
            },
            {
                "events": [
                    {
                        "category": "Personal",
                        "title": "Cooked Italian pasta sauce",
                        "summary": "Made garlic tomato pasta sauce for lunch.",
                        "detailed_notes": "Kitchen notes.",
                        "transcript_ids": [t2],
                        "keywords": ["pasta", "garlic", "cooking"],
                        "is_important": False,
                    }
                ],
                "ignored_transcript_ids": [],
            },
            {
                "events": [
                    {
                        "category": "Learning",
                        "title": "Learned Docker Compose",
                        "summary": "Studied Docker Compose services and container networking.",
                        "detailed_notes": "Docker Compose volumes.",
                        "transcript_ids": [t3],
                        "keywords": ["docker", "compose", "containers"],
                        "is_important": True,
                    }
                ],
                "ignored_transcript_ids": [],
            },
        ]
    )

    async def on_event(eid: int) -> None:
        vec_service.index_memory_event_and_link(eid)

    # Process one at a time via manual batching to simulate morning -> afternoon -> evening
    processor = ContextProcessor(test_db, settings_service, llm, on_event_created=on_event)
    # Process t1
    await processor._process_batch(
        [{"id": t1, "audio_source": "mic", "language": "en", "start_time": morning_utc, "end_time": morning_utc + timedelta(minutes=10), "original_text": "Learned Docker images and containers basics."}],
        "qwen3:4b",
    )
    # Process t2
    await processor._process_batch(
        [{"id": t2, "audio_source": "mic", "language": "en", "start_time": afternoon_utc, "end_time": afternoon_utc + timedelta(minutes=10), "original_text": "Cooked fresh Italian pasta sauce with garlic."}],
        "qwen3:4b",
    )
    # Process t3
    await processor._process_batch(
        [{"id": t3, "audio_source": "mic", "language": "en", "start_time": evening_utc, "end_time": evening_utc + timedelta(minutes=10), "original_text": "Learned Docker Compose multi-container volumes."}],
        "qwen3:4b",
    )

    with test_db.session() as sess:
        events = sess.query(MemoryEvent).order_by(MemoryEvent.start_time.asc()).all()
        assert len(events) == 3  # Separate chronological events preserved!
        docker_morning, pasta_event, docker_evening = events

        links = sess.query(MemoryEventLink).all()
        assert len(links) == 1
        assert {links[0].source_event_id, links[0].target_event_id} == {
            docker_morning.id,
            docker_evening.id,
        }
        assert pasta_event.id not in {links[0].source_event_id, links[0].target_event_id}

    # Semantic search & keyword search
    vec_service.index_transcripts_batch([t1, t2, t3])
    sem = vec_service.semantic_search("Docker containers")
    assert sem["memory_events"][0]["id"] in {docker_morning.id, docker_evening.id}
    kw = vec_service.keyword_search("Compose")
    assert any(tx["id"] == t3 for tx in kw["transcripts"])

    # Ask My Memory grounded answer + explicit missing info fallback
    qa_llm = FakeLLM(text_responses=["On today's session, you learned Docker images/containers and Docker Compose [Memory #1]."])
    qa = AskMemoryService(test_db, settings_service, vec_service, qa_llm)
    ans = await qa.ask("What have I learned about Docker?")
    assert ans["found"] is True
    assert "Docker" in ans["answer"]
    assert len(ans["memory_events"]) >= 2

    missing = await qa.ask("What did I buy in Tokyo in 1998?", start_time=datetime(1998, 1, 1, tzinfo=timezone.utc), end_time=datetime(1998, 12, 31, tzinfo=timezone.utc))
    assert missing["found"] is False
    assert "not found" in missing["answer"].lower()


def test_deleting_memory_and_transcript_removes_embeddings(test_config) -> None:
    app = create_app(
        test_config,
        helper=MockAudioHelper(),
        transcriber=FakeTranscriber(),
        llm=FakeLLM(),
        embedder=DeterministicEmbedder(),
        start_background_workers=False,
    )
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        db = app.state.container.db
        vec = app.state.container.vector_service
        t0 = datetime.now(timezone.utc)
        tid = _seed_transcript(db, "Client discussed Python FastAPI roadmap.", t0)
        vec.index_transcript(tid)

        with db.session() as sess:
            ev = MemoryEvent(
                category="Meeting",
                title="Client FastAPI roadmap",
                summary="Discussed Python API timeline.",
                detailed_notes="",
                start_time=t0,
                end_time=t0 + timedelta(minutes=5),
                keywords='["fastapi"]',
                structured_data="{}",
                is_important=True,
                created_at=t0,
                updated_at=t0,
            )
            sess.add(ev)
            sess.flush()
            eid = ev.id
        vec.index_memory_event_and_link(eid)

        with db.raw_connection() as conn:
            assert conn.execute("SELECT count(*) FROM vec_transcripts WHERE transcript_id = ?", (tid,)).fetchone()[0] == 1
            assert conn.execute("SELECT count(*) FROM vec_memory_events WHERE memory_event_id = ?", (eid,)).fetchone()[0] == 1

        del_tx = client.delete(f"/api/transcripts/{tid}")
        assert del_tx.status_code == 200
        del_ev = client.delete(f"/api/memories/{eid}")
        assert del_ev.status_code == 200

        with db.raw_connection() as conn:
            assert conn.execute("SELECT count(*) FROM vec_transcripts WHERE transcript_id = ?", (tid,)).fetchone()[0] == 0
            assert conn.execute("SELECT count(*) FROM vec_memory_events WHERE memory_event_id = ?", (eid,)).fetchone()[0] == 0
