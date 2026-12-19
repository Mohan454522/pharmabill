"""Home, Bootstrap, Staff Picker, QR Code, and Health routes."""

from __future__ import annotations

import io
import os
import logging
from datetime import datetime, timedelta

import qrcode
from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.core.backup import backup_now, last_backup_at
from app.core.config import get_settings
from app.core.db import get_db
from app.core.i18n import t
from app.core.ids import shop_tz
from app.ledger.bank_service import list_bank_account_summaries
from app.ledger.bill_service import get_dashboard_summary
from app.ledger.reports_service import build_dues_aging_report, build_period_summary_report, resolve_period_dates
from app.ledger.settings_service import ensure_default_settings, pin_is_set, set_setting
from app.ledger.staff_service import (
    create_staff,
    has_any_staff,
)
from app.web.deps import (
    lan_base_url,
    STAFF_COOKIE_NAME,
    build_base_context,
    extract_device_label,
    get_current_staff,
    templates,
)

router = APIRouter()
logger = logging.getLogger("pharmabill")


@router.get("/health")
def health() -> JSONResponse:
    settings = get_settings()
    # pid lets the launcher stop this exact server even if it was started some other way.
    return JSONResponse({"status": "ok", "version": settings.app_version, "pid": os.getpid()})


@router.get("/qr.png")
def lan_qr_code(request: Request) -> Response:
    """Return PNG QR code pointing to the shop LAN URL."""
    url = lan_base_url(request)
    qr = qrcode.QRCode(version=1, box_size=8, border=2)
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png")


@router.get("/", response_class=HTMLResponse)
def start_page(
    request: Request,
    banner: str = "",
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    if not has_any_staff(db):
        return RedirectResponse(url="/bootstrap", status_code=status.HTTP_303_SEE_OTHER)
    if staff is None:
        return RedirectResponse(url="/staff/pick", status_code=status.HTTP_303_SEE_OTHER)

    settings = get_settings()
    summary = get_dashboard_summary(db)
    bank_summaries = list_bank_account_summaries(db)
    default_bank_summary = bank_summaries[0] if bank_summaries else None
    month_from, month_to, _ = resolve_period_dates("month")

    last_backup = last_backup_at()
    ctx = build_base_context(request, db, staff)
    ctx.update(
        {
            "summary": summary,
            "overdue_minor": build_dues_aging_report(db, status_filter="all")["totals"]["overdue_minor"],
            "pin_set": pin_is_set(db),
            # The backup line turns into a warning when the newest copy is older than 2 days.
            "backup_stale": last_backup is None or datetime.now(shop_tz()) - last_backup > timedelta(days=2),
            "month": build_period_summary_report(db, date_from=month_from, date_to=month_to)["totals"],
            "default_bank_summary": default_bank_summary,
            "last_backup": last_backup,
            "backup_second_place": bool(settings.backup_copy_dir),
            "banner": {"backup_done": t("start.backup_done"), "backup_failed": t("start.backup_failed")}.get(banner),
            "banner_is_error": banner == "backup_failed",
        }
    )
    return templates.TemplateResponse(request=request, name="start.html", context=ctx)


@router.post("/backup")
def backup_now_route(db: Session = Depends(get_db), staff=Depends(get_current_staff)) -> Response:
    """Backup now button on the home page (a copy is also made automatically every day)."""
    if staff is None:
        return RedirectResponse(url="/staff/pick", status_code=status.HTTP_303_SEE_OTHER)
    try:
        backup_now()
    except Exception:
        logger.exception("Backup now failed")
        return RedirectResponse(url="/?banner=backup_failed", status_code=status.HTTP_303_SEE_OTHER)
    return RedirectResponse(url="/?banner=backup_done", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/bootstrap", response_class=HTMLResponse)
def bootstrap_form(request: Request, db: Session = Depends(get_db)) -> Response:
    if has_any_staff(db):
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    ctx = build_base_context(request, db, None)
    ctx["error"] = None
    return templates.TemplateResponse(request=request, name="bootstrap.html", context=ctx)


@router.post("/bootstrap", response_class=HTMLResponse)
def bootstrap_submit(
    request: Request,
    shop_name: str = Form(...),
    staff_name: str = Form(...),
    db: Session = Depends(get_db),
) -> Response:
    if has_any_staff(db):
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)

    clean_shop = " ".join(shop_name.strip().split())
    clean_staff = " ".join(staff_name.strip().split())
    error: str | None = None
    if not clean_shop:
        error = t("errors.invalid_shop_name")
    elif not clean_staff:
        error = t("errors.invalid_staff")

    if error:
        ctx = build_base_context(request, db, None)
        ctx.update({"error": error, "shop_name_input": shop_name, "staff_name_input": staff_name})
        return templates.TemplateResponse(
            request=request,
            name="bootstrap.html",
            context=ctx,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    ensure_default_settings(db)
    device_label = extract_device_label(request)
    staff = create_staff(db, name=clean_staff, role="owner", device_label=device_label)
    set_setting(db, "shop_name", clean_shop, staff_id=staff.id, device_label=device_label)
    db.commit()

    resp = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    resp.set_cookie(
        key=STAFF_COOKIE_NAME,
        value=staff.id,
        max_age=365 * 86400,
        httponly=False,
        samesite="lax",
    )
    return resp
