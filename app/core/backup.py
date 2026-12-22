"""Automatic backups of the database (and, optionally, the bill photos to a second place).

- Once a day (and at start-up when the last copy is older than a day) the SQLite database is
  copied with SQLite's own online backup, safe while the app is running, into data/backups/.
  The newest 14 copies are kept.
- If PHARMABILL_BACKUP_COPY_DIR is set (a USB drive or a Google Drive / OneDrive folder), each
  database copy also goes there, and bill photos not yet copied are added (never deleted).
  That second place protects against the PC's own disk failing.
"""

from __future__ import annotations

import logging
import shutil
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from app.core.config import get_settings
from app.core.ids import shop_tz

logger = logging.getLogger("pharmabill.backup")

KEEP_COPIES = 14
_PREFIX = "pharmabill-"
_lock = threading.Lock()


def list_backups(folder: Path | None = None) -> list[Path]:
    """Database copies, newest first."""
    folder = folder or get_settings().backups_dir
    if not folder.exists():
        return []
    return sorted(folder.glob(f"{_PREFIX}*.db"), key=lambda p: p.name, reverse=True)


def last_backup_at() -> datetime | None:
    """When the newest database copy was made (shop time), or None."""
    copies = list_backups()
    if not copies:
        return None
    return datetime.fromtimestamp(copies[0].stat().st_mtime, tz=shop_tz())


def copy_database(target: Path) -> None:
    """Copy the live database to target with SQLite's online backup: consistent even while staff are saving."""
    src = sqlite3.connect(str(get_settings().db_path))
    dst = sqlite3.connect(str(target))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def backup_now() -> Path:
    """Copy the database now (and photos to the second place, if set). Returns the new copy."""
    settings = get_settings()
    with _lock:
        settings.backups_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(shop_tz()).strftime("%Y%m%d-%H%M%S")
        target = settings.backups_dir / f"{_PREFIX}{stamp}.db"
        copy_database(target)
        for old in list_backups()[KEEP_COPIES:]:
            old.unlink(missing_ok=True)

        extra = settings.backup_copy_dir
        if extra:
            _copy_to_second_place(target, Path(extra))
        logger.info("Backup written: %s", target)
        return target


def _copy_to_second_place(db_copy: Path, extra: Path) -> None:
    settings = get_settings()
    try:
        (extra / "database").mkdir(parents=True, exist_ok=True)
        shutil.copy2(db_copy, extra / "database" / db_copy.name)
        for old in list_backups(extra / "database")[KEEP_COPIES:]:
            old.unlink(missing_ok=True)
        photos = settings.bills_dir
        if photos.exists():
            for src in photos.rglob("*"):
                if src.is_file():
                    dst = extra / "bills" / src.relative_to(photos)
                    if not dst.exists():
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src, dst)
    except OSError:  # USB unplugged or cloud folder missing: the local copy still exists
        logger.exception("Could not copy the backup to %s", extra)


def backup_if_due(max_age_hours: float = 24.0) -> Path | None:
    """Make a copy when the newest one is older than max_age_hours (or there is none)."""
    last = last_backup_at()
    if last is not None and (datetime.now(shop_tz()) - last).total_seconds() < max_age_hours * 3600:
        return None
    return backup_now()


class BackupScheduler:
    """Checks every hour whether a daily backup is due. Runs in the background."""

    def __init__(self, interval_sec: float = 3600.0) -> None:
        self._interval = interval_sec
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="pharmabill-backup", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                backup_if_due()
            except Exception:  # a failed backup must never stop the app
                logger.exception("Automatic backup failed")
            self._stop.wait(self._interval)
