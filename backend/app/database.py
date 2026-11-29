"""
Database wiring: the SQLAlchemy engine, session factory, and the
declarative `Base` that every ORM model (added in milestone 5 for
telemetry) will inherit from.

Milestone 1 only needs this to prove the database connection works
(via the /health endpoint) and to establish the pattern we'll reuse
for session guardrail state, cache metadata, and telemetry rows later.
"""

from collections.abc import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

settings = get_settings()

# `check_same_thread=False` is required for SQLite when the same connection
# might be used by different async request-handling threads/tasks under
# Uvicorn. This is a standard, safe setting for SQLite + FastAPI.
connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}

engine = create_engine(settings.database_url, connect_args=connect_args)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    """Shared base class for all ORM models in this project."""
    pass


def get_db() -> Generator[Session, None, None]:
    """
    FastAPI dependency that yields a database session and guarantees
    it's closed after the request, even if an error occurs.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_database_connection() -> bool:
    """
    Runs a trivial query to confirm the database is reachable.
    Used by the /health endpoint. Returns False instead of raising,
    so health checks can report a clear "unhealthy" status rather
    than crashing the health endpoint itself.
    """
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
