"""Initial Voide database schema including FTS5 and sqlite-vec tables.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-15 00:00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recording_sessions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("audio_sources", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "transcription_jobs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.Integer(), nullable=False),
        sa.Column("temporary_audio_path", sa.Text(), nullable=False),
        sa.Column("audio_source", sa.String(length=16), nullable=False),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("audio_deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("discard_notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["session_id"], ["recording_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "session_id",
            "audio_source",
            "start_time",
            "end_time",
            name="uq_transcription_job_segment",
        ),
    )
    op.create_index(
        "ix_transcription_jobs_status_start",
        "transcription_jobs",
        ["status", "start_time"],
    )
    op.create_index(
        "ix_transcription_jobs_session",
        "transcription_jobs",
        ["session_id", "start_time"],
    )

    op.create_table(
        "transcripts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=False),
        sa.Column("session_id", sa.Integer(), nullable=False),
        sa.Column("audio_source", sa.String(length=16), nullable=False),
        sa.Column("original_text", sa.Text(), nullable=False),
        sa.Column("language", sa.String(length=32), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("processing_status", sa.String(length=32), nullable=False),
        sa.Column("context_processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["job_id"], ["transcription_jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["session_id"], ["recording_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("job_id"),
    )
    op.create_index("ix_transcripts_start_time", "transcripts", ["start_time"])
    op.create_index(
        "ix_transcripts_context_pending",
        "transcripts",
        ["context_processed_at", "start_time"],
    )
    op.create_index(
        "ix_transcripts_session_start",
        "transcripts",
        ["session_id", "start_time"],
    )

    op.create_table(
        "memory_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("detailed_notes", sa.Text(), nullable=False),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("keywords", sa.Text(), nullable=False),
        sa.Column("structured_data", sa.Text(), nullable=False),
        sa.Column("is_important", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_memory_events_start_time", "memory_events", ["start_time"])
    op.create_index(
        "ix_memory_events_category_start",
        "memory_events",
        ["category", "start_time"],
    )

    op.create_table(
        "memory_event_transcripts",
        sa.Column("memory_event_id", sa.Integer(), nullable=False),
        sa.Column("transcript_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["memory_event_id"], ["memory_events.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["transcript_id"], ["transcripts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("memory_event_id", "transcript_id"),
    )

    op.create_table(
        "memory_event_links",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("source_event_id", sa.Integer(), nullable=False),
        sa.Column("target_event_id", sa.Integer(), nullable=False),
        sa.Column("similarity_score", sa.Float(), nullable=False),
        sa.Column("relationship_type", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["source_event_id"], ["memory_events.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["target_event_id"], ["memory_events.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_event_id", "target_event_id", name="uq_memory_event_link"),
    )
    op.create_index("ix_memory_event_links_source", "memory_event_links", ["source_event_id"])
    op.create_index("ix_memory_event_links_target", "memory_event_links", ["target_event_id"])

    op.create_table(
        "daily_summaries",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("date", sa.String(length=10), nullable=False),
        sa.Column("overview", sa.Text(), nullable=False),
        sa.Column("learning_summary", sa.Text(), nullable=False),
        sa.Column("important_events", sa.Text(), nullable=False),
        sa.Column("action_items", sa.Text(), nullable=False),
        sa.Column("decisions", sa.Text(), nullable=False),
        sa.Column("possible_expenses", sa.Text(), nullable=False),
        sa.Column("detailed_summary", sa.Text(), nullable=False),
        sa.Column("transcript_refs", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("date"),
    )
    op.create_index("ix_daily_summaries_date", "daily_summaries", ["date"])

    op.create_table(
        "settings",
        sa.Column("key", sa.String(length=128), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )

    op.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS vec_transcripts USING vec0(
            transcript_id INTEGER PRIMARY KEY,
            embedding float[384] distance_metric=cosine
        );
        """
    )
    op.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS vec_memory_events USING vec0(
            memory_event_id INTEGER PRIMARY KEY,
            embedding float[384] distance_metric=cosine
        );
        """
    )
    op.execute(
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
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS transcripts_ai AFTER INSERT ON transcripts BEGIN
            INSERT INTO transcripts_fts(rowid, original_text, language, audio_source)
            VALUES (new.id, new.original_text, new.language, new.audio_source);
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS transcripts_ad AFTER DELETE ON transcripts BEGIN
            INSERT INTO transcripts_fts(transcripts_fts, rowid, original_text, language, audio_source)
            VALUES('delete', old.id, old.original_text, old.language, old.audio_source);
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS transcripts_au AFTER UPDATE ON transcripts BEGIN
            INSERT INTO transcripts_fts(transcripts_fts, rowid, original_text, language, audio_source)
            VALUES('delete', old.id, old.original_text, old.language, old.audio_source);
            INSERT INTO transcripts_fts(rowid, original_text, language, audio_source)
            VALUES (new.id, new.original_text, new.language, new.audio_source);
        END;
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS transcripts_au;")
    op.execute("DROP TRIGGER IF EXISTS transcripts_ad;")
    op.execute("DROP TRIGGER IF EXISTS transcripts_ai;")
    op.execute("DROP TABLE IF EXISTS transcripts_fts;")
    op.execute("DROP TABLE IF EXISTS vec_memory_events;")
    op.execute("DROP TABLE IF EXISTS vec_transcripts;")
    op.drop_table("settings")
    op.drop_table("daily_summaries")
    op.drop_table("memory_event_links")
    op.drop_table("memory_event_transcripts")
    op.drop_table("memory_events")
    op.drop_table("transcripts")
    op.drop_table("transcription_jobs")
    op.drop_table("recording_sessions")
