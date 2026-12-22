"""The 'to check' queue: drafts waiting, which one is next, and drafts that are re-photos of a bill already entered."""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.bills.models import Bill
from app.capture.models import Document
from app.ocr.models import OcrJob
from app.suppliers.models import Supplier


def count_drafts(db: Session) -> int:
    """Drafts waiting to be checked, for the menu badge: the same ones "Next bill" opens.

    shortcut: up to 3 small queries per draft on every page, fine for tens of drafts; use one query if they reach hundreds.
    """
    return next_draft(db)[1]


def is_junk_draft(db: Session, bill: Bill) -> bool:
    """A draft nobody needs to check: a re-photo of a bill already confirmed, or a photo that
    was never read (no reading ever queued, nothing typed). It stays on the Drafts list to discard."""
    if bill.status != "draft":
        return False
    if find_already_entered(db, bill) is not None:
        return True
    if bill.ocr_confidence is not None or bill.bill_no or bill.total_minor is not None:
        return False

    # Has a photo, but reading was never even queued (old drafts from before the reading queue).
    # A bill typed by hand has no photo and is never junk.
    has_photo = db.scalar(
        select(func.count()).select_from(Document).where(Document.bill_id == bill.id, Document.deleted_at.is_(None))
    )
    ever_queued = db.scalar(select(func.count()).select_from(OcrJob).where(OcrJob.bill_id == bill.id))
    return bool(has_photo) and not ever_queued


def next_draft(db: Session, *, exclude_id: str | None = None) -> tuple[Bill | None, int]:
    """The draft to check next (oldest first, like a queue) and how many are waiting.

    Junk drafts (already entered, never read) are skipped so "Next bill" never lands on them.
    """
    stmt = select(Bill).where(Bill.status == "draft")
    if exclude_id:
        stmt = stmt.where(Bill.id != exclude_id)
    drafts = db.scalars(stmt.order_by(Bill.created_at.asc(), Bill.id.asc())).all()
    waiting = [b for b in drafts if not is_junk_draft(db, b)]
    return (waiting[0] if waiting else None), len(waiting)


def list_drafts(db: Session) -> list[tuple[Bill, Supplier | None]]:
    """Return all draft bills newest first with optional supplier."""
    stmt = (
        select(Bill, Supplier)
        .outerjoin(Supplier, Bill.supplier_id == Supplier.id)
        .where(Bill.status == "draft")
        .order_by(Bill.created_at.desc())
    )
    return list(db.execute(stmt).all())


def find_already_entered(db: Session, bill: Bill) -> Bill | None:
    """For a draft: a confirmed bill that looks like the same paper bill, or None.

    Looser than the Confirm block (no date needed, since OCR often misreads it): same bill
    number and either the same supplier or the same total. Used to tag drafts in lists.
    """
    if bill.status != "draft" or not bill.bill_no_normalised:
        return None
    same_party = []
    if bill.supplier_id:
        same_party.append(Bill.supplier_id == bill.supplier_id)
    if bill.total_minor is not None:
        same_party.append(Bill.total_minor == bill.total_minor)
    if not same_party:
        return None
    stmt = select(Bill).where(
        Bill.id != bill.id,
        Bill.status == "confirmed",
        Bill.bill_no_normalised == bill.bill_no_normalised,
        or_(*same_party),
    )
    return db.scalar(stmt.order_by(Bill.confirmed_at.asc()).limit(1))
