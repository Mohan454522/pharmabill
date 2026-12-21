"""A bill's life: draft, save, confirm (duplicate and version checks), edit with history, void, reopen, discard."""

from __future__ import annotations

import json
from datetime import date
from typing import Any
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.core.audit import record_audit
from app.core.db import acquire_write_lock
from app.core.ids import new_id, today_iso, utc_now_iso, validate_iso_date
from app.core.keys import bill_no_key
from app.core.errors import InputError
from app.people.service import check_record_version, get_setting
from app.payments.settlement import default_due_date
from app.payments.rebalance import rebalance_allocations_after_bill_change
from app.bills.models import Bill, BillRevision
from app.people.models import Staff
from app.suppliers.models import Supplier
from pydantic import BaseModel, Field
from app.bills.lines import _line_dict, list_bill_lines, save_bill_lines


class AlreadyConfirmedError(ValueError):
    """Confirm was pressed on a page that is out of date: the bill was confirmed elsewhere meanwhile."""


class DuplicateBillError(ValueError):
    """Raised when confirming a bill whose (supplier, bill_no_normalised, bill_date) already exists."""

    def __init__(self, existing_bill_id: str) -> None:
        self.existing_bill_id = existing_bill_id
        super().__init__("A confirmed bill with the same supplier, bill number, and bill date already exists.")


def normalise_bill_no(bill_no: str | None) -> str | None:
    """Duplicate-check key for a bill number: uppercase letters and digits only.

    "INV/12", "inv-12" and "INV 12" are the same bill. OCR grouping uses this same function.
    """
    return bill_no_key(bill_no) or None


def create_draft_bill(
    db: Session,
    *,
    paper_file_no: str | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
    source_channel: str = "file_upload",
) -> Bill:
    """Create an empty draft bill ready for page attachment or manual entry."""
    now = utc_now_iso()
    today = today_iso()
    bill = Bill(
        id=new_id(),
        bill_date=today if source_channel == "manual" else None,
        received_date=today,
        paper_file_no=paper_file_no.strip()[:64] if paper_file_no and paper_file_no.strip() else None,
        status="draft",
        entered_by=staff_id,
        created_at=now,
        updated_at=now,
    )
    db.add(bill)
    db.flush()

    record_audit(
        db,
        action="bill.create_draft",
        entity="bill",
        entity_id=bill.id,
        staff_id=staff_id,
        device_label=device_label,
        after={"status": "draft", "source_channel": source_channel, "paper_file_no": bill.paper_file_no},
    )
    return bill


def get_bill(db: Session, bill_id: str) -> Bill | None:
    """Fetch a bill by ULID."""
    return db.get(Bill, bill_id)


def count_drafts(db: Session) -> int:
    """Drafts waiting to be checked (one cheap query, used by the menu on every page)."""
    return int(db.scalar(select(func.count()).select_from(Bill).where(Bill.status == "draft")) or 0)


def is_junk_draft(db: Session, bill: Bill) -> bool:
    """A draft nobody needs to check: a re-photo of a bill already confirmed, or a photo that
    was never read (no reading ever queued, nothing typed). It stays on the Drafts list to discard."""
    if bill.status != "draft":
        return False
    if find_already_entered(db, bill) is not None:
        return True
    if bill.ocr_confidence is not None or bill.bill_no or bill.total_minor is not None:
        return False
    from app.capture.models import Document
    from app.ocr.models import OcrJob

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


def check_business_key_duplicate(
    db: Session,
    *,
    bill_id: str,
    supplier_id: str | None,
    bill_no: str | None,
    bill_date: str | None,
) -> Bill | None:
    """Return an existing confirmed bill matching (supplier_id, bill_no_normalised, bill_date)."""
    norm_no = normalise_bill_no(bill_no)
    if not supplier_id or not norm_no or not bill_date:
        return None
    stmt = select(Bill).where(
        Bill.id != bill_id,
        Bill.status == "confirmed",
        Bill.is_duplicate_override.is_(False),
        Bill.supplier_id == supplier_id,
        Bill.bill_no_normalised == norm_no,
        Bill.bill_date == bill_date,
    )
    return db.scalar(stmt.limit(1))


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


