"""Slice 2 Supplier Ledger: balances, computed bill status, payments, credit notes, D22 rebalance, and statements.

Words used for money in every service, report and screen (data keys use the same names):
- "Paid" (paid_minor): money paid to the supplier in cash or from the bank, net of the payment's
  adjustment (net_paid_minor). Credit notes are never part of it.
- "Credit notes" (credit_notes_minor; credited_minor on one bill): credit notes and expiry returns.
- "Settled" (settled_minor): Paid + Credit notes, the part of a bill or balance no longer owed.
- "Paid out" (paid_cash_minor): the amount handed over before the adjustment; only the cash vs
  bank split (is_bank_payment) uses it, because that is what left the drawer or the bank.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import AuditLog, record_audit
from app.core.db import acquire_write_lock
from app.core.ids import new_id, today_iso, utc_now_iso
from app.core.money import fmt_rupees, to_paise
from app.ledger.bank_service import (
    get_bank_account,
    get_default_bank_account,
    record_bank_transaction,
)
from app.ledger.models import (
    AdvanceAllocation,
    BankTransaction,
    Bill,
    CreditNote,
    CreditNoteAllocation,
    Payment,
    PaymentAllocation,
    Staff,
    Supplier,
)
from app.ledger.pdf_export import (
    render_statement_pdf_bytes as render_statement_pdf_bytes,
)
from app.ledger.settings_service import get_setting
from app.ledger.supplier_service import list_suppliers


class BillValidationError(ValueError):
    """Raised when bill, payment, or credit-note validation fails."""


class VersionConflictError(ValueError):
    """Raised when optimistic-lock version check detects another user saved first."""

    def __init__(self, entity_id: str, updated_by: str, updated_at: str) -> None:
        self.bill_id = entity_id
        self.updated_by = updated_by
        self.updated_at = updated_at
        super().__init__(f"Updated by {updated_by} at {updated_at}. Reload the page before saving.")


def parse_rupees_to_minor(raw: str | None) -> int | None:
    """Convert rupees typed by staff to integer paise (strict: at most 2 decimals, no rounding)."""
    if raw is None or not str(raw).strip():
        return None
    minor = to_paise(raw, strict=True)
    if minor is None:
        raise BillValidationError(f"Invalid amount: {raw}")
    return minor


def format_minor_rupees(minor: int | None) -> str:
    """Format integer paise as fixed 2-decimal rupee string (empty if None)."""
    return fmt_rupees(minor)


def validate_iso_date(val: str | None, field_label: str) -> str:
    """Validate required YYYY-MM-DD date string."""
    if not val:
        raise BillValidationError(f"{field_label} is required.")
    try:
        return date.fromisoformat(val.strip()).isoformat()
    except ValueError as exc:
        raise BillValidationError(f"{field_label} must be YYYY-MM-DD.") from exc


def check_record_version(
    db: Session,
    *,
    entity: str,
    entity_id: str,
    current_version: int,
    updated_at: str,
    expected_version: int | None,
) -> None:
    """Enforce optimistic-lock version check naming who modified first (PRD 4.2 #3)."""
    if expected_version is None or expected_version == current_version:
        return
    latest_log = db.scalar(
        select(AuditLog)
        .where(AuditLog.entity == entity, AuditLog.entity_id == entity_id)
        .order_by(AuditLog.time.desc(), AuditLog.id.desc())
        .limit(1)
    )
    who = "another staff member"
    when = updated_at
    if latest_log is not None:
        when = latest_log.time
        if latest_log.staff_id:
            st = db.get(Staff, latest_log.staff_id)
            if st is not None:
                who = st.name
    raise VersionConflictError(entity_id, who, when)


@dataclass(frozen=True)
class BillSettlement:
    """One bill's money: paid_minor (payments + advance), credited_minor (credit notes), settled = both."""

    bill_id: str
    paid_minor: int
    credited_minor: int
    settled_minor: int
    pending_minor: int
    effective_due_date: str | None
    is_overdue: bool
    is_part_paid: bool
    computed_status: str  # draft | unpaid | part_paid | paid | overdue | void


@dataclass(frozen=True)
class SupplierBalanceSummary:
    supplier: Supplier
    bill_count: int
    unpaid_bill_count: int
    opening_balance_minor: int
    opening_pending_minor: int
    billed_minor: int
    paid_minor: int
    credit_notes_minor: int
    on_account_minor: int
    pending_minor: int
    cash_paid_minor: int = 0
    adjustments_minor: int = 0


def get_payment_modes(db: Session) -> list[str]:
    """Return configured payment mode choices from Setting['payment_modes']."""
    raw = get_setting(db, "payment_modes", ["Cash", "UPI", "Bank transfer", "Cheque", "Card"])
    if isinstance(raw, list) and raw:
        return [str(x).strip() for x in raw if str(x).strip()]
    return ["Cash", "UPI", "Bank transfer", "Cheque", "Card"]


def net_paid_minor(payment: Payment) -> int:
    """What a payment counts as "Paid": the amount handed over minus its adjustment."""
    return int(payment.amount_minor) - int(payment.adjustment_minor or 0)


def is_bank_payment(payment: Payment) -> bool:
    """Cash vs bank, the one rule: "bank" when a shop bank account was charged, otherwise cash.

    The mode alone does not decide it: a UPI paid from a phone not linked to a shop account is cash.
    """
    return payment.bank_account_id is not None


def default_due_date(bill_date: str | None, credit_days: int) -> str | None:
    """Due date when none was typed: bill date + the supplier's credit days (0 = due on the bill date).

    Confirm and Edit store it on the bill, so changing a supplier's credit days later never
    moves the due date of bills already entered.
    """
    if not bill_date:
        return None
    try:
        return (date.fromisoformat(bill_date) + timedelta(days=max(0, int(credit_days or 0)))).isoformat()
    except ValueError:
        return None


def _effective_due_date(bill: Bill, supplier: Supplier | None) -> str | None:
    """The stored due date; a draft (not stored yet) shows what Confirm would store."""
    if bill.due_date or supplier is None:
        return bill.due_date
    return default_due_date(bill.bill_date, supplier.credit_days)


def get_bill_settlement_map(
    db: Session,
    *,
    supplier_id: str | None = None,
    bill_ids: list[str] | None = None,
    exclude_payment_id: str | None = None,
    exclude_credit_note_id: str | None = None,
    as_of_date: str | None = None,
) -> dict[str, BillSettlement]:
    """Compute per-bill paid/credited/pending amounts & FR-LED-04 computed status efficiently."""
    ref_today = as_of_date or today_iso()
    stmt = select(Bill, Supplier).outerjoin(Supplier, Bill.supplier_id == Supplier.id)
    if supplier_id is not None:
        stmt = stmt.where(Bill.supplier_id == supplier_id)
    if bill_ids is not None:
        if not bill_ids:
            return {}
        stmt = stmt.where(Bill.id.in_(bill_ids))
    rows = list(db.execute(stmt).all())
    if not rows:
        return {}

    target_ids = [b.id for b, _ in rows]

    pay_stmt = select(PaymentAllocation.bill_id, func.coalesce(func.sum(PaymentAllocation.amount_minor), 0)).where(
        PaymentAllocation.target == "bill",
        PaymentAllocation.bill_id.in_(target_ids),
    )
    if exclude_payment_id:
        pay_stmt = pay_stmt.where(PaymentAllocation.payment_id != exclude_payment_id)
    pay_map = {str(bid): int(amt) for bid, amt in db.execute(pay_stmt.group_by(PaymentAllocation.bill_id)).all() if bid}

    cn_stmt = (
        select(CreditNoteAllocation.bill_id, func.coalesce(func.sum(CreditNoteAllocation.amount_minor), 0))
        .join(CreditNote, CreditNoteAllocation.credit_note_id == CreditNote.id)
        .where(
            CreditNote.status == "confirmed",
            CreditNoteAllocation.target == "bill",
            CreditNoteAllocation.bill_id.in_(target_ids),
        )
    )
    if exclude_credit_note_id:
        cn_stmt = cn_stmt.where(CreditNoteAllocation.credit_note_id != exclude_credit_note_id)
    cn_map = {str(bid): int(amt) for bid, amt in db.execute(cn_stmt.group_by(CreditNoteAllocation.bill_id)).all() if bid}

    adv_stmt = select(AdvanceAllocation.bill_id, func.coalesce(func.sum(AdvanceAllocation.amount_minor), 0)).where(
        AdvanceAllocation.bill_id.in_(target_ids)
    )
    adv_map = {str(bid): int(amt) for bid, amt in db.execute(adv_stmt.group_by(AdvanceAllocation.bill_id)).all() if bid}

    out: dict[str, BillSettlement] = {}
    for bill, sup in rows:
        due = _effective_due_date(bill, sup)
        if bill.status == "draft":
            out[bill.id] = BillSettlement(bill.id, 0, 0, 0, 0, due, False, False, "draft")
            continue
        if bill.status == "void":
            out[bill.id] = BillSettlement(bill.id, 0, 0, 0, 0, due, False, False, "void")
            continue

        total = int(bill.total_minor or 0)
        paid = pay_map.get(bill.id, 0) + adv_map.get(bill.id, 0)
        credited = cn_map.get(bill.id, 0)
        settled = paid + credited
        pending = max(0, total - settled)
        is_overdue = bool(pending > 0 and due is not None and due < ref_today)
        is_part_paid = bool(pending > 0 and settled > 0)
        if pending <= 0:
            c_status = "paid"
        elif is_overdue:
            c_status = "overdue"
        elif is_part_paid:
            c_status = "part_paid"
        else:
            c_status = "unpaid"

        out[bill.id] = BillSettlement(
            bill_id=bill.id,
            paid_minor=paid,
            credited_minor=credited,
            settled_minor=settled,
            pending_minor=pending,
            effective_due_date=due,
            is_overdue=is_overdue,
            is_part_paid=is_part_paid,
            computed_status=c_status,
        )
    return out


def _opening_settled_minor(
    db: Session,
    supplier_id: str,
    *,
    exclude_payment_id: str | None = None,
    exclude_credit_note_id: str | None = None,
) -> int:
    p_stmt = (
        select(func.coalesce(func.sum(PaymentAllocation.amount_minor), 0))
        .join(Payment, PaymentAllocation.payment_id == Payment.id)
        .where(Payment.supplier_id == supplier_id, PaymentAllocation.target == "opening")
    )
    if exclude_payment_id:
        p_stmt = p_stmt.where(PaymentAllocation.payment_id != exclude_payment_id)
    p_open = int(db.scalar(p_stmt) or 0)

    c_stmt = (
        select(func.coalesce(func.sum(CreditNoteAllocation.amount_minor), 0))
        .join(CreditNote, CreditNoteAllocation.credit_note_id == CreditNote.id)
        .where(
            CreditNote.supplier_id == supplier_id,
            CreditNote.status == "confirmed",
            CreditNoteAllocation.target == "opening",
        )
    )
    if exclude_credit_note_id:
        c_stmt = c_stmt.where(CreditNoteAllocation.credit_note_id != exclude_credit_note_id)
    c_open = int(db.scalar(c_stmt) or 0)
    return p_open + c_open


def get_supplier_balance_summary(db: Session, supplier_id: str) -> SupplierBalanceSummary:
    """Compute FR-LED-05 balance summary agreeing exactly with per-bill pending + opening - on_account."""
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise BillValidationError("Supplier not found.")

    bill_count, billed_minor = db.execute(
        select(func.count(Bill.id), func.coalesce(func.sum(Bill.total_minor), 0)).where(
            Bill.supplier_id == supplier_id,
            Bill.status == "confirmed",
        )
    ).one()
    cash_paid_minor = int(
        db.scalar(
            select(func.coalesce(func.sum(Payment.amount_minor), 0)).where(
                Payment.supplier_id == supplier_id, Payment.status == "confirmed"
            )
        )
        or 0
    )
    adjustments_minor = int(
        db.scalar(
            select(func.coalesce(func.sum(Payment.adjustment_minor), 0)).where(
                Payment.supplier_id == supplier_id, Payment.status == "confirmed"
            )
        )
        or 0
    )
    paid_minor = cash_paid_minor - adjustments_minor
    credit_notes_minor = int(
        db.scalar(
            select(func.coalesce(func.sum(CreditNote.amount_minor), 0)).where(
                CreditNote.supplier_id == supplier_id,
                CreditNote.status == "confirmed",
            )
        )
        or 0
    )

    on_acct_pay = int(
        db.scalar(
            select(func.coalesce(func.sum(PaymentAllocation.amount_minor), 0))
            .join(Payment, PaymentAllocation.payment_id == Payment.id)
            .where(Payment.supplier_id == supplier_id, PaymentAllocation.target == "on_account")
        )
        or 0
    )
    on_acct_cn = int(
        db.scalar(
            select(func.coalesce(func.sum(CreditNoteAllocation.amount_minor), 0))
            .join(CreditNote, CreditNoteAllocation.credit_note_id == CreditNote.id)
            .where(
                CreditNote.supplier_id == supplier_id,
                CreditNote.status == "confirmed",
                CreditNoteAllocation.target == "on_account",
            )
        )
        or 0
    )

    opening_signed = int(supplier.opening_balance_minor or 0)
    opening_pos = max(0, opening_signed)
    opening_adv = max(0, -opening_signed)  # D23 negative opening balance is available on-account credit
    adv_consumed = int(
        db.scalar(
            select(func.coalesce(func.sum(AdvanceAllocation.amount_minor), 0)).where(
                AdvanceAllocation.supplier_id == supplier_id
            )
        )
        or 0
    )
    opening_adv_remaining = max(0, opening_adv - adv_consumed)
    opening_settled = _opening_settled_minor(db, supplier_id)
    opening_pending = max(0, opening_pos - opening_settled)

    settlements = get_bill_settlement_map(db, supplier_id=supplier_id)
    unpaid_bill_count = sum(1 for st in settlements.values() if st.computed_status in {"unpaid", "part_paid", "overdue"})

    pending_minor = opening_signed + int(billed_minor or 0) - paid_minor - credit_notes_minor
    on_account_minor = opening_adv_remaining + on_acct_pay + on_acct_cn

    return SupplierBalanceSummary(
        supplier=supplier,
        bill_count=int(bill_count or 0),
        unpaid_bill_count=unpaid_bill_count,
        opening_balance_minor=opening_signed,
        opening_pending_minor=opening_pending,
        billed_minor=int(billed_minor or 0),
        paid_minor=paid_minor,
        credit_notes_minor=credit_notes_minor,
        on_account_minor=on_account_minor,
        pending_minor=pending_minor,
        cash_paid_minor=cash_paid_minor,
        adjustments_minor=adjustments_minor,
    )


def list_supplier_balance_summaries(db: Session) -> list[SupplierBalanceSummary]:
    """List all active suppliers with balance metrics (billed, paid, credit notes, pending)."""
    return [get_supplier_balance_summary(db, sup.id) for sup in list_suppliers(db)]


def list_open_items_for_supplier(
    db: Session,
    *,
    supplier_id: str,
    exclude_payment_id: str | None = None,
    exclude_credit_note_id: str | None = None,
) -> tuple[int, list[tuple[Bill, BillSettlement]]]:
    """Return opening_pending_minor and confirmed bills sorted oldest-first with unpaid balances."""
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise BillValidationError("Supplier not found.")

    opening_pos = max(0, int(supplier.opening_balance_minor or 0))
    opening_settled = _opening_settled_minor(
        db,
        supplier_id,
        exclude_payment_id=exclude_payment_id,
        exclude_credit_note_id=exclude_credit_note_id,
    )
    opening_pending = max(0, opening_pos - opening_settled)

    bills = list(
        db.scalars(
            select(Bill)
            .where(Bill.supplier_id == supplier_id, Bill.status == "confirmed")
            .order_by(
                func.coalesce(Bill.bill_date, func.substr(Bill.created_at, 1, 10)).asc(),
                Bill.created_at.asc(),
                Bill.id.asc(),
            )
        ).all()
    )
    smap = get_bill_settlement_map(
        db,
        supplier_id=supplier_id,
        bill_ids=[b.id for b in bills],
        exclude_payment_id=exclude_payment_id,
        exclude_credit_note_id=exclude_credit_note_id,
    )
    open_bills = [(b, smap[b.id]) for b in bills if smap[b.id].pending_minor > 0]
    return opening_pending, open_bills


def propose_oldest_first_allocations(
    db: Session,
    *,
    supplier_id: str,
    amount_minor: int,
    exclude_payment_id: str | None = None,
    exclude_credit_note_id: str | None = None,
) -> list[dict[str, Any]]:
    """Propose oldest-first allocation plan (opening balance counts oldest, remainder -> on_account)."""
    if amount_minor <= 0:
        raise BillValidationError("Amount must be greater than zero.")

    opening_pending, open_bills = list_open_items_for_supplier(
        db,
        supplier_id=supplier_id,
        exclude_payment_id=exclude_payment_id,
        exclude_credit_note_id=exclude_credit_note_id,
    )
    remaining = amount_minor
    plan: list[dict[str, Any]] = []

    if opening_pending > 0 and remaining > 0:
        take = min(opening_pending, remaining)
        plan.append({"target": "opening", "bill_id": None, "amount_minor": take})
        remaining -= take

    for bill, st in open_bills:
        if remaining <= 0:
            break
        take = min(st.pending_minor, remaining)
        if take > 0:
            plan.append({"target": "bill", "bill_id": bill.id, "amount_minor": take})
            remaining -= take

    if remaining > 0:
        plan.append({"target": "on_account", "bill_id": None, "amount_minor": remaining})
    return plan


def _normalize_allocations(
    db: Session,
    *,
    supplier_id: str,
    total_amount_minor: int,
    raw_allocations: list[dict[str, Any]] | None,
    exclude_payment_id: str | None = None,
    exclude_credit_note_id: str | None = None,
) -> list[dict[str, Any]]:
    """Validate and merge requested allocations, moving any unallocated remainder to on_account."""
    if total_amount_minor <= 0:
        raise BillValidationError("Amount must be greater than zero.")

    if raw_allocations is None:
        return propose_oldest_first_allocations(
            db,
            supplier_id=supplier_id,
            amount_minor=total_amount_minor,
            exclude_payment_id=exclude_payment_id,
            exclude_credit_note_id=exclude_credit_note_id,
        )

    opening_pending, open_bills = list_open_items_for_supplier(
        db,
        supplier_id=supplier_id,
        exclude_payment_id=exclude_payment_id,
        exclude_credit_note_id=exclude_credit_note_id,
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
                raise BillValidationError("Selected bill is not confirmed for this supplier.")
            merged_bill[bid] = merged_bill.get(bid, 0) + amt
        else:
            raise BillValidationError(f"Unsupported allocation target: {target}")

    if opening_alloc > opening_pending:
        raise BillValidationError("Opening allocation exceeds unpaid opening balance.")
    for bid, amt in merged_bill.items():
        avail = open_pending_map.get(bid, 0)
        if amt > avail:
            raise BillValidationError("Bill allocation exceeds pending amount on bill.")

    allocated_sum = opening_alloc + sum(merged_bill.values())
    if allocated_sum > total_amount_minor:
        raise BillValidationError("Allocated amounts exceed total amount.")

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
        raise BillValidationError("Supplier not found.")
    clean_date = validate_iso_date(payment_date, "Payment date")
    clean_mode = (mode or "").strip()
    if not clean_mode:
        raise BillValidationError("Payment mode is required.")
    if int(amount_minor) <= 0:
        raise BillValidationError("Payment amount must be greater than zero.")
    adj_minor = int(adjustment_minor or 0)
    effective_settled_minor = int(amount_minor) - adj_minor
    if effective_settled_minor <= 0:
        raise BillValidationError("Net settled amount (Payment minus Adjustment) must be greater than zero.")

    resolved_bank_id: str | None = None
    if clean_mode.lower() != "cash" and bank_account_id != "none":
        if bank_account_id and bank_account_id.strip():
            bank_acc = get_bank_account(db, bank_account_id.strip())
            if bank_acc is None or not bank_acc.active:
                raise BillValidationError("Selected bank account not found.")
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
        raise BillValidationError("Duplicate payment submission.") from exc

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
        raise BillValidationError("Payment not found.")
    if payment.status == "void":
        raise BillValidationError("This payment is void and cannot be changed.")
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
        raise BillValidationError("Please give a reason before voiding a payment.")
    payment = db.get(Payment, payment_id)
    if payment is None:
        raise BillValidationError("Payment not found.")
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


def create_credit_note(
    db: Session,
    *,
    supplier_id: str,
    note_date: str,
    number: str | None,
    amount_minor: int,
    kind: str = "credit_note",
    reason: str | None = None,
    status: str = "confirmed",
    allocations: list[dict[str, Any]] | None = None,
    request_id: str | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> CreditNote:
    """FR-LED-03: Record a header-level credit note or expiry return reducing supplier balance."""
    acquire_write_lock(db)
    if request_id:
        existing = db.scalar(select(CreditNote).where(CreditNote.request_id == request_id))
        if existing is not None:
            return existing

    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise BillValidationError("Supplier not found.")
    clean_date = validate_iso_date(note_date, "Credit note date")
    clean_kind = kind if kind in {"credit_note", "expiry_return"} else "credit_note"
    clean_status = status if status in {"draft", "confirmed"} else "confirmed"

    plan = _normalize_allocations(
        db,
        supplier_id=supplier_id,
        total_amount_minor=amount_minor,
        raw_allocations=allocations,
    )
    now = utc_now_iso()
    cn = CreditNote(
        id=new_id(),
        supplier_id=supplier_id,
        note_date=clean_date,
        number=number.strip()[:80] if number and number.strip() else None,
        kind=clean_kind,
        amount_minor=amount_minor,
        reason=reason.strip() if reason and reason.strip() else None,
        status=clean_status,
        request_id=request_id or None,
        entered_by=staff_id,
        created_at=now,
        updated_at=now,
    )
    db.add(cn)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if request_id:
            existing = db.scalar(select(CreditNote).where(CreditNote.request_id == request_id))
            if existing is not None:
                return existing
        raise BillValidationError("Duplicate credit note submission.") from exc

    for row in plan:
        db.add(
            CreditNoteAllocation(
                id=new_id(),
                credit_note_id=cn.id,
                bill_id=row["bill_id"],
                target=row["target"],
                amount_minor=row["amount_minor"],
            )
        )
    db.flush()

    record_audit(
        db,
        action="credit_note.create",
        entity="credit_note",
        entity_id=cn.id,
        staff_id=staff_id,
        device_label=device_label,
        after={
            "supplier_id": supplier_id,
            "date": clean_date,
            "number": cn.number,
            "kind": clean_kind,
            "amount_minor": amount_minor,
            "status": clean_status,
            "allocations": plan,
        },
    )
    return cn


def list_supplier_credit_notes(db: Session, supplier_id: str) -> list[tuple[CreditNote, list[CreditNoteAllocation]]]:
    notes = list(
        db.scalars(
            select(CreditNote)
            .where(CreditNote.supplier_id == supplier_id)
            .order_by(CreditNote.note_date.desc(), CreditNote.created_at.desc())
        ).all()
    )
    return [
        (cn, list(db.scalars(select(CreditNoteAllocation).where(CreditNoteAllocation.credit_note_id == cn.id)).all()))
        for cn in notes
    ]


def void_credit_note(
    db: Session,
    *,
    credit_note_id: str,
    reason: str,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> CreditNote:
    """Void a credit note with audit log (never hard-delete)."""
    acquire_write_lock(db)
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise BillValidationError("Please provide a reason before voiding a credit note.")
    cn = db.get(CreditNote, credit_note_id)
    if cn is None:
        raise BillValidationError("Credit note not found.")
    if cn.status == "void":
        return cn
    before_status = cn.status
    cn.status = "void"
    cn.request_id = None
    cn.version += 1
    cn.updated_at = utc_now_iso()
    db.flush()
    record_audit(
        db,
        action="credit_note.void",
        entity="credit_note",
        entity_id=cn.id,
        staff_id=staff_id,
        device_label=device_label,
        before={"status": before_status},
        after={"status": "void"},
        reason=clean_reason,
    )
    return cn


def _alloc_dicts(rows: Any) -> list[dict[str, Any]]:
    return [{"target": a.target, "bill_id": a.bill_id, "amount_minor": int(a.amount_minor)} for a in rows]


def _allocation_lists(
    db: Session,
    *,
    payment_ids: Any = (),
    credit_note_ids: Any = (),
    advance_supplier_ids: Any = (),
) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """Current allocation list of each payment, credit note and supplier advance, keyed (entity, id)."""
    out: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for pid in sorted(set(payment_ids)):
        out[("payment", pid)] = _alloc_dicts(
            db.scalars(
                select(PaymentAllocation)
                .where(PaymentAllocation.payment_id == pid)
                .order_by(PaymentAllocation.target, PaymentAllocation.bill_id)
            )
        )
    for cid in sorted(set(credit_note_ids)):
        out[("credit_note", cid)] = _alloc_dicts(
            db.scalars(
                select(CreditNoteAllocation)
                .where(CreditNoteAllocation.credit_note_id == cid)
                .order_by(CreditNoteAllocation.target, CreditNoteAllocation.bill_id)
            )
        )
    for sid in sorted(set(advance_supplier_ids)):
        out[("supplier", sid)] = [
            {"target": "bill", "bill_id": a.bill_id, "amount_minor": int(a.amount_minor)}
            for a in db.scalars(
                select(AdvanceAllocation).where(AdvanceAllocation.supplier_id == sid).order_by(AdvanceAllocation.bill_id)
            )
        ]
    return out


def _audit_allocation_changes(
    db: Session,
    before: dict[tuple[str, str], list[dict[str, Any]]],
    *,
    action: str,
    staff_id: str | None,
    device_label: str,
    reason: str | None = None,
) -> None:
    """One audit row per payment, credit note or supplier advance whose allocations moved, with both lists."""
    db.flush()
    ids: dict[str, list[str]] = {"payment": [], "credit_note": [], "supplier": []}
    for entity, eid in before:
        ids[entity].append(eid)
    after = _allocation_lists(
        db, payment_ids=ids["payment"], credit_note_ids=ids["credit_note"], advance_supplier_ids=ids["supplier"]
    )
    for (entity, eid), rows in before.items():
        if after[(entity, eid)] != rows:
            record_audit(
                db,
                action=action,
                entity=entity,
                entity_id=eid,
                staff_id=staff_id,
                device_label=device_label,
                before={"allocations": rows},
                after={"allocations": after[(entity, eid)]},
                reason=reason,
            )


def _merge_on_account_row(db: Session, model_cls: type[PaymentAllocation] | type[CreditNoteAllocation], parent_col: str, parent_id: str, extra_minor: int) -> None:
    if extra_minor <= 0:
        return
    existing = db.scalar(
        select(model_cls).where(
            getattr(model_cls, parent_col) == parent_id,
            model_cls.target == "on_account",
        )
    )
    if existing is not None:
        existing.amount_minor += extra_minor
    else:
        kwargs: dict[str, Any] = {
            "id": new_id(),
            parent_col: parent_id,
            "bill_id": None,
            "target": "on_account",
            "amount_minor": extra_minor,
        }
        db.add(model_cls(**kwargs))


def rebalance_allocations_after_bill_change(
    db: Session,
    *,
    bill_id: str,
    staff_id: str | None = None,
    device_label: str = "unknown",
    reason: str | None = None,
) -> int:
    """D22: In the same transaction as Void/Edit/Reopen, move excess/invalid allocations to on_account."""
    bill = db.get(Bill, bill_id)
    if bill is None:
        return 0

    pay_rows = list(
        db.execute(
            select(PaymentAllocation, Payment)
            .join(Payment, PaymentAllocation.payment_id == Payment.id)
            .where(PaymentAllocation.bill_id == bill_id, PaymentAllocation.target == "bill")
            .order_by(Payment.payment_date.desc(), Payment.created_at.desc(), PaymentAllocation.id.desc())
        ).all()
    )
    cn_rows = list(
        db.execute(
            select(CreditNoteAllocation, CreditNote)
            .join(CreditNote, CreditNoteAllocation.credit_note_id == CreditNote.id)
            .where(
                CreditNoteAllocation.bill_id == bill_id,
                CreditNoteAllocation.target == "bill",
                CreditNote.status == "confirmed",
            )
            .order_by(CreditNote.note_date.desc(), CreditNote.created_at.desc(), CreditNoteAllocation.id.desc())
        ).all()
    )
    adv_rows = list(
        db.scalars(
            select(AdvanceAllocation)
            .where(AdvanceAllocation.bill_id == bill_id)
            .order_by(AdvanceAllocation.created_at.desc(), AdvanceAllocation.id.desc())
        ).all()
    )

    before_allocs = _allocation_lists(
        db,
        payment_ids=[pay.id for _, pay in pay_rows],
        credit_note_ids=[cn.id for _, cn in cn_rows],
        advance_supplier_ids=[aa.supplier_id for aa in adv_rows],
    )
    moved_minor = 0

    def _move_whole_row(alloc_obj: Any, model_cls: Any, parent_col: str, parent_id: str) -> int:
        amt = int(alloc_obj.amount_minor)
        _merge_on_account_row(db, model_cls, parent_col, parent_id, amt)
        db.delete(alloc_obj)
        return amt

    # 1. Void or Draft OR mismatched supplier: move ALL bill allocations to on_account / advance
    if bill.status != "confirmed":
        for aa in adv_rows:
            moved_minor += int(aa.amount_minor)
            db.delete(aa)
        for pa, pay in pay_rows:
            moved_minor += _move_whole_row(pa, PaymentAllocation, "payment_id", pay.id)
        for ca, cn in cn_rows:
            moved_minor += _move_whole_row(ca, CreditNoteAllocation, "credit_note_id", cn.id)
    else:
        remaining_adv_rows = []
        for aa in adv_rows:
            if aa.supplier_id != bill.supplier_id:
                moved_minor += int(aa.amount_minor)
                db.delete(aa)
            else:
                remaining_adv_rows.append(aa)
        remaining_pay_rows = []
        for pa, pay in pay_rows:
            if pay.supplier_id != bill.supplier_id:
                moved_minor += _move_whole_row(pa, PaymentAllocation, "payment_id", pay.id)
            else:
                remaining_pay_rows.append((pa, pay))
        remaining_cn_rows = []
        for ca, cn in cn_rows:
            if cn.supplier_id != bill.supplier_id:
                moved_minor += _move_whole_row(ca, CreditNoteAllocation, "credit_note_id", cn.id)
            else:
                remaining_cn_rows.append((ca, cn))

        allowed_total = max(0, int(bill.total_minor or 0))
        current_settled = (
            sum(int(aa.amount_minor) for aa in remaining_adv_rows)
            + sum(int(pa.amount_minor) for pa, _ in remaining_pay_rows)
            + sum(int(ca.amount_minor) for ca, _ in remaining_cn_rows)
        )
        excess = max(0, current_settled - allowed_total)

        for aa in remaining_adv_rows:
            if excess <= 0:
                break
            cur_amt = int(aa.amount_minor)
            if cur_amt <= excess:
                db.delete(aa)
                moved_minor += cur_amt
                excess -= cur_amt
            else:
                aa.amount_minor = cur_amt - excess
                moved_minor += excess
                excess = 0

        # Trim remaining excess from newest allocations (credit notes first, then payments)
        combined: list[tuple[Any, Any, str, str]] = [
            (ca, CreditNoteAllocation, "credit_note_id", cn.id) for ca, cn in remaining_cn_rows
        ] + [
            (pa, PaymentAllocation, "payment_id", pay.id) for pa, pay in remaining_pay_rows
        ]
        for alloc_obj, model_cls, parent_col, parent_id in combined:
            if excess <= 0:
                break
            cur_amt = int(alloc_obj.amount_minor)
            if cur_amt <= excess:
                moved_minor += _move_whole_row(alloc_obj, model_cls, parent_col, parent_id)
                excess -= cur_amt
            else:
                alloc_obj.amount_minor = cur_amt - excess
                _merge_on_account_row(db, model_cls, parent_col, parent_id, excess)
                moved_minor += excess
                excess = 0

    if moved_minor > 0:
        _audit_allocation_changes(
            db,
            before_allocs,
            action="allocations.rebalance_on_account",
            staff_id=staff_id,
            device_label=device_label,
            reason=reason or "D22 rebalance after bill void or edit",
        )
        record_audit(
            db,
            action="allocations.rebalance_on_account",
            entity="bill",
            entity_id=bill.id,
            staff_id=staff_id,
            device_label=device_label,
            after={"moved_to_on_account_minor": moved_minor, "bill_status": bill.status},
            reason=reason or "D22 rebalance after bill void or edit",
        )
    return moved_minor


def rebalance_supplier_opening_allocations(
    db: Session,
    *,
    supplier_id: str,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> int:
    """Move excess opening allocations to on_account if supplier opening_balance_minor decreases."""
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        return 0
    allowed_open = max(0, int(supplier.opening_balance_minor or 0))
    pay_rows = list(
        db.execute(
            select(PaymentAllocation, Payment)
            .join(Payment, PaymentAllocation.payment_id == Payment.id)
            .where(Payment.supplier_id == supplier_id, PaymentAllocation.target == "opening")
            .order_by(Payment.payment_date.desc(), Payment.created_at.desc())
        ).all()
    )
    cn_rows = list(
        db.execute(
            select(CreditNoteAllocation, CreditNote)
            .join(CreditNote, CreditNoteAllocation.credit_note_id == CreditNote.id)
            .where(
                CreditNote.supplier_id == supplier_id,
                CreditNote.status == "confirmed",
                CreditNoteAllocation.target == "opening",
            )
            .order_by(CreditNote.note_date.desc(), CreditNote.created_at.desc())
        ).all()
    )
    settled = sum(int(p.amount_minor) for p, _ in pay_rows) + sum(int(c.amount_minor) for c, _ in cn_rows)
    excess = max(0, settled - allowed_open)
    if excess <= 0:
        return 0
    before_allocs = _allocation_lists(
        db,
        payment_ids=[pay.id for _, pay in pay_rows],
        credit_note_ids=[cn.id for _, cn in cn_rows],
        advance_supplier_ids=[supplier_id],
    )

    moved = 0
    for alloc_obj, model_cls, parent_col, parent_id in (
        [(ca, CreditNoteAllocation, "credit_note_id", cn.id) for ca, cn in cn_rows]
        + [(pa, PaymentAllocation, "payment_id", pay.id) for pa, pay in pay_rows]
    ):
        if excess <= 0:
            break
        cur = int(alloc_obj.amount_minor)
        if cur <= excess:
            _merge_on_account_row(db, model_cls, parent_col, parent_id, cur)
            db.delete(alloc_obj)
            moved += cur
            excess -= cur
        else:
            alloc_obj.amount_minor = cur - excess
            _merge_on_account_row(db, model_cls, parent_col, parent_id, excess)
            moved += excess
            excess = 0

    allowed_adv = max(0, -int(supplier.opening_balance_minor or 0))
    adv_rows = list(
        db.scalars(
            select(AdvanceAllocation)
            .where(AdvanceAllocation.supplier_id == supplier_id)
            .order_by(AdvanceAllocation.created_at.desc(), AdvanceAllocation.id.desc())
        ).all()
    )
    adv_used = sum(int(a.amount_minor) for a in adv_rows)
    adv_excess = max(0, adv_used - allowed_adv)
    for aa in adv_rows:
        if adv_excess <= 0:
            break
        cur = int(aa.amount_minor)
        if cur <= adv_excess:
            db.delete(aa)
            moved += cur
            adv_excess -= cur
        else:
            aa.amount_minor = cur - adv_excess
            moved += adv_excess
            adv_excess = 0

    if moved > 0:
        _audit_allocation_changes(
            db, before_allocs, action="allocations.rebalance_opening", staff_id=staff_id, device_label=device_label
        )
        record_audit(
            db,
            action="allocations.rebalance_opening",
            entity="supplier",
            entity_id=supplier_id,
            staff_id=staff_id,
            device_label=device_label,
            after={"moved_to_on_account_minor": moved, "opening_balance_minor": supplier.opening_balance_minor},
        )
    return moved


def _merge_target_allocation_row(
    db: Session,
    model_cls: type[PaymentAllocation] | type[CreditNoteAllocation],
    parent_col: str,
    parent_id: str,
    target: str,
    bill_id: str | None,
    amount_minor: int,
) -> None:
    if amount_minor <= 0:
        return
    conds = [getattr(model_cls, parent_col) == parent_id, model_cls.target == target]
    if target == "bill":
        conds.append(model_cls.bill_id == bill_id)
    existing = db.scalar(select(model_cls).where(*conds))
    if existing is not None:
        existing.amount_minor += amount_minor
    else:
        db.add(
            model_cls(
                id=new_id(),
                **{parent_col: parent_id},
                bill_id=bill_id if target == "bill" else None,
                target=target,
                amount_minor=amount_minor,
            )
        )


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
        raise BillValidationError("Credit amount to apply must be greater than zero.")

    opening_pending, open_bills = list_open_items_for_supplier(db, supplier_id=supplier_id)
    if bill_id:
        match = [(b, st) for b, st in open_bills if b.id == bill_id]
        if not match:
            bill = db.get(Bill, bill_id)
            if bill is None or bill.supplier_id != supplier_id or bill.status != "confirmed":
                raise BillValidationError("Selected bill cannot receive supplier credit.")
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


def build_supplier_statement(
    db: Session,
    *,
    supplier_id: str,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    """Build chronological FR-LED-06 Supplier Statement (opening, bills, payments, credit notes, closing)."""
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise BillValidationError("Supplier not found.")

    clean_from = validate_iso_date(date_from, "From date") if date_from and date_from.strip() else None
    clean_to = validate_iso_date(date_to, "To date") if date_to and date_to.strip() else None

    bills = list(
        db.scalars(
            select(Bill).where(Bill.supplier_id == supplier_id, Bill.status == "confirmed")
        ).all()
    )
    payments = list(
        db.scalars(select(Payment).where(Payment.supplier_id == supplier_id, Payment.status == "confirmed")).all()
    )
    credit_notes = list(
        db.scalars(
            select(CreditNote).where(CreditNote.supplier_id == supplier_id, CreditNote.status == "confirmed")
        ).all()
    )

    events: list[dict[str, Any]] = []
    for b in bills:
        ev_date = b.bill_date or b.created_at[:10]
        events.append(
            {
                "date": ev_date,
                "rank": 1,
                "created_at": b.created_at,
                "id": b.id,
                "kind": "Bill",
                "ref": b.bill_no or b.id[:8],
                "details": f"File: {b.paper_file_no}" if b.paper_file_no else "",
                "debit_minor": int(b.total_minor or 0),
                "credit_minor": 0,
                "delta_minor": int(b.total_minor or 0),
                "bill_id": b.id,
            }
        )
    for p in payments:
        adj = int(p.adjustment_minor or 0)
        settled = net_paid_minor(p)
        detail_parts = []
        if adj != 0:
            sign_label = "Adj -" if adj < 0 else "Adj +"
            detail_parts.append(
                f"Paid Rs {format_minor_rupees(p.amount_minor)} ({sign_label}Rs {format_minor_rupees(abs(adj))})"
            )
        if p.notes:
            detail_parts.append(p.notes)
        events.append(
            {
                "date": p.payment_date,
                "rank": 2,
                "created_at": p.created_at,
                "id": p.id,
                "kind": f"Payment ({p.mode})",
                "ref": p.reference or p.id[:8],
                "details": " · ".join(detail_parts),
                "debit_minor": 0,
                "credit_minor": settled,
                "delta_minor": -settled,
                "bill_id": None,
            }
        )
    for cn in credit_notes:
        label = "Expiry Return" if cn.kind == "expiry_return" else "Credit Note"
        events.append(
            {
                "date": cn.note_date,
                "rank": 3,
                "created_at": cn.created_at,
                "id": cn.id,
                "kind": label,
                "ref": cn.number or cn.id[:8],
                "details": cn.reason or "",
                "debit_minor": 0,
                "credit_minor": int(cn.amount_minor),
                "delta_minor": -int(cn.amount_minor),
                "bill_id": None,
            }
        )

    events.sort(key=lambda e: (e["date"], e["rank"], e["created_at"], e["id"]))

    period_opening_minor = int(supplier.opening_balance_minor or 0)
    visible_rows: list[dict[str, Any]] = []
    for ev in events:
        if clean_from and ev["date"] < clean_from:
            period_opening_minor += ev["delta_minor"]
            continue
        if clean_to and ev["date"] > clean_to:
            continue
        visible_rows.append(ev)

    running = period_opening_minor
    total_billed = 0
    total_paid = 0
    total_cn = 0
    for ev in visible_rows:
        running += ev["delta_minor"]
        ev["running_minor"] = running
        if ev["kind"] == "Bill":
            total_billed += ev["debit_minor"]
        elif ev["kind"].startswith("Payment"):
            total_paid += ev["credit_minor"]
        else:
            total_cn += ev["credit_minor"]

    return {
        "supplier": supplier,
        "date_from": clean_from,
        "date_to": clean_to,
        "opening_minor": period_opening_minor,
        "rows": visible_rows,
        "total_billed_minor": total_billed,
        "total_paid_minor": total_paid,
        "total_credit_notes_minor": total_cn,
        "closing_minor": running,
    }
