"""First-run setup, Settings (shop name, credit days, PIN, staff), picking who uses this device, and the PIN screen."""

from __future__ import annotations

import shutil
import time
from typing import Literal

from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.bills.service import refresh_automatic_due_dates
from app.core.audit import record_audit
from app.core.config import get_settings
from app.core.db import acquire_write_lock, get_db
from app.core.errors import InputError
from app.core.i18n import t
from app.core.ids import today_iso, utc_now_iso
from app.core.money import fmt_rupees, to_paise
from app.people.models import MENUS, Staff
from app.people.service import (
    PIN_UNLOCK_MINUTES,
    check_pin,
    create_staff,
    ensure_default_settings,
    get_setting,
    get_shop_name,
    get_staff_by_id,
    has_any_staff,
    list_active_staff,
    make_unlock_token,
    pin_is_set,
    set_pin,
    set_setting,
    set_staff_menus,
    valid_pin_format,
)
from app.reports.all_data import browse_table, export_all_data_zip
from app.reports.fresh_start import start_fresh
from app.suppliers.models import Supplier
from app.web.access import PIN_COOKIE_NAME
from app.web.deps import (
    STAFF_COOKIE_NAME,
    build_base_context,
    extract_device_label,
    get_current_staff,
    guard_staff,
    lan_base_url,
    safe_next,
    templates,
)


router = APIRouter()


# Wrong PINs: after 5 tries the PIN screen waits a minute (kept in memory; a restart clears it).
_MAX_TRIES = 5


_LOCK_SECONDS = 60


_failures: dict[str, list[float]] = {}


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _locked_for(request: Request) -> int:
    now = time.time()
    recent = [ts for ts in _failures.get(_client_key(request), []) if now - ts < _LOCK_SECONDS]
    _failures[_client_key(request)] = recent
    return int(_LOCK_SECONDS - (now - recent[0])) + 1 if len(recent) >= _MAX_TRIES else 0


@router.get("/unlock", response_class=HTMLResponse)
def unlock_page(
    request: Request, next: str = "/", again: int = 0, db: Session = Depends(get_db), staff=Depends(get_current_staff)
):
    guard = guard_staff(db, staff)
    if guard:
        return guard
    ctx = build_base_context(request, db, staff)
    ctx.update({"next_url": safe_next(next), "again": bool(again), "error": None, "minutes": PIN_UNLOCK_MINUTES})
    return templates.TemplateResponse(request=request, name="unlock.html", context=ctx)


