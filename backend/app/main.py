"""FastAPI application factory, lifecycle management, and localhost security boundaries."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.staticfiles import StaticFiles

from app.api import memories, recording, search, settings, summaries, transcripts
from app.config import PROJECT_ROOT, AppConfig
from app.db.engine import DatabaseManager
from app.db.migrations import run_migrations
from app.logging_utils import configure_logging
from app.services.capture_manager import CaptureManager
from app.services.context_processor import ContextProcessor
from app.services.daily_summary import DailySummaryService
from app.services.embeddings import EmbedderBackend, MemoryVectorService
from app.services.job_queue import TranscriptionQueueWorker
from app.services.llm_client import LLMBackend, OllamaClient
from app.services.qa_service import AskMemoryService
from app.services.settings_service import SettingsService
from app.services.transcriber import TranscriberBackend


class AppContainer:
    """Dependency container wiring all local-first services together."""

    def __init__(
        self,
        config: AppConfig,
        *,
        helper: Any = None,
        transcriber: TranscriberBackend | None = None,
        llm: LLMBackend | None = None,
        embedder: EmbedderBackend | None = None,
        vad_scorer_factory: Any = None,
    ) -> None:
        self.config = config
        self.config.ensure_directories()
        run_migrations(self.config.db_path, embedding_dim=self.config.embedding_dim)
        self.db = DatabaseManager(self.config.db_path, embedding_dim=self.config.embedding_dim)
        self.settings_service = SettingsService(self.db, self.config)
        self.llm_client: LLMBackend = llm or OllamaClient(self.config.ollama_base_url)
        self.vector_service = MemoryVectorService(
            self.db, self.settings_service, embedder=embedder
        )
        self.daily_summary_service = DailySummaryService(
            self.db, self.settings_service, self.llm_client
        )

        async def _on_event_created(event_id: int) -> None:
            await asyncio.to_thread(self.vector_service.index_memory_event_and_link, event_id)

        self.context_processor = ContextProcessor(
            self.db,
            self.settings_service,
            self.llm_client,
            on_event_created=_on_event_created,
        )

        async def _on_transcript_saved(transcript_id: int) -> None:
            await asyncio.to_thread(self.vector_service.index_transcript, transcript_id)

        self.job_worker = TranscriptionQueueWorker(
            self.db,
            self.config,
            self.settings_service,
            transcriber=transcriber,
            on_transcript_saved=_on_transcript_saved,
        )
        self.qa_service = AskMemoryService(
            self.db,
            self.settings_service,
            self.vector_service,
            self.llm_client,
        )

        def _on_system_wake() -> None:
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(self.daily_summary_service.check_and_generate_missed())
            except RuntimeError:
                pass

        self.capture_manager = CaptureManager(
            self.db,
            self.config,
            self.settings_service,
            on_job_enqueued=self.job_worker.notify,
            on_system_wake=_on_system_wake,
            helper=helper,
            vad_scorer_factory=vad_scorer_factory,
        )


def create_app(
    config: AppConfig | None = None,
    *,
    helper: Any = None,
    transcriber: TranscriberBackend | None = None,
    llm: LLMBackend | None = None,
    embedder: EmbedderBackend | None = None,
    vad_scorer_factory: Any = None,
    start_background_workers: bool = True,
) -> FastAPI:
    configure_logging()
    cfg = config or AppConfig()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        container = AppContainer(
            cfg,
            helper=helper,
            transcriber=transcriber,
            llm=llm,
            embedder=embedder,
            vad_scorer_factory=vad_scorer_factory,
        )
        app.state.container = container
        if start_background_workers:
            await container.job_worker.start()
            await container.context_processor.start()
            await container.daily_summary_service.start()
        else:
            container.job_worker.recover_on_startup()
        try:
            yield
        finally:
            if container.capture_manager.state in {"recording", "paused"}:
                await container.capture_manager.stop()
            await container.job_worker.stop()
            await container.context_processor.stop()
            await container.daily_summary_service.stop()
            container.db.dispose()

    app = FastAPI(
        title="Voide — Local Personal Memory Assistant",
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["127.0.0.1", "localhost", "testserver"],
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            f"http://127.0.0.1:{cfg.port}",
            f"http://localhost:{cfg.port}",
            "http://127.0.0.1:5173",
            "http://localhost:5173",
        ],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["*"],
    )

    app.include_router(recording.router)
    app.include_router(transcripts.router)
    app.include_router(memories.router)
    app.include_router(summaries.router)
    app.include_router(search.router)
    app.include_router(settings.router)

    dist_dir = PROJECT_ROOT / "frontend" / "dist"
    if dist_dir.exists() and (dist_dir / "index.html").exists():
        app.mount("/", StaticFiles(directory=str(dist_dir), html=True), name="frontend")

    return app


app = create_app()
