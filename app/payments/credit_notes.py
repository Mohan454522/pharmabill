"""Credit notes and expiry returns: create (with a split over bills), list and void."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.db import acquire_write_lock
from app.core.errors import InputError
from app.core.ids import new_id, utc_now_iso, validate_iso_date
from app.payments.models import CreditNote, CreditNoteAllocation
from app.payments.service import _normalize_allocations
from app.suppliers.models import Supplier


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
        raise InputError("Supplier not found.")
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
        raise InputError("Duplicate credit note submission.") from exc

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
        raise InputError("Please provide a reason before voiding a credit note.")
    cn = db.get(CreditNote, credit_note_id)
    if cn is None:
        raise InputError("Credit note not found.")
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
