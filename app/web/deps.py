"""FastAPI web dependencies, templates, filters, and device/staff resolution."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlsplit, urlunsplit

from fastapi import Depends, Request, UploadFile
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from starlette.datastructures import FormData

from app.bills.drafts import count_drafts
from app.bills.medicines import mrp_questions
from app.capture.models import Document
from app.capture.service import get_storage, store_uploaded_file
from app.core.config import get_lan_ip, get_settings
from app.core.db import get_db
from app.core.i18n import t
from app.core.ids import fmt_date, fmt_datetime
from app.core.money import fmt_rupees
from app.core.release_notes import get_release_notes
from app.ocr.bank_ocr import ParsedBankProof, extract_bank_proof
from app.people.models import Staff
from app.people.service import get_setting, get_shop_name, get_staff_by_id, has_any_staff


STAFF_COOKIE_NAME = "pharmabill_staff_id"
WEB_DIR = Path(__file__).resolve().parent
# Shared templates (shell, macros) first, then each feature's own folder. Names are unique across folders.
TEMPLATE_DIRS = [WEB_DIR / "templates", *sorted(p for p in WEB_DIR.parent.glob("*/templates") if p.parent != WEB_DIR)]
STATIC_DIR = WEB_DIR / "static"


def format_expiry_mmyy(expiry_date: str | None, expiry_raw: str | None = None) -> str:
    """Format ISO YYYY-MM-DD expiry date as MM/YY."""
    if expiry_date and len(expiry_date) >= 7 and expiry_date[4] == "-":
        yyyy = expiry_date[:4]
        mm = expiry_date[5:7]
        return f"{mm}/{yyyy[2:]}"
    return expiry_raw or ""


def get_static_version(fallback: str) -> str:
    """Return mtime-based asset cache key so browsers fetch updated CSS/JS immediately."""
    try:
        mtimes = [int(p.stat().st_mtime) for p in STATIC_DIR.rglob("*") if p.is_file()]
        return f"{fallback}-{max(mtimes)}" if mtimes else fallback
    except OSError:
        return fallback


def rupees(minor: int | None) -> str:
    """Money on screen: 18420000 -> "₹1,84,200.00", -50000 -> "−₹500.00", None -> "–"."""
    return fmt_rupees(minor, empty="–", grouped=True, prefix="₹", minus="−")


templates = Jinja2Templates(directory=TEMPLATE_DIRS)
templates.env.globals["t"] = t
templates.env.globals["format_minor"] = fmt_rupees  # input values only (plain 1842.50)
templates.env.globals["rupees"] = rupees
templates.env.filters["dmy"] = lambda d, short=False: fmt_date(d, short=short)
templates.env.filters["dmy_time"] = fmt_datetime
templates.env.globals["format_expiry"] = format_expiry_mmyy


def lan_base_url(request: Request) -> str:
    """The address phones on the shop Wi-Fi use (shown with the QR code in Settings)."""
    return f"http://{get_lan_ip()}:{request.url.port or get_settings().port}"


def extract_device_label(request: Request) -> str:
    """Derive a short readable device label from client IP and User-Agent."""
    client_host = request.client.host if request.client else "local"
    ua = request.headers.get("user-agent", "")
    ua_lower = ua.lower()
    if "android" in ua_lower:
        kind = "Android"
    elif "iphone" in ua_lower or "ipad" in ua_lower:
        kind = "iOS"
    elif "windows" in ua_lower:
        kind = "Windows"
    elif "macintosh" in ua_lower:
        kind = "Mac"
    else:
        kind = "Browser"
    return f"{kind}@{client_host}"[:128]


def get_current_staff(request: Request, db: Session = Depends(get_db)) -> Staff | None:
    """Resolve current staff member from device cookie."""
    staff_id = request.cookies.get(STAFF_COOKIE_NAME)
    return get_staff_by_id(db, staff_id)


MRP_QUESTION_PAGES = ("/", "/drafts", "/bills", "/medicines", "/gst")  # Home and the pages with the Bills tabs


def build_base_context(
    request: Request,
    db: Session,
    staff: Staff | None = None,
) -> dict[str, object]:
    """Build common Jinja2 template context."""
    settings = get_settings()
    drafts_count = count_drafts(db) if staff is not None else 0
    return {
        "request": request,
        "active_path": request.url.path,
        "shop_name": get_shop_name(db),
        "current_staff": staff,
        "is_owner": bool(staff is not None and staff.is_owner),
        "has_staff": has_any_staff(db),
        "drafts_count": drafts_count,
        "mrp_question_count": len(mrp_questions(db)) if request.url.path in MRP_QUESTION_PAGES else 0,
        "default_credit_days": int(get_setting(db, "default_credit_days", 21) or 0),
        "app_version": settings.app_version,
        "static_version": get_static_version(settings.app_version),
        "release_notes": get_release_notes(settings.app_version),
    }


def guard_staff(db: Session, staff: Staff | None) -> RedirectResponse | None:
    """Redirect unauthenticated/unbootstrapped requests to staff selection or setup."""
    if not has_any_staff(db):
        return RedirectResponse(url="/bootstrap", status_code=303)
    if staff is None:
        return RedirectResponse(url="/staff/pick", status_code=303)
    return None


async def read_form(request: Request) -> FormData:
    """The posted form, for routes with free-named fields. Those routes stay plain `def`: FastAPI then runs them
    in a worker thread, so a slow save or photo never stops the other phones."""
    return await request.form()


def store_and_read_proof_file(db: Session, file: UploadFile) -> tuple["Document", "ParsedBankProof"]:
    """Save an uploaded GPay / Cheque / Deposit Slip photo and extract OCR metadata."""
    content = file.file.read()
    if not content:
        raise ValueError("Uploaded proof image is empty.")
    doc, _ = store_uploaded_file(
        db,
        filename=file.filename or "proof.jpg",
        content=content,
        bill_id=None,
    )
    db.commit()  # reading takes seconds: do not keep the database locked for the other phones
    orig_path = get_storage().resolve_path(doc.storage_path)
    parsed = extract_bank_proof(orig_path)
    return doc, parsed


# ?banner=key after a redirect -> the toast text (also read by the Payments list, reports/routes.py).
BANNERS = {
    "medicine_saved": "medicines.saved_banner",
    "medicine_hidden": "medicines.hidden_banner",
    "medicine_mrp_kept": "medicines.mrp_kept_banner",
    "created": "suppliers.saved_supplier_banner",
    "updated": "suppliers.saved_supplier_banner",
    "payment_saved": "suppliers.saved_payment_banner",
    "split_saved": "suppliers.saved_split_banner",
    "payment_voided": "suppliers.voided_payment_banner",
    "cn_saved": "suppliers.saved_cn_banner",
    "cn_voided": "suppliers.voided_cn_banner",
    "credit_applied": "suppliers.credit_applied_banner",
}


def banner_message(key: str | None) -> str | None:
    """The toast for ?banner=key, or None for an unknown key."""
    return t(BANNERS[key]) if key in BANNERS else None


def with_banner(url: str, key: str, value: str = "") -> str:
    """Add ?banner=key (or ?error=value) to a page address, replacing an old one."""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k not in {"banner", "error"}]
    query.append((key, value) if key == "error" else ("banner", key))
    return urlunsplit(("", "", parts.path, urlencode(query), ""))


def safe_next(raw: object, default: str = "/") -> str:
    """Only go back to a page of this app (never to another site); nothing given -> `default`."""
    if not raw:
        return default
    raw = str(raw)
    parsed = urlparse(raw)
    if parsed.netloc and not raw.startswith(("http://", "https://")):
        return "/"  # "//other.site/x" means another site
    path = parsed.path or "/"
    if not path.startswith("/") or path.startswith("//") or path.startswith("/unlock"):
        return "/"
    return path + (f"?{parsed.query}" if parsed.query else "")
