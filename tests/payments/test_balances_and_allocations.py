"""Balances, payments, credit notes, oldest-first splits, rebalancing and voids (the money rules)."""

from __future__ import annotations

import threading

import pytest
from sqlalchemy.exc import IntegrityError

from app.bank.models import BankTransaction
from app.bank.service import create_bank_account, get_bank_account_summary, void_bank_transaction
from app.bills.register import search_bill_register
from app.bills.service import (
    BillUpdateInput,
    confirm_bill,
    create_draft_bill,
    edit_confirmed_bill,
    reopen_bill_as_draft,
    void_bill,
)
from app.core.db import acquire_write_lock, db_session, get_session_factory
from app.core.errors import InputError, VersionConflictError
from app.core.ids import new_id
from app.payments.credit_notes import create_credit_note, void_credit_note
from app.payments.models import Payment, PaymentAllocation
from app.payments.service import apply_on_account_credit, record_payment, update_payment_allocations, void_payment
from app.payments.settlement import get_bill_settlement_map, get_supplier_balance_summary
from app.suppliers.service import create_supplier, update_supplier
from app.suppliers.statement import build_supplier_statement, render_statement_pdf_bytes
from tests.helpers import assert_supplier_invariant, confirmed_bill


def test_ledger_constraints_and_negative_opening_balance(isolated_env) -> None:
    with db_session() as db:
        sup_neg = create_supplier(
            db,
            name="Advance Depot",
            gstin="33AAACA1111A1Z1",
            opening_balance_minor=-50000,
            opening_balance_date="2026-11-01",
            credit_days=10,
        )
        db.commit()
        summary = get_supplier_balance_summary(db, sup_neg.id)
        # negative opening balance treated as available on_account credit
        assert summary.opening_balance_minor == -50000
        assert summary.opening_pending_minor == 0
        assert summary.on_account_minor == 50000
        assert summary.pending_minor == -50000
        assert_supplier_invariant(db, sup_neg.id)

        # Confirm ₹1,200 bill for Advance Depot
        b = create_draft_bill(db)
        confirm_bill(
            db,
            bill_id=b.id,
            form_data=BillUpdateInput(
                supplier_id=sup_neg.id,
                bill_no="ADV-1",
                bill_date="2026-11-15",
                total_minor=120000,
            ),
        )
        db.commit()
        assert_supplier_invariant(db, sup_neg.id)
        assert get_supplier_balance_summary(db, sup_neg.id).pending_minor == 70000

    # Payment CHECK constraints reject non-positive amount or bill target without bill_id
    with pytest.raises(IntegrityError):
        with db_session() as db:
            db.add(Payment(id=new_id(), supplier_id=sup_neg.id, payment_date="2026-11-16", amount_minor=0, mode="Cash"))

    with pytest.raises(IntegrityError):
        with db_session() as db:
            p = Payment(id=new_id(), supplier_id=sup_neg.id, payment_date="2026-11-16", amount_minor=100, mode="Cash")
            db.add(p)
            db.flush()
            db.add(PaymentAllocation(id=new_id(), payment_id=p.id, bill_id=None, target="bill", amount_minor=100))


