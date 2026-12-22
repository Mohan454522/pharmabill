"""Export all data: one ZIP with an Excel-ready CSV per table and a copy of the database.

The owner can open the CSVs in Excel or hand them to an accountant, and open pharmabill.db in any
SQLite tool. Money columns (*_minor, integer paise) are written as rupees (*_rupees, "1234.50").
The PIN hash and the unlock secret are left out of both. Bill photos are not included: they are
large and the backup's second place (PHARMABILL_BACKUP_COPY_DIR) already copies them.
"""

from __future__ import annotations

import csv
import io
import sqlite3
import tempfile
import zipfile
from pathlib import Path

from app.core.backup import copy_database
from app.core.money import fmt_rupees
from app.people.service import SECRET_SETTING_KEYS

_SKIP_TABLES = {"alembic_version"}


def export_all_data_zip() -> bytes:
    """Build the ZIP in memory (the database is a few MB) and return its bytes."""
    with tempfile.TemporaryDirectory() as tmp:
        db_copy = Path(tmp) / "pharmabill.db"
        copy_database(db_copy)
        con = sqlite3.connect(str(db_copy))
        try:
            marks = ",".join("?" * len(SECRET_SETTING_KEYS))
            con.execute(f"DELETE FROM settings WHERE key IN ({marks})", sorted(SECRET_SETTING_KEYS))
            con.commit()
            con.execute("VACUUM")  # rewrite the file so the deleted secrets are not left in free pages
            con.execute("PRAGMA journal_mode=DELETE")  # one standalone file, no -wal beside it
            csvs = {name: _table_csv(con, name)
                    for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
                    if name not in _SKIP_TABLES and not name.startswith("sqlite_")}
        finally:
            con.close()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, data in csvs.items():
                zf.writestr(f"{name}.csv", data)
            zf.write(db_copy, "pharmabill.db")
    return buf.getvalue()


def _table_csv(con: sqlite3.Connection, table: str) -> bytes:
    cur = con.execute(f'SELECT * FROM "{table}"')  # name comes from sqlite_master, not from the user
    names = [d[0] for d in cur.description]
    money = [n.endswith("_minor") for n in names]
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([n.removesuffix("_minor") + "_rupees" if m else n for n, m in zip(names, money)])
    for row in cur:
        writer.writerow([fmt_rupees(v) if m and isinstance(v, int) else ("" if v is None else v)
                         for v, m in zip(row, money)])
    return out.getvalue().encode("utf-8-sig")  # BOM: Excel then reads ₹ and Indian names correctly
