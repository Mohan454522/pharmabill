"""Tests for the 2026-12-19 ledger review fixes (reports, paid/settled, due dates, history, locks)."""

from __future__ import annotations

from app.core.db import db_session
from app.bank.service import create_bank_account, record_bank_transaction
from app.bills.service import BillUpdateInput, confirm_bill, create_draft_bill
from app.reports.service import build_bank_report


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
    from app.payments.service import record_payment
    from app.reports.service import build_payments_report, build_period_summary_report
    from app.suppliers.service import create_supplier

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
    from app.bills.register import search_bill_register
    from app.suppliers.statement import build_supplier_statement
    from app.payments.credit_notes import create_credit_note
    from app.payments.settlement import get_supplier_balance_summary
    from app.payments.service import record_payment
    from app.reports.service import build_bills_report, build_period_summary_report
    from app.suppliers.service import create_supplier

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
    from app.bills.register import search_bill_register
    from app.reports.service import build_bills_report, build_period_summary_report
    from app.suppliers.service import create_supplier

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


def test_due_date_is_stored_on_confirm_and_credit_day_changes_do_not_move_it(isolated_env) -> None:
    from app.bills.service import edit_confirmed_bill, get_bill
    from app.payments.settlement import get_bill_settlement_map
    from app.suppliers.service import create_supplier

    with db_session() as db:
        slow = create_supplier(db, name="Thirty Co", gstin=None, credit_days=30)
        cash = create_supplier(db, name="Cash Co", gstin=None, credit_days=0)
        b30 = _confirmed_bill(db, slow.id, "T-1", 1000, bill_date="2026-11-01")
        b0 = _confirmed_bill(db, cash.id, "C-1", 1000, bill_date="2026-11-01")
        assert (b30.due_date, b0.due_date) == ("2026-12-01", "2026-11-01")

        slow.credit_days = 90
        smap = get_bill_settlement_map(db, bill_ids=[b30.id, b0.id], as_of_date="2026-12-02")
        assert smap[b30.id].effective_due_date == "2026-12-01" and smap[b30.id].is_overdue
        assert smap[b0.id].is_overdue  # credit days 0: due on the bill date, not "never overdue"

        # Editing with the due-date box cleared stores a fresh one from today's credit days.
        edit_confirmed_bill(
            db, bill_id=b30.id, expected_version=get_bill(db, b30.id).version,
            form_data=BillUpdateInput(supplier_id=slow.id, bill_no="T-1", bill_date="2026-11-01", total_minor=1000),
        )
        assert b30.due_date == "2027-01-30"


def test_migration_backfills_due_dates_of_confirmed_bills_only_once(isolated_env) -> None:
    from alembic import command
    from alembic.config import Config

    from app.suppliers.service import create_supplier

    with db_session() as db:
        sup = create_supplier(db, name="Old Co", gstin=None, credit_days=21)
        old = _confirmed_bill(db, sup.id, "O-1", 1000, bill_date="2026-10-01")
        typed = _confirmed_bill(db, sup.id, "O-2", 1000, bill_date="2026-10-01", due_date="2026-10-05")
        draft = create_draft_bill(db)
        draft.supplier_id, draft.bill_date = sup.id, "2026-10-01"
        old.due_date = None  # as saved before due dates were stored
        db.commit()
        old_id, typed_id, draft_id = old.id, typed.id, draft.id

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{isolated_env.db_path.as_posix()}")
    command.downgrade(cfg, "20261219_0008")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "20261219_0008")
    command.upgrade(cfg, "head")  # running twice changes nothing more

    from app.bills.models import Bill

    with db_session() as db:
        assert db.get(Bill, old_id).due_date == "2026-10-22"
        assert db.get(Bill, typed_id).due_date == "2026-10-05"
        assert db.get(Bill, draft_id).due_date is None


def test_bank_entries_before_the_opening_date_are_not_added_to_the_opening_balance(isolated_env) -> None:
    from app.bank.service import get_bank_account_summary, get_bank_passbook

    with db_session() as db:
        acc = create_bank_account(db, name="Shop", opening_balance_minor=100000, opening_balance_date="2026-11-10")
        old = record_bank_transaction(db, bank_account_id=acc.id, tx_date="2026-11-05", kind="deposit", signed_amount_minor=5000)
        record_bank_transaction(db, bank_account_id=acc.id, tx_date="2026-11-12", kind="deposit", signed_amount_minor=2000)
        zero = create_bank_account(db, name="New", opening_balance_minor=0, opening_balance_date="2026-11-10")
        record_bank_transaction(db, bank_account_id=zero.id, tx_date="2026-11-05", kind="deposit", signed_amount_minor=700)
        db.commit()

        book = get_bank_passbook(db, bank_account_id=acc.id)
        assert book["closing_minor"] == 102000
        assert get_bank_account_summary(db, acc.id).current_balance_minor == 102000
        shown = {r["tx"].id: r for r in book["rows"]}
        assert shown[old.id]["before_opening"] and shown[old.id]["running_minor"] is None
        assert get_bank_passbook(db, bank_account_id=acc.id, date_from="2026-11-11")["period_opening_minor"] == 100000
        # A zero opening balance has no real "as of" date (the form fills today): everything counts.
        assert get_bank_account_summary(db, zero.id).current_balance_minor == 700
        report = build_bank_report(db, bank_account_id=acc.id)["totals"]
        assert report["period_opening_minor"] + report["inflows_minor"] - report["outflows_minor"] == report["closing_minor"]