def test_oldest_first_lump_sum_reallocation_credit_note_and_computed_statuses(isolated_env) -> None:
    with db_session() as db:
        sup = create_supplier(
            db,
            name="Kaveri Agencies",
            opening_balance_minor=30000,  # ₹300 opening owed
            opening_balance_date="2026-10-01",
            credit_days=10,
        )
        # Overdue bill (date far in past)
        b_old = create_draft_bill(db)
        confirm_bill(
            db,
            bill_id=b_old.id,
            form_data=BillUpdateInput(
                supplier_id=sup.id, bill_no="INV-OLD", bill_date="2026-10-10", total_minor=50000
            ),
        )
        # Recent part-paid / unpaid bill (due date in future)
        b_new = create_draft_bill(db)
        confirm_bill(
            db,
            bill_id=b_new.id,
            form_data=BillUpdateInput(
                supplier_id=sup.id,
                bill_no="INV-NEW",
                bill_date="2026-11-25",
                due_date="2099-12-31",
                total_minor=100000,
            ),
        )
        b_draft = create_draft_bill(db)
        b_draft.supplier_id = sup.id
        db.commit()

        # Pay ₹1,100 lump sum with request_id retry guard:
        # 300 opening + 500 INV-OLD + 300 part of INV-NEW
        req_key = new_id()
        p1 = record_payment(
            db,
            supplier_id=sup.id,
            payment_date="2026-11-26",
            amount_minor=110000,
            mode="UPI",
            reference="UTR123",
            request_id=req_key,
        )
        p1_retry = record_payment(
            db,
            supplier_id=sup.id,
            payment_date="2026-11-26",
            amount_minor=110000,
            mode="UPI",
            request_id=req_key,
        )
        assert p1_retry.id == p1.id
        db.commit()

        smap = get_bill_settlement_map(db, supplier_id=sup.id, as_of_date="2026-12-04")
        assert smap[b_old.id].computed_status == "paid"
        assert smap[b_new.id].computed_status == "part_paid"
        assert smap[b_new.id].pending_minor == 70000
        assert smap[b_draft.id].computed_status == "draft"
        assert_supplier_invariant(db, sup.id)

        # Reallocate payment p1 so only ₹800 goes to opening+INV-OLD and ₹300 sits on_account
        update_payment_allocations(
            db,
            payment_id=p1.id,
            expected_version=p1.version,
            allocations=[
                {"target": "opening", "bill_id": None, "amount_minor": 30000},
                {"target": "bill", "bill_id": b_old.id, "amount_minor": 50000},
            ],
        )
        with pytest.raises(VersionConflictError):
            update_payment_allocations(db, payment_id=p1.id, expected_version=1, allocations=[])
        db.commit()
        assert get_supplier_balance_summary(db, sup.id).on_account_minor == 30000
        # INV-NEW has 0 paid and past/future check -> 'unpaid'
        assert get_bill_settlement_map(db, bill_ids=[b_new.id], as_of_date="2026-12-04")[b_new.id].computed_status == "unpaid"

        # Add an unpaid overdue bill explicitly
        b_over = create_draft_bill(db)
        confirm_bill(
            db,
            bill_id=b_over.id,
            form_data=BillUpdateInput(
                supplier_id=sup.id, bill_no="INV-DUE", bill_date="2026-10-01", due_date="2026-10-15", total_minor=20000
            ),
        )
        assert get_bill_settlement_map(db, bill_ids=[b_over.id], as_of_date="2026-12-04")[b_over.id].computed_status == "overdue"

        # Apply expiry-return Credit Note to b_over, then void it
        cn = create_credit_note(
            db,
            supplier_id=sup.id,
            note_date="2026-11-28",
            number="EXP-01",
            kind="expiry_return",
            amount_minor=20000,
            reason="Expired syrups",
            allocations=[{"target": "bill", "bill_id": b_over.id, "amount_minor": 20000}],
        )
        db.commit()
        assert get_bill_settlement_map(db, bill_ids=[b_over.id], as_of_date="2026-12-04")[b_over.id].computed_status == "paid"
        assert_supplier_invariant(db, sup.id)

        void_credit_note(db, credit_note_id=cn.id, reason="Entered against wrong party")
        db.commit()
        assert get_bill_settlement_map(db, bill_ids=[b_over.id], as_of_date="2026-12-04")[b_over.id].computed_status == "overdue"
        assert_supplier_invariant(db, sup.id)

        # Verify statement + offline PDF generation
        stmt = build_supplier_statement(db, supplier_id=sup.id, date_from="2026-11-01")
        assert stmt["closing_minor"] == get_supplier_balance_summary(db, sup.id).pending_minor
        pdf_bytes = render_statement_pdf_bytes(stmt, shop_name="Test Medicals")
        assert pdf_bytes.startswith(b"%PDF-")


