"""What each bill and supplier still owes: settlement per bill, balances, open items.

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
from sqlalchemy.orm import Session
from app.core.ids import today_iso
from app.payments.models import (
    AdvanceAllocation,
    CreditNote,
    CreditNoteAllocation,
    Payment,
    PaymentAllocation,
)
from app.bills.models import Bill
from app.suppliers.models import Supplier
from app.suppliers.service import list_suppliers
from app.core.errors import InputError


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
    c_open = int(db.scalar(c_stmt) or 0)
    return p_open + c_open


def get_supplier_balance_summary(db: Session, supplier_id: str) -> SupplierBalanceSummary:
    """Compute FR-LED-05 balance summary agreeing exactly with per-bill pending + opening - on_account."""
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise InputError("Supplier not found.")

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
) -> tuple[int, list[tuple[Bill, BillSettlement]]]:
    """Return opening_pending_minor and confirmed bills sorted oldest-first with unpaid balances."""
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise InputError("Supplier not found.")

    opening_pos = max(0, int(supplier.opening_balance_minor or 0))
    opening_settled = _opening_settled_minor(
        db,
        supplier_id,
        exclude_payment_id=exclude_payment_id,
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
    )
    open_bills = [(b, smap[b.id]) for b in bills if smap[b.id].pending_minor > 0]
    return opening_pending, open_bills


def propose_oldest_first_allocations(
    db: Session,
    *,
    supplier_id: str,
    amount_minor: int,
    exclude_payment_id: str | None = None,
) -> list[dict[str, Any]]:
    """Propose oldest-first allocation plan (opening balance counts oldest, remainder -> on_account)."""
    if amount_minor <= 0:
        raise InputError("Amount must be greater than zero.")

    opening_pending, open_bills = list_open_items_for_supplier(
        db,
        supplier_id=supplier_id,
        exclude_payment_id=exclude_payment_id,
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
