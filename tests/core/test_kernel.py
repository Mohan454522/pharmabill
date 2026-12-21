"""Shared kernel: ids, i18n, storage, SQLite settings, server control, release notes, write lock."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest
from sqlalchemy import text

from app.core.config import get_settings
from app.core.ctl import (
    ServerRecord,
    get_pid_file,
    is_pid_alive,
    probe_health,
    read_pid_record,
    remove_pid_record,
    start_server,
    status_server,
    stop_server,
    write_pid_record,
)
from app.core.db import get_engine
from app.core.i18n import t
from app.core.ids import new_id, today_iso, utc_now_iso
from app.core.release_notes import get_release_notes, parse_changelog_entry
from app.core.storage import LocalFileStorage, sanitize_filename


def test_ulid_and_iso_helpers() -> None:
    first = new_id()
    second = new_id()
    assert len(first) == 26
    assert len(second) == 26
    assert first != second
    assert utc_now_iso().endswith("Z")
    assert len(today_iso()) == 10


def test_i18n_lookup() -> None:
    assert t("app.name") == "PharmaBill"
    assert t("nonexistent.key") == "nonexistent.key"


def test_storage_preserves_original_and_blocks_traversal(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    raw = b"original-bill-bytes-123"
    stored = storage.save_original("01ARZ3NDEKTSV4RRFFQ69G5FAV", "../../evil name?.jpg", raw)
    assert stored.size_bytes == len(raw)
    assert storage.read_bytes(stored.relative_path) == raw
    assert ".." not in stored.relative_path
    assert sanitize_filename("../../hello world!.JPG") == "hello_world_.JPG"

    with pytest.raises(ValueError):
        storage.resolve_path("../outside.txt")


def test_sqlite_wal_and_foreign_keys_enabled(isolated_env) -> None:
    engine = get_engine()
    with engine.connect() as conn:
        journal = conn.execute(text("PRAGMA journal_mode")).scalar()
        fk = conn.execute(text("PRAGMA foreign_keys")).scalar()
    assert str(journal).lower() == "wal"
    assert fk == 1


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_ctl_pid_and_background_start_stop_status(isolated_env) -> None:
    pid_file = get_pid_file(isolated_env.data_dir)
    rec = ServerRecord(pid=123456, port=8099, started_at="2026-12-03T16:00:00Z")
    write_pid_record(pid_file, rec)
    assert read_pid_record(pid_file) == rec
    remove_pid_record(pid_file)
    assert read_pid_record(pid_file) is None
    assert is_pid_alive(-1) is False

    port = _find_free_port()
    try:
        assert start_server(port=port, migrate=False, wait_seconds=15.0) == 0
        health = probe_health(port, timeout=1.0)
        assert health is not None
        assert health["version"] == isolated_env.app_version
        assert status_server(port=port) == 0
        # Calling start again reports already running cleanly without crashing
        assert start_server(port=port, migrate=False, wait_seconds=5.0) == 0
    finally:
        assert stop_server(port=port) == 0
        assert probe_health(port, timeout=0.5) is None
        assert read_pid_record(pid_file) is None


def test_ctl_start_replaces_an_old_version_left_running(isolated_env, monkeypatch) -> None:
    """After an update, Start in the Control Panel must not keep serving the old code."""
    port = _find_free_port()
    monkeypatch.setenv("PHARMABILL_APP_VERSION", "0.0.1-old")
    get_settings.cache_clear()
    try:
        assert start_server(port=port, migrate=False, wait_seconds=15.0) == 0
        old = probe_health(port, timeout=1.0)
        assert old is not None and old["version"] == "0.0.1-old"
        # Forget the PID file, as if the old server was started from another window.
        remove_pid_record(get_pid_file(isolated_env.data_dir))

        monkeypatch.delenv("PHARMABILL_APP_VERSION")
        get_settings.cache_clear()
        assert start_server(port=port, migrate=False, wait_seconds=15.0) == 0
        new = probe_health(port, timeout=1.0)
        assert new is not None and new["version"] == get_settings().app_version
        assert new["pid"] != old["pid"]
    finally:
        get_settings.cache_clear()
        stop_server(port=port)
        assert probe_health(port, timeout=0.5) is None


def test_release_notes_parser_and_live_changelog(tmp_path: Path) -> None:
    sample_md = """# Changelog

