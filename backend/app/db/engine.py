"""SQLite database engine with WAL mode and sqlite-vec support."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import sqlite_vec
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.db.models import Base


def configure_sqlite_connection(dbapi_connection: sqlite3.Connection) -> None:
    """Configure WAL mode, foreign keys, busy timeout, and load sqlite-vec."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA synchronous=NORMAL;")
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.execute("PRAGMA busy_timeout=10000;")
    cursor.execute("PRAGMA temp_store=MEMORY;")
    cursor.close()

    if hasattr(dbapi_connection, "enable_load_extension"):
        dbapi_connection.enable_load_extension(True)
        sqlite_vec.load(dbapi_connection)
        dbapi_connection.enable_load_extension(False)
    else:
        raise RuntimeError(
            "Python sqlite3 does not support extension loading. "
            "Use Python 3.12 via uv (.venv) to load sqlite-vec."
        )


def ensure_virtual_tables(dbapi_connection: sqlite3.Connection, embedding_dim: int = 384) -> None:
    """Ensure sqlite-vec virtual tables and FTS5 tables exist."""
    cursor = dbapi_connection.cursor()
    cursor.execute(
        f"""
        CREATE VIRTUAL TABLE IF NOT EXISTS vec_transcripts USING vec0(
            transcript_id INTEGER PRIMARY KEY,
            embedding float[{int(embedding_dim)}] distance_metric=cosine
        );
        """
    )
    cursor.execute(
        f"""
        CREATE VIRTUAL TABLE IF NOT EXISTS vec_memory_events USING vec0(
            memory_event_id INTEGER PRIMARY KEY,
            embedding float[{int(embedding_dim)}] distance_metric=cosine
        );
        """
    )
    cursor.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS transcripts_fts USING fts5(
            original_text,
            language,
            audio_source,
            content='transcripts',
            content_rowid='id'
        );
        """
    )
    cursor.execute(
        """
        CREATE TRIGGER IF NOT EXISTS transcripts_ai AFTER INSERT ON transcripts BEGIN
            INSERT INTO transcripts_fts(rowid, original_text, language, audio_source)
            VALUES (new.id, new.original_text, new.language, new.audio_source);
        END;
        """
    )
    cursor.execute(
        """
        CREATE TRIGGER IF NOT EXISTS transcripts_ad AFTER DELETE ON transcripts BEGIN
            INSERT INTO transcripts_fts(transcripts_fts, rowid, original_text, language, audio_source)
            VALUES('delete', old.id, old.original_text, old.language, old.audio_source);
        END;
        """
    )
    cursor.execute(
        """
        CREATE TRIGGER IF NOT EXISTS transcripts_au AFTER UPDATE ON transcripts BEGIN
            INSERT INTO transcripts_fts(transcripts_fts, rowid, original_text, language, audio_source)
            VALUES('delete', old.id, old.original_text, old.language, old.audio_source);
            INSERT INTO transcripts_fts(rowid, original_text, language, audio_source)
            VALUES (new.id, new.original_text, new.language, new.audio_source);
        END;
        """
    )
    cursor.close()


class DatabaseManager:
    """Manages SQLAlchemy Engine, Alembic/schema setup, and sessions."""

    def __init__(self, db_path: Path, embedding_dim: int = 384) -> None:
        self.db_path = db_path
        self.embedding_dim = embedding_dim
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.url = f"sqlite:///{self.db_path}"
        self.engine: Engine = create_engine(
            self.url,
            connect_args={"check_same_thread": False},
            poolclass=NullPool,
            future=True,
        )

        @event.listens_for(self.engine, "connect")
        def _on_connect(dbapi_conn, _connection_record) -> None:  # type: ignore[no-untyped-def]
            configure_sqlite_connection(dbapi_conn)

        self._session_factory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

    def init_schema(self) -> None:
        """Create ORM tables if missing and ensure virtual tables exist."""
        Base.metadata.create_all(self.engine)
        raw_conn = self.engine.raw_connection()
        try:
            ensure_virtual_tables(raw_conn.driver_connection, self.embedding_dim)
            raw_conn.commit()
        finally:
            raw_conn.close()

    @contextmanager
    def session(self) -> Iterator[Session]:
        """Provide a transactional SQLAlchemy session."""
        sess = self._session_factory()
        try:
            yield sess
            sess.commit()
        except Exception:
            sess.rollback()
            raise
        finally:
            sess.close()

    @contextmanager
    def raw_connection(self) -> Iterator[sqlite3.Connection]:
        """Provide a raw sqlite3 connection with sqlite-vec loaded."""
        conn = self.engine.raw_connection()
        try:
            yield conn.driver_connection
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def dispose(self) -> None:
        self.engine.dispose()
