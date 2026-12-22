"""Start fresh: put the test bills and money away and begin with an empty ledger.

The whole database is first copied to data/before-fresh-start-<date>/, which the daily backup never cleans up.
The owner chooses what happens to the photos: moved into that folder or deleted
forever. Suppliers and bank accounts go only if the owner ticks them. Medicines
with their MRP history, staff, settings and the audit log always stay.

To go back: stop the app, delete data/pharmabill.db with its -wal and -shm files (left in place, they would be
mixed into the old data), then copy everything in that folder into data/.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.backup import copy_database
from app.core.config import get_settings
from app.core.db import Base, acquire_write_lock
from app.core.errors import InputError
from app.core.ids import shop_tz

logger = logging.getLogger("pharmabill.fresh_start")

# Every table is in one of the three lists (tests/reports/test_fresh_start.py), so a new one is a decision.
KEPT = {"staff", "settings", "audit_logs", "medicines", "medicine_names", "medicine_prices"}
CLEARED = {
    "bills", "bill_lines", "bill_revisions", "documents", "ocr_jobs", "bank_transactions",
    "payments", "payment_allocations", "advance_allocations", "credit_notes", "credit_note_allocations",
}

OPTIONAL = {"suppliers", "bank_accounts"}  # emptied only when the owner ticks them
_PHOTO_FOLDERS = ("bills", "derived", "previews")


def start_fresh(
    db: Session, *, delete_photos: bool = False, also: frozenset[str] = frozenset(), staff_id: str, device_label: str
) -> int:
    """Copy the database, check the copy, empty the tables, commit, then move or delete the photos.

    `also` names the OPTIONAL tables to empty. Returns how many photo files could not be moved or deleted.
    """
    if not also <= OPTIONAL:
        raise InputError("Choose only suppliers or bank accounts.")
    cleared = CLEARED | also
    acquire_write_lock(db)  # nobody can save between the copy and the clearing
    if db.scalar(text("SELECT 1 FROM ocr_jobs WHERE status IN ('queued', 'running') LIMIT 1")):
        raise InputError("Bills are still being read. Wait until they are done, then try again.")
    settings = get_settings()
    folder = settings.data_dir / f"before-fresh-start-{datetime.now(shop_tz()):%Y%m%d-%H%M%S}"
    folder.mkdir(parents=True)
    copy_database(folder / "pharmabill.db")
    counts = {name: int(db.scalar(text(f'SELECT count(*) FROM "{name}"')) or 0) for name in sorted(cleared)}
    _check_copy(folder / "pharmabill.db", counts)
    known = set(db.scalars(text("SELECT id FROM documents")))
    for table in reversed(Base.metadata.sorted_tables):  # rows that point at others go first
        if table.name in cleared:
            db.execute(table.delete())
    record_audit(db, action="start_fresh", entity="database", entity_id="all", staff_id=staff_id,
                 device_label=device_label, before=counts, after={"copy": folder.name, "photos": "deleted" if delete_photos else "moved"})
    db.commit()
    return _clear_photos(settings.data_dir, None if delete_photos else folder, known)


def _clear_photos(root: Path, target: Path | None, known: set[str]) -> int:
    """Move every photo file to target, or delete it (None). A photo being uploaded right now is left alone."""
    failed = 0
    for path in [p for name in _PHOTO_FOLDERS for p in (root / name).rglob("*") if p.is_file()]:
        try:
            # The file name starts with its document id. No such document and new: an upload that is not saved yet.
            if path.name[:26] not in known and time.time() - path.stat().st_mtime < 3600:
                continue
            if target is None:
                path.unlink()
            else:
                new = target / path.relative_to(root)
                new.parent.mkdir(parents=True, exist_ok=True)
                os.replace(path, new)
        except OSError:  # open in another program
            failed += 1
            logger.exception("Could not clear %s", path)
    return failed


def _check_copy(path: Path, counts: dict[str, int]) -> None:
    con = sqlite3.connect(str(path))
    try:
        ok = con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        same = all(con.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0] == n for name, n in counts.items())
    finally:
        con.close()
    if not (ok and same):
        raise InputError("The safety copy is not complete, so nothing was removed. Check the free space on the PC.")