def test_rupee_text_with_currency_marks_and_strict_form_input() -> None:
    import pytest

    from app.core.money import to_paise
    from app.core.errors import InputError
    from app.core.money import parse_rupees_to_minor

    for text, paise in [("500/-", 50000), ("Rs.500/-", 50000), ("INR 500", 50000), ("₹ 1,250.50/-", 125050), ("rs 12.5", 1250)]:
        assert to_paise(text) == paise and parse_rupees_to_minor(text) == paise
    assert to_paise("1e3") is None and to_paise("10.125") == 1013  # OCR keeps rounding bills' 3rd decimal
    for typed in ("1e3", "10.125", "1.5.0"):
        with pytest.raises(InputError):
            parse_rupees_to_minor(typed)


def test_line_edits_on_a_confirmed_bill_keep_before_and_after_and_a_restorable_revision(isolated_env) -> None:
    import json

    from sqlalchemy import select

    from app.core.audit import AuditLog
    from app.bills.lines import LineInput, list_bill_lines
    from app.bills.service import edit_confirmed_bill
    from app.bills.models import BillRevision
    from app.suppliers.service import create_supplier

    with db_session() as db:
        sup = create_supplier(db, name="Lines Co", gstin=None)
        bill = create_draft_bill(db)
        form = BillUpdateInput(supplier_id=sup.id, bill_no="L-1", bill_date="2026-11-01", total_minor=1000)
        confirm_bill(db, bill_id=bill.id, form_data=form, lines=[LineInput("new", "DOLO", "B1", "", "", "", "10")])
        old = list_bill_lines(db, bill.id)[0]
        edit_confirmed_bill(
            db, bill_id=bill.id, form_data=form, expected_version=bill.version, reason="typo",
            lines=[LineInput(old.id, "", "", "", "", "", ""), LineInput("new", "DOLO 650", "B1", "", "", "", "10")],
        )
        db.commit()

        assert [ln.description for ln in list_bill_lines(db, bill.id)] == ["DOLO 650"]
        rev = db.scalars(select(BillRevision).where(BillRevision.bill_id == bill.id)).one()
        assert [ln["description"] for ln in json.loads(rev.snapshot_json)["lines"]] == ["DOLO"]
        log = db.scalars(select(AuditLog).where(AuditLog.action == "bill.lines_edit", AuditLog.entity_id == bill.id)).all()[-1]
        assert [ln["description"] for ln in json.loads(log.before_json)["lines"]] == ["DOLO"]
        assert [ln["description"] for ln in json.loads(log.after_json)["lines"]] == ["DOLO 650"]


def test_rereading_stored_lines_touches_drafts_only(isolated_env, monkeypatch) -> None:
    from app.bills import lines as bill_lines
    from app.ocr import lines as ocr_lines
    from app.ocr import worker
    from app.suppliers.service import create_supplier

    rewritten: list[str] = []
    monkeypatch.setattr(worker, "_collect_bill_pages", lambda db, bill_id: (["page"], []))
    monkeypatch.setattr(ocr_lines, "extract_lines", lambda pages, grouper: [])
    monkeypatch.setattr(bill_lines, "replace_ocr_lines", lambda db, bill_id, lines: rewritten.append(bill_id))
    with db_session() as db:
        sup = create_supplier(db, name="Reread Co", gstin=None)
        done = _confirmed_bill(db, sup.id, "R-1", 1000)
        draft = create_draft_bill(db)
        worker.reparse_stored_lines(db)
        assert rewritten == [draft.id] and done.id not in rewritten