def test_rebalance_on_void_edit_and_reopen(isolated_env) -> None:
    """Voiding, shrinking total, changing supplier, or reopening moves excess allocations to on_account."""
    with db_session() as db:
        sup_a = create_supplier(db, name="Supplier A")
        sup_b = create_supplier(db, name="Supplier B")

        b1 = create_draft_bill(db)
        confirm_bill(
            db,
            bill_id=b1.id,
            form_data=BillUpdateInput(supplier_id=sup_a.id, bill_no="B1", bill_date="2026-11-10", total_minor=100000),
        )
        b2 = create_draft_bill(db)
        confirm_bill(
            db,
            bill_id=b2.id,
            form_data=BillUpdateInput(supplier_id=sup_a.id, bill_no="B2", bill_date="2026-11-11", total_minor=100000),
        )
        b3 = create_draft_bill(db)
        confirm_bill(
            db,
            bill_id=b3.id,
            form_data=BillUpdateInput(supplier_id=sup_a.id, bill_no="B3", bill_date="2026-11-12", total_minor=100000),
        )

        # Pay ₹600 on b1, ₹800 on b2, ₹400 on b3
        record_payment(
            db,
            supplier_id=sup_a.id,
            payment_date="2026-11-15",
            amount_minor=180000,
            mode="Bank transfer",
            allocations=[
                {"target": "bill", "bill_id": b1.id, "amount_minor": 60000},
                {"target": "bill", "bill_id": b2.id, "amount_minor": 80000},
                {"target": "bill", "bill_id": b3.id, "amount_minor": 40000},
            ],
        )
        db.commit()
        assert_supplier_invariant(db, sup_a.id)

        # 1. Void b1 -> all ₹600 moves to on_account
        voided = void_bill(db, bill_id=b1.id, reason="Duplicate invoice", expected_version=b1.version)
        assert getattr(voided, "_rebalanced_on_account_minor") == 60000
        db.commit()
        assert get_supplier_balance_summary(db, sup_a.id).on_account_minor == 60000
        assert_supplier_invariant(db, sup_a.id)

        # 2. Edit b2 total down to ₹500 -> ₹300 excess moves to on_account
        edited = edit_confirmed_bill(
            db,
            bill_id=b2.id,
            form_data=BillUpdateInput(supplier_id=sup_a.id, bill_no="B2", bill_date="2026-11-11", total_minor=50000),
            expected_version=b2.version,
            reason="Quantity return on invoice",
        )
        assert getattr(edited, "_rebalanced_on_account_minor") == 30000
        db.commit()
        assert get_supplier_balance_summary(db, sup_a.id).on_account_minor == 90000
        assert get_bill_settlement_map(db, bill_ids=[b2.id])[b2.id].pending_minor == 0
        assert_supplier_invariant(db, sup_a.id)

        # 3. Edit b3 supplier to sup_b -> ₹400 on sup_a moves to sup_a's on_account
        edited3 = edit_confirmed_bill(
            db,
            bill_id=b3.id,
            form_data=BillUpdateInput(supplier_id=sup_b.id, bill_no="B3", bill_date="2026-11-12", total_minor=100000),
            expected_version=b3.version,
            reason="Wrong company selected",
        )
        assert getattr(edited3, "_rebalanced_on_account_minor") == 40000
        db.commit()
        assert get_supplier_balance_summary(db, sup_a.id).on_account_minor == 130000
        assert_supplier_invariant(db, sup_a.id)
        assert_supplier_invariant(db, sup_b.id)

        # 4. Also update_supplier test: verify b2 remains paid while sup_a net pending matches exactly
        update_supplier(db, supplier_id=sup_a.id, name="Supplier A Updated")
        reopen_bill_as_draft(db, bill_id=b2.id, expected_version=edited.version, reason="Fix invoice")
        db.commit()
        assert_supplier_invariant(db, sup_a.id)


