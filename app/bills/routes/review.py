"""One bill's page: pages (add, remove, rotate, move), OCR status and values, supplier added or edited from the bill."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.bills.drafts import find_already_entered, next_draft
from app.bills.lines import NEW_LINE, LineInput, list_bill_lines
from app.bills.medicines import line_notes, medicine_names
from app.bills.routes.add import _map_upload_error
from app.bills.service import (
    check_business_key_duplicate,
    compute_total_mismatch,
    get_bill,
    list_bill_revisions,
)
from app.capture.image_ops import UnsupportedFileError
from app.capture.service import (
    get_active_document,
    get_document_preview_paths,
    get_storage,
    has_hash_duplicates_for_bill,
    list_active_documents,
    move_bill_document,
    rotate_bill_document,
    soft_delete_document,
    store_uploaded_file,
)
from app.core.db import get_db
from app.core.i18n import t
from app.core.ids import new_id
from app.core.money import fmt_rupees
from app.ocr.drafts import apply_saved_ocr_draft_fields
from app.ocr.worker import enqueue_bill_ocr, get_bill_ocr_status, get_ocr_worker
from app.payments.settlement import get_bill_settlement_map
from app.people.service import get_staff_by_id
from app.suppliers.service import create_supplier, list_suppliers, update_supplier
from app.web.deps import (
    build_base_context,
    extract_device_label,
    get_current_staff,
    guard_staff,
    rupees,
    templates,
)


router = APIRouter()


def _build_bill_pages_view(db: Session, bill_id: str) -> list[dict[str, Any]]:
    docs = list_active_documents(db, bill_id)
    storage = get_storage()
    pages_view: list[dict[str, Any]] = []
    display_idx = 1
    for doc in docs:
        preview_paths = get_document_preview_paths(doc, storage)
        if not preview_paths:
            pages_view.append(
                {
                    "doc_id": doc.id,
                    "doc_page_no": doc.page_no,
                    "pdf_page_index": 1,
                    "display_no": display_idx,
                    "rotation_deg": doc.rotation_deg,
                    "preview_url": f"/documents/{doc.id}/preview?page=1&rot={doc.rotation_deg}",
                    "original_url": f"/documents/{doc.id}/original",
                    "mime": doc.mime,
                }
            )
            display_idx += 1
        else:
            for p_idx in range(1, len(preview_paths) + 1):
                pages_view.append(
                    {
                        "doc_id": doc.id,
                        "doc_page_no": doc.page_no,
                        "pdf_page_index": p_idx,
                        "display_no": display_idx,
                        "rotation_deg": doc.rotation_deg,
                        "preview_url": f"/documents/{doc.id}/preview?page={p_idx}&rot={doc.rotation_deg}",
                        "original_url": f"/documents/{doc.id}/original",
                        "mime": doc.mime,
                    }
                )
                display_idx += 1
    return pages_view


def _parse_ocr_draft(bill) -> dict[str, Any]:
    if not bill.ocr_draft_json:
        return {}
    try:
        return json.loads(bill.ocr_draft_json)
    except json.JSONDecodeError:
        return {}


def _compute_review_warnings(db: Session, bill) -> dict[str, Any]:
    biz_dup = check_business_key_duplicate(
        db,
        bill_id=bill.id,
        supplier_id=bill.supplier_id,
        bill_no=bill.bill_no,
        bill_date=bill.bill_date,
    )
    mismatch, diff_minor = compute_total_mismatch(
        db,
        taxable_minor=bill.taxable_minor,
        tax_total_minor=bill.tax_total_minor,
        round_off_minor=bill.round_off_minor,
        total_minor=bill.total_minor,
    )
    diff_str = rupees(abs(diff_minor)) if diff_minor is not None else ""
    return {
        "biz_dup": biz_dup,
        "biz_dup_url": f"/bills/{biz_dup.id}" if biz_dup else "",
        "biz_dup_message": t("review.dup_business_warning") if biz_dup else "",
        "total_mismatch": mismatch,
        "total_mismatch_diff": diff_str,
        "total_mismatch_message": t("review.total_mismatch_badge", diff=diff_str) if mismatch else "",
    }


def _format_revisions_view(db: Session, bill_id: str) -> list[dict[str, Any]]:
    revisions_raw = list_bill_revisions(db, bill_id)
    out: list[dict[str, Any]] = []
    for rev, staff_name in revisions_raw:
        try:
            snap = json.loads(rev.snapshot_json or "{}")
        except json.JSONDecodeError:
            snap = {}
        out.append(
            {
                "revision_no": rev.revision_no,
                "changed_at": rev.changed_at,
                "changed_by": staff_name or "-",
                "reason": rev.reason or "-",
                "prev_status": snap.get("status", "-"),
                "prev_bill_no": snap.get("bill_no") or "-",
                "prev_bill_date": snap.get("bill_date") or "-",
                "prev_total_minor": snap.get("total_minor"),
            }
        )
    return out


def _build_review_context(
    request: Request,
    db: Session,
    staff,
    bill,
    *,
    error: str | None = None,
    banner: str | None = None,
    edit_mode: bool = False,
    duplicate_error_bill_id: str | None = None,
    form_override: dict[str, str] | None = None,
    edit_reason: str = "",
    typed_lines: list[LineInput] | None = None,
) -> dict[str, Any]:
    ctx = build_base_context(request, db, staff)
    ocr_draft = _parse_ocr_draft(bill)
    ocr_status = get_bill_ocr_status(db, bill.id)
    pages_view = _build_bill_pages_view(db, bill.id)
    suppliers = list_suppliers(db)
    lines: list[Any] = list(list_bill_lines(db, bill.id))
    known_ids = {ln.id for ln in lines} | {NEW_LINE}
    if typed_lines is not None and all(r.line_id in known_ids for r in typed_lines):
        # Re-showing the form after an error: keep exactly what staff typed (it was rolled back).
        lines = [
            SimpleNamespace(
                id=r.line_id, description=r.description, batch_no=r.batch_no, raw_text="", is_user_edited=True,
                expiry_text=r.expiry, mrp_text=r.mrp, rate_text=r.rate, qty_text=r.qty,
            )
            for r in typed_lines
            if r.line_id != NEW_LINE or any((r.description, r.batch_no, r.expiry, r.mrp, r.rate, r.qty))
        ]
    hash_dups = has_hash_duplicates_for_bill(db, bill.id)
    warnings_info = _compute_review_warnings(db, bill)
    confirmed_staff = get_staff_by_id(db, bill.confirmed_by) if bill.confirmed_by else None
    current_supplier = next((s for s in suppliers if s.id == bill.supplier_id), None)
    revisions = _format_revisions_view(db, bill.id) if bill.status != "draft" else []
    settlement = get_bill_settlement_map(db, bill_ids=[bill.id]).get(bill.id) if bill.status == "confirmed" else None

    checking = bill.status == "draft" or edit_mode
    default_form = {
        "supplier_id": bill.supplier_id or "",
        "bill_no": bill.bill_no or "",
        "bill_date": bill.bill_date or "",
        "received_date": bill.received_date or "",
        "due_date": bill.due_date or "",
        "paper_file_no": bill.paper_file_no or "",
        "subtotal_rupees": fmt_rupees(bill.subtotal_minor),
        "discount_rupees": fmt_rupees(bill.discount_minor),
        "taxable_rupees": fmt_rupees(bill.taxable_minor),
        "tax_total_rupees": fmt_rupees(bill.tax_total_minor),
        "round_off_rupees": fmt_rupees(bill.round_off_minor),
        "total_rupees": fmt_rupees(bill.total_minor),
    }
    if form_override:
        default_form.update(form_override)

    ctx.update(
        {
            "bill": bill,
            "form_values": default_form,
            "edit_mode": bool(edit_mode and bill.status == "confirmed"),
            "edit_reason": edit_reason,
            "duplicate_error_bill_id": duplicate_error_bill_id,
            "suppliers": suppliers,
            "current_supplier": current_supplier,
            "confirmed_staff_name": confirmed_staff.name if confirmed_staff else None,
            "settlement": settlement,
            "pages_view": pages_view,
            "active_docs": list_active_documents(db, bill.id),
            "lines": lines,
            "notes": line_notes(db, bill.id, lines) if checking else {},
            "medicine_names": medicine_names(db) if checking else [],
            "revisions": revisions,
            "ocr_draft": ocr_draft,
            "field_confidences": ocr_draft.get("field_confidences", {}),
            "ocr_status": ocr_status,
            "hash_dups": hash_dups,
            "biz_dup": warnings_info["biz_dup"],
            "entered_as": find_already_entered(db, bill),
            "total_mismatch": warnings_info["total_mismatch"],
            "total_mismatch_diff": warnings_info["total_mismatch_diff"],
            "request_id": new_id(),
            "error": error,
            "banner": banner,
        }
    )
    return ctx


@router.post("/bills/{bill_id}/pages")
def add_pages_to_bill(
    bill_id: str,
    request: Request,
    files: list[UploadFile] = File(default=[]),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """Add more pages to a draft bill from its review screen, then read them."""
    guard = guard_staff(db, staff)
    if guard:
        return guard

    bill = get_bill(db, bill_id)
    if bill is None:
        raise HTTPException(status_code=404, detail=t("errors.bill_not_found"))
    redirect_target = f"/bills/{bill.id}"
    is_ajax = request.headers.get("x-pharmabill-ajax") == "1"
    valid_files = [f for f in files if f.filename]
    if bill.status != "draft" or not valid_files:
        return JSONResponse({"redirect_url": redirect_target}) if is_ajax else RedirectResponse(
            url=redirect_target, status_code=status.HTTP_303_SEE_OTHER
        )

    device_label = extract_device_label(request)
    added_doc_ids: list[str] = []
    try:
        for upload in valid_files:
            doc, _is_dup = store_uploaded_file(
                db,
                filename=upload.filename or "page.jpg",
                content=upload.file.read(),
                bill_id=bill.id,
                source_channel="file_upload",
                device_label=device_label,
                staff_id=staff.id,
            )
            added_doc_ids.append(doc.id)
        enqueue_bill_ocr(db, bill_id=bill.id, document_ids=added_doc_ids)
    except (UnsupportedFileError, ValueError) as exc:
        db.rollback()
        err_msg = _map_upload_error(exc)
        if is_ajax:
            return JSONResponse({"error": err_msg}, status_code=status.HTTP_400_BAD_REQUEST)
        ctx = _build_review_context(request, db, staff, bill, error=err_msg)
        return templates.TemplateResponse(
            request=request, name="bill_review.html", context=ctx, status_code=status.HTTP_400_BAD_REQUEST
        )

    db.commit()
    get_ocr_worker().notify()
    if is_ajax:
        return JSONResponse({"redirect_url": redirect_target})
    return RedirectResponse(url=redirect_target, status_code=status.HTTP_303_SEE_OTHER)


@router.post("/bills/{bill_id}/pages/{doc_id}/delete")
def delete_bill_page(
    bill_id: str,
    doc_id: str,
    request: Request,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard

    bill = get_bill(db, bill_id)
    if bill is None or bill.status != "draft":
        return RedirectResponse(url=f"/bills/{bill_id}", status_code=status.HTTP_303_SEE_OTHER)

    doc = get_active_document(db, doc_id)
    if doc is not None and doc.bill_id == bill_id:
        soft_delete_document(
            db,
            doc_id=doc_id,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()

    return RedirectResponse(url=f"/bills/{bill_id}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/bills/{bill_id}/pages/{doc_id}/rotate")
def rotate_bill_page_route(
    bill_id: str,
    doc_id: str,
    request: Request,
    angle_deg: int = Form(default=90),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """Rotate derived preview + working copy while original stays unchanged."""
    guard = guard_staff(db, staff)
    if guard:
        return guard

    bill = get_bill(db, bill_id)
    if bill is None or bill.status != "draft":
        return RedirectResponse(url=f"/bills/{bill_id}", status_code=status.HTTP_303_SEE_OTHER)

    try:
        rotate_bill_document(
            db,
            bill_id=bill_id,
            doc_id=doc_id,
            angle_deg=angle_deg,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        ctx = _build_review_context(request, db, staff, bill, error=str(exc))
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=400)

    return RedirectResponse(url=f"/bills/{bill_id}?banner=rotated", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/bills/{bill_id}/pages/{doc_id}/move")
def move_bill_page_route(
    bill_id: str,
    doc_id: str,
    request: Request,
    direction: str = Form(...),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """Move page left/right within a multi-page draft bill."""
    guard = guard_staff(db, staff)
    if guard:
        return guard

    bill = get_bill(db, bill_id)
    if bill is None or bill.status != "draft":
        return RedirectResponse(url=f"/bills/{bill_id}", status_code=status.HTTP_303_SEE_OTHER)

    try:
        move_bill_document(
            db,
            bill_id=bill_id,
            doc_id=doc_id,
            direction=direction,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        ctx = _build_review_context(request, db, staff, bill, error=str(exc))
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=400)

    return RedirectResponse(url=f"/bills/{bill_id}?banner=reordered", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/bills/{bill_id}", response_class=HTMLResponse)
def bill_review_page(
    bill_id: str,
    request: Request,
    banner: str | None = None,
    prev: str = Query(default=""),
    moved_minor: int = Query(default=0, ge=0),
    edit: int = Query(default=0),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard

    bill = get_bill(db, bill_id)
    if bill is None:
        raise HTTPException(status_code=404, detail=t("errors.bill_not_found"))

    banner_map = {
        "saved": t("review.draft_saved_banner"),
        "confirmed": t("review.confirmed_banner"),
        "reopened": t("review.reopened_banner"),
        "edited": t("review.edited_banner"),
        "voided": t("review.void_banner"),
        "rotated": t("review.rotated_banner"),
        "reordered": t("review.reordered_banner"),
        "same_photo": t("review.same_photo_banner"),
        "all_done": t("review.all_done_banner"),
        "discarded_next": t("review.discarded_next_banner"),
        "already_confirmed": t("review.already_confirmed_banner"),
    }
    nxt, waiting = next_draft(db, exclude_id=bill.id)
    if banner == "next":
        banner_map["next"] = t("review.next_banner", left=waiting + (1 if bill.status == "draft" else 0))
    banner_text = banner_map.get(banner or "")
    moved_warning = (
        t("review.moved_on_account_banner", amount=rupees(moved_minor))
        if moved_minor > 0
        else None
    )

    ctx = _build_review_context(
        request,
        db,
        staff,
        bill,
        banner=banner_text,
        edit_mode=(edit == 1 and bill.status == "confirmed"),
    )
    ctx["moved_warning"] = moved_warning
    ctx["next_draft_id"] = nxt.id if nxt is not None else None
    ctx["drafts_waiting"] = waiting
    ctx["prev_bill_id"] = prev if banner == "next" and prev and get_bill(db, prev) is not None else None
    return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx)


@router.get("/bills/{bill_id}/ocr-status")
def bill_ocr_status_json(
    bill_id: str,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> JSONResponse:
    if not staff:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    st = get_bill_ocr_status(db, bill_id)
    return JSONResponse(st)


@router.get("/bills/{bill_id}/ocr-data")
def bill_ocr_data_json(
    bill_id: str,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> JSONResponse:
    if not staff:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    bill = get_bill(db, bill_id)
    if bill is None:
        return JSONResponse({"error": "not_found"}, status_code=404)
    draft = _parse_ocr_draft(bill)
    st = get_bill_ocr_status(db, bill_id)
    lines = list_bill_lines(db, bill.id)
    warnings_info = _compute_review_warnings(db, bill)
    return JSONResponse(
        {
            "status": st,
            "bill": {
                "supplier_id": bill.supplier_id or "",
                "bill_no": bill.bill_no or "",
                "bill_date": bill.bill_date or "",
                "subtotal_rupees": fmt_rupees(bill.subtotal_minor),
                "discount_rupees": fmt_rupees(bill.discount_minor),
                "taxable_rupees": fmt_rupees(bill.taxable_minor),
                "tax_total_rupees": fmt_rupees(bill.tax_total_minor),
                "round_off_rupees": fmt_rupees(bill.round_off_minor),
                "total_rupees": fmt_rupees(bill.total_minor),
                "ocr_raw_text": bill.ocr_raw_text or "",
            },
            "line_count": len(lines),
            "lines_html": templates.env.get_template("_lines_table.html").render(
                lines=lines, editable=True, notes=line_notes(db, bill.id, lines)),
            "warnings": {
                "total_mismatch": warnings_info["total_mismatch"],
                "total_mismatch_message": warnings_info["total_mismatch_message"],
                "biz_dup_url": warnings_info["biz_dup_url"],
                "biz_dup_message": warnings_info["biz_dup_message"],
                "has_taxable": bill.taxable_minor is not None,
            },
            "ocr_draft": draft,
        }
    )


@router.post("/bills/{bill_id}/rerun-ocr")
def rerun_bill_ocr(
    bill_id: str,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    bill = get_bill(db, bill_id)
    if bill is None or bill.status != "draft":
        return RedirectResponse(url=f"/bills/{bill_id}", status_code=status.HTTP_303_SEE_OTHER)

    enqueue_bill_ocr(db, bill_id=bill.id)
    db.commit()
    get_ocr_worker().notify()
    return RedirectResponse(url=f"/bills/{bill.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/bills/{bill_id}/apply-ocr")
def apply_ocr_fields_route(
    bill_id: str,
    request: Request,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    apply_saved_ocr_draft_fields(
        db,
        bill_id=bill_id,
        staff_id=staff.id,
        device_label=extract_device_label(request),
    )
    db.commit()
    return RedirectResponse(url=f"/bills/{bill_id}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/bills/{bill_id}/suppliers/inline")
def add_inline_supplier(
    bill_id: str,
    request: Request,
    name: str = Form(...),
    gstin: str | None = Form(default=None),
    phone: str | None = Form(default=None),
    credit_days: str = Form(default=""),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    if not staff:
        raise HTTPException(status_code=401, detail="Staff selection required.")

    is_json = "application/json" in request.headers.get("accept", "").lower()
    try:
        supplier = create_supplier(
            db,
            name=name,
            gstin=gstin,
            phone=phone,
            credit_days=int(credit_days) if credit_days.strip().isdigit() else None,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        bill = get_bill(db, bill_id)
        if bill is not None and bill.status == "draft":
            bill.supplier_id = supplier.id
        db.commit()
    except ValueError as exc:
        db.rollback()
        if is_json:
            return JSONResponse({"error": str(exc)}, status_code=400)
        bill = get_bill(db, bill_id)
        if bill is None:
            raise HTTPException(status_code=404, detail="Bill not found.")
        ctx = _build_review_context(request, db, staff, bill, error=str(exc))
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=400)

    if is_json:
        return JSONResponse(
            {
                "id": supplier.id,
                "name": supplier.name,
                "gstin": supplier.gstin,
                "phone": supplier.phone,
                "credit_days": supplier.credit_days,
            }
        )
    return RedirectResponse(url=f"/bills/{bill_id}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/bills/{bill_id}/suppliers/inline-edit")
def edit_inline_supplier(
    bill_id: str,
    request: Request,
    supplier_id: str = Form(...),
    name: str = Form(...),
    gstin: str | None = Form(default=None),
    phone: str | None = Form(default=None),
    credit_days: int = Form(default=0),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    if not staff:
        raise HTTPException(status_code=401, detail="Staff selection required.")

    is_json = "application/json" in request.headers.get("accept", "").lower()
    try:
        supplier = update_supplier(
            db,
            supplier_id=supplier_id,
            name=name,
            gstin=gstin,
            phone=phone,
            credit_days=credit_days,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        bill = get_bill(db, bill_id)
        if bill is not None and bill.status == "draft":
            bill.supplier_id = supplier.id
        db.commit()
    except ValueError as exc:
        db.rollback()
        if is_json:
            return JSONResponse({"error": str(exc)}, status_code=400)
        bill = get_bill(db, bill_id)
        if bill is None:
            raise HTTPException(status_code=404, detail="Bill not found.")
        ctx = _build_review_context(request, db, staff, bill, error=str(exc))
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=400)

    if is_json:
        return JSONResponse(
            {
                "id": supplier.id,
                "name": supplier.name,
                "gstin": supplier.gstin,
                "phone": supplier.phone,
                "credit_days": supplier.credit_days,
            }
        )
    return RedirectResponse(url=f"/bills/{bill_id}", status_code=status.HTTP_303_SEE_OTHER)
