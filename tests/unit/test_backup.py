"""Automatic daily backup and the Backup now button (2026-12-15)."""

from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from app.core import backup
from app.core.config import get_settings
from app.core.db import db_session
from app.ledger.supplier_service import create_supplier
from app.main import create_app


def test_backup_copies_database_keeps_14_and_fills_second_place(isolated_env, tmp_path, monkeypatch) -> None:
    client = TestClient(create_app(run_startup_migrations=False))
    client.post("/bootstrap", data={"shop_name": "Shop", "staff_name": "Mohan"}, follow_redirects=False)
    with db_session() as db:
        create_supplier(db, name="Backup Pharma", gstin=None)
        db.commit()
    settings = get_settings()
    photo = settings.bills_dir / "2026" / "a.jpg"
    photo.parent.mkdir(parents=True, exist_ok=True)
    photo.write_bytes(b"jpg")
    second = tmp_path / "usb"
    monkeypatch.setattr(settings, "backup_copy_dir", str(second))

    first = backup.backup_now()
    con = sqlite3.connect(str(first))
    assert con.execute("select name from suppliers").fetchall() == [("Backup Pharma",)]
    con.close()
    assert (second / "database" / first.name).exists() and (second / "bills" / "2026" / "a.jpg").exists()
    assert backup.backup_if_due() is None  # a fresh copy exists: not due yet

    for i in range(20):  # only the newest 14 are kept
        (settings.backups_dir / f"pharmabill-20200101-0000{i:02d}.db").write_bytes(b"x")
    backup.backup_now()
    assert len(backup.list_backups()) == backup.KEEP_COPIES

    r = client.post("/backup", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/?banner=backup_done"
    home = client.get("/?banner=backup_done").text
    assert "Backup done." in home and "Last copy:" in home
