"""Settings (shop name, credit days, PIN) and the PIN check for money and cancel actions."""

from __future__ import annotations

import re
import time
from urllib.parse import quote, urlparse

from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.core.db import get_db, get_session_factory
from app.core.i18n import t
from app.ledger.settings_service import (
    PIN_UNLOCK_MINUTES,
    check_pin,
    get_setting,
    get_shop_name,
    make_unlock_token,
    pin_is_set,
    set_pin,
    set_setting,
    unlock_token_ok,
    valid_pin_format,
)
from app.web.deps import (
    build_base_context,
    extract_device_label,
    get_current_staff,
    templates,
)
from app.web.deps import guard_staff as _guard_staff

router = APIRouter()

PIN_COOKIE_NAME = "pharmabill_pin_ok"

# Pages and actions that move money, cancel something, or change settings.
PROTECTED_PATH_RE = re.compile(
    r"^/(payments(/|$)|suppliers/[^/]+/(pay|apply-credit)(/|$)|bills/[^/]+/(void|reopen)$|credit-notes/[^/]+/void$"
    r"|bank/tx/[^/]+/void$|settings(/|$))"
)

# Wrong PINs: after 5 tries the PIN screen waits a minute (kept in memory; a restart clears it).
_MAX_TRIES = 5
_LOCK_SECONDS = 60
_failures: dict[str, list[float]] = {}


def _safe_next(raw: str | None) -> str:
    """Only go back to a page of this app (never to another site)."""
    if not raw:
        return "/"
    parsed = urlparse(raw)
    if parsed.netloc and not raw.startswith(("http://", "https://")):
        return "/"  # "//other.site/x" means another site
    path = parsed.path or "/"
    if not path.startswith("/") or path.startswith("//") or path.startswith("/unlock"):
        return "/"
    return path + (f"?{parsed.query}" if parsed.query else "")


async def pin_middleware(request: Request, call_next):
    """Ask for the PIN before a protected page or action, once per device every 30 minutes."""
    if not PROTECTED_PATH_RE.match(request.url.path):
        return await call_next(request)
    db = get_session_factory()()
    try:
        needed = pin_is_set(db) and not unlock_token_ok(db, request.cookies.get(PIN_COOKIE_NAME), int(time.time()))
    finally:
        db.close()
    if not needed:
        return await call_next(request)
    if request.method == "GET":
        target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    else:  # a form was sent from a page: after the PIN, go back to that page and press again
        target = _safe_next(request.headers.get("referer"))
    return RedirectResponse(url=f"/unlock?next={quote(target, safe='')}", status_code=status.HTTP_303_SEE_OTHER)


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _locked_for(request: Request) -> int:
    now = time.time()
    recent = [ts for ts in _failures.get(_client_key(request), []) if now - ts < _LOCK_SECONDS]
    _failures[_client_key(request)] = recent
    return int(_LOCK_SECONDS - (now - recent[0])) + 1 if len(recent) >= _MAX_TRIES else 0


@router.get("/unlock", response_class=HTMLResponse)
def unlock_page(request: Request, next: str = "/", db: Session = Depends(get_db), staff=Depends(get_current_staff)):
    guard = _guard_staff(db, staff)
    if guard:
        return guard
    ctx = build_base_context(request, db, staff)
    ctx.update({"next_url": _safe_next(next), "error": None, "minutes": PIN_UNLOCK_MINUTES})
    return templates.TemplateResponse(request=request, name="unlock.html", context=ctx)