## [0.2.0] - 2026-12-05
### Added
- **Smart batch:**
  - **Auto-grouping (`app/ocr/pages.py`):** Groups adjacent bill scans automatically.
  - **Confidence badges:** Highlights low-confidence fields.
- Fixed [duplicate warning](docs/fix.md) on save.

## [0.1.0] - 2026-12-01
- Initial release.
"""
    summary = parse_changelog_entry(sample_md, target_version="0.2.0", max_items=2)
    assert summary.release_date == "2026-12-05"
    assert summary.highlights == (
        "Auto-grouping (app/ocr/pages.py): Groups adjacent bill scans automatically.",
        "Confidence badges: Highlights low-confidence fields.",
    )
    assert summary.extra_count == 1

    # Unknown version falls back cleanly to latest release notes
    fallback = parse_changelog_entry(sample_md, target_version="9.9.9")
    assert fallback.release_date == "2026-12-05"
    assert len(fallback.highlights) == 3

    # Real repo CHANGELOG.md must match current app_version and have highlights
    live_ver = get_settings().app_version
    live = get_release_notes(live_ver)
    assert live.version == live_ver
    assert live.highlights

    # Missing file returns safe empty summary; mtime change invalidates cache
    missing = get_release_notes("0.2.0", changelog_path=tmp_path / "NONE.md")
    assert missing.highlights == ()

    custom_log = tmp_path / "CHANGELOG.md"
    custom_log.write_text("## [0.2.0] - 2026-12-05\n- First note\n", encoding="utf-8")
    first = get_release_notes("0.2.0", changelog_path=custom_log)
    assert first.highlights == ("First note",)

    custom_log.write_text("## [0.2.0] - 2026-12-06\n- Updated note\n", encoding="utf-8")
    updated = get_release_notes("0.2.0", changelog_path=custom_log)
    assert updated.highlights == ("Updated note",)


def test_ctl_start_never_kills_another_program_named_by_a_stale_pid_file(isolated_env) -> None:
    """After a power cut the PID file may name a program that is not PharmaBill: leave it alone."""
    import subprocess
    import sys

    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    port = _find_free_port()
    try:
        write_pid_record(get_pid_file(isolated_env.data_dir), ServerRecord(pid=other.pid, port=port, started_at=utc_now_iso()))
        assert start_server(port=port, migrate=False, wait_seconds=15.0) == 0
        assert other.poll() is None  # still running
    finally:
        stop_server(port=port)
        other.kill()


def test_ctl_stop_never_kills_another_program_named_by_a_stale_pid_file(isolated_env) -> None:
    import subprocess
    import sys

    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    port = _find_free_port()
    try:
        write_pid_record(get_pid_file(isolated_env.data_dir), ServerRecord(pid=other.pid, port=port, started_at=utc_now_iso()))
        assert stop_server(port=port) == 0  # "already stopped"
        assert other.poll() is None  # still running
        assert read_pid_record(get_pid_file(isolated_env.data_dir)) is None
    finally:
        other.kill()


def test_acquire_write_lock_holds_the_write_lock_until_commit(tmp_path: Path) -> None:
    """The ledger relies on this: after acquire_write_lock no other writer can start until we commit."""
    import sqlite3

    from sqlalchemy.orm import Session

    from app.core.db import acquire_write_lock, create_sqlite_engine

    db_path = tmp_path / "lock.db"
    with sqlite3.connect(db_path) as c:
        c.execute("CREATE TABLE settings (key TEXT PRIMARY KEY)")

    def other_writer_blocked() -> bool:
        other = sqlite3.connect(db_path, timeout=0, isolation_level=None)
        try:
            other.execute("BEGIN IMMEDIATE")
            other.execute("ROLLBACK")
            return False
        except sqlite3.OperationalError:
            return True
        finally:
            other.close()

    engine = create_sqlite_engine(db_path)
    with Session(engine) as session:
        session.execute(text("SELECT COUNT(*) FROM settings"))
        assert not other_writer_blocked()  # a plain read takes no write lock
        acquire_write_lock(session)
        assert other_writer_blocked()
        session.commit()
        assert not other_writer_blocked()
    engine.dispose()
