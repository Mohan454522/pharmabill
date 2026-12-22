"""Home page (this month, dues, bank balance, backup), the LAN QR code and /health."""

from __future__ import annotations

import io
import logging
import os
from datetime import datetime, timedelta

import qrcode
from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.bank.service import list_bank_account_summaries
from app.bills.models import Bill
from app.core.backup import backup_now, last_backup_at
from app.core.config import get_settings
from app.core.db import get_db
from app.core.i18n import t
from app.core.ids import local_day_utc_bounds, shop_tz, today_iso
from app.core.periods import resolve_period_dates
from app.payments.settlement import list_supplier_balance_summaries
from app.people.service import has_any_staff, pin_is_set
from app.reports.service import build_dues_aging_report, build_period_summary_report
from app.web.deps import build_base_context, get_current_staff, lan_base_url, templates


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


class DashboardSummary(BaseModel):
    drafts_waiting: int
    confirmed_today: int
    total_pending_minor: int = 0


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
    # What the shop owes. An advance with one supplier does not pay another (Suppliers shows both and the net).
    summaries = list_supplier_balance_summaries(db)
    total_pending = sum(max(s.pending_minor, 0) for s in summaries)

    return DashboardSummary(
        drafts_waiting=drafts_waiting,
        confirmed_today=confirmed_today,
        total_pending_minor=total_pending,
    )
