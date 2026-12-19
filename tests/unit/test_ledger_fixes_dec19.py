"""Tests for the 2026-12-19 ledger review fixes (reports, paid/settled, due dates, history, locks)."""

from __future__ import annotations

from app.core.db import db_session
from app.ledger.bank_service import create_bank_account, record_bank_transaction
from app.ledger.bill_service import confirm_bill, create_draft_bill
from app.ledger.reports_service import build_bank_report
from app.ledger.schemas import BillUpdateInput


def _confirmed_bill(db, supplier_id: str, bill_no: str, total_minor: int, bill_date: str = "2026-11-15", **extra):
    b = create_draft_bill(db)
    confirm_bill(
        db,
        bill_id=b.id,
        form_data=BillUpdateInput(
            supplier_id=supplier_id, bill_no=bill_no, bill_date=bill_date, total_minor=total_minor, **extra
        ),
    )
    return b


def test_all_banks_report_opening_and_closing_follow_the_date_range(isolated_env) -> None:
    with db_session() as db:
        a = create_bank_account(db, name="A", opening_balance_minor=100000, opening_balance_date="2026-01-01")
        b = create_bank_account(db, name="B", opening_balance_minor=100000, opening_balance_date="2026-01-01")
        record_bank_transaction(db, bank_account_id=a.id, tx_date="2026-02-10", kind="deposit", signed_amount_minor=50000)
        record_bank_transaction(db, bank_account_id=b.id, tx_date="2026-03-10", kind="deposit", signed_amount_minor=20000)
        db.commit()
        feb = build_bank_report(db, date_from="2026-02-01", date_to="2026-02-28")["totals"]
        assert (feb["period_opening_minor"], feb["closing_minor"]) == (200000, 250000)
        mar = build_bank_report(db, date_from="2026-03-01", date_to="2026-03-31")["totals"]
        assert (mar["period_opening_minor"], mar["closing_minor"]) == (250000, 270000)


def test_cash_vs_bank_split_is_the_same_in_summary_and_payments_report(isolated_env) -> None:
    from app.ledger.ledger_service import record_payment
    from app.ledger.reports_service import build_payments_report, build_period_summary_report
    from app.ledger.supplier_service import create_supplier

    with db_session() as db:
        sup = create_supplier(db, name="Split Co", gstin=None)
        bank = create_bank_account(db, name="Shop", opening_balance_minor=1_000_000)
        # UPI from the owner's own phone: no shop bank account charged, so it is cash for the shop.
        record_payment(db, supplier_id=sup.id, payment_date="2026-11-20", amount_minor=30000, mode="UPI", bank_account_id="none")
        record_payment(db, supplier_id=sup.id, payment_date="2026-11-20", amount_minor=50000, mode="Cheque", bank_account_id=bank.id)
        record_payment(db, supplier_id=sup.id, payment_date="2026-11-20", amount_minor=20000, mode="Cash")
        db.commit()
        summary = build_period_summary_report(db)["totals"]
        payments = build_payments_report(db)["totals"]
        assert (summary["cash_mode_minor"], summary["bank_mode_minor"]) == (50000, 50000)
        assert (payments["cash_mode_minor"], payments["bank_mode_minor"]) == (50000, 50000)


def test_paid_means_money_paid_and_settled_adds_credit_notes_everywhere(isolated_env) -> None:
    from app.ledger.bill_service import search_bill_register
    from app.ledger.ledger_service import (
        build_supplier_statement,
        create_credit_note,
        get_supplier_balance_summary,
        record_payment,
    )
    from app.ledger.reports_service import build_bills_report, build_period_summary_report
    from app.ledger.supplier_service import create_supplier

    with db_session() as db:
        sup = create_supplier(db, name="Words Co", gstin=None)
        _confirmed_bill(db, sup.id, "W-1", 100000)
        # Rs 500 handed over with a Rs 100 discount: Rs 600 of the bill is paid.
        record_payment(db, supplier_id=sup.id, payment_date="2026-11-20", amount_minor=50000, adjustment_minor=-10000, mode="Cash")
        create_credit_note(db, supplier_id=sup.id, note_date="2026-11-21", number="CN1", amount_minor=20000)
        db.commit()

        reg = search_bill_register(db, group_by="supplier")
        expected = {"paid_minor": 60000, "credit_notes_minor": 20000, "settled_minor": 80000, "pending_minor": 20000}
        assert {k: reg["totals"][k] for k in expected} == expected
        assert {k: reg["groups"][0][k] for k in expected} == expected
        assert {k: build_bills_report(db, status_filter="all")["totals"][k] for k in expected} == expected

        summary = build_period_summary_report(db)["totals"]
        assert (summary["paid_minor"], summary["credit_notes_minor"], summary["settled_minor"]) == (60000, 20000, 80000)
        statement = build_supplier_statement(db, supplier_id=sup.id)
        assert (statement["total_paid_minor"], statement["total_credit_notes_minor"]) == (60000, 20000)
        assert get_supplier_balance_summary(db, sup.id).paid_minor == 60000


def test_gst_totals_count_only_confirmed_bills_and_summary_uses_register_dates(isolated_env) -> None:
    from app.ledger.bill_service import search_bill_register
    from app.ledger.reports_service import build_bills_report, build_period_summary_report
    from app.ledger.supplier_service import create_supplier

    with db_session() as db:
        sup = create_supplier(db, name="Gst Co", gstin=None)
        _confirmed_bill(db, sup.id, "G-1", 118000, taxable_minor=100000, tax_total_minor=18000)
        draft = create_draft_bill(db)
        draft.taxable_minor, draft.tax_total_minor, draft.total_minor = 50000, 9000, 59000
        # An old bill with no received date: both screens must use the same fallback day.
        late = _confirmed_bill(db, sup.id, "G-2", 1000)
        late.received_date, late.created_at = None, "2026-11-30T20:00:00Z"
        db.commit()

        gst = build_bills_report(db, status_filter="all")["totals"]
        assert (gst["billed_minor"], gst["taxable_minor"], gst["tax_minor"]) == (119000, 100000, 18000)

        day = "2026-11-30"
        reg = search_bill_register(db, status_filter="confirmed", date_from=day, date_to=day)["totals"]
        summary = build_period_summary_report(db, date_from=day, date_to=day)["totals"]
        assert summary["bills_count"] == reg["count"]