@router.post("/unlock", response_class=HTMLResponse)
def unlock_submit(
    request: Request,
    pin: str = Form(default=""),
    next: str = Form(default="/"),
    again: int = Form(default=0),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    target = safe_next(next)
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
    ctx.update({"next_url": target, "again": bool(again), "error": error, "minutes": PIN_UNLOCK_MINUTES})
    return templates.TemplateResponse(request=request, name="unlock.html", context=ctx, status_code=403)


def _zero_credit_suppliers(db: Session) -> int:
    stmt = select(func.count()).select_from(Supplier).where(Supplier.active.is_(True), Supplier.credit_days == 0)
    return int(db.scalar(stmt) or 0)


def _settings_ctx(request: Request, db: Session, staff, **extra) -> dict:
    ctx = build_base_context(request, db, staff)
    ctx.update(
        {
            "shop_name_value": get_shop_name(db),
            "credit_days_value": int(get_setting(db, "default_credit_days", 21) or 0),
            "payment_modes_value": ", ".join(get_setting(db, "payment_modes")),
            "payment_modes": get_setting(db, "payment_modes"),
            "tolerance_value": fmt_rupees(int(get_setting(db, "total_tolerance_minor"))),
            "pin_set": pin_is_set(db),
            "pin_for_staff_money": bool(get_setting(db, "pin_for_staff_money", True)),
            "staff_list": list_active_staff(db),
            "all_menus": MENUS,
            "section": request.query_params.get("section", ""),  # the one that is open
            "zero_credit_suppliers": _zero_credit_suppliers(db),
            "lan_url": lan_base_url(request),
            "local_url": f"http://localhost:{request.url.port or get_settings().port}",
            "tesseract_found": shutil.which("tesseract") is not None,
            "server_started_at": getattr(request.app.state, "started_at", ""),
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
    bills_moved: int = 0,
    staff_added: int = 0,
    fresh: int = 0,
    photos_left: int = 0,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
):
    guard = guard_staff(db, staff)
    if guard:
        return guard
    banner = t("settings.saved") if saved else None
    if staff_added:
        banner = t("settings.staff_added" if staff_added == 1 else "settings.menus_saved")
    if credit_applied >= 0:
        banner = t("settings.credit_applied", count=credit_applied, bills=bills_moved)
    if fresh:
        banner = t("settings.fresh_photos_left", count=photos_left) if photos_left else t("settings.fresh_banner")
    ctx = _settings_ctx(request, db, staff, banner=banner)
    return templates.TemplateResponse(request=request, name="settings.html", context=ctx)


@router.post("/settings", response_class=HTMLResponse)
def settings_save(
    request: Request,
    shop_name: str = Form(default=""),
    default_credit_days: str = Form(default=""),
    payment_modes: str | None = Form(default=None),
    default_mode: str = Form(default=""),
    total_tolerance_rupees: str | None = Form(default=None),
    new_pin: str = Form(default=""),
    new_pin_again: str = Form(default=""),
    remove_pin: bool = Form(default=False),
    pin_for_staff_money: bool = Form(default=False),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    clean_shop = " ".join(shop_name.split())
    days_txt = default_credit_days.strip()
    pin_txt, pin_again = new_pin.strip(), new_pin_again.strip()
    # Not sent = not changed.
    modes = list(dict.fromkeys(" ".join(m.split()) for m in (payment_modes or "").split(",") if m.strip()))
    if default_mode in modes and default_mode != get_setting(db, "payment_modes")[0]:  # chosen in the drop-down
        modes = [default_mode, *(m for m in modes if m != default_mode)]
    tolerance = to_paise(total_tolerance_rupees, allow_negative=False, max_rupees=1000, strict=True)
    error = None
    if not clean_shop:
        error = t("errors.invalid_shop_name")
    elif not days_txt.isdigit() or int(days_txt) > 365:
        error = t("settings.bad_credit_days")
    elif payment_modes is not None and (not modes or any(len(m) > 40 for m in modes)):
        error = t("settings.bad_payment_modes")
    elif total_tolerance_rupees is not None and tolerance is None:
        error = t("settings.bad_tolerance")
    elif pin_txt and not valid_pin_format(pin_txt):
        error = t("settings.bad_pin")
    elif pin_txt and pin_txt != pin_again:
        error = t("settings.pin_mismatch")
    if error:
        section = "pin" if pin_txt else "pay" if error == t("settings.bad_payment_modes") else "shop"
        ctx = _settings_ctx(request, db, staff, error=error, section=section, shop_name_value=shop_name, credit_days_value=default_credit_days,
                            payment_modes_value=payment_modes or "", tolerance_value=total_tolerance_rupees or "")
        return templates.TemplateResponse(request=request, name="settings.html", context=ctx, status_code=400)

    device = extract_device_label(request)
    if clean_shop != get_shop_name(db):
        set_setting(db, "shop_name", clean_shop, staff_id=staff.id, device_label=device)
    if int(days_txt) != int(get_setting(db, "default_credit_days", 21) or 0):
        set_setting(db, "default_credit_days", int(days_txt), staff_id=staff.id, device_label=device)
    if modes and modes != get_setting(db, "payment_modes"):
        set_setting(db, "payment_modes", modes, staff_id=staff.id, device_label=device)
    if tolerance is not None and tolerance != int(get_setting(db, "total_tolerance_minor")):
        set_setting(db, "total_tolerance_minor", tolerance, staff_id=staff.id, device_label=device)
    # The switch is shown (and sent) only once a PIN exists; before that its default stays.
    if pin_is_set(db) and pin_for_staff_money != bool(get_setting(db, "pin_for_staff_money", True)):
        set_setting(db, "pin_for_staff_money", pin_for_staff_money, staff_id=staff.id, device_label=device)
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


@router.get("/settings/export.zip")
def export_all_data(request: Request, db: Session = Depends(get_db), staff=Depends(get_current_staff)) -> Response:
    """Owner only (OWNER_PATH_RE): every table as CSV plus a database copy, in one ZIP."""
    guard = guard_staff(db, staff)
    if guard:
        return guard
    content = export_all_data_zip()
    record_audit(db, action="export_all", entity="database", entity_id="all", staff_id=staff.id,
                 device_label=extract_device_label(request))
    db.commit()
    return Response(
        content=content,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="pharmabill-data-{today_iso()}.zip"'},
    )


@router.post("/settings/staff/{staff_id}/menus")
def staff_menus_save(
    staff_id: str,
    request: Request,
    menus: list[str] = Form(default=[]),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """Owner only (OWNER_PATH_RE): which menus this person sees."""
    guard = guard_staff(db, staff)
    if guard:
        return guard
    set_staff_menus(db, staff_id=staff_id, menus=menus, actor_staff_id=staff.id, device_label=extract_device_label(request))
    db.commit()
    return RedirectResponse(url="/settings?staff_added=2&section=staff", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/settings/database", response_class=HTMLResponse)
def database_page(
    request: Request, table: str = "bills", q: str = "", page: int = 1, db: Session = Depends(get_db), staff=Depends(get_current_staff)
) -> Response:
    """Owner only (OWNER_PATH_RE): look at every table. Nothing can be changed here."""
    guard = guard_staff(db, staff)
    if guard:
        return guard
    ctx = build_base_context(request, db, staff)
    ctx.update(browse_table(db, table, q.strip(), page))
    return templates.TemplateResponse(request=request, name="database.html", context=ctx)


@router.post("/settings/start-fresh")
def start_fresh_route(
    request: Request,
    word: str = Form(default=""),
    photos: Literal["keep", "delete"] = Form(default="keep"),
    also: list[str] = Form(default=[]),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """Owner only (OWNER_PATH_RE): test bills and money are put away, the master lists stay."""
    guard = guard_staff(db, staff)
    if guard:
        return guard
    error = None
    if " ".join(word.upper().split()) != "START FRESH":
        error = t("settings.fresh_wrong")
    else:
        try:
            left = start_fresh(db, delete_photos=photos == "delete", also=frozenset(also), staff_id=staff.id,
                               device_label=extract_device_label(request))
        except InputError as exc:
            db.rollback()
            error = str(exc)
    if error:
        ctx = _settings_ctx(request, db, staff, error=error, section="data")
        return templates.TemplateResponse(request=request, name="settings.html", context=ctx, status_code=400)
    return RedirectResponse(url=f"/settings?fresh=1&photos_left={left}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/settings/apply-credit-days")
def apply_default_credit_days(request: Request, db: Session = Depends(get_db), staff=Depends(get_current_staff)) -> Response:
    """Give every supplier that has 0 credit days the shop default, and their bills the due date that follows from it."""
    guard = guard_staff(db, staff)
    if guard:
        return guard

    acquire_write_lock(db)
    days = int(get_setting(db, "default_credit_days", 21) or 0)
    changed = moved = 0
    for sup in db.scalars(select(Supplier).where(Supplier.active.is_(True), Supplier.credit_days == 0)).all():
        sup.credit_days = days
        sup.version += 1
        sup.updated_at = utc_now_iso()
        record_audit(db, action="supplier.credit_days_default", entity="supplier", entity_id=sup.id,
                     staff_id=staff.id, device_label=extract_device_label(request),
                     before={"credit_days": 0}, after={"credit_days": days})
        moved += refresh_automatic_due_dates(db, supplier=sup, staff_id=staff.id, device_label=extract_device_label(request))
        changed += 1
    db.commit()
    return RedirectResponse(url=f"/settings?credit_applied={changed}&bills_moved={moved}", status_code=status.HTTP_303_SEE_OTHER)


def _set_staff_cookie(resp: Response, staff_id: str) -> None:
    resp.set_cookie(key=STAFF_COOKIE_NAME, value=staff_id, max_age=365 * 86400, httponly=False, samesite="lax")


def _pick_page(request: Request, db: Session, staff, *, error: str | None = None, status_code: int = 200) -> Response:
    ctx = build_base_context(request, db, staff)
    ctx.update({"staff_list": list_active_staff(db), "pin_set": pin_is_set(db), "error": error})
    return templates.TemplateResponse(request=request, name="pick_staff.html", context=ctx, status_code=status_code)


@router.get("/staff/pick", response_class=HTMLResponse)
def pick_staff_page(request: Request, db: Session = Depends(get_db), current_staff=Depends(get_current_staff)) -> Response:
    if not has_any_staff(db):
        return RedirectResponse(url="/bootstrap", status_code=status.HTTP_303_SEE_OTHER)
    return _pick_page(request, db, current_staff)


@router.post("/staff/select", response_class=HTMLResponse)
def select_staff_submit(
    request: Request,
    staff_id: str = Form(...),
    pin: str = Form(default=""),
    db: Session = Depends(get_db),
    current_staff=Depends(get_current_staff),
) -> Response:
    """Staff names are free to pick; the owner's name needs the PIN (once one is set)."""
    person = get_staff_by_id(db, staff_id)
    if person is None:
        return RedirectResponse(url="/staff/pick", status_code=status.HTTP_303_SEE_OTHER)
    resp = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    if person.is_owner and pin_is_set(db):
        wait = _locked_for(request)
        if wait or not check_pin(db, pin.strip()):
            if not wait:
                _failures.setdefault(_client_key(request), []).append(time.time())
                wait = _locked_for(request)
            error = t("pin.locked", seconds=wait) if wait else t("pin.wrong")
            return _pick_page(request, db, current_staff, error=error, status_code=403)
        _failures.pop(_client_key(request), None)
        resp.set_cookie(PIN_COOKIE_NAME, make_unlock_token(db, int(time.time())),
                        max_age=PIN_UNLOCK_MINUTES * 60, httponly=True, samesite="lax")
    else:
        resp.delete_cookie(PIN_COOKIE_NAME)  # a new person: the last one's PIN unlock ends here
    _set_staff_cookie(resp, person.id)
    return resp


@router.post("/staff/add", response_class=HTMLResponse)
def add_staff_submit(
    request: Request,
    staff_name: str = Form(...),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """Owner only (see OWNER_PATH_RE): add a staff member from Settings."""
    guard = guard_staff(db, staff)
    if guard:
        return guard
    try:
        create_staff(db, name=staff_name, actor_staff_id=staff.id, device_label=extract_device_label(request))
    except ValueError as exc:
        db.rollback()
        ctx = _settings_ctx(request, db, staff, error=str(exc), section="staff")
        return templates.TemplateResponse(request=request, name="settings.html", context=ctx, status_code=400)
    db.commit()
    return RedirectResponse(url="/settings?staff_added=1&section=staff", status_code=status.HTTP_303_SEE_OTHER)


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
