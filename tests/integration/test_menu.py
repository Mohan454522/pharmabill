"""Menu clean-up (2026-12-19): each list shows everything in one place."""

from __future__ import annotations

from app.core.db import db_session
from app.ledger.bill_service import confirm_bill, create_draft_bill
from app.ledger.schemas import BillUpdateInput
from app.ledger.supplier_service import create_supplier
from tests.integration.test_audit_week_fixes import _client


def test_suppliers_opens_as_a_table_of_all_suppliers_with_overdue(isolated_env) -> None:
    client = _client()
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
    assert row.count("₹1,500.00") == 3  # pending, overdue (bill is long past 10 days), billed

    detail = client.get("/suppliers", params={"supplier_id": late_id}).text
    assert "All suppliers" in detail and "L1" in detail
    # The ledger of one supplier does not repeat the list of all suppliers beside it.
    assert "Fresh Agencies" not in detail
