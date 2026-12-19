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
