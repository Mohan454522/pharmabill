"""ULID identifiers and ISO 8601 date/time helpers."""

from __future__ import annotations

import calendar
import re
from datetime import UTC, date, datetime, timedelta, timezone

from ulid import ULID

from app.core.config import get_settings
from app.core.errors import InputError

# Month names as printed on bills ("Nov", "NOV", "Sept") -> month number. Look up with .lower()[:3].
MONTH_NUMBERS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

EXPIRY_RE = re.compile(
    r"\b(0?[1-9]|1[0-2])\s*[/\-.]\s*(\d{4}|\d{2})\b"
    r"|\b(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|SEPT|OCT|NOV|DEC)[A-Z]*\s*[-/' ]?\s*(\d{4}|\d{2})\b",
    re.IGNORECASE,
)


def new_id() -> str:
    """Generate a new 26-character lexicographically sortable ULID string."""
    return str(ULID())


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO 8601 format."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def shop_tz() -> timezone:
    """The shop's time zone (IST by default). A fixed offset, so Windows needs no tz database."""
    return timezone(timedelta(minutes=get_settings().shop_utc_offset_minutes))


def today_iso() -> str:
    """Return today's date in the shop's time zone, YYYY-MM-DD, whatever the PC clock zone is."""
    return datetime.now(shop_tz()).date().isoformat()


def local_day_utc_bounds(day_iso: str) -> tuple[str, str]:
    """Return [start, end) UTC timestamps (as stored in *_at columns) for a local calendar day.

    Timestamps are saved in UTC but staff think in shop time (IST), so "confirmed today"
    must compare against the local day converted to UTC.
    """
    start_local = datetime.combine(date.fromisoformat(day_iso), datetime.min.time(), tzinfo=shop_tz())
    end_local = start_local + timedelta(days=1)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return start_local.astimezone(UTC).strftime(fmt), end_local.astimezone(UTC).strftime(fmt)


def local_date_of(ts: str | None) -> str | None:
    """'2026-12-15T07:20:00Z' (UTC, as stored) -> '2026-12-15', the shop-time day it happened."""
    if not ts:
        return None
    try:
        when = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return ts[:10]
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return when.astimezone(shop_tz()).date().isoformat()


def fmt_date(day_iso: str | None, *, short: bool = False, empty: str = "–") -> str:
    """'2026-12-19' -> '19 Dec 2026' (short=True drops the year when it is this year)."""
    if not day_iso:
        return empty
    try:
        day = date.fromisoformat(str(day_iso)[:10])
    except ValueError:
        return str(day_iso)
    if short and day.year == datetime.now(shop_tz()).year:
        return f"{day.day} {day:%b}"
    return f"{day.day} {day:%b %Y}"


def fmt_datetime(ts: str | None, *, empty: str = "–") -> str:
    """'2026-12-19T10:35:00Z' (UTC, as stored) -> '19 Dec, 4:05 pm' in shop time (year added if not this year)."""
    if not ts:
        return empty
    try:
        when = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return str(ts)
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    local = when.astimezone(shop_tz())
    hour = local.hour % 12 or 12
    year = "" if local.year == datetime.now(shop_tz()).year else f" {local.year}"
    return f"{local.day} {local:%b}{year}, {hour}:{local:%M} {'am' if local.hour < 12 else 'pm'}"


def validate_iso_date(val: str | None, field_label: str) -> str:
    """Validate required YYYY-MM-DD date string."""
    if not val:
        raise InputError(f"{field_label} is required.")
    try:
        return date.fromisoformat(val.strip()).isoformat()
    except ValueError as exc:
        raise InputError(f"{field_label} must be YYYY-MM-DD.") from exc


def parse_expiry(token: str | None) -> tuple[str | None, str | None]:
    """'5/28', '05/2028', 'MAY-28' -> ('2028-05-31', raw). Expiry is stored as the month's last day."""
    if not token:
        return None, None
    m = EXPIRY_RE.search(token.upper())
    if not m:
        return None, None
    if m.group(1):
        month, year_txt = int(m.group(1)), m.group(2)
    else:
        month, year_txt = MONTH_NUMBERS[m.group(3)[:3].lower()], m.group(4)
    year = int(year_txt)
    if year < 100:
        year += 2000
    if not 2015 <= year <= 2045:
        return None, None
    return date(year, month, calendar.monthrange(year, month)[1]).isoformat(), m.group(0).strip()