@router.post("/unlock", response_class=HTMLResponse)
def unlock_submit(
    request: Request,
    pin: str = Form(default=""),
    next: str = Form(default="/"),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = _guard_staff(db, staff)
    if guard:
        return guard
    target = _safe_next(next)
    wait = _locked_for(request)
    if not wait and (not pin_is_set(db) or check_pin(db, pin.strip())):
        _failures.pop(_client_key(request), None)
        resp = RedirectResponse(url=target, status_code=status.HTTP_303_SEE_OTHER)
        if pin_is_set(db):
            resp.set_cookie(PIN_COOKIE_NAME, make_unlock_token(db, int(time.time())),
                            max_age=PIN_UNLOCK_MINUTES * 60, httponly=True, samesite="lax")
        return resp
    if not wait:
        _failures.setdefault(_client_key(request), []).append(time.time())
        wait = _locked_for(request)
    ctx = build_base_context(request, db, staff)
    error = t("pin.locked", seconds=wait) if wait else t("pin.wrong")
    ctx.update({"next_url": target, "error": error, "minutes": PIN_UNLOCK_MINUTES})
    return templates.TemplateResponse(request=request, name="unlock.html", context=ctx, status_code=403)


def _zero_credit_suppliers(db: Session) -> int:
    from sqlalchemy import func, select

    from app.ledger.models import Supplier

    stmt = select(func.count()).select_from(Supplier).where(Supplier.active.is_(True), Supplier.credit_days == 0)
    return int(db.scalar(stmt) or 0)


def _settings_ctx(request: Request, db: Session, staff, **extra) -> dict:
    ctx = build_base_context(request, db, staff)
    ctx.update(
        {
            "shop_name_value": get_shop_name(db),
            "credit_days_value": int(get_setting(db, "default_credit_days", 21) or 0),
            "pin_set": pin_is_set(db),
            "zero_credit_suppliers": _zero_credit_suppliers(db),
            "error": None,
            "banner": None,
        }
    )
    ctx.update(extra)
    return ctx


@router.get("/settings", response_class=HTMLResponse)
def settings_page(
    request: Request,
    saved: int = 0,
    credit_applied: int = -1,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
):
    guard = _guard_staff(db, staff)
    if guard:
        return guard
    banner = t("settings.saved") if saved else None
    if credit_applied >= 0:
        banner = t("settings.credit_applied", count=credit_applied)
    ctx = _settings_ctx(request, db, staff, banner=banner)
    return templates.TemplateResponse(request=request, name="settings.html", context=ctx)


@router.post("/settings", response_class=HTMLResponse)
def settings_save(
    request: Request,
    shop_name: str = Form(default=""),
    default_credit_days: str = Form(default=""),
    new_pin: str = Form(default=""),
    new_pin_again: str = Form(default=""),
    remove_pin: bool = Form(default=False),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = _guard_staff(db, staff)
    if guard:
        return guard
    clean_shop = " ".join(shop_name.split())
    days_txt = default_credit_days.strip()
    pin_txt, pin_again = new_pin.strip(), new_pin_again.strip()
    error = None
    if not clean_shop:
        error = t("errors.invalid_shop_name")
    elif not days_txt.isdigit() or int(days_txt) > 365:
        error = t("settings.bad_credit_days")
    elif pin_txt and not valid_pin_format(pin_txt):
        error = t("settings.bad_pin")
    elif pin_txt and pin_txt != pin_again:
        error = t("settings.pin_mismatch")
    if error:
        ctx = _settings_ctx(request, db, staff, error=error, shop_name_value=shop_name, credit_days_value=default_credit_days)
        return templates.TemplateResponse(request=request, name="settings.html", context=ctx, status_code=400)

    device = extract_device_label(request)
    if clean_shop != get_shop_name(db):
        set_setting(db, "shop_name", clean_shop, staff_id=staff.id, device_label=device)
    if int(days_txt) != int(get_setting(db, "default_credit_days", 21) or 0):
        set_setting(db, "default_credit_days", int(days_txt), staff_id=staff.id, device_label=device)
    resp = RedirectResponse(url="/settings?saved=1", status_code=status.HTTP_303_SEE_OTHER)
    if pin_txt:
        set_pin(db, pin_txt, staff_id=staff.id, device_label=device)
        db.flush()
        # The person who just chose the PIN stays unlocked on this device.
        resp.set_cookie(PIN_COOKIE_NAME, make_unlock_token(db, int(time.time())),
                        max_age=PIN_UNLOCK_MINUTES * 60, httponly=True, samesite="lax")
    elif remove_pin and pin_is_set(db):
        set_pin(db, None, staff_id=staff.id, device_label=device)
    db.commit()
    return resp


@router.post("/settings/apply-credit-days")
def apply_default_credit_days(request: Request, db: Session = Depends(get_db), staff=Depends(get_current_staff)) -> Response:
    """Give every supplier that has 0 credit days the shop default (each one stays editable)."""
    guard = _guard_staff(db, staff)
    if guard:
        return guard
    from sqlalchemy import select

    from app.core.audit import record_audit
    from app.core.ids import utc_now_iso
    from app.ledger.models import Supplier

    days = int(get_setting(db, "default_credit_days", 21) or 0)
    changed = 0
    for sup in db.scalars(select(Supplier).where(Supplier.active.is_(True), Supplier.credit_days == 0)).all():
        sup.credit_days = days
        sup.version += 1
        sup.updated_at = utc_now_iso()
        record_audit(db, action="supplier.credit_days_default", entity="supplier", entity_id=sup.id,
                     staff_id=staff.id, device_label=extract_device_label(request),
                     before={"credit_days": 0}, after={"credit_days": days})
        changed += 1
    db.commit()
    return RedirectResponse(url=f"/settings?credit_applied={changed}", status_code=status.HTTP_303_SEE_OTHER)
