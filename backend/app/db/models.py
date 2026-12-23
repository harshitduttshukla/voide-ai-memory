"""SQLAlchemy ORM models for Voide's SQLite memory database."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    """Return current UTC timestamp."""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


class RecordingSession(Base):
    __tablename__ = "recording_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    audio_sources: Mapped[str] = mapped_column(String(32), nullable=False, default="mic")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    jobs: Mapped[list["TranscriptionJob"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )
    transcripts: Mapped[list["Transcript"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )


class TranscriptionJob(Base):
    __tablename__ = "transcription_jobs"
    __table_args__ = (
        UniqueConstraint(
            "session_id",
            "audio_source",
            "start_time",
            "end_time",
            name="uq_transcription_job_segment",
        ),
        Index("ix_transcription_jobs_status_start", "status", "start_time"),
        Index("ix_transcription_jobs_session", "session_id", "start_time"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("recording_sessions.id", ondelete="CASCADE"), nullable=False
    )
    temporary_audio_path: Mapped[str] = mapped_column(Text, nullable=False)
    audio_source: Mapped[str] = mapped_column(String(16), nullable=False)
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    audio_deleted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    discard_notified_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    session: Mapped["RecordingSession"] = relationship(back_populates="jobs")
    transcript: Mapped[Optional["Transcript"]] = relationship(
        back_populates="job", uselist=False, cascade="all, delete-orphan"
    )


class Transcript(Base):
    __tablename__ = "transcripts"
    __table_args__ = (
        Index("ix_transcripts_start_time", "start_time"),
        Index("ix_transcripts_context_pending", "context_processed_at", "start_time"),
        Index("ix_transcripts_session_start", "session_id", "start_time"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("transcription_jobs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    session_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("recording_sessions.id", ondelete="CASCADE"), nullable=False
    )
    audio_source: Mapped[str] = mapped_column(String(16), nullable=False)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    processing_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="transcribed"
    )
    context_processed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    job: Mapped["TranscriptionJob"] = relationship(back_populates="transcript")
    session: Mapped["RecordingSession"] = relationship(back_populates="transcripts")
    memory_events: Mapped[list["MemoryEvent"]] = relationship(
        secondary="memory_event_transcripts",
        back_populates="transcripts",
    )


class MemoryEvent(Base):
    __tablename__ = "memory_events"
    __table_args__ = (
        Index("ix_memory_events_start_time", "start_time"),
        Index("ix_memory_events_category_start", "category", "start_time"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    detailed_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    keywords: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    structured_data: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    is_important: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    transcripts: Mapped[list["Transcript"]] = relationship(
        secondary="memory_event_transcripts",
        back_populates="memory_events",
    )


class MemoryEventTranscript(Base):
    __tablename__ = "memory_event_transcripts"

    memory_event_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("memory_events.id", ondelete="CASCADE"), primary_key=True
    )
    transcript_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("transcripts.id", ondelete="CASCADE"), primary_key=True
    )


class MemoryEventLink(Base):
    __tablename__ = "memory_event_links"
    __table_args__ = (
        UniqueConstraint("source_event_id", "target_event_id", name="uq_memory_event_link"),
        Index("ix_memory_event_links_source", "source_event_id"),
        Index("ix_memory_event_links_target", "target_event_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_event_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("memory_events.id", ondelete="CASCADE"), nullable=False
    )
    target_event_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("memory_events.id", ondelete="CASCADE"), nullable=False
    )
    similarity_score: Mapped[float] = mapped_column(Float, nullable=False)
    relationship_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="related_topic"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class DailySummary(Base):
    __tablename__ = "daily_summaries"
    __table_args__ = (Index("ix_daily_summaries_date", "date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[str] = mapped_column(String(10), nullable=False, unique=True)
    overview: Mapped[str] = mapped_column(Text, nullable=False, default="")
    learning_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    important_events: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    action_items: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    decisions: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    possible_expenses: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    detailed_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    transcript_refs: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