def compute_total_mismatch(
    db: Session,
    *,
    taxable_minor: int | None,
    tax_total_minor: int | None,
    round_off_minor: int | None,
    total_minor: int | None,
) -> tuple[bool, int | None]:
    """Check whether taxable + tax + round_off matches total within Setting['total_tolerance_minor']."""
    if taxable_minor is None or tax_total_minor is None or total_minor is None:
        return False, None
    tolerance = int(get_setting(db, "total_tolerance_minor", 200))
    expected = taxable_minor + tax_total_minor + (round_off_minor or 0)
    diff = total_minor - expected
    return abs(diff) > tolerance, diff


def _apply_form_fields_to_bill(bill: Bill, form_data: BillUpdateInput) -> None:
    existing_touched = set(json.loads(bill.user_touched_fields_json or "[]"))

    updates = {
        "supplier_id": form_data.supplier_id.strip() if form_data.supplier_id and form_data.supplier_id.strip() else None,
        "bill_no": form_data.bill_no.strip() if form_data.bill_no and form_data.bill_no.strip() else None,
        "bill_date": form_data.bill_date.strip() if form_data.bill_date and form_data.bill_date.strip() else None,
        "received_date": form_data.received_date.strip() if form_data.received_date and form_data.received_date.strip() else None,
        "due_date": form_data.due_date.strip() if form_data.due_date and form_data.due_date.strip() else None,
        "paper_file_no": form_data.paper_file_no.strip() if form_data.paper_file_no and form_data.paper_file_no.strip() else None,
        "subtotal_minor": form_data.subtotal_minor,
        "discount_minor": form_data.discount_minor,
        "taxable_minor": form_data.taxable_minor,
        "tax_total_minor": form_data.tax_total_minor,
        "round_off_minor": form_data.round_off_minor,
        "total_minor": form_data.total_minor,
    }

    for field_name, new_val in updates.items():
        old_val = getattr(bill, field_name)
        if old_val != new_val or field_name in form_data.touched_fields:
            existing_touched.add(field_name)
        setattr(bill, field_name, new_val)

    bill.bill_no_normalised = normalise_bill_no(bill.bill_no)
    bill.user_touched_fields_json = json.dumps(sorted(existing_touched))
    bill.updated_at = utc_now_iso()


def _store_due_date(db: Session, bill: Bill) -> None:
    """On Confirm and Edit: a bill with no typed due date gets one from the supplier's credit days now."""
    if not bill.due_date:
        supplier = db.get(Supplier, bill.supplier_id)
        bill.due_date = default_due_date(bill.bill_date, supplier.credit_days if supplier else 0)


def _check_bill_version(db: Session, bill: Bill, expected_version: int | None) -> None:
    """Enforce optimistic-lock version check before mutating a bill (PRD 4.2 #3)."""
    check_record_version(
        db,
        entity="bill",
        entity_id=bill.id,
        current_version=bill.version,
        updated_at=bill.updated_at,
        expected_version=expected_version,
    )


def _validate_confirm_fields(db: Session, form_data: BillUpdateInput) -> None:
    """Validate the 4 required confirmation fields and optional dates (FR-REV-04)."""
    if not form_data.supplier_id or db.get(Supplier, form_data.supplier_id) is None:
        raise InputError("Please choose or add a supplier before confirming.")
    if not form_data.bill_no or not form_data.bill_no.strip():
        raise InputError("Bill number is required.")
    validate_iso_date(form_data.bill_date, "Bill date")
    if form_data.received_date:
        validate_iso_date(form_data.received_date, "Received date")
    if form_data.due_date:
        validate_iso_date(form_data.due_date, "Due date")
    if form_data.total_minor is None or form_data.total_minor < 0:
        raise InputError("Total amount must be non-negative.")


def _bill_snapshot(db: Session, bill: Bill) -> dict[str, Any]:
    """Serialize the bill's header and medicine lines for BillRevision and AuditLog (enough to restore it)."""
    return {
        "lines": [_line_dict(ln) for ln in list_bill_lines(db, bill.id)],
        "supplier_id": bill.supplier_id,
        "bill_no": bill.bill_no,
        "bill_no_normalised": bill.bill_no_normalised,
        "bill_date": bill.bill_date,
        "received_date": bill.received_date,
        "due_date": bill.due_date,
        "paper_file_no": bill.paper_file_no,
        "subtotal_minor": bill.subtotal_minor,
        "discount_minor": bill.discount_minor,
        "taxable_minor": bill.taxable_minor,
        "tax_breakdown_json": bill.tax_breakdown_json,
        "tax_total_minor": bill.tax_total_minor,
        "round_off_minor": bill.round_off_minor,
        "total_minor": bill.total_minor,
        "status": bill.status,
        "is_duplicate_override": bill.is_duplicate_override,
        "duplicate_override_reason": bill.duplicate_override_reason,
        "confirmed_by": bill.confirmed_by,
        "confirmed_at": bill.confirmed_at,
        "version": bill.version,
    }