def test_rebalancing_audits_each_payment_and_credit_note_allocation_list(isolated_env) -> None:
    import json

    from sqlalchemy import select

    from app.core.audit import AuditLog
    from app.bills.service import edit_confirmed_bill
    from app.payments.service import apply_on_account_credit, record_payment
    from app.payments.credit_notes import create_credit_note
    from app.payments.rebalance import rebalance_supplier_opening_allocations
    from app.suppliers.service import create_supplier

    def history(entity_id: str, action: str) -> list[tuple[list, list]]:
        db.flush()
        rows = db.scalars(select(AuditLog).where(AuditLog.entity_id == entity_id, AuditLog.action == action)).all()
        return [(json.loads(r.before_json)["allocations"], json.loads(r.after_json)["allocations"]) for r in rows]

    with db_session() as db:
        sup = create_supplier(db, name="Moves Co", gstin=None, opening_balance_minor=50000)
        opening_pay = record_payment(db, supplier_id=sup.id, payment_date="2026-11-02", amount_minor=50000, mode="Cash")
        bill = _confirmed_bill(db, sup.id, "M-1", 100000)
        pay = record_payment(db, supplier_id=sup.id, payment_date="2026-11-20", amount_minor=60000, mode="Cash")
        cn = create_credit_note(db, supplier_id=sup.id, note_date="2026-11-21", number="CN", amount_minor=40000)

        edit_confirmed_bill(
            db, bill_id=bill.id, expected_version=bill.version,
            form_data=BillUpdateInput(supplier_id=sup.id, bill_no="M-1", bill_date="2026-11-15", total_minor=70000),
        )
        assert history(cn.id, "allocations.rebalance_on_account") == [(
            [{"target": "bill", "bill_id": bill.id, "amount_minor": 40000}],
            [{"target": "bill", "bill_id": bill.id, "amount_minor": 10000},
             {"target": "on_account", "bill_id": None, "amount_minor": 30000}],
        )]
        assert history(pay.id, "allocations.rebalance_on_account") == []  # untouched

        sup.opening_balance_minor = 20000
        rebalance_supplier_opening_allocations(db, supplier_id=sup.id)
        assert history(opening_pay.id, "allocations.rebalance_opening") == [(
            [{"target": "opening", "bill_id": None, "amount_minor": 50000}],
            [{"target": "on_account", "bill_id": None, "amount_minor": 30000},
             {"target": "opening", "bill_id": None, "amount_minor": 20000}],
        )]

        new_bill = _confirmed_bill(db, sup.id, "M-2", 30000)
        apply_on_account_credit(db, supplier_id=sup.id, bill_id=new_bill.id)
        assert history(cn.id, "credit.apply_on_account") == [(
            [{"target": "bill", "bill_id": bill.id, "amount_minor": 10000},
             {"target": "on_account", "bill_id": None, "amount_minor": 30000}],
            [{"target": "bill", "bill_id": bill.id, "amount_minor": 10000},
             {"target": "bill", "bill_id": new_bill.id, "amount_minor": 30000}],
        )]


def test_supplier_edit_with_blank_boxes_keeps_credit_days_and_opening(isolated_env) -> None:
    from fastapi.testclient import TestClient

    from app.suppliers.models import Supplier
    from app.suppliers.service import create_supplier
    from app.main import create_app

    client = TestClient(create_app(run_startup_migrations=False))
    assert client.post("/bootstrap", data={"shop_name": "Shop", "staff_name": "Owner"}, follow_redirects=False).status_code == 303
    with db_session() as db:
        sup = create_supplier(db, name="Keep Co", gstin=None, credit_days=30, opening_balance_minor=50000)
        db.commit()
        sup_id = sup.id
    r = client.post(
        f"/suppliers/{sup_id}/edit",
        data={"name": "Keep Co", "credit_days": "", "opening_balance_rupees": "", "opening_balance_date": ""},
        follow_redirects=False,
    )
    assert r.status_code == 303 and "error" not in r.headers["location"]
    with db_session() as db:
        sup = db.get(Supplier, sup_id)
        assert (sup.name, sup.credit_days, sup.opening_balance_minor) == ("Keep Co", 30, 50000)


def test_supplier_edit_and_bank_void_take_the_write_lock_and_rebalance_opening(isolated_env, monkeypatch) -> None:
    from app.bank import service as bank_service
    from app.suppliers import service as supplier_service
    from app.payments.settlement import get_supplier_balance_summary
    from app.payments.service import record_payment
    from app.suppliers.service import create_supplier, update_supplier

    locked: list[str] = []
    monkeypatch.setattr(supplier_service, "acquire_write_lock", lambda db: locked.append("supplier"))
    monkeypatch.setattr(bank_service, "acquire_write_lock", lambda db: locked.append("bank"))
    with db_session() as db:
        sup = create_supplier(db, name="Lock Co", gstin=None, opening_balance_minor=50000)
        record_payment(db, supplier_id=sup.id, payment_date="2026-11-02", amount_minor=50000, mode="Cash")
        updated = update_supplier(db, supplier_id=sup.id, name="Lock Co", opening_balance_minor=20000)
        assert getattr(updated, "_rebalanced_on_account_minor") == 30000
        assert get_supplier_balance_summary(db, sup.id).on_account_minor == 30000

        acc = create_bank_account(db, name="Shop", opening_balance_minor=0)
        tx = record_bank_transaction(db, bank_account_id=acc.id, tx_date="2026-11-05", kind="deposit", signed_amount_minor=100)
        bank_service.void_bank_transaction(db, tx_id=tx.id, reason="typed twice")
        assert locked == ["supplier", "bank"]


def test_ledger_has_one_rupee_formatter_and_no_unused_exclude_parameter() -> None:
    import inspect

    from app.payments import settlement as ledger_service

    assert not hasattr(ledger_service, "format_minor_rupees")  # app.core.money.fmt_rupees is the one
    for fn in (ledger_service.get_bill_settlement_map, ledger_service.list_open_items_for_supplier,
               ledger_service.propose_oldest_first_allocations):
        assert "exclude_credit_note_id" not in inspect.signature(fn).parameters
