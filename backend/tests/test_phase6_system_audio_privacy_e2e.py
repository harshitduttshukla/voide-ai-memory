"""Phase 6 tests: dual-source system audio, duplicate prevention, sleep/wake, privacy, and full E2E."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.db.models import DailySummary, MemoryEvent, Transcript, TranscriptionJob
from app.services.audio_helper import AudioPacket, HelperEvent
from app.services.capture_manager import CaptureManager
from app.services.context_processor import ContextProcessor
from app.services.daily_summary import DailySummaryService
from app.services.embeddings import MemoryVectorService
from app.services.job_queue import TranscriptionQueueWorker
from app.services.qa_service import AskMemoryService
from app.services.vad import SpeechSegment
from tests.conftest import MockAudioHelper
from tests.test_phase1_vad_capture import amplitude_scorer, make_pcm_frames
from tests.test_phase2_queue_transcription import FakeTranscriber
from tests.test_phase3_llm_context_summary import FakeLLM
from tests.test_phase4_api_endpoints import DeterministicEmbedder


@pytest.mark.asyncio
async def test_dual_source_mic_and_system_audio_and_duplicate_prevention(
    test_db, test_config, settings_service
) -> None:
    helper = MockAudioHelper()
    wake_called = False

    def on_wake() -> None:
        nonlocal wake_called
        wake_called = True

    manager = CaptureManager(
        db=test_db,
        config=test_config,
        settings_service=settings_service,
        on_system_wake=on_wake,
        helper=helper,
        vad_scorer_factory=lambda: amplitude_scorer,
    )
    await manager.start(mic=True, system=True)

    t0 = datetime(2026, 12, 23, 6, 0, 0, tzinfo=timezone.utc)
    pcm = make_pcm_frames(20, 8000) + make_pcm_frames(100, 0)

    await manager.handle_audio_packet(AudioPacket("mic", t0, pcm))
    await manager.handle_audio_packet(AudioPacket("system", t0, pcm))

    # Duplicate exact segment must be rejected by DB uniqueness constraint and WAV cleaned
    dup_seg = SpeechSegment(
        audio_source="mic",
        pcm_bytes=make_pcm_frames(20, 8000),
        start_time=t0,
        end_time=t0 + timedelta(seconds=1),
        speech_ms=640,
        total_ms=640,
    )
    first_id = manager._enqueue_segment(dup_seg)
    second_id = manager._enqueue_segment(dup_seg)
    assert first_id is not None
    assert second_id is None

    # Sleep / wake notifications
    await manager.handle_helper_event(HelperEvent("system_sleep", {"type": "system_sleep"}))
    await manager.handle_helper_event(HelperEvent("system_wake", {"type": "system_wake"}))
    assert wake_called is True
    assert any(a["code"] == "system_sleep" for a in manager.alerts)
    assert any(a["code"] == "system_wake" for a in manager.alerts)

    with test_db.session() as sess:
        jobs = sess.query(TranscriptionJob).all()
        sources = {j.audio_source for j in jobs}
        assert sources == {"mic", "system"}
        assert len(jobs) == 3  # 1 mic VAD + 1 system VAD + 1 unique dup_seg


@pytest.mark.asyncio
async def test_full_end_to_end_pipeline_and_telemetry_safeguards(
    test_db, test_config, settings_service
) -> None:
    assert os.environ.get("HF_HUB_DISABLE_TELEMETRY") == "1"
    assert os.environ.get("DO_NOT_TRACK") == "1"
    assert os.environ.get("ANONYMIZED_TELEMETRY") == "False"
    assert os.environ.get("TOKENIZERS_PARALLELISM") == "false"

    helper = MockAudioHelper()
    embedder = DeterministicEmbedder()
    vec_service = MemoryVectorService(test_db, settings_service, embedder=embedder)

    async def on_tx(tid: int) -> None:
        vec_service.index_transcript(tid)

    async def on_ev(eid: int) -> None:
        vec_service.index_memory_event_and_link(eid)

    transcriber = FakeTranscriber()
    worker = TranscriptionQueueWorker(
        test_db, test_config, settings_service, transcriber=transcriber, on_transcript_saved=on_tx
    )
    manager = CaptureManager(
        db=test_db,
        config=test_config,
        settings_service=settings_service,
        on_job_enqueued=worker.notify,
        helper=helper,
        vad_scorer_factory=lambda: amplitude_scorer,
    )

    # 1) Record mic speech
    await manager.start(mic=True, system=False)
    local_now = datetime.now().astimezone()
    t0 = local_now.replace(hour=10, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    pcm = make_pcm_frames(22, 9000) + make_pcm_frames(100, 0)
    await manager.handle_audio_packet(AudioPacket("mic", t0, pcm))
    await manager.stop()

    # Confirm temp WAV exists before transcription
    wav_files_before = list(test_config.tmp_audio_dir.rglob("*.wav"))
    assert len(wav_files_before) == 1

    # 2) Transcribe & verify safe post-commit audio deletion
    assert await worker.process_next_job() is True
    assert list(test_config.tmp_audio_dir.rglob("*.wav")) == []

    with test_db.session() as sess:
        tx = sess.query(Transcript).one()
        tid = tx.id
        assert tx.audio_source == "mic"

    # 3) Context processing -> memory event + embedding
    llm = FakeLLM(
        structured_responses=[
            {
                "events": [
                    {
                        "category": "Learning",
                        "title": "Studied FastAPI and sqlite-vec",
                        "summary": "Reviewed FastAPI async lifespan and sqlite-vec cosine search.",
                        "detailed_notes": "Local-first architecture notes.",
                        "transcript_ids": [tid],
                        "keywords": ["fastapi", "sqlite"],
                        "is_important": True,
                    }
                ],
                "ignored_transcript_ids": [],
            },
            {
                "overview": "Productive study session on FastAPI and sqlite-vec.",
                "learning_summary": "Learned FastAPI lifespan and sqlite-vec vector queries.",
                "important_events": ["Studied FastAPI and sqlite-vec"],
                "work_completed_or_discussed": [],
                "decisions": [],
                "action_items": [],
                "possible_expenses": [],
                "chronological_timeline": [f"10:00 - Studied FastAPI [Transcript #{tid}]"],
                "detailed_summary": f"Morning learning block [Transcript #{tid}].",
            },
        ],
        text_responses=[f"Today you studied FastAPI and sqlite-vec [Transcript #{tid}]."],
    )

    processor = ContextProcessor(test_db, settings_service, llm, on_event_created=on_ev)
    proc_res = await processor.process_pending_transcripts()
    assert proc_res["created_events"] == 1

    # 4) Daily summary generation
    summary_svc = DailySummaryService(test_db, settings_service, llm)
    today_str = local_now.date().isoformat()
    sum_res = await summary_svc.generate_for_date(today_str, force=True)
    assert sum_res["generated"] is True

    # 5) Ask My Memory
    qa = AskMemoryService(test_db, settings_service, vec_service, llm)
    qa_res = await qa.ask("What did I learn today?")
    assert qa_res["found"] is True
    assert "FastAPI" in qa_res["answer"]

    with test_db.session() as sess:
        assert sess.query(MemoryEvent).count() == 1
        assert sess.query(DailySummary).count() == 1
