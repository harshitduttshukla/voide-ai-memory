"""Programmatic Alembic migration runner."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config

from app.db.engine import DatabaseManager


def run_migrations(db_path: Path, embedding_dim: int = 384) -> None:
    """Run Alembic migrations up to head for the given SQLite database."""
    backend_dir = Path(__file__).resolve().parents[2]
    alembic_ini = backend_dir / "alembic.ini"
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")

    # Ensure virtual tables match embedding_dim if customized
    db = DatabaseManager(db_path=db_path, embedding_dim=embedding_dim)
    try:
        db.init_schema()
    finally:
        db.dispose()
