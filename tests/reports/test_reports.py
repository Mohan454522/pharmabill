"""Reports and exports: totals agree with the ledger, PDF and CSV for every report."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.bank.service import create_bank_account, record_bank_transaction, void_bank_transaction
from app.bills.register import search_bill_register
from app.bills.service import BillUpdateInput, confirm_bill, create_draft_bill
from app.core.db import db_session
from app.core.ids import today_iso
from app.main import create_app
from app.payments.credit_notes import create_credit_note
from app.payments.service import record_payment
from app.reports.export import build_report_export_spec
from app.reports.service import build_bank_report, build_dues_aging_report
from app.suppliers.service import create_supplier
from app.web.home import get_dashboard_summary
from tests.helpers import bootstrap, confirmed_bill


def test_all_six_reports_pdf_csv_filters_sorts_and_home_links(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    bootstrap(client)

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
    assert client.get("/reports", follow_redirects=False).headers["location"] == "/"  # old link: no Reports page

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


def test_home_totals_match_supplier_pages_even_with_inactive_supplier(isolated_env) -> None:
    with db_session() as db:
        a = create_supplier(db, name="Active Co", gstin=None, opening_balance_minor=10000)
        b = create_supplier(db, name="Old Co", gstin=None, opening_balance_minor=20000)
        confirmed_bill(db, a.id, "A-1", 30000)
        confirmed_bill(db, b.id, "B-1", 40000)
        b.active = False  # no screen deactivates suppliers yet; the totals must still agree
        db.commit()
        dash = get_dashboard_summary(db)
        from app.payments.settlement import list_supplier_balance_summaries

        assert dash.total_pending_minor == sum(max(s.pending_minor, 0) for s in list_supplier_balance_summaries(db))
        assert dash.total_pending_minor == 40000  # Active Co only: 100 opening + 300 bill
        create_supplier(db, name="Advance Co", opening_balance_minor=-90000)  # its advance does not pay Active Co
        db.flush()
        assert get_dashboard_summary(db).total_pending_minor == 40000


def test_all_banks_report_opening_and_closing_follow_the_date_range(isolated_env) -> None:
    with db_session() as db:
        a = create_bank_account(db, bank_name="Test Bank", name="A", opening_balance_minor=100000, opening_balance_date="2026-01-01")
        b = create_bank_account(db, bank_name="Test Bank", name="B", opening_balance_minor=100000, opening_balance_date="2026-01-01")
        record_bank_transaction(db, bank_account_id=a.id, tx_date="2026-02-10", kind="deposit", signed_amount_minor=50000)
        record_bank_transaction(db, bank_account_id=b.id, tx_date="2026-03-10", kind="deposit", signed_amount_minor=20000)
        db.commit()
        feb = build_bank_report(db, date_from="2026-02-01", date_to="2026-02-28")["totals"]
        assert (feb["period_opening_minor"], feb["closing_minor"]) == (200000, 250000)
        mar = build_bank_report(db, date_from="2026-03-01", date_to="2026-03-31")["totals"]
        assert (mar["period_opening_minor"], mar["closing_minor"]) == (250000, 270000)


def test_cash_vs_bank_split_is_the_same_in_summary_and_payments_report(isolated_env) -> None:
    from app.payments.service import record_payment
    from app.reports.service import build_payments_report, build_period_summary_report
    from app.suppliers.service import create_supplier

    with db_session() as db:
        sup = create_supplier(db, name="Split Co", gstin=None)
        bank = create_bank_account(db, bank_name="Test Bank", name="Shop", opening_balance_minor=1_000_000)
        # UPI from the owner's own phone: no shop bank account charged, so it is cash for the shop.
        record_payment(db, supplier_id=sup.id, payment_date="2026-11-20", amount_minor=30000, mode="UPI", bank_account_id="none")
        record_payment(db, supplier_id=sup.id, payment_date="2026-11-20", amount_minor=50000, mode="Cheque", bank_account_id=bank.id)
        record_payment(db, supplier_id=sup.id, payment_date="2026-11-20", amount_minor=20000, mode="Cash")
        db.commit()
        summary = build_period_summary_report(db)["totals"]
        payments = build_payments_report(db)["totals"]
        assert (summary["cash_mode_minor"], summary["bank_mode_minor"]) == (50000, 50000)
        assert (payments["cash_mode_minor"], payments["bank_mode_minor"]) == (50000, 50000)


def test_gst_totals_count_only_confirmed_bills_and_summary_uses_register_dates(isolated_env) -> None:
    from app.bills.register import search_bill_register
    from app.reports.service import build_bills_report, build_period_summary_report
    from app.suppliers.service import create_supplier

    with db_session() as db:
        sup = create_supplier(db, name="Gst Co", gstin=None)
        confirmed_bill(db, sup.id, "G-1", 118000, taxable_minor=100000, tax_total_minor=18000)
        draft = create_draft_bill(db)
        draft.taxable_minor, draft.tax_total_minor, draft.total_minor = 50000, 9000, 59000
        # An old bill with no received date: both screens must use the same fallback day.
        late = confirmed_bill(db, sup.id, "G-2", 1000)
        late.received_date, late.created_at = None, "2026-11-30T20:00:00Z"
        db.commit()

        gst = build_bills_report(db, status_filter="all")["totals"]
        assert (gst["billed_minor"], gst["taxable_minor"], gst["tax_minor"]) == (119000, 100000, 18000)

        day = "2026-11-30"
        reg = search_bill_register(db, status_filter="confirmed", date_from=day, date_to=day)["totals"]
        summary = build_period_summary_report(db, date_from=day, date_to=day)["totals"]
        assert summary["bills_count"] == reg["count"]


def test_dues_sorted_by_earliest_due_puts_that_supplier_first(isolated_env) -> None:
    with db_session() as db:
        late, soon = create_supplier(db, name="Big Late"), create_supplier(db, name="Small Soon")
        confirmed_bill(db, late.id, "L1", 900000, "2026-11-20")
        confirmed_bill(db, soon.id, "S1", 1000, "2026-11-02")
        rows = build_dues_aging_report(db, sort_by="due_asc")["rows"]
        assert [r["supplier"].name for r in rows] == ["Small Soon", "Big Late"]


def test_passbook_pdf_marks_a_voided_entry(isolated_env) -> None:
    with db_session() as db:
        bank = create_bank_account(db, bank_name="Test Bank", name="A", opening_balance_minor=100000, opening_balance_date="2026-01-01")
        tx = record_bank_transaction(db, bank_account_id=bank.id, tx_date="2026-02-10", kind="deposit", signed_amount_minor=50000)
        void_bank_transaction(db, tx_id=tx.id, reason="typed twice")
        spec = build_report_export_spec("bank", build_bank_report(db, bank_account_id=bank.id))
        assert [row[2] for row in spec["pdf_rows"]] == ["VOID Deposit"]
