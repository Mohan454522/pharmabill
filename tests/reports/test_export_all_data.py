"""Settings > Export all data: one ZIP, a CSV per table (money in rupees) and a database copy without the PIN."""

from __future__ import annotations

import csv
import io
import sqlite3
import zipfile

from app.bills.models import Bill
from app.core.audit import AuditLog
from app.core.db import db_session
from app.people.service import get_setting
from tests.helpers import confirm_form, draft, owner_client, set_pin, staff_device


def test_owner_exports_every_table_with_rupees_and_no_pin(isolated_env, tmp_path) -> None:
    owner = owner_client()
    set_pin(owner, staff_money=False)
    sup_id, bill_id, version = draft()
    owner.post(f"/bills/{bill_id}/confirm", data=confirm_form(sup_id, version, "req-1"))
    with db_session() as db:
        secrets = [get_setting(db, "pin_hash", ""), get_setting(db, "pin_secret", "")]
    assert all(secrets)  # the live database keeps them

    r = owner.get("/settings/export.zip")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(zf.namelist())
    assert {"bills.csv", "bill_lines.csv", "suppliers.csv", "payments.csv", "settings.csv", "pharmabill.db"} <= names
    assert "alembic_version.csv" not in names

    bills_csv = zf.read("bills.csv")
    assert bills_csv.startswith(b"\xef\xbb\xbf")  # BOM for Excel
    bills = list(csv.DictReader(io.StringIO(bills_csv.decode("utf-8-sig"))))
    assert [b["id"] for b in bills] == [bill_id]
    assert "total_minor" not in bills[0]
    with db_session() as db:
        assert bills[0]["total_rupees"] == f"{db.get(Bill, bill_id).total_minor / 100:.2f}"

    settings_keys = {row["key"] for row in csv.DictReader(io.StringIO(zf.read("settings.csv").decode("utf-8-sig")))}
    assert "shop_name" in settings_keys and not settings_keys & {"pin_hash", "pin_secret"}

    db_file = tmp_path / "copy.db"
    db_file.write_bytes(zf.read("pharmabill.db"))
    con = sqlite3.connect(db_file)
    try:
        assert con.execute("SELECT count(*) FROM bills").fetchone() == (1,)
        assert con.execute("SELECT count(*) FROM settings WHERE key IN ('pin_hash','pin_secret')").fetchone() == (0,)
    finally:
        con.close()
    whole_zip = b"".join(zf.read(n) for n in names)
    assert not any(str(v).encode() in whole_zip for v in secrets)  # not even in the database's free pages

    with db_session() as db:
        assert db.query(AuditLog).filter_by(action="export_all").count() == 1


def test_staff_cannot_export_all_data(isolated_env) -> None:
    phone = staff_device(owner_client())
    assert phone.get("/settings/export.zip", follow_redirects=False).status_code == 403
