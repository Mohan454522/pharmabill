"""End-to-end web integration tests for Slice 2 ('Ledger and front page')."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from app.core.db import db_session
from app.ledger.bill_service import confirm_bill, create_draft_bill
from app.ledger.models import CreditNote, Payment
from app.ledger.schemas import BillUpdateInput
from app.ledger.supplier_service import list_suppliers
from app.main import create_app


def _bootstrap(client: TestClient) -> None:
    r = client.post(
        "/bootstrap",
        data={"shop_name": "Sri Ganapathy Medicals", "staff_name": "Mohan"},
        follow_redirects=False,
    )
    assert r.status_code == 303


def test_slice_2_suppliers_payments_credit_notes_statement_register_and_start_totals(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    _bootstrap(client)

    # 1. Create two suppliers via /suppliers (one positive opening balance, one negative advance D23)
    r_s1 = client.post(
        "/suppliers",
        data={
            "name": "Palepu Pharma Distributors",
            "gstin": "33AAMCP7950M2ZR",
            "phone": "9876543210",
            "email": "orders@palepu.example",
            "licence_no": "DL-TN-1001",
            "credit_days": "15",
            "opening_balance_rupees": "500.00",
            "opening_balance_date": "2026-10-01",
            "notes": "Main wholesale partner",
        },
        follow_redirects=False,
    )
    assert r_s1.status_code == 303
    r_s2 = client.post(
        "/suppliers",
        data={
            "name": "Amman Agencies",
            "opening_balance_rupees": "-200.00",
            "opening_balance_date": "2026-10-01",
            "credit_days": "10",
        },
        follow_redirects=False,
    )
    assert r_s2.status_code == 303

    with db_session() as db:
        sups = {s.name: s for s in list_suppliers(db)}
        sup1 = sups["Palepu Pharma Distributors"]
        sup2 = sups["Amman Agencies"]

        # Confirm two bills on sup1 (one overdue, one recent) and one on sup2
        b1 = create_draft_bill(db, paper_file_no="F-10")
        confirm_bill(
            db,
            bill_id=b1.id,
            form_data=BillUpdateInput(
                supplier_id=sup1.id,
                bill_no="PP-101",
                bill_date="2026-10-05",
                due_date="2026-10-20",
                total_minor=100000,
            ),
        )
        b2 = create_draft_bill(db, paper_file_no="F-11")
        confirm_bill(
            db,
            bill_id=b2.id,
            form_data=BillUpdateInput(
                supplier_id=sup1.id,
                bill_no="PP-102",
                bill_date="2026-11-28",
                due_date="2099-12-31",
                total_minor=150000,
            ),
        )
        b3 = create_draft_bill(db, paper_file_no="F-12")
        confirm_bill(
            db,
            bill_id=b3.id,
            form_data=BillUpdateInput(
                supplier_id=sup2.id,
                bill_no="AA-201",
                bill_date="2026-11-28",
                due_date="2099-12-31",
                total_minor=80000,
            ),
        )
        db.commit()
        b1_id, b2_id = b1.id, b2.id
        sup1_id, sup2_id = sup1.id, sup2.id

    # 2. Check Suppliers workspace shows both companies, bill counts, and opening/billed/pending
    sup_page = client.get(f"/suppliers?supplier_id={sup1_id}")
    assert sup_page.status_code == 200
    assert "Palepu Pharma Distributors" in sup_page.text
    assert "PP-101" in sup_page.text and "PP-102" in sup_page.text
    assert "₹3,000.00" in sup_page.text  # 500 opening + 2500 billed

    # 3. Record lump-sum payment of ₹1,800 via auto oldest-first split -> clears ₹500 opening + ₹1,000 PP-101 + ₹300 PP-102
    pay_form = client.get(f"/payments/new?supplier_id={sup1_id}")
    assert pay_form.status_code == 200
    req_pay = re.search(r'name="request_id" value="([^"]+)"', pay_form.text).group(1)

    p_resp = client.post(
        "/payments/new",
        data={
            "supplier_id": sup1_id,
            "payment_date": "2026-11-29",
            "amount_rupees": "1800.00",
            "mode": "UPI",
            "reference": "UTR-9911",
            "split_mode": "auto",
            "request_id": req_pay,
        },
        follow_redirects=False,
    )
    assert p_resp.status_code == 303

    with db_session() as db:
        pay_row = db.query(Payment).filter_by(supplier_id=sup1_id).one()
        pay_id = pay_row.id

    # 4. Change Payment Split (move PP-102 allocation down to 0 so ₹300 stays On Account)
    edit_pay_html = client.get(f"/payments/{pay_id}/edit").text
    assert "Change split" in edit_pay_html
    re_resp = client.post(
        f"/payments/{pay_id}/allocations",
        data={
            "expected_version": "1",
            "split_mode": "manual",
            "opening_alloc_rupees": "500.00",
            f"bill_alloc_{b1_id}": "1000.00",
            f"bill_alloc_{b2_id}": "0.00",
        },
        follow_redirects=False,
    )
    assert re_resp.status_code == 303
    assert "₹300.00 advance not used yet" in client.get(f"/suppliers?supplier_id={sup1_id}").text

    # 5. Record Credit Note on PP-102 (₹200) -> PP-102 pending becomes ₹1,300 (part_paid)
    cn_form = client.get(f"/suppliers/{sup1_id}/credit-notes/new").text
    req_cn = re.search(r'name="request_id" value="([^"]+)"', cn_form).group(1)
    cn_resp = client.post(
        f"/suppliers/{sup1_id}/credit-notes",
        data={
            "note_date": "2026-11-30",
            "kind": "expiry_return",
            "number": "CN-900",
            "amount_rupees": "200.00",
            "reason": "Damaged box",
            "split_mode": "manual",
            f"bill_alloc_{b2_id}": "200.00",
            "request_id": req_cn,
        },
        follow_redirects=False,
    )
    assert cn_resp.status_code == 303
    with db_session() as db:
        cn_row = db.query(CreditNote).filter_by(supplier_id=sup1_id).one()
        assert cn_row.kind == "expiry_return"

    # 6. Check Start Page totals (Total paid ₹1,800.00, Net Pending: sup1 (500+2500-1800-200=1000) + sup2 (-200+800=600) = ₹1,600.00)
    home_html = client.get("/").text
    assert "Paid to suppliers" in home_html
    assert "Total pending" in home_html
    assert "₹1,600.00" in home_html

    # 7. Check Bill Register filters + Totals Bar + Group By Date / Supplier (FR-VIEW-02/03/09)
    reg_all = client.get("/bills?group_by=supplier").text
    assert re.search(r'Bills</span>\s*<span class="stat-value">3</span>', reg_all)
    assert "Palepu Pharma Distributors" in reg_all
    assert "Amman Agencies" in reg_all

    reg_part = client.get("/bills?status_filter=part_paid").text
    assert "PP-102" in reg_part
    assert "PP-101" not in reg_part

    reg_nov = client.get(f"/bills?date_field=bill&month=2026-11&supplier_id={sup1_id}&group_by=date&min_total=1000&max_total=2000").text
    assert "PP-102" in reg_nov
    assert "AA-201" not in reg_nov
    assert re.search(r'Bills</span>\s*<span class="stat-value">1</span>', reg_nov)

    # 8. Void PP-101 (which has ₹1,000 paid) -> D22 warning shown cleanly
    b1_html = client.get(f"/bills/{b1_id}").text
    ver_b1 = re.search(r'name="expected_version" value="([^"]+)"', b1_html).group(1)
    v_resp = client.post(
        f"/bills/{b1_id}/void",
        data={"confirm_void": "1", "reason": "Wrong scan", "expected_version": ver_b1},
        follow_redirects=True,
    )
    assert v_resp.status_code == 200
    assert "moved to Supplier On-Account credit" in v_resp.text

    # 9. Printable Supplier Statement HTML & PDF bytes (FR-LED-06)
    stmt_html = client.get(f"/suppliers/{sup1_id}/statement?date_from=2026-11-01").text
    assert "Statement</h1>" in stmt_html
    assert "CN-900" in stmt_html

    stmt_pdf = client.get(f"/suppliers/{sup1_id}/statement.pdf")
    assert stmt_pdf.status_code == 200
    assert stmt_pdf.headers["content-type"] == "application/pdf"
    assert stmt_pdf.content.startswith(b"%PDF-")

    # 10. Edit Supplier Opening Balance via /suppliers/{id}/edit cleanly
    ed_sup = client.post(
        f"/suppliers/{sup2_id}/edit",
        data={
            "name": "Amman Agencies Pvt",
            "credit_days": "20",
            "opening_balance_rupees": "-100.00",
            "opening_balance_date": "2026-10-01",
            "expected_version": "1",
        },
        follow_redirects=False,
    )
    assert ed_sup.status_code == 303
