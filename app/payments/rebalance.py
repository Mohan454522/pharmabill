"""Keep allocations valid when a bill or an opening balance changes: the excess moves to advance (on account), each move audited."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bills.models import Bill
from app.core.audit import record_audit
from app.core.ids import new_id
from app.payments.models import (
    AdvanceAllocation,
    CreditNote,
    CreditNoteAllocation,
    Payment,
    PaymentAllocation,
)
from app.suppliers.models import Supplier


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
