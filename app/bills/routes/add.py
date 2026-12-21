"""Add bill: photos or PDFs (each one a bill, or all one bill) and bills typed by hand."""

from __future__ import annotations

import hashlib
import logging
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.bills.service import create_draft_bill
from app.capture.image_ops import UnsupportedFileError, detect_mime_from_bytes
from app.capture.service import find_duplicate_by_sha256, store_uploaded_file
from app.core.config import get_settings
from app.core.db import get_db
from app.core.i18n import t
from app.ocr.worker import enqueue_bill_ocr, get_ocr_worker
from app.web.deps import build_base_context, extract_device_label, get_current_staff, guard_staff, templates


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


@router.get("/bills/new", response_class=HTMLResponse)
def add_bill_page(
    request: Request,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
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
    guard = guard_staff(db, staff)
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
    guard = guard_staff(db, staff)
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
