"""SQLAlchemy engine, SQLite WAL configuration, and session management."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    """Shared declarative base for all domain models."""


def _configure_sqlite_connection(dbapi_conn: Any, _connection_record: Any) -> None:
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=15000")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.close()


def create_sqlite_engine(db_path: Path | str) -> Engine:
    """Create a SQLite engine configured with WAL mode and foreign keys."""
    if str(db_path) == ":memory:":
        url = "sqlite:///:memory:"
    else:
        path = Path(db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        url = f"sqlite:///{path.as_posix()}"

    engine = create_engine(
        url,
        connect_args={"check_same_thread": False},
        future=True,
    )
    event.listen(engine, "connect", _configure_sqlite_connection)
    return engine


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def configure_database(db_path: Path | str | None = None) -> tuple[Engine, sessionmaker[Session]]:
    """Initialize or reconfigure the module-level SQLite engine and session factory."""
    global _engine, _session_factory
    target = db_path if db_path is not None else get_settings().db_path
    if _engine is not None:
        _engine.dispose()
    _engine = create_sqlite_engine(target)
    _session_factory = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine, _session_factory


def get_engine() -> Engine:
    """Return active SQLAlchemy engine, configuring defaults on first access."""
    if _engine is None:
        configure_database()
    assert _engine is not None
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return active session factory, configuring defaults on first access."""
    if _session_factory is None:
        configure_database()
    assert _session_factory is not None
    return _session_factory


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session."""
    factory = get_session_factory()
    db = factory()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def db_session() -> Generator[Session, None, None]:
    """Context manager for background workers and CLI scripts."""
    factory = get_session_factory()
    db = factory()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def acquire_write_lock(db: Session) -> None:
    """Take SQLite's write lock now, before reading balances that a write depends on.

    Payments, credit notes and bill changes read "what is still pending" and then write.
    Without this, two phones saving at the same moment could both read the same pending
    amount and over-pay a bill. A no-op UPDATE starts the write transaction immediately;
    other writers wait (busy_timeout) until this request commits, so the reads that follow
    always see the latest committed data.
    """
    if db.new or db.dirty or db.deleted:
        db.flush()
    db.execute(text("UPDATE settings SET key = key WHERE 0"))
    db.expire_all()  # rows loaded before the lock may be old by now: read them again
