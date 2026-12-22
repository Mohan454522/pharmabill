"""Suppliers list, a supplier's ledger page, dues and statement pages."""

from __future__ import annotations

from app.bills.service import BillUpdateInput, confirm_bill, create_draft_bill
from app.core.db import db_session
from app.core.ids import today_iso
from app.payments.credit_notes import create_credit_note
from app.payments.service import record_payment
from app.suppliers.service import create_supplier
from tests.helpers import owner_client


def test_suppliers_opens_as_a_table_of_all_suppliers_with_overdue(isolated_env) -> None:
    client = owner_client()
    with db_session() as db:
        late = create_supplier(db, name="Late Pharma", credit_days=10)
        create_supplier(db, name="Fresh Agencies")
        bill = create_draft_bill(db)
        confirm_bill(db, bill_id=bill.id, form_data=BillUpdateInput(
            supplier_id=late.id, bill_no="L1", bill_date="2026-01-05", total_minor=150000))
        db.commit()
        late_id = late.id

    page = client.get("/suppliers").text
    # Both suppliers on one screen, no supplier opened yet (no ledger: no Statement link).
    assert "Late Pharma" in page and "Fresh Agencies" in page and "/statement" not in page
    row = page.split("Late Pharma")[1].split("</tr>")[0]
    assert "₹1,500.00 overdue" in row and "Pay</a>" in row  # the bill is long past 10 days
    assert "Late Pharma" in client.get("/suppliers", params={"q": "late"}).text
    assert "Fresh Agencies" not in client.get("/suppliers", params={"q": "late"}).text

    detail = client.get("/suppliers", params={"supplier_id": late_id}).text
    assert "All suppliers" in detail and "L1" in detail
    # The ledger of one supplier does not repeat the list of all suppliers beside it.
    assert "Fresh Agencies" not in detail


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


def test_dues_and_statement_pages_render(isolated_env) -> None:
    owner = owner_client()
    sup_id, *_ = _supplier_with_payment_and_credit_note()
    dues = owner.get("/dues").text
    assert "Next Pharma" in dues and "NX-1" in dues and 'data-dialog-open="sp-add-supplier"' in dues  # the Suppliers page, "To pay"
    assert owner.get("/dues", params={"status_filter": "overdue"}).status_code == 200
    stmt = owner.get(f"/suppliers/{sup_id}/statement", params={"period": "month"})
    assert stmt.status_code == 200 and "NX-1" in stmt.text and 'aria-pressed="true"' in stmt.text
    ledger = owner.get("/suppliers", params={"supplier_id": sup_id, "tab": "payments"}).text
    assert "NX-1 ₹400.00" in ledger  # where the payment went (chip)
