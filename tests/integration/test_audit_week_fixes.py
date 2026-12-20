"""Audit 2026-12-15, "Do this week": each test reproduces a bug the review found on a copy."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from app.core.db import db_session
from app.ledger.bill_service import create_draft_bill, list_bill_lines
from app.ledger.models import Bill
from app.ledger.supplier_service import create_supplier
from app.main import create_app


def _client() -> TestClient:
    client = TestClient(create_app(run_startup_migrations=False))
    r = client.post("/bootstrap", data={"shop_name": "Sri Ganapathy Medicals", "staff_name": "Mohan"}, follow_redirects=False)
    assert r.status_code == 303
    return client


def _draft(supplier_name: str = "Subam Pharma"):
    with db_session() as db:
        sup = create_supplier(db, name=supplier_name, gstin=None)
        bill = create_draft_bill(db)
        db.commit()
        return sup.id, bill.id, bill.version


def _confirm_data(sup_id, version, request_id, *, line_ids=("new",), descs=("GUTLYTE GS POWDER",)):
    return {
        "supplier_id": sup_id, "bill_no": "A003753", "bill_date": "2026-11-11", "total_rupees": "3,369.00",
        "expected_version": str(version), "request_id": request_id,
        "line_id": list(line_ids), "line_desc": list(descs), "line_batch": ["GUT1002"] * len(descs),
        "line_exp": ["5/28"] * len(descs), "line_mrp": ["33.00"] * len(descs), "line_rate": [""] * len(descs),
        "line_qty": ["1"] * len(descs),
    }


def test_confirm_pressed_twice_saves_lines_once(isolated_env) -> None:
    client = _client()
    sup_id, bill_id, version = _draft()
    data = _confirm_data(sup_id, version, "req-double")
    first = client.post(f"/bills/{bill_id}/confirm", data=data, follow_redirects=False)
    second = client.post(f"/bills/{bill_id}/confirm", data=data, follow_redirects=False)
    assert first.status_code == 303 and second.status_code == 303
    with db_session() as db:
        assert len(list_bill_lines(db, bill_id)) == 1  # was 2


def test_old_page_on_phone_cannot_wipe_a_confirmed_bill(isolated_env) -> None:
    client = _client()
    sup_id, bill_id, version = _draft()
    r = client.post(f"/bills/{bill_id}/confirm", data=_confirm_data(sup_id, version, "req-pc"), follow_redirects=False)
    assert r.status_code == 303
    with db_session() as db:
        [line] = list_bill_lines(db, bill_id)
        line_id = line.id
    # The phone still shows the draft and sends it with the line cleared (and a new request id).
    stale = _confirm_data(sup_id, version, "req-phone", line_ids=(line_id,), descs=("",))
    r = client.post(f"/bills/{bill_id}/confirm", data=stale, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("banner=already_confirmed")
    with db_session() as db:
        assert len(list_bill_lines(db, bill_id)) == 1  # was 0
        assert db.get(Bill, bill_id).status == "confirmed"
    page = client.get(r.headers["location"])
    assert "already confirmed" in page.text


def test_supplier_with_a_different_gstin_is_not_picked_by_a_similar_name(isolated_env) -> None:
    from app.ledger.supplier_service import match_supplier

    with db_session() as db:
        create_supplier(db, name="RAJA PHARMA", gstin="33AACFR5008B1ZW")
        db.commit()
        # Seen in live data: GRAND PHARMA's bill (its own valid GSTIN) went to RAJA PHARMA.
        sup, _ = match_supplier(db, gstin="33COYPS1246C2ZQ", name="RAND PHARMA")
        assert sup is None
        # A misread GSTIN (bad check letter) does not block a name match.
        sup, _ = match_supplier(db, gstin="33COYPS1246C2ZX", name="RAJA PHARMA")
        assert sup is not None and sup.name == "RAJA PHARMA"
        # No GSTIN read: name match as before.
        sup, _ = match_supplier(db, gstin=None, name="RAJA PHARMAA")
        assert sup is not None


def test_settings_page_changes_shop_name_and_pin_guards_money_actions(isolated_env) -> None:
    from app.core.audit import AuditLog
    from app.ledger.settings_service import get_shop_name

    client = _client()
    sup_id, bill_id, _ = _draft()
    assert client.get("/payments/new").status_code == 200  # no PIN yet: open

    r = client.post("/settings", data={"shop_name": "Sri Ganapathy Medicals Karadivavi", "default_credit_days": "21",
                                      "new_pin": "4821", "new_pin_again": "4821", "pin_for_staff_money": "true"},
                    follow_redirects=False)
    assert r.status_code == 303
    with db_session() as db:
        assert get_shop_name(db) == "Sri Ganapathy Medicals Karadivavi"
        assert all("4821" not in (a.after_json or "") for a in db.query(AuditLog).all())  # PIN never stored plainly

    # The device that set the PIN stays open; another phone is asked.
    assert client.get("/payments/new").status_code == 200
    phone = TestClient(client.app)
    phone.cookies.set("pharmabill_staff_id", client.cookies.get("pharmabill_staff_id"))
    r = phone.get("/payments/new", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/unlock?next=%2Fpayments%2Fnew")
    r = phone.post(f"/bills/{bill_id}/void", data={"reason": "x"}, headers={"referer": f"http://testserver/bills/{bill_id}"},
                   follow_redirects=False)
    assert r.status_code == 303 and "/unlock?next=%2Fbills%2F" in r.headers["location"]
    with db_session() as db:
        assert db.get(Bill, bill_id).status == "draft"  # nothing was cancelled
    assert phone.get("/settings", follow_redirects=False).status_code == 303
    assert phone.get("/bills", follow_redirects=False).status_code == 200  # everyday pages stay open

    r = phone.post("/unlock", data={"pin": "1111", "next": "/payments/new"}, follow_redirects=False)
    assert r.status_code == 403 and "Wrong PIN" in r.text
    r = phone.post("/unlock", data={"pin": "4821", "next": "/payments/new"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/payments/new"
    assert phone.get("/payments/new", follow_redirects=False).status_code == 200
    # Never sent to another site after the PIN.
    r = phone.post("/unlock", data={"pin": "4821", "next": "//evil.example/x"}, follow_redirects=False)
    assert r.headers["location"] == "/"


def test_new_suppliers_get_default_credit_days_and_old_ones_can_be_given_them(isolated_env) -> None:
    from app.ledger.models import Supplier

    client = _client()
    with db_session() as db:
        old = Supplier(id="01OLDSUPPLIER0000000000000", name="Old Pharma", credit_days=0, aliases_json="[]")
        db.add(old)
        db.commit()
    r = client.post("/suppliers", data={"name": "New Pharma", "credit_days": ""}, follow_redirects=False)
    assert r.status_code == 303
    _, bill_id, _ = _draft("Other Pharma")
    r = client.post(f"/bills/{bill_id}/suppliers/inline", data={"name": "Inline Pharma"}, follow_redirects=False)
    assert r.status_code in (200, 303)
    with db_session() as db:
        days = {s.name: s.credit_days for s in db.query(Supplier).all()}
    assert days["New Pharma"] == 21 and days["Inline Pharma"] == 21 and days["Old Pharma"] == 0
    assert 'name="credit_days" min="0" value="21"' in client.get("/suppliers").text

    page = client.get("/settings")
    assert "have 0 credit days" in page.text
    r = client.post("/settings/apply-credit-days", follow_redirects=False)
    assert r.status_code == 303
    with db_session() as db:
        assert db.get(Supplier, "01OLDSUPPLIER0000000000000").credit_days == 21


def test_next_bill_skips_rephotos_and_never_read_drafts(isolated_env) -> None:
    from app.capture.models import Document
    from app.ledger.bill_service import confirm_bill, next_draft
    from app.ledger.schemas import BillUpdateInput

    with db_session() as db:
        sup = create_supplier(db, name="Queue Pharma", gstin=None)
        done = create_draft_bill(db)
        confirm_bill(db, bill_id=done.id, form_data=BillUpdateInput(
            supplier_id=sup.id, bill_no="A-1", bill_date="2026-12-01", total_minor=1000))
        rephoto = create_draft_bill(db)  # the same paper photographed again
        rephoto.bill_no, rephoto.bill_no_normalised, rephoto.supplier_id = "A-1", "A1", sup.id
        never_read = create_draft_bill(db)
        db.add(Document(bill_id=never_read.id, storage_path="x.jpg", sha256="0" * 64, mime="image/jpeg"))
        typed_by_hand = create_draft_bill(db)  # no photo: a real bill typed in
        db.commit()
        nxt, waiting = next_draft(db)
        assert nxt is not None and nxt.id == typed_by_hand.id and waiting == 1


def test_register_all_totals_count_confirmed_bills_only_and_discarded_has_its_own_label(isolated_env) -> None:
    client = _client()
    sup_id, bill_id, version = _draft()
    r = client.post(f"/bills/{bill_id}/confirm", data=_confirm_data(sup_id, version, "req-1"), follow_redirects=False)
    assert r.status_code == 303
    with db_session() as db:
        d1 = create_draft_bill(db)
        d1.total_minor = 2_000_000  # a draft (maybe a re-photo) with a big total
        d2 = create_draft_bill(db)
        db.commit()
        d2_id = d2.id
    r = client.post(f"/bills/{d2_id}/discard", follow_redirects=False)
    assert r.status_code == 303
    page = client.get("/bills", params={"status_filter": "all", "period": "all"}).text
    assert re.search(r'Bills</span>\s*<span class="stat-value">1</span>', page)
    assert re.search(r'Billed</span>\s*<span class="stat-value"><span class="money">₹3,369.00<', page)  # was ₹23,369.00 with the draft counted
    assert "1 to check, not counted" in page
    void_page = client.get("/bills", params={"status_filter": "void", "period": "all"}).text
    assert "Discarded" in void_page
    assert "Discarded draft" in client.get(f"/bills/{d2_id}").text


def test_confirmed_bill_cannot_be_cancelled_by_reopen_and_discard(isolated_env) -> None:
    from app.ledger.settings_service import set_pin

    client = _client()
    sup_id, bill_id, version = _draft()
    client.post(f"/bills/{bill_id}/confirm", data=_confirm_data(sup_id, version, "req-1"), follow_redirects=False)
    with db_session() as db:
        set_pin(db, "4821")
        db.commit()
    # Without the PIN, Reopen is asked for the PIN like Void.
    r = client.post(f"/bills/{bill_id}/reopen", headers={"referer": f"http://testserver/bills/{bill_id}"},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/unlock")
    client.post("/unlock", data={"pin": "4821", "next": "/"})
    client.post(f"/bills/{bill_id}/reopen", data={"reason": "wrong supplier"})
    with db_session() as db:
        assert db.get(Bill, bill_id).status == "draft"
    # A reopened bill is not thrown away with Discard (no reason); it needs Void.
    client.post(f"/bills/{bill_id}/discard")
    with db_session() as db:
        assert db.get(Bill, bill_id).status == "draft"


def test_save_draft_conflict_keeps_what_was_typed(isolated_env) -> None:
    """Two people save the same draft: the second sees the conflict with their own typing kept."""
    client = _client()
    sup_id, bill_id, version = _draft()
    first = {"supplier_id": sup_id, "bill_no": "FIRST-1", "expected_version": str(version),
             "line_id": ["new"], "line_desc": ["DOLO 650"], "line_batch": [""], "line_exp": [""],
             "line_mrp": [""], "line_rate": [""], "line_qty": [""]}
    assert client.post(f"/bills/{bill_id}/save", data=first, follow_redirects=False).status_code == 303
    second = dict(first, bill_no="TYPED-BY-PHONE", line_desc=["AZEE 500 TYPED"], line_batch=["AZ9"])
    r = client.post(f"/bills/{bill_id}/save", data=second, follow_redirects=False)
    assert r.status_code == 409
    assert 'value="TYPED-BY-PHONE"' in r.text and "AZEE 500 TYPED" in r.text and "AZ9" in r.text
