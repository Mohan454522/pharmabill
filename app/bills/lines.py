"""A bill's medicine lines: list, save staff corrections (audited), replace with a fresh OCR reading."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bills.medicines import find_medicine, known_medicines
from app.bills.models import BillLine
from app.core.audit import record_audit
from app.core.errors import InputError
from app.core.ids import new_id, parse_expiry
from app.core.keys import medicine_key
from app.core.money import parse_rupees_to_minor


def list_bill_lines(db: Session, bill_id: str) -> list[BillLine]:
    """Return best-effort parsed line items for bill_id ordered by line_no."""
    stmt = select(BillLine).where(BillLine.bill_id == bill_id).order_by(BillLine.line_no.asc())
    return list(db.scalars(stmt).all())


def line_dict(ln: BillLine) -> dict[str, Any]:
    """Every saved field of a line, so history can show it and a revision can put it back."""
    return {c.key: getattr(ln, c.key) for c in BillLine.__table__.columns if c.key != "bill_id"}


NEW_LINE = "new"  # line_id of a row staff added on the page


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
    if any(row.line_id not in existing and row.line_id != NEW_LINE for row in rows):
        # "Read again" on another device replaced the lines: saving these too would list every medicine twice.
        raise InputError("The medicine lines were read again while this page was open. Check them and save again.")
    before = {lid: line_dict(ln) for lid, ln in existing.items()}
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
        exp_iso, exp_raw = parse_expiry(row.expiry)
        if (row.expiry or "").strip() and exp_iso is None:
            raise InputError(f"Expiry '{row.expiry}' on line '{desc}' must look like MM/YY.")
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
        if ln.description != desc:
            ln.name_changed = True
        if any(getattr(ln, k) != v for k, v in values.items()):
            for k, v in values.items():
                setattr(ln, k, v)
            ln.is_user_edited = True
            changed += 1
    if changed:
        db.flush()
        after = {lid: line_dict(ln) for lid, ln in existing.items()}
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
        raise InputError(f"Quantity '{raw}' on line '{desc}' must be a number.") from exc


def replace_ocr_lines(db: Session, *, bill_id: str, lines: list) -> None:
    """Replace a bill's OCR lines with freshly parsed ones (caller checks no line is staff-edited).

    A name the medicine list knows is written the list's way; read_name keeps what the photo gave.
    """
    known = known_medicines(db)
    db.query(BillLine).filter(BillLine.bill_id == bill_id).delete()
    for line in lines:
        med = find_medicine(known, medicine_key(line.description))
        db.add(
            BillLine(
                id=new_id(),
                bill_id=bill_id,
                line_no=line.line_no,
                raw_text=line.raw_text,
                description=med.name if med and not med.hidden else line.description,
                read_name=line.description,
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
