"""Start fresh: put the test bills and money away and begin with an empty ledger.

Nothing is lost: the whole database is first copied to data/before-fresh-start-<date>/pharmabill.db, which the
daily backup never cleans up, and the photo files stay in place. To go back: stop the app, delete
data/pharmabill.db with its -wal and -shm files (left in place, they would be mixed into the old data), and copy
that file to data/pharmabill.db. Suppliers, bank accounts, medicines with their MRP history, staff, settings and the audit
log stay.
"""

from __future__ import annotations

import sqlite3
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

# Every table is in one of the two lists (tests/reports/test_fresh_start.py), so a new one is a decision.
KEPT = {"staff", "settings", "audit_logs", "suppliers", "bank_accounts", "medicines", "medicine_names", "medicine_prices"}
CLEARED = {
    "bills", "bill_lines", "bill_revisions", "documents", "ocr_jobs", "bank_transactions",
    "payments", "payment_allocations", "advance_allocations", "credit_notes", "credit_note_allocations",
}


def start_fresh(db: Session, *, staff_id: str, device_label: str) -> Path:
    """Copy everything away, check the copy, then empty the CLEARED tables. Commits. Returns the folder of the copy."""
    acquire_write_lock(db)  # nobody can save between the copy and the clearing
    if db.scalar(text("SELECT 1 FROM ocr_jobs WHERE status IN ('queued', 'running') LIMIT 1")):
        raise InputError("Bills are still being read. Wait until they are done, then try again.")
    settings = get_settings()
    folder = settings.data_dir / f"before-fresh-start-{datetime.now(shop_tz()):%Y%m%d-%H%M%S}"
    folder.mkdir(parents=True)
    copy_database(folder / "pharmabill.db")
    counts = {name: int(db.scalar(text(f'SELECT count(*) FROM "{name}"')) or 0) for name in sorted(CLEARED)}
    _check_copy(folder / "pharmabill.db", counts)
    for table in reversed(Base.metadata.sorted_tables):  # rows that point at others go first
        if table.name in CLEARED:
            db.execute(table.delete())
    record_audit(db, action="start_fresh", entity="database", entity_id="all", staff_id=staff_id,
                 device_label=device_label, before=counts, after={"copy": folder.name})
    db.commit()
    return folder


def _check_copy(path: Path, counts: dict[str, int]) -> None:
    con = sqlite3.connect(str(path))
    try:
        ok = con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        same = all(con.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0] == n for name, n in counts.items())
    finally:
        con.close()
    if not (ok and same):
        raise InputError("The safety copy is not complete, so nothing was removed. Check the free space on the PC.")
