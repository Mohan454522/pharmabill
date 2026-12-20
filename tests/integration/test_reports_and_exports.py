"""Unit and end-to-end integration tests for Unified Reports & Exports (/reports PDF & Excel CSV)."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.core.db import db_session
from app.core.ids import today_iso
from app.ledger.bank_service import create_bank_account, record_bank_transaction
from app.ledger.bill_service import confirm_bill, create_draft_bill
from app.ledger.ledger_service import create_credit_note, record_payment
from app.ledger.reports_service import resolve_period_dates
from app.ledger.schemas import BillUpdateInput
from app.ledger.supplier_service import create_supplier
from app.main import create_app


def _bootstrap(client: TestClient) -> None:
    r = client.post(
        "/bootstrap",
        data={"shop_name": "Sri Ganapathy Medicals", "staff_name": "Mohan"},
        follow_redirects=False,
    )
    assert r.status_code == 303


def test_resolve_period_dates_presets() -> None:
    ref = date(2026, 12, 4)
    assert resolve_period_dates("today", "", "", as_of=ref) == ("2026-12-04", "2026-12-04", "today")
    assert resolve_period_dates("yesterday", "", "", as_of=ref) == ("2026-12-03", "2026-12-03", "yesterday")
    assert resolve_period_dates("week", "", "", as_of=ref) == ("2026-11-30", "2026-12-04", "week")
    assert resolve_period_dates("last_week", "", "", as_of=ref) == ("2026-11-23", "2026-11-29", "last_week")
    assert resolve_period_dates("month", "", "", as_of=ref) == ("2026-12-01", "2026-12-04", "month")
    assert resolve_period_dates("last_month", "", "", as_of=ref) == ("2026-11-01", "2026-11-30", "last_month")
    assert resolve_period_dates("fy", "", "", as_of=ref) == ("2026-04-01", "2026-12-04", "fy")
    assert resolve_period_dates("all", "", "", as_of=ref) == ("", "", "all")
    assert resolve_period_dates("", "2026-12-04", "2026-11-01", as_of=ref) == ("2026-11-01", "2026-12-04", "")


def test_all_six_reports_pdf_csv_filters_sorts_and_home_links(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    _bootstrap(client)

    today_s = today_iso()
    today_d = date.fromisoformat(today_s)
    month_day = f"{today_s[:7]}-01"
    overdue_due = (today_d - timedelta(days=20)).isoformat()
    overdue_bill_date = (today_d - timedelta(days=25)).isoformat()

    with db_session() as db:
        bob = create_bank_account(
            db,
            name="Test Current A/c",
            bank_name="Test Bank",
            account_number="11112222333344",
            opening_balance_minor=5000000,
            opening_balance_date=month_day,
            is_default=True,
        )
        record_bank_transaction(
            db,
            bank_account_id=bob.id,
            tx_date=today_s,
            kind="deposit",
            signed_amount_minor=1500000,
            reference="DEP-99",
        )
        sup_a = create_supplier(db, name="Palepu Pharma", gstin="33AAMCP7950M2ZR", credit_days=5)
        sup_b = create_supplier(db, name="Amman Agencies", gstin="33AASFA3290J1Z8", credit_days=10)

        # Bill 1 (this month, paid by UPI with -200 discount adj)
        b1 = create_draft_bill(db, source_channel="manual")
        confirm_bill(
            db,
            bill_id=b1.id,
            form_data=BillUpdateInput(
                supplier_id=sup_a.id,
                bill_no="PP-101",
                bill_date=month_day,
                taxable_minor=100000,
                tax_total_minor=20000,
                total_minor=120000,
            ),
        )
        record_payment(
            db,
            supplier_id=sup_a.id,
            payment_date=today_s,
            amount_minor=100000,
            adjustment_minor=-20000,
            mode="UPI",
            bank_account_id=bob.id,
            reference="UTR123456",
            allocations=[{"target": "bill", "bill_id": b1.id, "amount_minor": 120000}],
        )

        # Bill 2 (cash payment in same month)
        b2 = create_draft_bill(db, source_channel="manual")
        confirm_bill(
            db,
            bill_id=b2.id,
            form_data=BillUpdateInput(
                supplier_id=sup_b.id,
                bill_no="AA-202",
                bill_date=today_s,
                taxable_minor=50000,
                tax_total_minor=2500,
                total_minor=52500,
            ),
        )
        record_payment(
            db,
            supplier_id=sup_b.id,
            payment_date=today_s,
            amount_minor=20000,
            mode="Cash",
            allocations=[{"target": "bill", "bill_id": b2.id, "amount_minor": 20000}],
        )

        # Bill 3 (20 days overdue unpaid on sup_a + expiry return Credit Note)
        b3 = create_draft_bill(db, source_channel="manual")
        confirm_bill(
            db,
            bill_id=b3.id,
            form_data=BillUpdateInput(
                supplier_id=sup_a.id,
                bill_no="PP-080",
                bill_date=overdue_bill_date,
                due_date=overdue_due,
                taxable_minor=200000,
                tax_total_minor=10000,
                total_minor=210000,
            ),
        )
        create_credit_note(
            db,
            supplier_id=sup_a.id,
            note_date=today_s,
            number="EXP-12",
            amount_minor=10000,
            kind="expiry_return",
            reason="Expired stock",
            allocations=[{"target": "bill", "bill_id": b3.id, "amount_minor": 10000}],
        )
        db.commit()

    # Home: this month's summary, linking to the lists; no Reports page any more.
    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "/payments?preset=month" in r_home.text and "report=summary" in r_home.text
    assert client.get("/reports").status_code == 404

    # Test every report type renders cleanly on screen, PDF, and Excel CSV
    # Each report lives on its own list page (None = export only: Home summary, Bank passbook).
    page_for = {"summary": None, "payments": "/payments", "dues": "/dues", "bills": "/gst",
                "credit_notes": "/payments", "bank": None}
    queries = [
        ("summary", "preset=month", "Palepu Pharma"),
        ("payments", "preset=month&mode=UPI&group_by=mode&sort_by=amount_desc", "UTR123456"),
        ("dues", "status_filter=overdue&sort_by=overdue_desc", "PP-080"),
        ("bills", "preset=fy&sort_by=pending_desc", "33AAMCP7950M2ZR"),
        ("credit_notes", "preset=month&kind=expiry_return", "EXP-12"),
        ("bank", "preset=month", "DEP-99"),
    ]
    for rtype, qs, marker in queries:
        if page_for[rtype]:
            r_html = client.get(f"{page_for[rtype]}?report={rtype}&{qs}")
            assert r_html.status_code == 200
            assert marker in r_html.text

        r_pdf = client.get(f"/reports/export.pdf?report={rtype}&{qs}")
        assert r_pdf.status_code == 200
        assert r_pdf.headers["content-type"].startswith("application/pdf")
        assert r_pdf.content.startswith(b"%PDF-")

        r_csv = client.get(f"/reports/export.csv?report={rtype}&{qs}")
        assert r_csv.status_code == 200
        assert r_csv.headers["content-type"].startswith("text/csv")
        assert r_csv.content.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM for Excel
        assert marker in r_csv.content.decode("utf-8-sig")
