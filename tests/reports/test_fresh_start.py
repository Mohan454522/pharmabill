"""Start fresh: the ledger is emptied after a checked copy, photos go where the owner chose, the medicine list always stays."""

from __future__ import annotations

import json
import os
import sqlite3

from sqlalchemy import func, select, text

from app.bank.service import create_bank_account, record_bank_transaction
from app.bills.lines import LineInput, save_bill_lines
from app.bills.medicines import medicine_list
from app.bills.service import BillUpdateInput, confirm_bill, create_draft_bill
from app.capture.service import store_uploaded_file
from app.core.audit import AuditLog
from app.core.db import Base, db_session
from app.ocr.worker import enqueue_bill_ocr
from app.payments.credit_notes import create_credit_note
from app.payments.service import record_payment
from app.reports import fresh_start
from app.reports.fresh_start import CLEARED, KEPT, OPTIONAL
from app.suppliers.service import create_supplier
from tests.helpers import owner_client, png, staff_device


def _counts() -> dict[str, int]:
    with db_session() as db:
        return {t: db.scalar(text(f'SELECT count(*) FROM "{t}"')) for t in KEPT | CLEARED | OPTIONAL}


def _full_shop() -> None:
    with db_session() as db:
        sup = create_supplier(db, name="Keep Pharma")
        bank = create_bank_account(db, name="Shop A/c", bank_name="Test Bank", account_number="1234", opening_balance_minor=0, opening_balance_date="2026-10-01")
        bill = create_draft_bill(db)
        store_uploaded_file(db, filename="a.png", content=png(), bill_id=bill.id, source_channel="file_upload")
        save_bill_lines(db, bill_id=bill.id, rows=[LineInput("new", "DOLO 650", "B1", "", "30.00", "", "1")])
        confirm_bill(db, bill_id=bill.id, form_data=BillUpdateInput(supplier_id=sup.id, bill_no="1", bill_date="2026-11-01", total_minor=5000))
        record_payment(db, supplier_id=sup.id, payment_date="2026-11-02", amount_minor=2000, mode="UPI", bank_account_id=bank.id)
        create_credit_note(db, supplier_id=sup.id, note_date="2026-11-03", number="C1", amount_minor=500)
        record_bank_transaction(db, bank_account_id=bank.id, kind="deposit", signed_amount_minor=100, tx_date="2026-11-04")
        db.commit()


def _photos(root) -> list[str]:
    return [p.name for name in ("bills", "derived", "previews") for p in (root / name).rglob("*") if p.is_file()]


def test_every_table_is_either_kept_or_cleared() -> None:
    assert len(KEPT) + len(CLEARED) + len(OPTIONAL) == len(Base.metadata.tables)
    assert KEPT | CLEARED | OPTIONAL == set(Base.metadata.tables)
    assert {"medicines", "medicine_names", "medicine_prices"} <= KEPT  # the owner's rule: never deleted


def test_start_fresh_keeps_the_lists_and_copies_everything_first(isolated_env) -> None:
    client = owner_client()
    _full_shop()
    before = _counts()
    assert before["payments"] and before["bank_transactions"] and before["credit_notes"] and before["documents"]
    assert client.post("/settings/start-fresh", data={"word": "yes"}).status_code == 400
    assert staff_device(client).post("/settings/start-fresh", data={"word": "START FRESH"}).status_code == 403
    before = _counts()

    r = client.post("/settings/start-fresh", data={"word": "start fresh"}, follow_redirects=False)
    assert r.status_code == 303
    after = _counts()
    assert {t: after[t] for t in CLEARED} == dict.fromkeys(CLEARED, 0)
    stays = (KEPT | OPTIONAL) - {"audit_logs"}
    assert {t: after[t] for t in stays} == {t: before[t] for t in stays}
    assert after["audit_logs"] == before["audit_logs"] + 1

    [folder] = isolated_env.data_dir.glob("before-fresh-start-*")
    con = sqlite3.connect(folder / "pharmabill.db")
    assert {t: con.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] for t in KEPT | CLEARED | OPTIONAL} == before
    con.close()

    assert _photos(isolated_env.data_dir) == []
    [photo] = (folder / "bills").rglob("*.png")
    assert photo.read_bytes() == png()

    with db_session() as db:
        [[dolo], _] = medicine_list(db)
        assert dolo["name"] == "DOLO 650" and dolo["mrp_minor"] == 3000 and dolo["purchases"] == []
        log = db.scalars(select(AuditLog).where(AuditLog.action == "start_fresh")).one()
        assert json.loads(log.before_json)["bills"] == before["bills"]
    for url in ("/", "/bills", "/medicines", "/suppliers", "/payments", "/bank", "/gst", "/drafts"):
        assert client.get(url).status_code == 200, url
    assert client.post("/bills/manual", follow_redirects=False).status_code == 303  # and new work starts


