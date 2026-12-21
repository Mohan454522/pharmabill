"""Bill lifecycle, OCR draft application, validation, confirmation, and register search."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.db import acquire_write_lock
from app.core.config import get_settings
from app.core.ids import local_date_of, local_day_utc_bounds, new_id, today_iso, utc_now_iso
from app.core.keys import bill_no_key
from app.ledger.ledger_service import (
    BillSettlement,
    BillValidationError,
    check_record_version,
    default_due_date,
    get_bill_settlement_map,
    list_supplier_balance_summaries,
    rebalance_allocations_after_bill_change,
    validate_iso_date,
)
from app.ledger.ledger_service import (
    VersionConflictError as VersionConflictError,
)
from app.ledger.ledger_service import (
    parse_rupees_to_minor as parse_rupees_to_minor,
)
from app.ledger.models import (
    Bill,
    BillLine,
    BillRevision,
    Staff,
    Supplier,
)
from app.ledger.schemas import BillUpdateInput, DashboardSummary
from app.ledger.settings_service import get_setting
from app.ocr.lines import parse_expiry
from app.ocr.parser import ParsedBill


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


def get_dashboard_summary(db: Session) -> DashboardSummary:
    """Home cards: drafts waiting, confirmed today, total pending (this month's figures: period summary)."""
    today = today_iso()
    drafts_waiting = db.scalar(select(func.count(Bill.id)).where(Bill.status == "draft")) or 0
    day_start, day_end = local_day_utc_bounds(today)
    confirmed_today = (
        db.scalar(
            select(func.count(Bill.id)).where(
                Bill.status == "confirmed",
                Bill.confirmed_at >= day_start,
                Bill.confirmed_at < day_end,
            )
        )
        or 0
    )
    # Same numbers as the Suppliers page: one balance formula, summed over the same suppliers.
    summaries = list_supplier_balance_summaries(db)
    total_pending = sum(s.pending_minor for s in summaries)

    return DashboardSummary(
        drafts_waiting=drafts_waiting,
        confirmed_today=confirmed_today,
        total_pending_minor=total_pending,
    )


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


def list_bill_lines(db: Session, bill_id: str) -> list[BillLine]:
    """Return best-effort parsed line items for bill_id ordered by line_no."""
    stmt = select(BillLine).where(BillLine.bill_id == bill_id).order_by(BillLine.line_no.asc())
    return list(db.scalars(stmt).all())


def _line_dict(ln: BillLine) -> dict[str, Any]:
    """Every saved field of a line, so history can show it and a revision can put it back."""
    return {c.key: getattr(ln, c.key) for c in BillLine.__table__.columns if c.key != "bill_id"}


@dataclass
class LineInput:
    """One row of the editable medicine-lines table on the review screen."""

    line_id: str
    description: str
    batch_no: str
    expiry: str
    mrp: str
    rate: str
    qty: str


def save_bill_lines(
    db: Session,
    *,
    bill_id: str,
    rows: list[LineInput],
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> int:
    """Save staff corrections to a bill's medicine lines. An empty name removes the line.

    Corrected lines are marked is_user_edited so a later OCR run never overwrites them.
    The audit row keeps each changed line before and after. Returns how many lines changed.
    Lines never block Confirm.
    """
    existing = {ln.id: ln for ln in list_bill_lines(db, bill_id)}
    before = {lid: _line_dict(ln) for lid, ln in existing.items()}
    changed = 0
    next_no = max((ln.line_no for ln in existing.values()), default=0) + 1
    for row in rows:
        desc = (row.description or "").strip()[:240]
        ln = existing.get(row.line_id)
        if ln is None and not desc:
            continue
        if ln is not None and not desc:
            db.delete(ln)
            del existing[ln.id]
            changed += 1
            continue
        exp_iso, exp_raw = parse_expiry(row.expiry) if (row.expiry or "").strip() else (None, None)
        if (row.expiry or "").strip() and exp_iso is None:
            raise BillValidationError(f"Expiry '{row.expiry}' on line '{desc}' must look like MM/YY.")
        values = {
            "description": desc,
            "batch_no": (row.batch_no or "").strip().upper()[:64] or None,
            "expiry_date": exp_iso,
            "expiry_raw": exp_raw,
            "mrp_minor": parse_rupees_to_minor(row.mrp),
            "rate_minor": parse_rupees_to_minor(row.rate),
            "qty": _parse_qty(row.qty, desc),
        }
        if ln is None:
            ln = BillLine(id=new_id(), bill_id=bill_id, line_no=next_no, raw_text="", is_user_edited=True, **values)
            db.add(ln)
            existing[ln.id] = ln
            next_no += 1
            changed += 1
            continue
        same_expiry = (ln.expiry_date == values["expiry_date"]) or (
            exp_iso is None and not (row.expiry or "").strip() and ln.expiry_date is None
        )
        if same_expiry:
            values.pop("expiry_raw")  # keep the OCR's original text when the date did not change
        if any(getattr(ln, k) != v for k, v in values.items()):
            for k, v in values.items():
                setattr(ln, k, v)
            ln.is_user_edited = True
            changed += 1
    if changed:
        db.flush()
        after = {lid: _line_dict(ln) for lid, ln in existing.items()}
        touched = [lid for lid in {**before, **after} if before.get(lid) != after.get(lid)]
        record_audit(
            db,
            action="bill.lines_edit",
            entity="bill",
            entity_id=bill_id,
            staff_id=staff_id,
            device_label=device_label,
            before={"lines": [before[lid] for lid in touched if lid in before]},
            after={"changed_lines": changed, "lines": [after[lid] for lid in touched if lid in after]},
        )
    return changed


def _parse_qty(raw: str | None, desc: str) -> float | None:
    txt = (raw or "").replace(",", "").strip()
    if not txt:
        return None
    try:
        return float(txt)
    except ValueError as exc:
        raise BillValidationError(f"Quantity '{raw}' on line '{desc}' must be a number.") from exc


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


def search_bill_register(
    db: Session,
    *,
    query: str | None = None,
    status_filter: str = "all",
    supplier_id: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    month: str | None = None,
    min_total_minor: int | None = None,
    max_total_minor: int | None = None,
    paper_file_no: str | None = None,
    group_by: str = "none",
    sort_by: str = "date_desc",
    date_field: str = "entered",
) -> dict[str, Any]:
    """Slice 2 FR-VIEW-02 / FR-VIEW-03 / FR-VIEW-09 full register search, totals bar, and groupings.

    Which day a bill belongs to (date_field):
    - "entered" (default): the day it was received in the shop (received_date, else the day it was
      added). The Register and the period Summary both use this, so their counts agree.
    - "bill": the supplier's invoice date. Only the GST register uses it, as GST returns need.
    - "confirmed": the day it was confirmed.
    Totals and groups count confirmed bills only (drafts are listed, counted apart), in the ledger
    words (see ledger_service): paid_minor, credit_notes_minor, settled_minor (= paid + credit
    notes), pending_minor, plus taxable_minor and tax_minor for the GST register.
    """
    stmt = select(Bill, Supplier).outerjoin(Supplier, Bill.supplier_id == Supplier.id)

    computed_filters = {"unpaid", "part_paid", "paid", "overdue"}
    if status_filter in {"draft", "confirmed", "void"}:
        stmt = stmt.where(Bill.status == status_filter)
    elif status_filter in computed_filters:
        stmt = stmt.where(Bill.status == "confirmed")
    else:
        stmt = stmt.where(Bill.status != "void")

    if supplier_id and supplier_id.strip():
        stmt = stmt.where(Bill.supplier_id == supplier_id.strip())

    # created_at is UTC; its shop-time day (like local_date_of) so bills added after midnight IST count today.
    added_day = func.substr(func.datetime(Bill.created_at, f"{get_settings().shop_utc_offset_minutes:+d} minutes"), 1, 10)
    eff_date = func.coalesce(Bill.bill_date, added_day)
    received = func.coalesce(Bill.received_date, added_day)
    if date_field == "entered":
        # Staff think "today's bills" = bills received/added today (shop date, set when the photo
        # is added and editable on review), not the supplier's invoice date, usually days earlier.
        if date_from and date_from.strip():
            stmt = stmt.where(received >= validate_iso_date(date_from, "From date"))
        if date_to and date_to.strip():
            stmt = stmt.where(received <= validate_iso_date(date_to, "To date"))
        if month and month.strip():
            stmt = stmt.where(received.startswith(month.strip()[:7]))
    elif date_field == "confirmed":
        stamp = Bill.confirmed_at
        if month and month.strip():
            first = validate_iso_date(month.strip()[:7] + "-01", "Month")
            nxt = (date.fromisoformat(first).replace(day=28) + timedelta(days=4)).replace(day=1)
            date_from, date_to = first, (nxt - timedelta(days=1)).isoformat()
        if date_from and date_from.strip():
            start, _ = local_day_utc_bounds(validate_iso_date(date_from, "From date"))
            stmt = stmt.where(stamp >= start)
        if date_to and date_to.strip():
            _, end = local_day_utc_bounds(validate_iso_date(date_to, "To date"))
            stmt = stmt.where(stamp < end)
    else:
        if date_from and date_from.strip():
            stmt = stmt.where(eff_date >= validate_iso_date(date_from, "From date"))
        if date_to and date_to.strip():
            stmt = stmt.where(eff_date <= validate_iso_date(date_to, "To date"))
        if month and month.strip():
            stmt = stmt.where(eff_date.startswith(month.strip()[:7]))

    if min_total_minor is not None:
        stmt = stmt.where(Bill.total_minor.is_not(None), Bill.total_minor >= min_total_minor)
    if max_total_minor is not None:
        stmt = stmt.where(Bill.total_minor.is_not(None), Bill.total_minor <= max_total_minor)
    if paper_file_no and paper_file_no.strip():
        stmt = stmt.where(Bill.paper_file_no.ilike(f"%{paper_file_no.strip()}%"))

    clean_q = (query or "").strip()
    if clean_q:
        like_pat = f"%{clean_q}%"
        norm_pat = f"%{normalise_bill_no(clean_q) or clean_q.upper()}%"
        stmt = stmt.where(
            or_(
                Bill.bill_no.ilike(like_pat),
                Bill.bill_no_normalised.ilike(norm_pat),
                Bill.paper_file_no.ilike(like_pat),
                Supplier.name.ilike(like_pat),
                Supplier.gstin.ilike(like_pat),
            )
        )

    if date_field == "bill":
        stmt = stmt.order_by(eff_date.desc(), Bill.created_at.desc())
    else:
        stmt = stmt.order_by(received.desc(), Bill.created_at.desc())  # newest received on top
    raw_rows = list(db.execute(stmt).all())
    settlement_map = get_bill_settlement_map(db, bill_ids=[b.id for b, _ in raw_rows])

    entries: list[dict[str, Any]] = []
    for bill, sup in raw_rows:
        st = settlement_map.get(bill.id) or BillSettlement(bill.id, 0, 0, 0, 0, bill.due_date, False, False, bill.status)
        if status_filter in computed_filters and st.computed_status != status_filter:
            continue
        entries.append({"bill": bill, "supplier": sup, "settlement": st})

    valid_sorts = {"date_desc", "date_asc", "total_desc", "total_asc", "pending_desc", "supplier_asc"}
    clean_sort = sort_by if sort_by in valid_sorts else "date_desc"
    if clean_sort == "date_asc" and date_field == "bill":
        entries.sort(key=lambda e: (e["bill"].bill_date or e["bill"].created_at[:10], e["bill"].created_at))
    elif clean_sort == "date_asc":
        entries.reverse()
    elif clean_sort == "total_desc":
        entries.sort(key=lambda e: int(e["bill"].total_minor or -1), reverse=True)
    elif clean_sort == "total_asc":
        entries.sort(key=lambda e: int(e["bill"].total_minor or 0))
    elif clean_sort == "pending_desc":
        entries.sort(key=lambda e: int(e["settlement"].pending_minor), reverse=True)
    elif clean_sort == "supplier_asc":
        entries.sort(key=lambda e: (e["supplier"].name if e["supplier"] else "~~~").upper())

    # Money totals count confirmed bills only: a draft is not a bill yet (it may be a re-photo),
    # and a cancelled or discarded one is not owed. Drafts are still listed, and counted apart.
    counted = [e for e in entries if e["bill"].status == "confirmed"]
    totals = {
        "count": len(counted),
        "drafts": sum(1 for e in entries if e["bill"].status == "draft"),
        "billed_minor": sum(int(e["bill"].total_minor or 0) for e in counted),
        "taxable_minor": sum(int(e["bill"].taxable_minor or 0) for e in counted),
        "tax_minor": sum(int(e["bill"].tax_total_minor or 0) for e in counted),
        "paid_minor": sum(e["settlement"].paid_minor for e in counted),
        "credit_notes_minor": sum(e["settlement"].credited_minor for e in counted),
        "settled_minor": sum(e["settlement"].settled_minor for e in counted),
        "pending_minor": sum(e["settlement"].pending_minor for e in counted),
    }

    groups: list[dict[str, Any]] = []
    clean_group = group_by if group_by in {"date", "supplier", "month"} else "none"
    if clean_group != "none":
        buckets: dict[str, dict[str, Any]] = {}
        for item in entries:
            b = item["bill"]
            s = item["supplier"]
            st = item["settlement"]
            if date_field == "bill":
                bdate = b.bill_date or b.created_at[:10]
            else:
                bdate = (
                    local_date_of(b.confirmed_at) if date_field == "confirmed"
                    else b.received_date or local_date_of(b.created_at)
                ) or "-"
            if clean_group == "date":
                key = bdate
                label = bdate
            elif clean_group == "month":
                key = bdate[:7]
                label = bdate[:7]
            else:
                key = s.id if s else "_none"
                label = s.name if s else "Supplier not set"
            grp = buckets.setdefault(
                key,
                {
                    "key": key, "label": label, "count": 0, "billed_minor": 0, "paid_minor": 0,
                    "credit_notes_minor": 0, "settled_minor": 0, "pending_minor": 0,
                },
            )
            if b.status != "confirmed":
                continue
            grp["count"] += 1
            grp["billed_minor"] += int(b.total_minor or 0)
            grp["paid_minor"] += st.paid_minor
            grp["credit_notes_minor"] += st.credited_minor
            grp["settled_minor"] += st.settled_minor
            grp["pending_minor"] += st.pending_minor

        groups = list(buckets.values())
        if clean_group in {"date", "month"}:
            groups.sort(key=lambda g: g["key"], reverse=True)
        else:
            groups.sort(key=lambda g: g["label"].upper())

    return {"entries": entries, "totals": totals, "groups": groups, "group_by": clean_group, "sort_by": clean_sort}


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


def _build_ocr_draft_payload(
    parsed: ParsedBill,
    *,
    matched_supplier_id: str | None,
    engine_name: str,
    pending_apply: bool = False,
) -> dict[str, Any]:
    return {
        "extracted_at": utc_now_iso(),
        "engine": engine_name,
        "supplier_id": matched_supplier_id,
        "supplier_name": parsed.supplier_name,
        "supplier_gstin": parsed.supplier_gstin,
        "gstin_valid": parsed.gstin_valid,
        "bill_no": parsed.bill_no,
        "bill_date": parsed.bill_date,
        "subtotal_minor": parsed.subtotal_minor,
        "discount_minor": parsed.discount_minor,
        "taxable_minor": parsed.taxable_minor,
        "cgst_minor": parsed.cgst_minor,
        "sgst_minor": parsed.sgst_minor,
        "igst_minor": parsed.igst_minor,
        "tax_total_minor": parsed.tax_total_minor,
        "round_off_minor": parsed.round_off_minor,
        "total_minor": parsed.total_minor,
        "field_confidences": parsed.field_confidences,
        "warnings": parsed.warnings,
        "math_check_ok": parsed.math_check_ok,
        "matched_rule": parsed.matched_rule,
        "parser_trace": parsed.parser_trace,
        "ocr_pending_apply": pending_apply,
    }


def apply_ocr_result_to_draft(
    db: Session,
    *,
    bill_id: str,
    parsed: ParsedBill,
    raw_text: str,
    avg_confidence: float,
    matched_supplier_id: str | None,
    engine_name: str,
) -> dict[str, Any]:
    """Save OCR output + ocr_draft_json on bill, filling only untouched fields (PRD 5.2)."""
    bill = get_bill(db, bill_id)
    if bill is None:
        raise ValueError(f"Bill {bill_id} not found.")

    if bill.status != "draft":
        # OCR finished after Confirm (or Discard): money fields only change through Edit.
        # A confirmed bill that has no medicine lines yet may still receive them.
        has_lines = db.scalar(select(func.count(BillLine.id)).where(BillLine.bill_id == bill_id))
        if bill.status == "confirmed" and not has_lines:
            replace_ocr_lines(db, bill_id=bill_id, lines=parsed.lines)
        return {}
    bill.ocr_raw_text = raw_text
    bill.ocr_confidence = round(avg_confidence * 100.0, 1)

    # Refresh OCR lines, unless staff already corrected some: their work is never overwritten.
    staff_edited = db.scalar(
        select(func.count(BillLine.id)).where(BillLine.bill_id == bill_id, BillLine.is_user_edited.is_(True))
    )
    if not staff_edited:
        replace_ocr_lines(db, bill_id=bill_id, lines=parsed.lines)

    touched = set(json.loads(bill.user_touched_fields_json or "[]"))

    candidate_values: dict[str, Any] = {
        "supplier_id": matched_supplier_id,
        "bill_no": parsed.bill_no,
        "bill_date": parsed.bill_date,
        "subtotal_minor": parsed.subtotal_minor,
        "discount_minor": parsed.discount_minor,
        "taxable_minor": parsed.taxable_minor,
        "tax_total_minor": parsed.tax_total_minor,
        "round_off_minor": parsed.round_off_minor,
        "total_minor": parsed.total_minor,
    }

    pending_apply = False
    if bill.status == "draft":
        for field_name, val in candidate_values.items():
            if val is None:
                continue
            if field_name in touched:
                if getattr(bill, field_name) != val:
                    pending_apply = True
                continue
            setattr(bill, field_name, val)

        bill.bill_no_normalised = normalise_bill_no(bill.bill_no)
        tax_breakdown = {
            k: v
            for k, v in (
                ("cgst_minor", parsed.cgst_minor),
                ("sgst_minor", parsed.sgst_minor),
                ("igst_minor", parsed.igst_minor),
            )
            if v is not None
        }
        if tax_breakdown:
            bill.tax_breakdown_json = json.dumps(tax_breakdown)

    payload = _build_ocr_draft_payload(
        parsed,
        matched_supplier_id=matched_supplier_id,
        engine_name=engine_name,
        pending_apply=pending_apply,
    )
    bill.ocr_draft_json = json.dumps(payload, ensure_ascii=False)
    bill.updated_at = utc_now_iso()
    db.flush()
    return payload


def mark_ocr_failed_on_draft(db: Session, *, bill_id: str, error_message: str) -> None:
    """Record a non-blocking failure banner inside ocr_draft_json when all pages fail."""
    bill = get_bill(db, bill_id)
    if bill is None:
        return
    existing = json.loads(bill.ocr_draft_json) if bill.ocr_draft_json else {}
    existing["ocr_failed"] = True
    existing["ocr_error"] = error_message[:300]
    existing["ocr_pending_apply"] = False
    bill.ocr_draft_json = json.dumps(existing, ensure_ascii=False)
    bill.updated_at = utc_now_iso()
    db.flush()


def apply_saved_ocr_draft_fields(
    db: Session,
    *,
    bill_id: str,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> Bill:
    """Explicitly overwrite user-edited draft fields with latest OCR extraction (PRD 5.2)."""
    bill = get_bill(db, bill_id)
    if bill is None:
        raise BillValidationError("Bill not found.")
    if bill.status != "draft":
        raise BillValidationError("Can only apply OCR fields to a draft bill.")
    if not bill.ocr_draft_json:
        return bill

    draft = json.loads(bill.ocr_draft_json)
    for field_name in (
        "supplier_id",
        "bill_no",
        "bill_date",
        "subtotal_minor",
        "discount_minor",
        "taxable_minor",
        "tax_total_minor",
        "round_off_minor",
        "total_minor",
    ):
        val = draft.get(field_name)
        if val is not None:
            setattr(bill, field_name, val)

    bill.bill_no_normalised = normalise_bill_no(bill.bill_no)
    draft["ocr_pending_apply"] = False
    bill.ocr_draft_json = json.dumps(draft, ensure_ascii=False)
    bill.user_touched_fields_json = "[]"
    bill.updated_at = utc_now_iso()
    db.flush()

    record_audit(
        db,
        action="bill.apply_ocr_draft",
        entity="bill",
        entity_id=bill.id,
        staff_id=staff_id,
        device_label=device_label,
    )
    return bill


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
        raise BillValidationError("Please choose or add a supplier before confirming.")
    if not form_data.bill_no or not form_data.bill_no.strip():
        raise BillValidationError("Bill number is required.")
    validate_iso_date(form_data.bill_date, "Bill date")
    if form_data.received_date:
        validate_iso_date(form_data.received_date, "Received date")
    if form_data.due_date:
        validate_iso_date(form_data.due_date, "Due date")
    if form_data.total_minor is None or form_data.total_minor < 0:
        raise BillValidationError("Total amount must be non-negative.")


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
        raise BillValidationError("Bill not found.")
    if bill.status != "draft":
        raise BillValidationError("Only draft bills can be edited directly. Use Edit on confirmed bills.")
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
        raise BillValidationError("Bill not found.")
    if bill.status == "confirmed":
        raise AlreadyConfirmedError("This bill was already confirmed. Nothing was changed.")
    if bill.status == "void":
        raise BillValidationError("Void bills cannot be confirmed.")
    _check_bill_version(db, bill, expected_version)

    _validate_confirm_fields(db, form_data)
    if lines is not None:
        save_bill_lines(db, bill_id=bill.id, rows=lines, staff_id=staff_id, device_label=device_label)

    clean_override_reason = (duplicate_override_reason or "").strip() or None
    if is_duplicate_override:
        if not clean_override_reason:
            raise BillValidationError("Please enter a reason to confirm a duplicate bill.")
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
        raise BillValidationError("Bill not found.")
    if bill.status != "confirmed":
        raise BillValidationError("Only confirmed bills can be edited here.")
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
        raise BillValidationError("Please enter a reason to save a duplicate bill.")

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
        raise BillValidationError("Bill not found.")
    if bill.status != "draft":
        raise BillValidationError("Only a draft can be discarded. Use Void for a confirmed bill.")
    # A reopened bill was confirmed before: it needs Void (PIN and reason), not Discard.
    if db.scalar(select(BillRevision.id).where(BillRevision.bill_id == bill.id).limit(1)):
        raise BillValidationError("This bill was confirmed before. Confirm it again, then use Void with a reason.")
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
        raise BillValidationError("Please provide a reason before voiding a bill.")

    bill = get_bill(db, bill_id)
    if bill is None:
        raise BillValidationError("Bill not found.")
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
        raise BillValidationError("Bill not found.")
    if bill.status != "confirmed":
        raise BillValidationError("Only confirmed bills can be reopened as draft.")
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


def list_confirmed_bills_with_ocr_drafts(db: Session) -> list[tuple[Bill, Supplier | None]]:
    """Return confirmed bills that have saved OCR draft payloads paired with their supplier."""
    stmt = (
        select(Bill, Supplier)
        .outerjoin(Supplier, Bill.supplier_id == Supplier.id)
        .where(Bill.status == "confirmed", Bill.ocr_draft_json.is_not(None))
        .order_by(Bill.confirmed_at.desc(), Bill.id.desc())
    )
    return [(bill, supplier) for bill, supplier in db.execute(stmt).all()]


def replace_ocr_lines(db: Session, *, bill_id: str, lines: list) -> None:
    """Replace a bill's OCR lines with freshly parsed ones (caller checks no line is staff-edited)."""
    db.query(BillLine).filter(BillLine.bill_id == bill_id).delete()
    for line in lines:
        db.add(
            BillLine(
                id=new_id(),
                bill_id=bill_id,
                line_no=line.line_no,
                raw_text=line.raw_text,
                description=line.description,
                pack_text=line.pack_text,
                hsn=line.hsn,
                batch_no=line.batch_no,
                expiry_date=line.expiry_date,
                expiry_raw=line.expiry_raw,
                qty=line.qty,
                free_qty=line.free_qty,
                mrp_minor=line.mrp_minor,
                rate_minor=line.rate_minor,
                tax_pct_bps=line.tax_pct_bps,
                amount_minor=line.amount_minor,
                parse_confidence=line.parse_confidence,
            )
        )
    db.flush()
