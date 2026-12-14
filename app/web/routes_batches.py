"""Smart batch Group Review, progress polling, and confirmation routes (Slice 1C)."""

from __future__ import annotations

from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.capture.batch_service import (
    apply_batch_action,
    build_batch_review_data,
    create_bills_from_batch,
    finalize_batch_ocr_if_ready,
    get_batch,
    get_batch_progress,
    get_grouping_report,
)
from app.core.db import get_db
from app.core.i18n import t
from app.web.deps import (
    build_base_context,
    extract_device_label,
    get_current_staff,
    guard_staff,
    templates,
)

router = APIRouter()


@router.get("/batches/report", response_class=HTMLResponse)
def grouping_report_page(
    request: Request,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    ctx = build_base_context(request, db, staff)
    ctx["report"] = get_grouping_report(db)
    return templates.TemplateResponse(request=request, name="batch_report.html", context=ctx)


@router.get("/batches/{batch_id}", response_class=HTMLResponse)
def batch_review_page(
    batch_id: str,
    request: Request,
    error: str | None = None,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard

    batch = get_batch(db, batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail=t("errors.batch_not_found"))

    data = build_batch_review_data(db, batch_id)
    db.commit()
    ctx = build_base_context(request, db, staff)
    ctx.update(data)
    ctx["error"] = error
    return templates.TemplateResponse(request=request, name="batch_review.html", context=ctx)


@router.get("/batches/{batch_id}/status")
def batch_status_json(
    batch_id: str,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> JSONResponse:
    if not staff:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    if get_batch(db, batch_id) is None:
        return JSONResponse({"error": "not_found"}, status_code=404)

    progress = get_batch_progress(db, batch_id)
    if not progress["ready_for_review"] and progress["total"] > 0 and progress["done"] >= progress["total"]:
        finalize_batch_ocr_if_ready(db, batch_id=batch_id)
        db.commit()
        progress = get_batch_progress(db, batch_id)
    return JSONResponse(progress)


@router.post("/batches/{batch_id}/action")
def batch_action_route(
    batch_id: str,
    request: Request,
    action: str = Form(...),
    group_id: str | None = Form(default=None),
    target_group_id: str | None = Form(default=None),
    page_id: str | None = Form(default=None),
    included: str | None = Form(default=None),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard

    inc_bool: bool | None = None
    if included is not None:
        inc_bool = included.strip().lower() in {"1", "true", "yes", "on"}

    try:
        apply_batch_action(
            db,
            batch_id=batch_id,
            action=action,
            group_id=group_id or None,
            target_group_id=target_group_id or None,
            page_id=page_id or None,
            included=inc_bool,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        return RedirectResponse(
            url=f"/batches/{batch_id}?error={quote_plus(str(exc))}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    return RedirectResponse(url=f"/batches/{batch_id}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/batches/{batch_id}/create")
def create_bills_from_batch_route(
    batch_id: str,
    request: Request,
    selected_group_ids: list[str] = Form(default=[]),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard

    if not selected_group_ids:
        return RedirectResponse(
            url=f"/batches/{batch_id}?error={quote_plus(t('batch.select_at_least_one'))}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    try:
        created_ids = create_bills_from_batch(
            db,
            batch_id=batch_id,
            selected_group_ids=selected_group_ids,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        return RedirectResponse(
            url=f"/batches/{batch_id}?error={quote_plus(str(exc))}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    if len(created_ids) == 1:
        return RedirectResponse(url=f"/bills/{created_ids[0]}", status_code=status.HTTP_303_SEE_OTHER)
    return RedirectResponse(url=f"/drafts?queued={len(created_ids)}", status_code=status.HTTP_303_SEE_OTHER)