def _record_bill_revision(
    db: Session,
    bill: Bill,
    *,
    snapshot: dict[str, Any],
    changed_by: str | None,
    reason: str | None,
) -> BillRevision:
    """Append an immutable BillRevision capturing the pre-change state (FR-REV-06 / D10)."""
    max_rev = db.scalar(
        select(func.max(BillRevision.revision_no)).where(BillRevision.bill_id == bill.id)
    )
    rev = BillRevision(
        id=new_id(),
        bill_id=bill.id,
        revision_no=int(max_rev or 0) + 1,
        snapshot_json=json.dumps(snapshot, ensure_ascii=False),
        changed_by=changed_by,
        changed_at=utc_now_iso(),
        reason=reason,
    )
    db.add(rev)
    db.flush()
    return rev


def list_bill_revisions(db: Session, bill_id: str) -> list[tuple[BillRevision, str | None]]:
    """Return revisions for bill_id newest first alongside staff name."""
    stmt = (
        select(BillRevision, Staff.name)
        .outerjoin(Staff, BillRevision.changed_by == Staff.id)
        .where(BillRevision.bill_id == bill_id)
        .order_by(BillRevision.revision_no.desc())
    )
    return list(db.execute(stmt).all())


def save_draft_bill(
    db: Session,
    *,
    bill_id: str,
    form_data: BillUpdateInput,
    expected_version: int | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> Bill:
    """Save partial or complete edits on a draft bill (required fields may be empty per FR-REV-04)."""
    bill = get_bill(db, bill_id)
    if bill is None:
        raise InputError("Bill not found.")
    if bill.status != "draft":
        raise InputError("Only draft bills can be edited directly. Use Edit on confirmed bills.")
    _check_bill_version(db, bill, expected_version)

    if form_data.bill_date:
        validate_iso_date(form_data.bill_date, "Bill date")
    if form_data.received_date:
        validate_iso_date(form_data.received_date, "Received date")
    if form_data.due_date:
        validate_iso_date(form_data.due_date, "Due date")

    _apply_form_fields_to_bill(bill, form_data)
    bill.version += 1
    db.flush()

    record_audit(
        db,
        action="bill.save_draft",
        entity="bill",
        entity_id=bill.id,
        staff_id=staff_id,
        device_label=device_label,
        after={
            "supplier_id": bill.supplier_id,
            "bill_no": bill.bill_no,
            "bill_date": bill.bill_date,
            "total_minor": bill.total_minor,
            "version": bill.version,
        },
    )
    return bill


def confirm_bill(
    db: Session,
    *,
    bill_id: str,
    form_data: BillUpdateInput,
    expected_version: int | None = None,
    is_duplicate_override: bool = False,
    duplicate_override_reason: str | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
    request_id: str | None = None,
    lines: list[LineInput] | None = None,
) -> Bill:
    """Validate 4 required fields (FR-REV-04), guard duplicates (FR-CAP-04), and confirm atomically.

    The medicine lines are saved only after the checks: a second press of Confirm (same request_id)
    or an old page on another phone must not add or delete lines on a bill that is already done.
    """
    acquire_write_lock(db)
    if request_id:
        already = db.scalar(select(Bill).where(Bill.request_id == request_id))
        if already is not None:
            return already

    bill = get_bill(db, bill_id)
    if bill is None:
        raise InputError("Bill not found.")
    if bill.status == "confirmed":
        raise AlreadyConfirmedError("This bill was already confirmed. Nothing was changed.")
    if bill.status == "void":
        raise InputError("Void bills cannot be confirmed.")
    _check_bill_version(db, bill, expected_version)

    _validate_confirm_fields(db, form_data)
    if lines is not None:
        save_bill_lines(db, bill_id=bill.id, rows=lines, staff_id=staff_id, device_label=device_label)

    clean_override_reason = (duplicate_override_reason or "").strip() or None
    if is_duplicate_override:
        if not clean_override_reason:
            raise InputError("Please enter a reason to confirm a duplicate bill.")
    else:
        dup = check_business_key_duplicate(
            db,
            bill_id=bill.id,
            supplier_id=form_data.supplier_id,
            bill_no=form_data.bill_no,
            bill_date=form_data.bill_date,
        )
        if dup is not None:
            raise DuplicateBillError(dup.id)

    _apply_form_fields_to_bill(bill, form_data)
    _store_due_date(db, bill)
    bill.status = "confirmed"
    bill.is_duplicate_override = bool(is_duplicate_override)
    bill.duplicate_override_reason = clean_override_reason if is_duplicate_override else None
    bill.confirmed_by = staff_id
    bill.confirmed_at = utc_now_iso()
    if request_id:
        bill.request_id = request_id
    bill.version += 1

    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if request_id:
            already = db.scalar(select(Bill).where(Bill.request_id == request_id))
            if already is not None:
                return already
        raise DuplicateBillError("duplicate") from exc

    record_audit(
        db,
        action="bill.confirm",
        entity="bill",
        entity_id=bill.id,
        staff_id=staff_id,
        device_label=device_label,
        after={
            "supplier_id": bill.supplier_id,
            "bill_no": bill.bill_no,
            "bill_date": bill.bill_date,
            "total_minor": bill.total_minor,
            "status": "confirmed",
            "is_duplicate_override": bill.is_duplicate_override,
            "duplicate_override_reason": bill.duplicate_override_reason,
            "version": bill.version,
        },
        reason=clean_override_reason if is_duplicate_override else None,
    )
    return bill


def edit_confirmed_bill(
    db: Session,
    *,
    bill_id: str,
    form_data: BillUpdateInput,
    expected_version: int,
    reason: str | None = None,
    is_duplicate_override: bool = False,
    duplicate_override_reason: str | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
    lines: list[LineInput] | None = None,
) -> Bill:
    """FR-REV-06 [1B]: Edit a confirmed bill with optimistic version lock & BillRevision.

    The revision is taken before the medicine lines change, so it holds the old lines too.
    """
    acquire_write_lock(db)
    bill = get_bill(db, bill_id)
    if bill is None:
        raise InputError("Bill not found.")
    if bill.status != "confirmed":
        raise InputError("Only confirmed bills can be edited here.")
    _check_bill_version(db, bill, expected_version)
    _validate_confirm_fields(db, form_data)

    clean_reason = (reason or "").strip() or None
    clean_override_reason = (duplicate_override_reason or "").strip() or clean_reason
    # An earlier "save as duplicate" only covers the same supplier, number and date.
    key_changed = (bill.supplier_id, bill.bill_no_normalised, bill.bill_date) != (
        form_data.supplier_id,
        normalise_bill_no(form_data.bill_no),
        form_data.bill_date,
    )
    effective_override = bool(is_duplicate_override or (bill.is_duplicate_override and not key_changed))
    if is_duplicate_override and not clean_override_reason:
        raise InputError("Please enter a reason to save a duplicate bill.")

    if not effective_override:
        dup = check_business_key_duplicate(
            db,
            bill_id=bill.id,
            supplier_id=form_data.supplier_id,
            bill_no=form_data.bill_no,
            bill_date=form_data.bill_date,
        )
        if dup is not None:
            raise DuplicateBillError(dup.id)

    before_snap = _bill_snapshot(db, bill)
    _record_bill_revision(
        db,
        bill,
        snapshot=before_snap,
        changed_by=staff_id,
        reason=clean_reason,
    )
    if lines is not None:
        save_bill_lines(db, bill_id=bill.id, rows=lines, staff_id=staff_id, device_label=device_label)

    _apply_form_fields_to_bill(bill, form_data)
    _store_due_date(db, bill)
    bill.is_duplicate_override = effective_override
    if is_duplicate_override:
        bill.duplicate_override_reason = clean_override_reason
    bill.version += 1

    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise DuplicateBillError("duplicate") from exc

    moved_minor = rebalance_allocations_after_bill_change(
        db,
        bill_id=bill.id,
        staff_id=staff_id,
        device_label=device_label,
        reason=clean_reason,
    )
    setattr(bill, "_rebalanced_on_account_minor", moved_minor)

    record_audit(
        db,
        action="bill.edit",
        entity="bill",
        entity_id=bill.id,
        staff_id=staff_id,
        device_label=device_label,
        before=before_snap,
        after=_bill_snapshot(db, bill),
        reason=clean_reason,
    )
    return bill


def discard_draft(
    db: Session,
    *,
    bill_id: str,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> Bill:
    """Hide a draft that should not be entered (a re-photo, an empty or wrong upload).

    Nothing is deleted: the draft becomes void and an audit row keeps who did it.
    """
    acquire_write_lock(db)
    bill = get_bill(db, bill_id)
    if bill is None:
        raise InputError("Bill not found.")
    if bill.status != "draft":
        raise InputError("Only a draft can be discarded. Use Void for a confirmed bill.")
    # A reopened bill was confirmed before: it needs Void (PIN and reason), not Discard.
    if db.scalar(select(BillRevision.id).where(BillRevision.bill_id == bill.id).limit(1)):
        raise InputError("This bill was confirmed before. Confirm it again, then use Void with a reason.")
    bill.status = "void"
    bill.request_id = None
    bill.version += 1
    bill.updated_at = utc_now_iso()
    db.flush()
    record_audit(
        db,
        action="bill.discard_draft",
        entity="bill",
        entity_id=bill.id,
        staff_id=staff_id,
        device_label=device_label,
        before={"status": "draft"},
        after={"status": "void"},
    )
    return bill


def void_bill(
    db: Session,
    *,
    bill_id: str,
    reason: str,
    expected_version: int | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> Bill:
    """FR-REV-05 / D20 [1B] & D22 [2]: Void a bill cleanly moving allocations to on_account."""
    acquire_write_lock(db)
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise InputError("Please provide a reason before voiding a bill.")

    bill = get_bill(db, bill_id)
    if bill is None:
        raise InputError("Bill not found.")
    if bill.status == "void":
        setattr(bill, "_rebalanced_on_account_minor", 0)
        return bill
    _check_bill_version(db, bill, expected_version)

    before_snap = _bill_snapshot(db, bill)
    _record_bill_revision(
        db,
        bill,
        snapshot=before_snap,
        changed_by=staff_id,
        reason=clean_reason,
    )

    bill.status = "void"
    bill.request_id = None
    bill.version += 1
    bill.updated_at = utc_now_iso()
    db.flush()

    moved_minor = rebalance_allocations_after_bill_change(
        db,
        bill_id=bill.id,
        staff_id=staff_id,
        device_label=device_label,
        reason=clean_reason,
    )
    setattr(bill, "_rebalanced_on_account_minor", moved_minor)

    record_audit(
        db,
        action="bill.void",
        entity="bill",
        entity_id=bill.id,
        staff_id=staff_id,
        device_label=device_label,
        before=before_snap,
        after=_bill_snapshot(db, bill),
        reason=clean_reason,
    )
    return bill


def reopen_bill_as_draft(
    db: Session,
    *,
    bill_id: str,
    expected_version: int | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
    reason: str | None = None,
) -> Bill:
    """FR-REV-12 [1A] & D22 [2]: Reopen a mistakenly confirmed bill to draft, moving allocations to on_account."""
    acquire_write_lock(db)
    bill = get_bill(db, bill_id)
    if bill is None:
        raise InputError("Bill not found.")
    if bill.status != "confirmed":
        raise InputError("Only confirmed bills can be reopened as draft.")
    _check_bill_version(db, bill, expected_version)

    before = _bill_snapshot(db, bill)
    _record_bill_revision(
        db,
        bill,
        snapshot=before,
        changed_by=staff_id,
        reason=reason or "Reopened as draft",
    )

    bill.status = "draft"
    bill.confirmed_by = None
    bill.confirmed_at = None
    bill.is_duplicate_override = False
    bill.duplicate_override_reason = None
    bill.request_id = None
    bill.version += 1
    bill.updated_at = utc_now_iso()
    db.flush()

    moved_minor = rebalance_allocations_after_bill_change(
        db,
        bill_id=bill.id,
        staff_id=staff_id,
        device_label=device_label,
        reason=reason,
    )
    setattr(bill, "_rebalanced_on_account_minor", moved_minor)

    record_audit(
        db,
        action="bill.reopen_as_draft",
        entity="bill",
        entity_id=bill.id,
        staff_id=staff_id,
        device_label=device_label,
        before=before,
        after={"status": "draft", "version": bill.version},
        reason=reason,
    )
    return bill


class BillUpdateInput(BaseModel):
    supplier_id: str | None = None
    bill_no: str | None = None
    bill_date: str | None = None
    received_date: str | None = None
    due_date: str | None = None
    paper_file_no: str | None = None
    subtotal_minor: int | None = None
    discount_minor: int | None = None
    taxable_minor: int | None = None
    tax_total_minor: int | None = None
    round_off_minor: int | None = None
    total_minor: int | None = None
    touched_fields: list[str] = Field(default_factory=list)
