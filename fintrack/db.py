"""FinTrack – database connection and session management."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fintrack.models import Base

_engine = None
_SessionLocal = None


def init_db(db_path: str = "fintrack.db") -> None:
    """Initialize the database engine and create all tables."""
    global _engine, _SessionLocal
    path = Path(db_path)
    _engine = create_engine(f"sqlite:///{path}", echo=False)
    Base.metadata.create_all(_engine)
    _SessionLocal = sessionmaker(bind=_engine)


def get_session() -> Session:
    """Return a new database session. Caller is responsible for closing it."""
    if _SessionLocal is None:
        raise RuntimeError("Database not initialized. Call init_db() first.")
    return _SessionLocal()
