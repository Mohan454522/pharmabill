"""Web flows for 2026-12-09: edit medicine lines on review, batch search, void payment, register by confirm date."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.bills.lines import list_bill_lines
from app.bills.service import create_draft_bill
from app.core.db import db_session
from app.main import create_app
from app.payments.models import Payment
from app.suppliers.service import create_supplier


def test_lines_batch_search_void_payment_and_register(isolated_env) -> None:
    client = TestClient(create_app(run_startup_migrations=False))
    r = client.post("/bootstrap", data={"shop_name": "Sri Ganapathy Medicals", "staff_name": "Mohan"}, follow_redirects=False)
    assert r.status_code == 303
    with db_session() as db:
        sup = create_supplier(db, name="Subam Pharma", gstin=None)
        bill = create_draft_bill(db)
        db.commit()
        sup_id, bill_id, version = sup.id, bill.id, bill.version

    page = client.get(f"/bills/{bill_id}")
    assert page.status_code == 200 and 'name="line_desc"' in page.text  # editable table with blank rows

    r = client.post(
        f"/bills/{bill_id}/confirm",
        data={
            "supplier_id": sup_id, "bill_no": "A003753", "bill_date": "2026-01-11", "total_rupees": "3,369.00",
            "expected_version": str(version), "request_id": "req-1",
            "line_id": ["new", "new"], "line_desc": ["GUTLYTE GS POWDER", ""], "line_batch": ["gut-1002", ""],
            "line_exp": ["5/28", ""], "line_mrp": ["33.00", ""], "line_rate": ["26.19", ""], "line_qty": ["19", ""],
        },
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text[:500]
    with db_session() as db:
        [ln] = list_bill_lines(db, bill_id)
        assert (ln.batch_no, ln.expiry_date, ln.mrp_minor) == ("GUT-1002", "2028-05-31", 3300)

    hits = client.get("/batch-search", params={"q": "GUT1002"})
    assert hits.status_code == 200
    assert "GUTLYTE GS POWDER" in hits.text and f"/bills/{bill_id}" in hits.text and "Subam Pharma" in hits.text
    assert 'href="/batch-search"' in client.get("/bills").text  # a tab of Bills

    # "Confirmed today" on the home page opens the register by confirm date: the bill is listed
    # even though its invoice date is in January.
    reg = client.get("/bills", params={"preset": "today", "date_field": "confirmed", "status_filter": "confirmed"})
    assert "A003753" in reg.text
    reg_added = client.get("/bills", params={"preset": "today"})  # default: the day it was added
    assert "A003753" in reg_added.text
    reg_bill_date = client.get("/bills", params={"preset": "today", "date_field": "bill", "status_filter": "confirmed"})
    assert "A003753" not in reg_bill_date.text

    # Pay, then void the payment from the supplier page.
    r = client.post(
        "/payments/new",
        data={"supplier_id": sup_id, "payment_date": "2026-01-20", "amount_rupees": "3,369.00", "mode": "Cash", "split_mode": "auto"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    with db_session() as db:
        pay = db.query(Payment).one()
        pay_id, pay_ver = pay.id, pay.version
    r = client.post(f"/payments/{pay_id}/void", data={"reason": "wrong amount", "expected_version": str(pay_ver)}, follow_redirects=False)
    assert r.status_code == 303 and "payment_voided" in r.headers["location"]
    page = client.get(r.headers["location"])
    assert "Payment voided" in page.text and "wrong amount" in page.text
    with db_session() as db:
        assert db.get(Payment, pay_id).status == "void"
