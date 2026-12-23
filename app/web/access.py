"""Who may do what: owner-only pages, the menus each staff member sees, and the PIN for owner actions and (switch on) staff money entries."""

from __future__ import annotations

import re
import time
from urllib.parse import quote

from fastapi import Request, status
from fastapi.responses import RedirectResponse

from app.core.db import get_session_factory
from app.core.money import to_paise
from app.people.service import get_setting, get_staff_by_id, pin_is_set, unlock_token_ok
from app.web.deps import STAFF_COOKIE_NAME, build_base_context, safe_next, templates


PIN_COOKIE_NAME = "pharmabill_pin_ok"


# Owner only (and the PIN, once one is set): settings, staff, cancelling or changing confirmed
# records, editing suppliers, opening balances and bank accounts.
OWNER_PATH_RE = re.compile(
    r"^/(settings(/|$)|staff/add$|bills/[^/]+/(void|reopen|edit|suppliers/inline-edit)$|credit-notes/[^/]+/void$"
    r"|bank/tx/[^/]+/void$"
    r"|bank/accounts(/|$)|payments/[^/]+/(void|allocations|edit)$|suppliers/[^/]+/(edit|apply-credit)$)"
)


# Everyday money entries: any staff member, with the PIN only while the owner's switch is on.
STAFF_MONEY_PATH_RE = re.compile(
    r"^/(payments/new(-from-proof)?$|suppliers/[^/]+/credit-notes(/|$)|bank/[^/]+/(tx|read-slip)$)"
)


# Pages of a menu (first match). Photos (/documents/...) belong to several menus and need their unguessable id.
_MENU_PATHS = [
    (re.compile(r"^/(payments|credit-notes|suppliers/[^/]+/(credit-notes|apply-credit)|api/suppliers)(/|$)"), "payments"),
    (re.compile(r"^/(suppliers|dues)(/|$)"), "suppliers"),
    (re.compile(r"^/(medicines|batch-search)(/|$)"), "medicines"),
    (re.compile(r"^/(bills|drafts|gst)(/|$)"), "bills"),
    (re.compile(r"^/bank(/|$)"), "bank"),
]
_REPORT_MENUS = {"bank": {"bank"}, "payments": {"payments"}, "credit_notes": {"payments"}, "bills": {"bills"}, "dues": {"suppliers"}}


def _menus_of(request: Request) -> set[str]:
    """The menus a page belongs to; a person needs all of them."""
    path = request.url.path
    if path.startswith("/reports/export."):  # any other report is the summary: bills and payments
        return _REPORT_MENUS.get(request.query_params.get("report", ""), {"bills", "payments"})
    return next(({menu} for pattern, menu in _MENU_PATHS if pattern.match(path)), set())


async def _sets_opening_balance(request: Request) -> bool:
    """A new supplier with an opening balance: owner only (staff may still add the supplier itself)."""
    if request.method != "POST" or request.url.path != "/suppliers":
        return False
    await request.body()  # read the body first: Starlette then hands the same body on to the route
    form = await request.form()
    return bool(to_paise(form.get("opening_balance_rupees")))


async def pin_middleware(request: Request, call_next):
    """Owner-only actions need the owner, a page needs its menu; owner actions and (switch on) staff money entries need the PIN."""
    path = request.url.path
    owner_only = bool(OWNER_PATH_RE.match(path)) or await _sets_opening_balance(request)
    staff_money = bool(STAFF_MONEY_PATH_RE.match(path))
    menus = _menus_of(request)
    if not (owner_only or staff_money or menus):
        return await call_next(request)
    db = get_session_factory()()
    try:
        staff = get_staff_by_id(db, request.cookies.get(STAFF_COOKIE_NAME))
        if staff is not None and ((owner_only and not staff.is_owner) or not menus <= staff.menu_set):
            ctx = build_base_context(request, db, staff) | {"menu_hidden": not menus <= staff.menu_set}
            return templates.TemplateResponse(request=request, name="owner_only.html", context=ctx, status_code=403)
        needed = (
            staff is not None
            and (owner_only or staff_money)
            and pin_is_set(db)
            and (owner_only or bool(get_setting(db, "pin_for_staff_money", True)))
            and not unlock_token_ok(db, request.cookies.get(PIN_COOKIE_NAME), int(time.time()))
        )
    finally:
        db.close()
    if not needed:  # no staff picked yet: the page itself sends them to pick a name
        return await call_next(request)
    again = ""
    if request.method == "GET":
        target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    else:  # a form was sent from a page: after the PIN, go back to that page and press again
        target, again = safe_next(request.headers.get("referer")), "&again=1"
    return RedirectResponse(url=f"/unlock?next={quote(target, safe='')}{again}", status_code=status.HTTP_303_SEE_OTHER)