def test_void_payment_restores_pending_and_reverses_bank(isolated_env) -> None:
    with db_session() as db:
        sup = create_supplier(db, name="Void Pharma", gstin=None)
        bank = create_bank_account(db, bank_name="Test Bank", name="Shop A/c", opening_balance_minor=1_000_000, opening_balance_date="2026-11-01")
        bill = confirmed_bill(db, sup.id, "V-1", 500000)
        pay = record_payment(
            db, supplier_id=sup.id, payment_date="2026-11-20", amount_minor=500000, mode="UPI", bank_account_id=bank.id
        )
        db.commit()
        assert get_bill_settlement_map(db, bill_ids=[bill.id])[bill.id].computed_status == "paid"
        assert get_bank_account_summary(db, bank.id).current_balance_minor == 500000

        # The payment's bank row cannot be voided on its own (books would disagree).
        tx = db.query(BankTransaction).filter(BankTransaction.payment_id == pay.id).one()
        with pytest.raises(ValueError):
            void_bank_transaction(db, tx_id=tx.id, reason="oops")

        with pytest.raises(InputError):
            void_payment(db, payment_id=pay.id, reason="  ")
        void_payment(db, payment_id=pay.id, reason="Typed 5,000 as 50,000")
        db.commit()

        assert pay.status == "void"
        assert get_bill_settlement_map(db, bill_ids=[bill.id])[bill.id].pending_minor == 500000
        summary = get_supplier_balance_summary(db, sup.id)
        assert summary.paid_minor == 0 and summary.pending_minor == 500000
        assert get_bank_account_summary(db, bank.id).current_balance_minor == 1_000_000
        # Voiding twice is harmless
        assert void_payment(db, payment_id=pay.id, reason="again").status == "void"


def test_write_lock_serialises_two_payments_on_one_bill(isolated_env) -> None:
    """Two phones paying the same bill at once must not both take the full pending amount."""
    with db_session() as db:
        sup = create_supplier(db, name="Race Co", gstin=None)
        bill = confirmed_bill(db, sup.id, "RC-1", 100000)
        db.commit()
        sup_id, bill_id = sup.id, bill.id

    factory = get_session_factory()
    first = factory()
    acquire_write_lock(first)  # phone 1 holds the lock, as if half-way through saving
    errors: list[Exception] = []

    def phone_two() -> None:
        s = factory()
        try:
            record_payment(
                s, supplier_id=sup_id, payment_date="2026-11-20", amount_minor=100000, mode="Cash",
                allocations=[{"target": "bill", "bill_id": bill_id, "amount_minor": 100000}],
            )
            s.commit()
        except Exception as exc:  # noqa: BLE001 - surfaced through the list
            errors.append(exc)
            s.rollback()
        finally:
            s.close()

    t = threading.Thread(target=phone_two)
    t.start()
    record_payment(
        first, supplier_id=sup_id, payment_date="2026-11-20", amount_minor=100000, mode="Cash",
        allocations=[{"target": "bill", "bill_id": bill_id, "amount_minor": 100000}],
    )
    first.commit()
    first.close()
    t.join(timeout=10)

    # Phone 2 waited, then saw the bill already paid and was refused (or put nothing on the bill).
    assert len(errors) == 1 and "exceeds pending" in str(errors[0])
    with db_session() as db:
        assert get_bill_settlement_map(db, bill_ids=[bill_id])[bill_id].paid_minor == 100000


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
        confirmed_bill(db, sup.id, "W-1", 100000)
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
        bill = confirmed_bill(db, sup.id, "M-1", 100000)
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

        new_bill = confirmed_bill(db, sup.id, "M-2", 30000)
        apply_on_account_credit(db, supplier_id=sup.id, bill_id=new_bill.id)
        assert history(cn.id, "credit.apply_on_account") == [(
            [{"target": "bill", "bill_id": bill.id, "amount_minor": 10000},
             {"target": "on_account", "bill_id": None, "amount_minor": 30000}],
            [{"target": "bill", "bill_id": bill.id, "amount_minor": 10000},
             {"target": "bill", "bill_id": new_bill.id, "amount_minor": 30000}],
        )]


def test_bill_is_unpaid_again_when_the_opening_advance_is_corrected_away(isolated_env) -> None:
    with db_session() as db:
        sup = create_supplier(db, name="Adv", opening_balance_minor=-100000, opening_balance_date="2026-11-01")
        bill = confirmed_bill(db, sup.id, "A1", 100000)
        apply_on_account_credit(db, supplier_id=sup.id)
        assert get_bill_settlement_map(db)[bill.id].pending_minor == 0
        update_supplier(db, supplier_id=sup.id, name="Adv", opening_balance_minor=0, opening_balance_date="2026-11-01")
        assert get_bill_settlement_map(db)[bill.id].pending_minor == 100000
        assert_supplier_invariant(db, sup.id)
