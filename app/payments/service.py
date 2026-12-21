"""Payments: record one (with its split over bills and its bank entry), change the split, void, and use an advance on bills."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.bank.models import BankTransaction
from app.bank.service import get_bank_account, get_default_bank_account, record_bank_transaction
from app.bills.models import Bill
from app.core.audit import record_audit
from app.core.db import acquire_write_lock
from app.core.errors import InputError
from app.core.ids import new_id, utc_now_iso, validate_iso_date
from app.payments.models import (
    AdvanceAllocation,
    CreditNote,
    CreditNoteAllocation,
    Payment,
    PaymentAllocation,
)
from app.payments.rebalance import (
    _alloc_dicts,
    _allocation_lists,
    _audit_allocation_changes,
    _merge_target_allocation_row,
)
from app.payments.settlement import (
    get_supplier_balance_summary,
    list_open_items_for_supplier,
    propose_oldest_first_allocations,
)
from app.people.service import check_record_version, get_setting
from app.suppliers.models import Supplier


def get_payment_modes(db: Session) -> list[str]:
    """Return configured payment mode choices from Setting['payment_modes']."""
    raw = get_setting(db, "payment_modes", ["Cash", "UPI", "Bank transfer", "Cheque", "Card"])
    if isinstance(raw, list) and raw:
        return [str(x).strip() for x in raw if str(x).strip()]
    return ["Cash", "UPI", "Bank transfer", "Cheque", "Card"]


def _normalize_allocations(
    db: Session,
    *,
    supplier_id: str,
    total_amount_minor: int,
    raw_allocations: list[dict[str, Any]] | None,
    exclude_payment_id: str | None = None,
) -> list[dict[str, Any]]:
    """Validate and merge requested allocations, moving any unallocated remainder to on_account."""
    if total_amount_minor <= 0:
        raise InputError("Amount must be greater than zero.")

    if raw_allocations is None:
        return propose_oldest_first_allocations(
            db,
            supplier_id=supplier_id,
            amount_minor=total_amount_minor,
            exclude_payment_id=exclude_payment_id,
            )

    opening_pending, open_bills = list_open_items_for_supplier(
        db,
        supplier_id=supplier_id,
        exclude_payment_id=exclude_payment_id,
    )
    all_confirmed = set(
        db.scalars(select(Bill.id).where(Bill.supplier_id == supplier_id, Bill.status == "confirmed")).all()
    )
    open_pending_map = {b.id: st.pending_minor for b, st in open_bills}

    merged_bill: dict[str, int] = {}
    opening_alloc = 0
    for item in raw_allocations:
        target = str(item.get("target") or "").strip()
        amt = int(item.get("amount_minor") or 0)
        if amt <= 0:
            continue
        if target == "on_account":
            continue  # Remainder is computed cleanly below
        elif target == "opening":
            opening_alloc += amt
        elif target == "bill":
            bid = str(item.get("bill_id") or "").strip()
            if not bid or bid not in all_confirmed:
                raise InputError("Selected bill is not confirmed for this supplier.")
            merged_bill[bid] = merged_bill.get(bid, 0) + amt
        else:
            raise InputError(f"Unsupported allocation target: {target}")

    if opening_alloc > opening_pending:
        raise InputError("Opening allocation exceeds unpaid opening balance.")
    for bid, amt in merged_bill.items():
        avail = open_pending_map.get(bid, 0)
        if amt > avail:
            raise InputError("Bill allocation exceeds pending amount on bill.")

    allocated_sum = opening_alloc + sum(merged_bill.values())
    if allocated_sum > total_amount_minor:
        raise InputError("Allocated amounts exceed total amount.")

    out: list[dict[str, Any]] = []
    if opening_alloc > 0:
        out.append({"target": "opening", "bill_id": None, "amount_minor": opening_alloc})
    for bid, amt in merged_bill.items():
        out.append({"target": "bill", "bill_id": bid, "amount_minor": amt})
    rem = total_amount_minor - allocated_sum
    if rem > 0:
        out.append({"target": "on_account", "bill_id": None, "amount_minor": rem})
    return out


def record_payment(
    db: Session,
    *,
    supplier_id: str,
    payment_date: str,
    amount_minor: int,
    mode: str,
    adjustment_minor: int = 0,
    bank_account_id: str | None = None,
    document_id: str | None = None,
    reference: str | None = None,
    notes: str | None = None,
    allocations: list[dict[str, Any]] | None = None,
    request_id: str | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> Payment:
    """Create a Payment + allocations, optional +/- adjustment, proof document, and Bank deduction."""
    acquire_write_lock(db)
    if request_id:
        existing = db.scalar(select(Payment).where(Payment.request_id == request_id))
        if existing is not None:
            return existing

    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise InputError("Supplier not found.")
    clean_date = validate_iso_date(payment_date, "Payment date")
    clean_mode = (mode or "").strip()
    if not clean_mode:
        raise InputError("Payment mode is required.")
    if int(amount_minor) <= 0:
        raise InputError("Payment amount must be greater than zero.")
    adj_minor = int(adjustment_minor or 0)
    effective_settled_minor = int(amount_minor) - adj_minor
    if effective_settled_minor <= 0:
        raise InputError("Net settled amount (Payment minus Adjustment) must be greater than zero.")

    resolved_bank_id: str | None = None
    if clean_mode.lower() != "cash" and bank_account_id != "none":
        if bank_account_id and bank_account_id.strip():
            bank_acc = get_bank_account(db, bank_account_id.strip())
            if bank_acc is None or not bank_acc.active:
                raise InputError("Selected bank account not found.")
            resolved_bank_id = bank_acc.id
        else:
            default_bank = get_default_bank_account(db)
            if default_bank is not None:
                resolved_bank_id = default_bank.id

    plan = _normalize_allocations(
        db,
        supplier_id=supplier_id,
        total_amount_minor=effective_settled_minor,
        raw_allocations=allocations,
    )
    now = utc_now_iso()
    payment = Payment(
        id=new_id(),
        supplier_id=supplier_id,
        payment_date=clean_date,
        amount_minor=int(amount_minor),
        adjustment_minor=adj_minor,
        mode=clean_mode[:40],
        bank_account_id=resolved_bank_id,
        document_id=document_id or None,
        reference=reference.strip()[:120] if reference and reference.strip() else None,
        notes=notes.strip() if notes and notes.strip() else None,
        request_id=request_id or None,
        entered_by=staff_id,
        created_at=now,
        updated_at=now,
    )
    db.add(payment)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if request_id:
            existing = db.scalar(select(Payment).where(Payment.request_id == request_id))
            if existing is not None:
                return existing
        raise InputError("Duplicate payment submission.") from exc

    for row in plan:
        db.add(
            PaymentAllocation(
                id=new_id(),
                payment_id=payment.id,
                bill_id=row["bill_id"],
                target=row["target"],
                amount_minor=row["amount_minor"],
            )
        )
    if resolved_bank_id is not None:
        bank_notes = f"Paid {supplier.name}"
        if payment.notes:
            bank_notes = f"{bank_notes} · {payment.notes}"
        record_bank_transaction(
            db,
            bank_account_id=resolved_bank_id,
            tx_date=clean_date,
            kind="supplier_payment",
            signed_amount_minor=-int(payment.amount_minor),
            payment_id=payment.id,
            document_id=payment.document_id,
            reference=payment.reference,
            notes=bank_notes,
            request_id=f"pay:{payment.id}",
            staff_id=staff_id,
            device_label=device_label,
        )
    db.flush()

    record_audit(
        db,
        action="payment.create",
        entity="payment",
        entity_id=payment.id,
        staff_id=staff_id,
        device_label=device_label,
        after={
            "supplier_id": supplier_id,
            "payment_date": clean_date,
            "amount_minor": payment.amount_minor,
            "adjustment_minor": adj_minor,
            "effective_settled_minor": effective_settled_minor,
            "mode": clean_mode,
            "bank_account_id": resolved_bank_id,
            "document_id": payment.document_id,
            "allocations": plan,
        },
    )
    return payment


def get_payment(db: Session, payment_id: str) -> Payment | None:
    return db.get(Payment, payment_id)


def list_payment_allocations(db: Session, payment_id: str) -> list[PaymentAllocation]:
    return list(
        db.scalars(select(PaymentAllocation).where(PaymentAllocation.payment_id == payment_id)).all()
    )


def list_supplier_payments(db: Session, supplier_id: str) -> list[tuple[Payment, list[PaymentAllocation]]]:
    """Return all payments for supplier_id newest first paired with allocations."""
    payments = list(
        db.scalars(
            select(Payment)
            .where(Payment.supplier_id == supplier_id)
            .order_by(Payment.payment_date.desc(), Payment.created_at.desc())
        ).all()
    )
    return [(p, list_payment_allocations(db, p.id)) for p in payments]


def update_payment_allocations(
    db: Session,
    *,
    payment_id: str,
    allocations: list[dict[str, Any]],
    expected_version: int | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> Payment:
    """FR-LED-02: Re-allocate an existing payment across bills/opening/on_account safely."""
    acquire_write_lock(db)
    payment = db.get(Payment, payment_id)
    if payment is None:
        raise InputError("Payment not found.")
    if payment.status == "void":
        raise InputError("This payment is void and cannot be changed.")
    check_record_version(
        db,
        entity="payment",
        entity_id=payment.id,
        current_version=payment.version,
        updated_at=payment.updated_at,
        expected_version=expected_version,
    )

    before_allocs = _alloc_dicts(list_payment_allocations(db, payment.id))
    new_plan = _normalize_allocations(
        db,
        supplier_id=payment.supplier_id,
        total_amount_minor=int(payment.amount_minor) - int(payment.adjustment_minor or 0),
        raw_allocations=allocations,
        exclude_payment_id=payment.id,
    )

    db.query(PaymentAllocation).filter(PaymentAllocation.payment_id == payment.id).delete()
    for row in new_plan:
        db.add(
            PaymentAllocation(
                id=new_id(),
                payment_id=payment.id,
                bill_id=row["bill_id"],
                target=row["target"],
                amount_minor=row["amount_minor"],
            )
        )
    payment.version += 1
    payment.updated_at = utc_now_iso()
    db.flush()

    record_audit(
        db,
        action="payment.reallocate",
        entity="payment",
        entity_id=payment.id,
        staff_id=staff_id,
        device_label=device_label,
        before={"allocations": before_allocs},
        after={"allocations": new_plan, "version": payment.version},
    )
    return payment


def void_payment(
    db: Session,
    *,
    payment_id: str,
    reason: str,
    expected_version: int | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> Payment:
    """Void a wrongly entered payment: its bills become pending again and its bank entry is voided.

    The row is kept (status "void") with who, when and why, so nothing silently disappears.
    To correct a payment, void it and enter it again.
    """
    acquire_write_lock(db)
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise InputError("Please give a reason before voiding a payment.")
    payment = db.get(Payment, payment_id)
    if payment is None:
        raise InputError("Payment not found.")
    if payment.status == "void":
        return payment
    check_record_version(
        db,
        entity="payment",
        entity_id=payment.id,
        current_version=payment.version,
        updated_at=payment.updated_at,
        expected_version=expected_version,
    )
    before_allocs = _alloc_dicts(list_payment_allocations(db, payment.id))
    db.query(PaymentAllocation).filter(PaymentAllocation.payment_id == payment.id).delete()
    now = utc_now_iso()
    for tx in db.scalars(
        select(BankTransaction).where(BankTransaction.payment_id == payment.id, BankTransaction.status == "confirmed")
    ).all():
        tx.status = "void"
        tx.request_id = None
        tx.updated_at = now
    payment.status = "void"
    payment.void_reason = clean_reason
    payment.voided_at = now
    payment.voided_by = staff_id
    payment.request_id = None
    payment.version += 1
    payment.updated_at = now
    db.flush()
    record_audit(
        db,
        action="payment.void",
        entity="payment",
        entity_id=payment.id,
        staff_id=staff_id,
        device_label=device_label,
        before={"amount_minor": payment.amount_minor, "allocations": before_allocs},
        after={"status": "void", "version": payment.version},
        reason=clean_reason,
    )
    return payment


def apply_on_account_credit(
    db: Session,
    *,
    supplier_id: str,
    bill_id: str | None = None,
    amount_minor: int | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> int:
    """Apply supplier D23 negative-opening advance and/or unallocated on_account credit onto unpaid bills."""
    acquire_write_lock(db)
    summary = get_supplier_balance_summary(db, supplier_id)
    if summary.on_account_minor <= 0:
        return 0
    if amount_minor is not None and int(amount_minor) <= 0:
        raise InputError("Credit amount to apply must be greater than zero.")

    opening_pending, open_bills = list_open_items_for_supplier(db, supplier_id=supplier_id)
    if bill_id:
        match = [(b, st) for b, st in open_bills if b.id == bill_id]
        if not match:
            bill = db.get(Bill, bill_id)
            if bill is None or bill.supplier_id != supplier_id or bill.status != "confirmed":
                raise InputError("Selected bill cannot receive supplier credit.")
            return 0
        target_opening = 0
        target_bills = match
    else:
        target_opening = opening_pending
        target_bills = open_bills

    budget = min(int(amount_minor), summary.on_account_minor) if amount_minor is not None else summary.on_account_minor
    applied_minor = 0
    before_allocs = _allocation_lists(
        db,
        payment_ids=db.scalars(
            select(PaymentAllocation.payment_id)
            .join(Payment, PaymentAllocation.payment_id == Payment.id)
            .where(Payment.supplier_id == supplier_id, PaymentAllocation.target == "on_account")
        ).all(),
        credit_note_ids=db.scalars(
            select(CreditNoteAllocation.credit_note_id)
            .join(CreditNote, CreditNoteAllocation.credit_note_id == CreditNote.id)
            .where(CreditNote.supplier_id == supplier_id, CreditNoteAllocation.target == "on_account")
        ).all(),
        advance_supplier_ids=[supplier_id],
    )

    opening_adv = max(0, -int(summary.opening_balance_minor or 0))
    adv_used = int(
        db.scalar(
            select(func.coalesce(func.sum(AdvanceAllocation.amount_minor), 0)).where(
                AdvanceAllocation.supplier_id == supplier_id
            )
        )
        or 0
    )
    adv_avail = max(0, opening_adv - adv_used)

    bill_needs: dict[str, int] = {b.id: st.pending_minor for b, st in target_bills}
    if adv_avail > 0 and budget > 0:
        for b, _ in target_bills:
            need = bill_needs.get(b.id, 0)
            if need <= 0 or adv_avail <= 0 or budget <= 0:
                continue
            take = min(need, adv_avail, budget)
            existing_adv = db.scalar(
                select(AdvanceAllocation).where(
                    AdvanceAllocation.supplier_id == supplier_id,
                    AdvanceAllocation.bill_id == b.id,
                )
            )
            if existing_adv is not None:
                existing_adv.amount_minor += take
            else:
                db.add(
                    AdvanceAllocation(
                        id=new_id(),
                        supplier_id=supplier_id,
                        bill_id=b.id,
                        amount_minor=take,
                        created_by=staff_id,
                        created_at=utc_now_iso(),
                    )
                )
            bill_needs[b.id] -= take
            adv_avail -= take
            budget -= take
            applied_minor += take

    if budget > 0:
        on_cn_rows = list(
            db.execute(
                select(CreditNoteAllocation, CreditNote)
                .join(CreditNote, CreditNoteAllocation.credit_note_id == CreditNote.id)
                .where(
                    CreditNote.supplier_id == supplier_id,
                    CreditNote.status == "confirmed",
                    CreditNoteAllocation.target == "on_account",
                )
                .order_by(CreditNote.note_date.asc(), CreditNote.created_at.asc())
            ).all()
        )
        on_pay_rows = list(
            db.execute(
                select(PaymentAllocation, Payment)
                .join(Payment, PaymentAllocation.payment_id == Payment.id)
                .where(Payment.supplier_id == supplier_id, PaymentAllocation.target == "on_account")
                .order_by(Payment.payment_date.asc(), Payment.created_at.asc())
            ).all()
        )
        sources: list[tuple[Any, Any, str, str]] = [
            (ca, CreditNoteAllocation, "credit_note_id", cn.id) for ca, cn in on_cn_rows
        ] + [
            (pa, PaymentAllocation, "payment_id", pay.id) for pa, pay in on_pay_rows
        ]

        for on_row, model_cls, parent_col, parent_id in sources:
            if budget <= 0:
                break
            row_avail = int(on_row.amount_minor)
            if target_opening > 0 and row_avail > 0 and budget > 0:
                take = min(row_avail, target_opening, budget)
                _merge_target_allocation_row(db, model_cls, parent_col, parent_id, "opening", None, take)
                row_avail -= take
                target_opening -= take
                budget -= take
                applied_minor += take
            for b, _ in target_bills:
                need = bill_needs.get(b.id, 0)
                if need <= 0 or row_avail <= 0 or budget <= 0:
                    continue
                take = min(row_avail, need, budget)
                _merge_target_allocation_row(db, model_cls, parent_col, parent_id, "bill", b.id, take)
                row_avail -= take
                bill_needs[b.id] -= take
                budget -= take
                applied_minor += take
            if row_avail <= 0:
                db.delete(on_row)
            else:
                on_row.amount_minor = row_avail

    if applied_minor > 0:
        _audit_allocation_changes(
            db, before_allocs, action="credit.apply_on_account", staff_id=staff_id, device_label=device_label
        )
        record_audit(
            db,
            action="credit.apply_on_account",
            entity="supplier",
            entity_id=supplier_id,
            staff_id=staff_id,
            device_label=device_label,
            after={"applied_minor": applied_minor, "bill_id": bill_id},
        )
    return applied_minor
