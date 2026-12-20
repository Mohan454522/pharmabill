"""Slice 1A Capture, Drafts, Review & Confirm, Reopen as Draft, and Bill Register routes."""

from __future__ import annotations

import hashlib
import json
import logging
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlencode

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.capture.image_ops import UnsupportedFileError, detect_mime_from_bytes
from app.capture.service import (
    find_duplicate_by_sha256,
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
from app.core.config import get_settings
from app.core.db import get_db
from app.core.i18n import t
from app.core.ids import local_date_of, new_id
from app.ledger.bill_service import (
    AlreadyConfirmedError,
    BillValidationError,
    DuplicateBillError,
    LineInput,
    VersionConflictError,
    apply_saved_ocr_draft_fields,
    check_business_key_duplicate,
    compute_total_mismatch,
    confirm_bill,
    create_draft_bill,
    discard_draft,
    edit_confirmed_bill,
    find_already_entered,
    format_minor_rupees,
    get_bill,
    list_bill_lines,
    list_bill_revisions,
    list_drafts,
    next_draft,
    parse_rupees_to_minor,
    reopen_bill_as_draft,
    save_bill_lines,
    save_draft_bill,
    search_bill_register,
    void_bill,
)
from app.ledger.ledger_service import get_bill_settlement_map
from app.ledger.medicine_service import SEARCH_MODES, medicine_list, search_lines
from app.ledger.pdf_export import render_bill_register_pdf_bytes
from app.ledger.schemas import BillUpdateInput
from app.ledger.settings_service import get_shop_name
from app.ledger.staff_service import get_staff_by_id
from app.ledger.supplier_service import create_supplier, list_suppliers, update_supplier
from app.ocr.worker import enqueue_bill_ocr, get_bill_ocr_status, get_ocr_worker
from app.web.deps import (
    build_base_context,
    extract_device_label,
    get_current_staff,
    resolve_date_preset,
    rupees,
    templates,
)
from app.web.deps import (
    guard_staff as _guard_staff,
)

router = APIRouter()
logger = logging.getLogger("pharmabill")


def _map_upload_error(exc: Exception) -> str:
    msg = str(exc)
    if "HEIC_UNSUPPORTED" in msg:
        return t("errors.heic_unsupported")
    if "UNSUPPORTED_FILE_TYPE" in msg:
        return t("errors.unsupported_file_type")
    if "exceeds" in msg:
        return t("errors.file_too_large")
    return msg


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


def _ocr_label(st: dict[str, Any]) -> str:
    """Reading chip on a draft card: Waiting / Reading 2 of 3 / Read / Could not read."""
    return t(f"drafts.status_{st['state']}", done=st["done_pages"], total=st["total_pages"])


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
    if typed_lines is not None:
        # Re-showing the form after an error: keep exactly what staff typed (it was rolled back).
        lines = [
            SimpleNamespace(
                id=r.line_id, description=r.description, batch_no=r.batch_no, raw_text="", is_user_edited=True,
                expiry_text=r.expiry, mrp_text=r.mrp, rate_text=r.rate, qty_text=r.qty,
            )
            for r in typed_lines
            if r.line_id != "new" or any((r.description, r.batch_no, r.expiry, r.mrp, r.rate, r.qty))
        ]
    hash_dups = has_hash_duplicates_for_bill(db, bill.id)
    warnings_info = _compute_review_warnings(db, bill)
    confirmed_staff = get_staff_by_id(db, bill.confirmed_by) if bill.confirmed_by else None
    current_supplier = next((s for s in suppliers if s.id == bill.supplier_id), None)
    revisions = _format_revisions_view(db, bill.id) if bill.status != "draft" else []
    settlement = get_bill_settlement_map(db, bill_ids=[bill.id]).get(bill.id) if bill.status == "confirmed" else None

    default_form = {
        "supplier_id": bill.supplier_id or "",
        "bill_no": bill.bill_no or "",
        "bill_date": bill.bill_date or "",
        "received_date": bill.received_date or "",
        "due_date": bill.due_date or "",
        "paper_file_no": bill.paper_file_no or "",
        "subtotal_rupees": format_minor_rupees(bill.subtotal_minor),
        "discount_rupees": format_minor_rupees(bill.discount_minor),
        "taxable_rupees": format_minor_rupees(bill.taxable_minor),
        "tax_total_rupees": format_minor_rupees(bill.tax_total_minor),
        "round_off_rupees": format_minor_rupees(bill.round_off_minor),
        "total_rupees": format_minor_rupees(bill.total_minor),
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


def _lines_from_form(*cols: list[str]) -> list[LineInput]:
    """Zip the repeated line_* form fields into rows (the table posts one value per row)."""
    n = len(cols[0])
    padded = [list(c) + [""] * (n - len(c)) for c in cols]
    return [LineInput(*(c[i] for c in padded)) for i in range(n)]


def _form_to_bill_update(
    *,
    supplier_id: str | None,
    bill_no: str | None,
    bill_date: str | None,
    received_date: str | None,
    due_date: str | None,
    paper_file_no: str | None,
    subtotal_rupees: str | None,
    discount_rupees: str | None,
    taxable_rupees: str | None,
    tax_total_rupees: str | None,
    round_off_rupees: str | None,
    total_rupees: str | None,
    touched_fields_csv: str | None,
) -> BillUpdateInput:
    touched = [x.strip() for x in (touched_fields_csv or "").split(",") if x.strip()]
    return BillUpdateInput(
        supplier_id=supplier_id,
        bill_no=bill_no,
        bill_date=bill_date,
        received_date=received_date,
        due_date=due_date,
        paper_file_no=paper_file_no,
        subtotal_minor=parse_rupees_to_minor(subtotal_rupees),
        discount_minor=parse_rupees_to_minor(discount_rupees),
        taxable_minor=parse_rupees_to_minor(taxable_rupees),
        tax_total_minor=parse_rupees_to_minor(tax_total_rupees),
        round_off_minor=parse_rupees_to_minor(round_off_rupees),
        total_minor=parse_rupees_to_minor(total_rupees),
        touched_fields=touched,
    )


# ---------------------------------------------------------------------------
# Capture: Add Bill and add pages
# ---------------------------------------------------------------------------


@router.get("/bills/new", response_class=HTMLResponse)
def add_bill_page(
    request: Request,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = _guard_staff(db, staff)
    if guard:
        return guard
    ctx = build_base_context(request, db, staff)
    ctx["error"] = None
    return templates.TemplateResponse(request=request, name="bill_new.html", context=ctx)


@router.post("/bills/manual")
def create_manual_bill(
    request: Request,
    paper_file_no: str | None = Form(default=None),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = _guard_staff(db, staff)
    if guard:
        return guard

    device_label = extract_device_label(request)
    bill = create_draft_bill(
        db,
        paper_file_no=paper_file_no,
        staff_id=staff.id,
        device_label=device_label,
        source_channel="manual",
    )
    db.commit()
    return RedirectResponse(url=f"/bills/{bill.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/bills/new", response_class=HTMLResponse)
async def create_bill_from_upload(
    request: Request,
    files: list[UploadFile] = File(default=[]),
    paper_file_no: str | None = Form(default=None),
    one_bill: str | None = Form(default=None),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """Add Bill: each photo becomes its own draft, or all photos one bill when "one bill" is ticked.

    A photo already on another (not void) bill is skipped, so the same bill is never entered twice.
    """
    guard = _guard_staff(db, staff)
    if guard:
        return guard

    is_ajax = request.headers.get("x-pharmabill-ajax") == "1"

    def _fail(msg: str) -> Response:
        if is_ajax:
            return JSONResponse({"error": msg}, status_code=status.HTTP_400_BAD_REQUEST)
        ctx = build_base_context(request, db, staff)
        ctx["error"] = msg
        return templates.TemplateResponse(
            request=request, name="bill_new.html", context=ctx, status_code=status.HTTP_400_BAD_REQUEST
        )

    valid_files = [f for f in files if f.filename]
    if not valid_files:
        return _fail(t("errors.no_file_selected"))

    device_label = extract_device_label(request)
    max_bytes = get_settings().upload_max_mb * 1024 * 1024
    payloads: list[tuple[str, bytes]] = []
    existing_bill_ids: list[str] = []
    errors: list[str] = []
    seen_hashes: set[str] = set()
    for upload in valid_files:
        content = await upload.read()
        name = upload.filename or "bill.jpg"
        # Check each file on its own: one bad photo must not throw away the others.
        try:
            if len(content) > max_bytes:
                raise ValueError("exceeds")
            detect_mime_from_bytes(content, name)
        except (UnsupportedFileError, ValueError) as exc:
            errors.append(f"{name}: {_map_upload_error(exc)}")
            continue
        digest = hashlib.sha256(content).hexdigest()
        if digest in seen_hashes:  # the same photo picked twice in one go
            continue
        seen_hashes.add(digest)
        same = find_duplicate_by_sha256(db, digest)
        if same is not None:
            existing_bill_ids.append(str(same.bill_id))
        else:
            payloads.append((name, content))

    if not payloads:
        if existing_bill_ids:
            target_url = f"/bills/{existing_bill_ids[0]}?banner=same_photo"
            if is_ajax:
                return JSONResponse({"redirect_url": target_url, "created": [], "skipped": len(existing_bill_ids),
                                     "errors": errors, "existing_url": target_url})
            return RedirectResponse(url=target_url, status_code=status.HTTP_303_SEE_OTHER)
        return _fail("; ".join(errors) or t("errors.no_file_selected"))

    groups = [payloads] if one_bill else [[item] for item in payloads]
    created_bill_ids: list[str] = []
    for group in groups:
        try:
            with db.begin_nested():  # a photo that fails while saving only loses its own draft
                bill = create_draft_bill(
                    db,
                    paper_file_no=paper_file_no,
                    staff_id=staff.id,
                    device_label=device_label,
                    source_channel="file_upload",
                )
                for filename, content in group:
                    store_uploaded_file(
                        db,
                        filename=filename,
                        content=content,
                        bill_id=bill.id,
                        source_channel="file_upload",
                        device_label=device_label,
                        staff_id=staff.id,
                    )
                enqueue_bill_ocr(db, bill_id=bill.id)
                created_bill_ids.append(bill.id)
        except Exception as exc:  # unreadable image, disk error...
            logger.exception("Upload of %s failed", group[0][0])
            errors.append(f"{group[0][0]}: {_map_upload_error(exc)}")

    db.commit()
    if created_bill_ids:
        get_ocr_worker().notify()
    if not created_bill_ids:
        return _fail("; ".join(errors))
    if len(created_bill_ids) >= 2 or existing_bill_ids or errors:
        query: dict[str, Any] = {"queued": len(created_bill_ids)}
        if existing_bill_ids:
            query["skipped"] = len(existing_bill_ids)
        if errors:
            query["failed"] = len(errors)
        target_url = f"/drafts?{urlencode(query)}"
    else:
        target_url = f"/bills/{created_bill_ids[0]}"
    if is_ajax:
        return JSONResponse(
            {"redirect_url": target_url, "created": created_bill_ids, "skipped": len(existing_bill_ids), "errors": errors}
        )
    return RedirectResponse(url=target_url, status_code=status.HTTP_303_SEE_OTHER)


@router.post("/bills/{bill_id}/pages")
async def add_pages_to_bill(
    bill_id: str,
    request: Request,
    files: list[UploadFile] = File(default=[]),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """Add more pages to a draft bill from its review screen, then read them."""
    guard = _guard_staff(db, staff)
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
                content=await upload.read(),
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
    guard = _guard_staff(db, staff)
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
    """FR-CAP-02 / FR-CAP-03 [1B]: Rotate derived preview + working copy while original stays unchanged."""
    guard = _guard_staff(db, staff)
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
    """FR-CAP-02 [1B]: Move page left/right within a multi-page draft bill."""
    guard = _guard_staff(db, staff)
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


# ---------------------------------------------------------------------------
# Document Preview & Original Access via Unguessable ULID
# ---------------------------------------------------------------------------


@router.get("/documents/{doc_id}/preview")
def serve_document_preview(
    doc_id: str,
    page: int = Query(default=1, ge=1, le=50),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    if not staff:
        raise HTTPException(status_code=403, detail="Staff selection required.")
    doc = get_active_document(db, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found.")

    storage = get_storage()
    rel = doc.preview_path if page == 1 else f"previews/{doc.id}_p{page}.png"
    if not rel or not storage.exists(rel):
        raise HTTPException(status_code=404, detail="Preview not found.")

    return Response(
        content=storage.read_bytes(rel),
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=300"},
    )


_INLINE_ORIGINAL_MIMES = {"image/jpeg", "image/png", "image/webp", "application/pdf"}


@router.get("/documents/{doc_id}/original")
def serve_document_original(
    doc_id: str,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    if not staff:
        raise HTTPException(status_code=403, detail="Staff selection required.")
    doc = get_active_document(db, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    storage = get_storage()
    if not storage.exists(doc.storage_path):
        raise HTTPException(status_code=404, detail="File not found.")
    # Only bill photos and PDFs open in the browser; anything else is a download, and the browser
    # must never guess a type (a file passed off as an image could otherwise run as a page).
    inline = doc.mime in _INLINE_ORIGINAL_MIMES
    return Response(
        content=storage.read_bytes(doc.storage_path),
        media_type=doc.mime if inline else "application/octet-stream",
        headers={
            "Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{doc.id}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


# ---------------------------------------------------------------------------
# Draft List & Bill Register
# ---------------------------------------------------------------------------


@router.get("/drafts", response_class=HTMLResponse)
def drafts_list_page(
    request: Request,
    queued: int = Query(default=0, ge=0),
    skipped: int = Query(default=0, ge=0),
    discarded: int = Query(default=0, ge=0),
    failed: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = _guard_staff(db, staff)
    if guard:
        return guard

    draft_cards = []
    any_running = False
    for bill, supplier in list_drafts(db):
        ocr_status = get_bill_ocr_status(db, bill.id)
        any_running = any_running or ocr_status["running"]
        docs = list_active_documents(db, bill.id)
        draft_cards.append(
            {
                "bill": bill,
                "supplier": supplier,
                "ocr_status": ocr_status,
                "ocr_label": _ocr_label(ocr_status),
                "pages_count": len(docs),
                "first_preview_url": f"/documents/{docs[0].id}/preview?page=1" if docs else None,
                "same_photo": bool(has_hash_duplicates_for_bill(db, bill.id)),
                "entered_as": find_already_entered(db, bill),
            }
        )

    banners = []
    if queued:
        banners.append(t("drafts.batch_queued_banner", count=queued))
    if skipped:
        banners.append(t("drafts.skipped_same_photo_banner", count=skipped))
    if discarded:
        banners.append(t("drafts.discarded_banner"))
    if failed:
        banners.append(t("drafts.failed_files_banner", count=failed))
    ctx = build_base_context(request, db, staff)
    nxt, _ = next_draft(db)
    ctx.update(
        {
            "draft_cards": draft_cards,
            "any_running": any_running,
            "banners": banners,
            "banners_warn": bool(failed),
            "first_to_check": nxt.id if nxt is not None else None,
        }
    )
    return templates.TemplateResponse(request=request, name="drafts.html", context=ctx)


@router.post("/bills/{bill_id}/discard")
def discard_draft_route(
    bill_id: str,
    request: Request,
    then: str = Query(default=""),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = _guard_staff(db, staff)
    if guard:
        return guard
    try:
        discard_draft(db, bill_id=bill_id, staff_id=staff.id, device_label=extract_device_label(request))
    except BillValidationError:
        db.rollback()
        return RedirectResponse(url=f"/bills/{bill_id}", status_code=status.HTTP_303_SEE_OTHER)
    db.commit()
    if then == "next":  # discarded from the review screen: carry on with the next bill
        nxt, _ = next_draft(db)
        if nxt is not None:
            return RedirectResponse(url=f"/bills/{nxt.id}?banner=discarded_next", status_code=status.HTTP_303_SEE_OTHER)
    return RedirectResponse(url="/drafts?discarded=1", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/drafts/poll")
def drafts_poll_json(
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> JSONResponse:
    if not staff:
        return JSONResponse({"items": [], "any_running": False}, status_code=401)
    rows = list_drafts(db)
    items = []
    any_running = False
    for bill, supplier in rows:
        st = get_bill_ocr_status(db, bill.id)
        if st["running"]:
            any_running = True
        items.append(
            {
                "bill_id": bill.id,
                "state": st["state"],
                "running": st["running"],
                "label": _ocr_label(st),
                "bill_no": bill.bill_no or "",
                "supplier_name": supplier.name if supplier else "",
                "total": rupees(bill.total_minor),
                "entered_as_url": f"/bills/{dup.id}" if (dup := find_already_entered(db, bill)) else "",
            }
        )
    return JSONResponse({"items": items, "any_running": any_running})


def _resolve_register_query(
    db: Session,
    *,
    q: str,
    status_filter: str,
    supplier_id: str,
    date_from: str,
    date_to: str,
    month: str,
    min_total: str,
    max_total: str,
    paper_file_no: str,
    group_by: str,
    sort_by: str,
    preset: str,
    period: str = "",
    date_field: str = "entered",
) -> tuple[dict[str, Any], dict[str, str], str | None]:
    allowed_statuses = {"all", "draft", "confirmed", "void", "unpaid", "part_paid", "paid", "overdue"}
    clean_status = status_filter if status_filter in allowed_statuses else "all"

    eff_from = date_from.strip()
    eff_to = date_to.strip()
    clean_preset = ""
    clean_date_field = date_field if date_field in {"entered", "bill", "confirmed"} else "entered"

    filter_error: str | None = None
    try:
        eff_from, eff_to, clean_preset = resolve_date_preset(period, preset, date_from, date_to)
        if clean_preset or eff_from or eff_to:
            month = ""  # a date button or typed dates always beat an old Month value (old links)
        min_minor = parse_rupees_to_minor(min_total)
        max_minor = parse_rupees_to_minor(max_total)
        reg = search_bill_register(
            db,
            query=q,
            status_filter=clean_status,
            supplier_id=supplier_id or None,
            date_from=eff_from or None,
            date_to=eff_to or None,
            month=month or None,
            min_total_minor=min_minor,
            max_total_minor=max_minor,
            paper_file_no=paper_file_no or None,
            group_by=group_by,
            sort_by=sort_by,
            date_field=clean_date_field,
        )
    except BillValidationError as exc:
        filter_error = str(exc)
        reg = search_bill_register(db, query=q, status_filter=clean_status, sort_by=sort_by, date_field=clean_date_field)

    resolved = {
        "q": q,
        "status_filter": clean_status,
        "supplier_id": supplier_id,
        "date_from": eff_from,
        "date_to": eff_to,
        "month": month,
        "min_total": min_total,
        "max_total": max_total,
        "paper_file_no": paper_file_no,
        "group_by": reg["group_by"],
        "sort_by": reg["sort_by"],
        "preset": clean_preset,
        "date_field": clean_date_field,
    }
    return reg, resolved, filter_error


@router.get("/bills", response_class=HTMLResponse)
def bill_register_page(
    request: Request,
    q: str = Query(default=""),
    status_filter: str = Query(default="all"),
    supplier_id: str = Query(default=""),
    date_from: str = Query(default=""),
    date_to: str = Query(default=""),
    month: str = Query(default=""),
    min_total: str = Query(default=""),
    max_total: str = Query(default=""),
    paper_file_no: str = Query(default=""),
    group_by: str = Query(default="none"),
    sort_by: str = Query(default="date_desc"),
    preset: str = Query(default=""),
    period: str = Query(default=""),
    date_field: str = Query(default="entered"),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = _guard_staff(db, staff)
    if guard:
        return guard

    reg, res, filter_error = _resolve_register_query(
        db,
        q=q,
        status_filter=status_filter,
        supplier_id=supplier_id,
        date_from=date_from,
        date_to=date_to,
        month=month,
        min_total=min_total,
        max_total=max_total,
        paper_file_no=paper_file_no,
        group_by=group_by,
        sort_by=sort_by,
        preset=preset,
        period=period,
        date_field=date_field,
    )

    entries = []
    for item in reg["entries"]:
        bill = item["bill"]
        docs = list_active_documents(db, bill.id)
        entries.append(
            {
                "bill": bill,
                "supplier": item["supplier"],
                "settlement": item["settlement"],
                "pages_count": len(docs),
                "first_preview_url": f"/documents/{docs[0].id}/preview?page=1" if docs else None,
                "entered_as": find_already_entered(db, bill),
                "entered_on": bill.received_date or local_date_of(bill.created_at),
            }
        )

    has_active_filters = any(
        [
            res["q"].strip(),
            res["status_filter"] != "all",
            res["supplier_id"].strip(),
            res["date_from"].strip(),
            res["date_to"].strip(),
            res["month"].strip(),
            res["min_total"].strip(),
            res["max_total"].strip(),
            res["paper_file_no"].strip(),
            res["group_by"] != "none",
            res["sort_by"] != "date_desc",
            res["date_field"] != "entered",
        ]
    )
    pdf_params = {k: v for k, v in res.items() if v and k != "preset" and not (k == "date_field" and v == "entered")}
    pdf_url = "/bills/pdf" + (f"?{urlencode(pdf_params)}" if pdf_params else "")

    ctx = build_base_context(request, db, staff)
    ctx.update(
        {
            "entries": entries,
            "totals": reg["totals"],
            "groups": reg["groups"],
            "group_by": res["group_by"],
            "sort_by": res["sort_by"],
            "suppliers": list_suppliers(db),
            "query": res["q"],
            "status_filter": res["status_filter"],
            "supplier_id": res["supplier_id"],
            "date_from": res["date_from"],
            "date_to": res["date_to"],
            "month": res["month"],
            "min_total": res["min_total"],
            "max_total": res["max_total"],
            "paper_file_no": res["paper_file_no"],
            "preset": res["preset"],
            "date_field": res["date_field"],
            "pdf_url": pdf_url,
            "has_active_filters": has_active_filters,
            "filter_error": filter_error,
        }
    )
    return templates.TemplateResponse(request=request, name="bill_register.html", context=ctx)


@router.get("/batch-search", response_class=HTMLResponse)
def batch_search_page(
    request: Request,
    q: str = Query(default=""),
    mode: str = Query(default="both"),
    partial: int = Query(default=0),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = _guard_staff(db, staff)
    if guard:
        return guard
    mode = mode if mode in SEARCH_MODES else "both"
    query = q.strip()
    results = search_lines(db, query, mode=mode)
    found_in_both = len(search_lines(db, query, mode="both")) if query and not results and mode != "both" else 0
    ctx = build_base_context(request, db, staff)
    ctx.update(
        {
            "query": query,
            "mode": mode,
            "modes": SEARCH_MODES,
            "results": results,
            "found_in_both": found_in_both,
        }
    )
    # While typing, the page asks for just the result rows and swaps them in (no reload).
    name = "_batch_results.html" if partial else "batch_search.html"
    return templates.TemplateResponse(request=request, name=name, context=ctx)


@router.get("/medicines", response_class=HTMLResponse)
def medicines_page(
    request: Request,
    q: str = Query(default=""),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """Every medicine on confirmed bills; open one to see each purchase (supplier, bill, batch, expiry, price)."""
    guard = _guard_staff(db, staff)
    if guard:
        return guard
    ctx = build_base_context(request, db, staff)
    ctx.update({"query": q.strip(), "medicines": medicine_list(db, q.strip())})
    return templates.TemplateResponse(request=request, name="medicines.html", context=ctx)


@router.get("/bills/pdf")
def bill_register_pdf(
    q: str = Query(default=""),
    status_filter: str = Query(default="all"),
    supplier_id: str = Query(default=""),
    date_from: str = Query(default=""),
    date_to: str = Query(default=""),
    month: str = Query(default=""),
    min_total: str = Query(default=""),
    max_total: str = Query(default=""),
    paper_file_no: str = Query(default=""),
    group_by: str = Query(default="none"),
    sort_by: str = Query(default="date_desc"),
    preset: str = Query(default=""),
    period: str = Query(default=""),
    date_field: str = Query(default="entered"),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = _guard_staff(db, staff)
    if guard:
        return guard

    reg, res, _ = _resolve_register_query(
        db,
        q=q,
        status_filter=status_filter,
        supplier_id=supplier_id,
        date_from=date_from,
        date_to=date_to,
        month=month,
        min_total=min_total,
        max_total=max_total,
        paper_file_no=paper_file_no,
        group_by=group_by,
        sort_by=sort_by,
        preset=preset,
        period=period,
        date_field=date_field,
    )
    parts: list[str] = []
    if res["date_from"] or res["date_to"]:
        parts.append(f"Dates: {res['date_from'] or 'Start'} to {res['date_to'] or 'Today'}")
    elif res["month"]:
        parts.append(f"Month: {res['month']}")
    if res["supplier_id"]:
        sup_obj = next((s for s in list_suppliers(db) if s.id == res["supplier_id"]), None)
        if sup_obj:
            parts.append(f"Supplier: {sup_obj.name}")
    if res["status_filter"] != "all":
        parts.append(f"Status: {res['status_filter']}")
    if res["q"]:
        parts.append(f"Search: {res['q']}")
    parts.append(f"Sort: {res['sort_by']}")
    pdf_bytes = render_bill_register_pdf_bytes(
        reg,
        filters_desc=" | ".join(parts),
        shop_name=get_shop_name(db),
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="pharmabill-register.pdf"'},
    )


# ---------------------------------------------------------------------------
# Review & Confirm, Polling, Inline Supplier, Reopen as Draft
# ---------------------------------------------------------------------------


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
    guard = _guard_staff(db, staff)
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
                "subtotal_rupees": format_minor_rupees(bill.subtotal_minor),
                "discount_rupees": format_minor_rupees(bill.discount_minor),
                "taxable_rupees": format_minor_rupees(bill.taxable_minor),
                "tax_total_rupees": format_minor_rupees(bill.tax_total_minor),
                "round_off_rupees": format_minor_rupees(bill.round_off_minor),
                "total_rupees": format_minor_rupees(bill.total_minor),
                "ocr_raw_text": bill.ocr_raw_text or "",
            },
            "line_count": len(lines),
            "lines_html": templates.env.get_template("_lines_table.html").render(lines=lines, editable=True),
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
    guard = _guard_staff(db, staff)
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
    guard = _guard_staff(db, staff)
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


def _submitted_form_dict(
    *,
    supplier_id: str | None,
    bill_no: str | None,
    bill_date: str | None,
    received_date: str | None,
    due_date: str | None,
    paper_file_no: str | None,
    subtotal_rupees: str | None,
    discount_rupees: str | None,
    taxable_rupees: str | None,
    tax_total_rupees: str | None,
    round_off_rupees: str | None,
    total_rupees: str | None,
) -> dict[str, str]:
    return {
        "supplier_id": supplier_id or "",
        "bill_no": bill_no or "",
        "bill_date": bill_date or "",
        "received_date": received_date or "",
        "due_date": due_date or "",
        "paper_file_no": paper_file_no or "",
        "subtotal_rupees": subtotal_rupees or "",
        "discount_rupees": discount_rupees or "",
        "taxable_rupees": taxable_rupees or "",
        "tax_total_rupees": tax_total_rupees or "",
        "round_off_rupees": round_off_rupees or "",
        "total_rupees": total_rupees or "",
    }


@router.post("/bills/{bill_id}/save", response_class=HTMLResponse)
def save_draft_route(
    bill_id: str,
    request: Request,
    supplier_id: str | None = Form(default=None),
    bill_no: str | None = Form(default=None),
    bill_date: str | None = Form(default=None),
    received_date: str | None = Form(default=None),
    due_date: str | None = Form(default=None),
    paper_file_no: str | None = Form(default=None),
    subtotal_rupees: str | None = Form(default=None),
    discount_rupees: str | None = Form(default=None),
    taxable_rupees: str | None = Form(default=None),
    tax_total_rupees: str | None = Form(default=None),
    round_off_rupees: str | None = Form(default=None),
    total_rupees: str | None = Form(default=None),
    touched_fields_csv: str | None = Form(default=None),
    expected_version: int | None = Form(default=None),
    line_id: list[str] = Form(default=[]),
    line_desc: list[str] = Form(default=[]),
    line_batch: list[str] = Form(default=[]),
    line_exp: list[str] = Form(default=[]),
    line_mrp: list[str] = Form(default=[]),
    line_rate: list[str] = Form(default=[]),
    line_qty: list[str] = Form(default=[]),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = _guard_staff(db, staff)
    if guard:
        return guard

    bill = get_bill(db, bill_id)
    if bill is None:
        raise HTTPException(status_code=404, detail=t("errors.bill_not_found"))

    submitted = _submitted_form_dict(
        supplier_id=supplier_id,
        bill_no=bill_no,
        bill_date=bill_date,
        received_date=received_date,
        due_date=due_date,
        paper_file_no=paper_file_no,
        subtotal_rupees=subtotal_rupees,
        discount_rupees=discount_rupees,
        taxable_rupees=taxable_rupees,
        tax_total_rupees=tax_total_rupees,
        round_off_rupees=round_off_rupees,
        total_rupees=total_rupees,
    )
    typed_lines = _lines_from_form(line_id, line_desc, line_batch, line_exp, line_mrp, line_rate, line_qty)
    try:
        form_data = _form_to_bill_update(touched_fields_csv=touched_fields_csv, **submitted)
        save_bill_lines(
            db,
            bill_id=bill.id,
            rows=typed_lines,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        save_draft_bill(
            db,
            bill_id=bill.id,
            form_data=form_data,
            expected_version=expected_version,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except VersionConflictError as exc:
        db.rollback()
        bill = get_bill(db, bill_id) or bill
        # Someone else saved first: show their version number but keep what this person typed.
        ctx = _build_review_context(request, db, staff, bill, error=str(exc), form_override=submitted, typed_lines=typed_lines)
        ctx["conflict"] = True
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=409)
    except BillValidationError as exc:
        db.rollback()
        ctx = _build_review_context(request, db, staff, bill, error=str(exc), form_override=submitted, typed_lines=typed_lines)
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=400)

    return RedirectResponse(url=f"/bills/{bill.id}?banner=saved", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/bills/{bill_id}/confirm", response_class=HTMLResponse)
def confirm_bill_route(
    bill_id: str,
    request: Request,
    supplier_id: str | None = Form(default=None),
    bill_no: str | None = Form(default=None),
    bill_date: str | None = Form(default=None),
    received_date: str | None = Form(default=None),
    due_date: str | None = Form(default=None),
    paper_file_no: str | None = Form(default=None),
    subtotal_rupees: str | None = Form(default=None),
    discount_rupees: str | None = Form(default=None),
    taxable_rupees: str | None = Form(default=None),
    tax_total_rupees: str | None = Form(default=None),
    round_off_rupees: str | None = Form(default=None),
    total_rupees: str | None = Form(default=None),
    touched_fields_csv: str | None = Form(default=None),
    request_id: str | None = Form(default=None),
    expected_version: int | None = Form(default=None),
    line_id: list[str] = Form(default=[]),
    line_desc: list[str] = Form(default=[]),
    line_batch: list[str] = Form(default=[]),
    line_exp: list[str] = Form(default=[]),
    line_mrp: list[str] = Form(default=[]),
    line_rate: list[str] = Form(default=[]),
    line_qty: list[str] = Form(default=[]),
    is_duplicate_override: bool = Form(default=False),
    duplicate_override_reason: str | None = Form(default=None),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = _guard_staff(db, staff)
    if guard:
        return guard

    bill = get_bill(db, bill_id)
    if bill is None:
        raise HTTPException(status_code=404, detail=t("errors.bill_not_found"))

    submitted = _submitted_form_dict(
        supplier_id=supplier_id,
        bill_no=bill_no,
        bill_date=bill_date,
        received_date=received_date,
        due_date=due_date,
        paper_file_no=paper_file_no,
        subtotal_rupees=subtotal_rupees,
        discount_rupees=discount_rupees,
        taxable_rupees=taxable_rupees,
        tax_total_rupees=tax_total_rupees,
        round_off_rupees=round_off_rupees,
        total_rupees=total_rupees,
    )
    typed_lines = _lines_from_form(line_id, line_desc, line_batch, line_exp, line_mrp, line_rate, line_qty)
    try:
        form_data = _form_to_bill_update(touched_fields_csv=touched_fields_csv, **submitted)
        confirm_bill(
            db,
            bill_id=bill.id,
            form_data=form_data,
            expected_version=expected_version,
            is_duplicate_override=is_duplicate_override,
            duplicate_override_reason=duplicate_override_reason,
            staff_id=staff.id,
            device_label=extract_device_label(request),
            request_id=request_id,
            lines=typed_lines,
        )
        db.commit()
    except AlreadyConfirmedError:
        db.rollback()
        return RedirectResponse(url=f"/bills/{bill.id}?banner=already_confirmed", status_code=status.HTTP_303_SEE_OTHER)
    except VersionConflictError as exc:
        db.rollback()
        bill = get_bill(db, bill_id) or bill
        ctx = _build_review_context(request, db, staff, bill, error=str(exc))
        ctx["conflict"] = True
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=409)
    except DuplicateBillError as exc:
        db.rollback()
        ctx = _build_review_context(
            request,
            db,
            staff,
            bill,
            error=t("errors.duplicate_confirm_blocked"),
            duplicate_error_bill_id=exc.existing_bill_id,
            form_override=submitted, typed_lines=typed_lines,
        )
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=409)
    except BillValidationError as exc:
        db.rollback()
        ctx = _build_review_context(
            request,
            db,
            staff,
            bill,
            error=str(exc),
            duplicate_error_bill_id=("override" if is_duplicate_override else None),
            form_override=submitted, typed_lines=typed_lines,
        )
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=400)

    # Straight on to the next bill waiting to be checked, so staff never hunt through the menu.
    nxt, _ = next_draft(db, exclude_id=bill.id)
    if nxt is not None:
        return RedirectResponse(url=f"/bills/{nxt.id}?banner=next&prev={bill.id}", status_code=status.HTTP_303_SEE_OTHER)
    return RedirectResponse(url=f"/bills/{bill.id}?banner=all_done", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/bills/{bill_id}/edit", response_class=HTMLResponse)
def edit_confirmed_bill_route(
    bill_id: str,
    request: Request,
    supplier_id: str | None = Form(default=None),
    bill_no: str | None = Form(default=None),
    bill_date: str | None = Form(default=None),
    received_date: str | None = Form(default=None),
    due_date: str | None = Form(default=None),
    paper_file_no: str | None = Form(default=None),
    subtotal_rupees: str | None = Form(default=None),
    discount_rupees: str | None = Form(default=None),
    taxable_rupees: str | None = Form(default=None),
    tax_total_rupees: str | None = Form(default=None),
    round_off_rupees: str | None = Form(default=None),
    total_rupees: str | None = Form(default=None),
    touched_fields_csv: str | None = Form(default=None),
    expected_version: int = Form(...),
    reason: str | None = Form(default=None),
    line_id: list[str] = Form(default=[]),
    line_desc: list[str] = Form(default=[]),
    line_batch: list[str] = Form(default=[]),
    line_exp: list[str] = Form(default=[]),
    line_mrp: list[str] = Form(default=[]),
    line_rate: list[str] = Form(default=[]),
    line_qty: list[str] = Form(default=[]),
    is_duplicate_override: bool = Form(default=False),
    duplicate_override_reason: str | None = Form(default=None),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """FR-REV-06 / FR-REV-10 [1B]: Edit a confirmed bill with optimistic version lock & BillRevision."""
    guard = _guard_staff(db, staff)
    if guard:
        return guard

    bill = get_bill(db, bill_id)
    if bill is None:
        raise HTTPException(status_code=404, detail=t("errors.bill_not_found"))
    if bill.status != "confirmed":
        ctx = _build_review_context(request, db, staff, bill, error=t("errors.edit_confirmed_only"))
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=400)

    submitted = _submitted_form_dict(
        supplier_id=supplier_id,
        bill_no=bill_no,
        bill_date=bill_date,
        received_date=received_date,
        due_date=due_date,
        paper_file_no=paper_file_no,
        subtotal_rupees=subtotal_rupees,
        discount_rupees=discount_rupees,
        taxable_rupees=taxable_rupees,
        tax_total_rupees=tax_total_rupees,
        round_off_rupees=round_off_rupees,
        total_rupees=total_rupees,
    )
    typed_lines = _lines_from_form(line_id, line_desc, line_batch, line_exp, line_mrp, line_rate, line_qty)
    try:
        form_data = _form_to_bill_update(touched_fields_csv=touched_fields_csv, **submitted)
        save_bill_lines(
            db,
            bill_id=bill.id,
            rows=typed_lines,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        edited = edit_confirmed_bill(
            db,
            bill_id=bill.id,
            form_data=form_data,
            expected_version=expected_version,
            reason=reason,
            is_duplicate_override=is_duplicate_override,
            duplicate_override_reason=duplicate_override_reason,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        moved_minor = int(getattr(edited, "_rebalanced_on_account_minor", 0) or 0)
        db.commit()
    except VersionConflictError as exc:
        db.rollback()
        bill = get_bill(db, bill_id) or bill
        ctx = _build_review_context(request, db, staff, bill, error=str(exc), edit_mode=True)
        ctx["conflict"] = True
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=409)
    except DuplicateBillError as exc:
        db.rollback()
        ctx = _build_review_context(
            request,
            db,
            staff,
            bill,
            error=t("errors.duplicate_confirm_blocked"),
            edit_mode=True,
            duplicate_error_bill_id=exc.existing_bill_id,
            form_override=submitted, typed_lines=typed_lines,
            edit_reason=reason or "",
        )
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=409)
    except BillValidationError as exc:
        db.rollback()
        ctx = _build_review_context(
            request,
            db,
            staff,
            bill,
            error=str(exc),
            edit_mode=True,
            form_override=submitted, typed_lines=typed_lines,
            edit_reason=reason or "",
        )
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=400)

    extra_q = f"&moved_minor={moved_minor}" if moved_minor > 0 else ""
    return RedirectResponse(url=f"/bills/{bill.id}?banner=edited{extra_q}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/bills/{bill_id}/void", response_class=HTMLResponse)
def void_bill_route(
    bill_id: str,
    request: Request,
    reason: str = Form(default=""),
    confirm_void: str | None = Form(default=None),
    expected_version: int | None = Form(default=None),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """FR-REV-05 / D20 [1B]: Two-step Void confirmation (audited, never hard-deleted)."""
    guard = _guard_staff(db, staff)
    if guard:
        return guard

    bill = get_bill(db, bill_id)
    if bill is None:
        raise HTTPException(status_code=404, detail=t("errors.bill_not_found"))

    if confirm_void != "1":
        ctx = _build_review_context(request, db, staff, bill, error=t("errors.confirm_void_required"))
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=400)

    try:
        voided = void_bill(
            db,
            bill_id=bill.id,
            reason=reason,
            expected_version=expected_version,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        moved_minor = int(getattr(voided, "_rebalanced_on_account_minor", 0) or 0)
        db.commit()
    except VersionConflictError as exc:
        db.rollback()
        bill = get_bill(db, bill_id) or bill
        ctx = _build_review_context(request, db, staff, bill, error=str(exc))
        ctx["conflict"] = True
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=409)
    except BillValidationError as exc:
        db.rollback()
        ctx = _build_review_context(request, db, staff, bill, error=str(exc))
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=400)

    extra_q = f"&moved_minor={moved_minor}" if moved_minor > 0 else ""
    return RedirectResponse(url=f"/bills/{bill.id}?banner=voided{extra_q}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/bills/{bill_id}/reopen", response_class=HTMLResponse)
def reopen_bill_route(
    bill_id: str,
    request: Request,
    reason: str | None = Form(default=None),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """FR-REV-12 [1A]: Reopen a mistakenly confirmed bill as draft."""
    guard = _guard_staff(db, staff)
    if guard:
        return guard

    bill = get_bill(db, bill_id)
    if bill is None:
        raise HTTPException(status_code=404, detail=t("errors.bill_not_found"))

    try:
        reopened = reopen_bill_as_draft(
            db,
            bill_id=bill.id,
            staff_id=staff.id,
            device_label=extract_device_label(request),
            reason=reason.strip() if reason and reason.strip() else None,
        )
        moved_minor = int(getattr(reopened, "_rebalanced_on_account_minor", 0) or 0)
        db.commit()
    except BillValidationError as exc:
        db.rollback()
        ctx = _build_review_context(request, db, staff, bill, error=str(exc))
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=400)

    extra_q = f"&moved_minor={moved_minor}" if moved_minor > 0 else ""
    return RedirectResponse(url=f"/bills/{bill.id}?banner=reopened{extra_q}", status_code=status.HTTP_303_SEE_OTHER)
