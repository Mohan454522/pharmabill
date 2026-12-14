"""Shared pytest fixtures."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import get_settings
from app.core.db import configure_database
from app.main import run_migrations


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Point PharmaBill data/db settings at a fresh temp folder and migrate from empty."""
    data_dir = tmp_path / "data"
    db_path = data_dir / "pharmabill.db"
    monkeypatch.setenv("PHARMABILL_DATA_DIR", str(data_dir))
    monkeypatch.setenv("PHARMABILL_DB_PATH", str(db_path))
    get_settings.cache_clear()
    settings = get_settings()
    settings.ensure_directories()
    configure_database(db_path)
    run_migrations(db_path)
    yield settings
    get_settings.cache_clear()
