"""See and export all data (owner). Export: one ZIP with an Excel-ready CSV per table and a copy of the database.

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
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.backup import copy_database
from app.core.money import fmt_rupees
from app.people.service import SECRET_SETTING_KEYS

_SKIP_TABLES = {"alembic_version"}
ROWS_PER_PAGE = 50


def browse_table(db: Session, table: str, query: str = "", page: int = 1) -> dict[str, Any]:
    """One page of one table, newest first, for the owner to look at. `query` is searched in every column."""
    con = db.connection()
    # Table and column names below come from the database itself, never from the address.
    tables = [n for (n,) in con.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"))
              if n not in _SKIP_TABLES]
    table = table if table in tables else "bills"
    names = [row[1] for row in con.execute(text(f'PRAGMA table_info("{table}")'))]
    names.sort(key=lambda n: n == "id" or n.endswith("_id"))  # the long id codes last
    columns = ", ".join(f'"{n}"' for n in names)
    params: dict[str, Any] = {"q": query.lower(), "money": query.replace(",", "").lstrip("₹")}
    where = "1=1"
    if table == "settings":
        where = "key NOT IN ({})".format(",".join(f":s{i}" for i in range(len(SECRET_SETTING_KEYS))))
        params |= {f"s{i}": key for i, key in enumerate(sorted(SECRET_SETTING_KEYS))}
    if query:
        where += " AND ({})".format(" OR ".join(
            f"instr(printf('%.2f', \"{n}\" / 100.0), :money)" if n.endswith("_minor") else f'instr(lower("{n}"), :q)' for n in names))
    count = con.execute(text(f'SELECT count(*) FROM "{table}" WHERE {where}'), params).scalar() or 0
    pages = max(1, -(-count // ROWS_PER_PAGE))
    page = min(max(page, 1), pages)
    rows = con.execute(text(f'SELECT {columns} FROM "{table}" WHERE {where} ORDER BY rowid DESC LIMIT {ROWS_PER_PAGE} OFFSET {(page - 1) * ROWS_PER_PAGE}'), params)
    return {
        "tables": tables, "table": table, "query": query, "count": count, "page": page, "pages": pages,
        "columns": [n.removesuffix("_minor") for n in names],
        "rows": [[fmt_rupees(v, grouped=True, prefix="₹") if n.endswith("_minor") and isinstance(v, int) else "" if v is None else str(v)
                  for n, v in zip(names, row, strict=True)] for row in rows],
    }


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
