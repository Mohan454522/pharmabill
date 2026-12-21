"""Bills to check (drafts): the list, live reading status, discard."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.bills.drafts import find_already_entered, list_drafts, next_draft
from app.bills.service import discard_draft
from app.capture.service import has_hash_duplicates_for_bill, list_active_documents
from app.core.db import get_db
from app.core.errors import InputError
from app.core.i18n import t
from app.ocr.worker import get_bill_ocr_status
from app.web.deps import (
    build_base_context,
    extract_device_label,
    get_current_staff,
    guard_staff,
    rupees,
    templates,
)


router = APIRouter()


def _ocr_label(st: dict[str, Any]) -> str:
    """Reading chip on a draft card: Waiting / Reading 2 of 3 / Read / Could not read."""
    return t(f"drafts.status_{st['state']}", done=st["done_pages"], total=st["total_pages"])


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
    guard = guard_staff(db, staff)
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
    guard = guard_staff(db, staff)
    if guard:
        return guard
    try:
        discard_draft(db, bill_id=bill_id, staff_id=staff.id, device_label=extract_device_label(request))
    except InputError:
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
