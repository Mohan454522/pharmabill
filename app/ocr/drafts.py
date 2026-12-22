"""Put an OCR reading on a draft bill: fill only fields staff did not touch, keep the reading for 'Use OCR values'."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.bills.lines import replace_ocr_lines
from app.bills.medicines import sync_bill_medicines
from app.bills.models import Bill, BillLine
from app.bills.service import get_bill, normalise_bill_no
from app.core.audit import record_audit
from app.core.errors import InputError
from app.core.ids import utc_now_iso
from app.ocr.parser import ParsedBill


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
    """Save OCR output + ocr_draft_json on bill, filling only untouched fields."""
    bill = get_bill(db, bill_id)
    if bill is None:
        raise ValueError(f"Bill {bill_id} not found.")

    if bill.status != "draft":
        # OCR finished after Confirm (or Discard): money fields only change through Edit.
        # A confirmed bill that has no medicine lines yet may still receive them.
        has_lines = db.scalar(select(func.count(BillLine.id)).where(BillLine.bill_id == bill_id))
        if bill.status == "confirmed" and not has_lines:
            replace_ocr_lines(db, bill_id=bill_id, lines=parsed.lines)
            sync_bill_medicines(db, bill)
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
    """Explicitly overwrite user-edited draft fields with latest OCR extraction."""
    bill = get_bill(db, bill_id)
    if bill is None:
        raise InputError("Bill not found.")
    if bill.status != "draft":
        raise InputError("Can only apply OCR fields to a draft bill.")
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
