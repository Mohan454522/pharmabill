"""Unit tests for Slice 2 Supplier Ledger, Allocations, Credit Notes, Computed Status, and D22 Rebalance."""

from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError

from app.bills.service import (
    BillUpdateInput,
    confirm_bill,
    create_draft_bill,
    edit_confirmed_bill,
    reopen_bill_as_draft,
    void_bill,
)
from app.core.db import db_session
from app.core.errors import VersionConflictError
from app.core.ids import new_id
from app.payments.credit_notes import create_credit_note, void_credit_note
from app.payments.models import Payment, PaymentAllocation
from app.payments.service import record_payment, update_payment_allocations
from app.payments.settlement import get_bill_settlement_map, get_supplier_balance_summary
from app.suppliers.service import create_supplier, update_supplier
from app.suppliers.statement import build_supplier_statement, render_statement_pdf_bytes


def _assert_supplier_invariant(db, supplier_id: str) -> None:
    """Assert FR-LED-05 exact integer parity between ledger balance and open items minus on_account."""
    summary = get_supplier_balance_summary(db, supplier_id)
    smap = get_bill_settlement_map(db, supplier_id=supplier_id)
    bill_pending_sum = sum(st.pending_minor for st in smap.values())
    assert summary.pending_minor == (
        summary.opening_balance_minor
        + summary.billed_minor
        - summary.paid_minor
        - summary.credit_notes_minor
    )
    assert summary.pending_minor == (
        summary.opening_pending_minor + bill_pending_sum - summary.on_account_minor
    )


def test_slice_2_constraints_and_negative_opening_balance_d23(isolated_env) -> None:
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
        # D23 negative opening balance treated as available on_account credit
        assert summary.opening_balance_minor == -50000
        assert summary.opening_pending_minor == 0
        assert summary.on_account_minor == 50000
        assert summary.pending_minor == -50000
        _assert_supplier_invariant(db, sup_neg.id)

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
        _assert_supplier_invariant(db, sup_neg.id)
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
        _assert_supplier_invariant(db, sup.id)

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
        _assert_supplier_invariant(db, sup.id)

        void_credit_note(db, credit_note_id=cn.id, reason="Entered against wrong party")
        db.commit()
        assert get_bill_settlement_map(db, bill_ids=[b_over.id], as_of_date="2026-12-04")[b_over.id].computed_status == "overdue"
        _assert_supplier_invariant(db, sup.id)

        # Verify statement + offline PDF generation
        stmt = build_supplier_statement(db, supplier_id=sup.id, date_from="2026-11-01")
        assert stmt["closing_minor"] == get_supplier_balance_summary(db, sup.id).pending_minor
        pdf_bytes = render_statement_pdf_bytes(stmt, shop_name="Test Medicals")
        assert pdf_bytes.startswith(b"%PDF-")


def test_d22_rebalance_on_void_edit_and_reopen(isolated_env) -> None:
    """D22: Voiding, shrinking total, changing supplier, or reopening moves excess allocations to on_account."""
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
        _assert_supplier_invariant(db, sup_a.id)

        # 1. Void b1 -> all ₹600 moves to on_account
        voided = void_bill(db, bill_id=b1.id, reason="Duplicate invoice", expected_version=b1.version)
        assert getattr(voided, "_rebalanced_on_account_minor") == 60000
        db.commit()
        assert get_supplier_balance_summary(db, sup_a.id).on_account_minor == 60000
        _assert_supplier_invariant(db, sup_a.id)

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
        _assert_supplier_invariant(db, sup_a.id)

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
        _assert_supplier_invariant(db, sup_a.id)
        _assert_supplier_invariant(db, sup_b.id)

        # 4. Also update_supplier test: verify b2 remains paid while sup_a net pending matches exactly
        update_supplier(db, supplier_id=sup_a.id, name="Supplier A Updated")
        reopen_bill_as_draft(db, bill_id=b2.id, expected_version=edited.version, reason="Fix invoice")
        db.commit()
        _assert_supplier_invariant(db, sup_a.id)