def test_start_fresh_stops_while_a_photo_is_read_or_when_the_copy_is_bad(isolated_env, monkeypatch) -> None:
    client = owner_client()
    _full_shop()
    with db_session() as db:
        bill = create_draft_bill(db)
        store_uploaded_file(db, filename="b.png", content=png((1, 2, 3)), bill_id=bill.id, source_channel="file_upload")
        enqueue_bill_ocr(db, bill_id=bill.id)
        db.commit()
    before = _counts()
    r = client.post("/settings/start-fresh", data={"word": "START FRESH"})
    assert r.status_code == 400 and "still being read" in r.text and _counts() == before
    with db_session() as db:
        db.execute(text("UPDATE ocr_jobs SET status = 'done'"))
        db.commit()
    before = _counts()
    real_copy = fresh_start.copy_database

    def half_copy(path) -> None:
        real_copy(path)
        con = sqlite3.connect(path)
        con.execute("DELETE FROM payment_allocations")
        con.commit()
        con.close()

    monkeypatch.setattr(fresh_start, "copy_database", half_copy)
    r = client.post("/settings/start-fresh", data={"word": "START FRESH"})
    assert r.status_code == 400 and "not complete" in r.text and _counts() == before


def test_delete_photos_and_suppliers_but_never_medicines_or_an_upload_in_progress(isolated_env) -> None:
    client = owner_client()
    _full_shop()
    uploading = isolated_env.bills_dir / "01ZZZZZZZZZZZZZZZZZZZZZZZZ_new.jpg"  # its row is not saved yet
    leftover = isolated_env.bills_dir / "01AAAAAAAAAAAAAAAAAAAAAAAA_old.jpg"
    for f in (uploading, leftover):
        f.write_bytes(b"x")
    os.utime(leftover, (0, 0))
    before = _counts()
    assert client.post("/settings/start-fresh", data={"word": "START FRESH", "also": "medicines"}).status_code == 400
    assert _counts() == before and len(_photos(isolated_env.data_dir)) == 4

    r = client.post("/settings/start-fresh", follow_redirects=False,
                    data={"word": "START FRESH", "photos": "delete", "also": ["suppliers", "bank_accounts"]})
    assert r.status_code == 303 and r.headers["location"].endswith("photos_left=0")
    after = _counts()
    assert after["suppliers"] == after["bank_accounts"] == after["bills"] == 0
    assert after["medicines"] == before["medicines"] == 1 and after["medicine_prices"] == 1
    assert (isolated_env.data_dir / "dataset" / "medicine_prices.csv").read_bytes().count(b"\n") == 2  # the data set stays
    assert _photos(isolated_env.data_dir) == [uploading.name]
    [folder] = isolated_env.data_dir.glob("before-fresh-start-*")
    assert [p.name for p in folder.iterdir()] == ["pharmabill.db"]
    for url in ("/", "/suppliers", "/payments", "/bank", "/payments/new", "/medicines", "/settings"):
        assert client.get(url).status_code == 200, url
