"""Suppliers + Payments screens (UI revamp P3): safe "next" after voids and split saves, owner-only row actions."""

from __future__ import annotations

from tests.integration.test_audit_week_fixes import _client
from tests.integration.test_roles import _staff_device

from app.bills.service import BillUpdateInput, confirm_bill, create_draft_bill
from app.core.db import db_session
from app.core.ids import today_iso
from app.payments.credit_notes import create_credit_note
from app.payments.models import CreditNote, Payment
from app.payments.service import record_payment
from app.suppliers.models import Supplier
from app.suppliers.service import create_supplier


def _supplier_with_payment_and_credit_note():
    with db_session() as db:
        sup = create_supplier(db, name="Next Pharma")
        bill = create_draft_bill(db)
        confirm_bill(db, bill_id=bill.id, form_data=BillUpdateInput(
            supplier_id=sup.id, bill_no="NX-1", bill_date=today_iso(), total_minor=100000))
        pay = record_payment(db, supplier_id=sup.id, payment_date=today_iso(), amount_minor=40000, mode="Cash")
        cn = create_credit_note(db, supplier_id=sup.id, note_date=today_iso(), number="CN-7", amount_minor=5000)
        db.commit()
        return sup.id, bill.id, pay.id, pay.version, cn.id


def test_void_and_split_go_back_to_a_local_next_page_only(isolated_env) -> None:
    owner = _client()
    sup_id, bill_id, pay_id, pay_ver, cn_id = _supplier_with_payment_and_credit_note()

    # Split saved from the Payments list: back to that list (with its filters), toast key added.
    r = owner.post(f"/payments/{pay_id}/allocations", data={
        "expected_version": str(pay_ver), "split_mode": "manual", f"bill_alloc_{bill_id}": "400.00",
        "next": "/payments?preset=month&q=NX"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/payments?preset=month&q=NX&banner=split_saved")
    page = owner.get(r.headers["location"]).text
    assert "Split saved." in page

    # Another site is never a target: "//evil.example" and missing next fall back to this app.
    with db_session() as db:
        pay_ver = db.get(Payment, pay_id).version
    r = owner.post(f"/payments/{pay_id}/void", data={
        "expected_version": str(pay_ver), "reason": "typed twice", "next": "//evil.example/x"}, follow_redirects=False)
    loc = r.headers["location"]
    assert r.status_code == 303 and loc.startswith("/") and not loc.startswith("//") and "evil" not in loc

    r = owner.post(f"/credit-notes/{cn_id}/void", data={"supplier_id": sup_id, "reason": "wrong note"}, follow_redirects=False)
    assert r.headers["location"] == f"/suppliers?supplier_id={sup_id}&tab=credit_notes&banner=cn_voided"
    with db_session() as db:
        assert db.get(Payment, pay_id).status == "void" and db.get(CreditNote, cn_id).status == "void"

    # A void that fails (no reason) goes back to the same page with the error.
    with db_session() as db:
        new_pay = record_payment(db, supplier_id=sup_id, payment_date=today_iso(), amount_minor=100, mode="Cash")
        db.commit()
        new_id, new_ver = new_pay.id, new_pay.version
    r = owner.post(f"/payments/{new_id}/void", data={"expected_version": str(new_ver), "reason": "",
                                                    "next": "/payments?report=payments"}, follow_redirects=False)
    assert r.headers["location"].startswith("/payments?report=payments&error=")


def test_payments_list_row_actions_are_for_the_owner_only(isolated_env) -> None:
    owner = _client()
    _sup_id, _bill_id, pay_id, _ver, cn_id = _supplier_with_payment_and_credit_note()
    staff = _staff_device(owner)

    mine = owner.get("/payments").text
    assert f"/payments/{pay_id}/edit?next=" in mine and f"/payments/{pay_id}/void" in mine
    theirs = staff.get("/payments").text
    assert "Next Pharma" in theirs and f"/payments/{pay_id}/edit" not in theirs and f"/payments/{pay_id}/void" not in theirs

    mine_cn = owner.get("/payments", params={"report": "credit_notes"}).text
    assert f"/credit-notes/{cn_id}/void" in mine_cn
    theirs_cn = staff.get("/payments", params={"report": "credit_notes"}).text
    assert "CN-7" in theirs_cn and f"/credit-notes/{cn_id}/void" not in theirs_cn

    # + Credit note on that tab picks a supplier, then opens its form.
    r = staff.get("/credit-notes/new", params={"supplier_id": _sup_id}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/suppliers/{_sup_id}/credit-notes/new"


def test_staff_cannot_set_an_opening_balance_and_legacy_pay_routes_are_gone(isolated_env) -> None:
    owner = _client()
    staff = _staff_device(owner)
    r = staff.post("/suppliers", data={"name": "Staff Refused", "opening_balance_rupees": "5000"}, follow_redirects=False)
    assert r.status_code == 403  # pin_middleware: an opening balance is owner-only
    r = staff.post("/suppliers", data={"name": "Staff Added"}, follow_redirects=False)
    assert r.status_code == 303
    owner.post("/suppliers", data={"name": "Owner Added", "opening_balance_rupees": "5000"}, follow_redirects=False)
    with db_session() as db:
        by_name = {s.name: s for s in db.query(Supplier).all()}
        assert "Staff Refused" not in by_name and by_name["Staff Added"].opening_balance_minor == 0
        assert by_name["Owner Added"].opening_balance_minor == 500000
        sup_id = by_name["Owner Added"].id
    # Only the owner sees the opening balance box.
    assert 'name="opening_balance_rupees"' in owner.get("/suppliers").text
    assert 'name="opening_balance_rupees"' not in staff.get("/suppliers").text

    assert owner.get(f"/suppliers/{sup_id}/pay").status_code in (404, 405)
    assert owner.post(f"/suppliers/{sup_id}/pay", data={}).status_code in (404, 405)
    assert owner.post(f"/suppliers/{sup_id}/pay/read-proof", data={}).status_code in (404, 405)


def test_dues_and_statement_pages_render(isolated_env) -> None:
    owner = _client()
    sup_id, *_ = _supplier_with_payment_and_credit_note()
    dues = owner.get("/dues").text
    assert "Next Pharma" in dues and "NX-1" in dues and 'href="/suppliers"' in dues  # tab back to All suppliers
    assert owner.get("/dues", params={"status_filter": "overdue"}).status_code == 200
    stmt = owner.get(f"/suppliers/{sup_id}/statement", params={"period": "month"})
    assert stmt.status_code == 200 and "NX-1" in stmt.text and 'aria-pressed="true"' in stmt.text
    ledger = owner.get("/suppliers", params={"supplier_id": sup_id, "tab": "payments"}).text
    assert "NX-1 ₹400.00" in ledger  # where the payment went (chip)
