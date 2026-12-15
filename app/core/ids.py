"""ULID identifiers and ISO 8601 date/time helpers."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

from ulid import ULID

from app.core.config import get_settings

# Month names as printed on bills ("Nov", "NOV", "Sept") -> month number. Look up with .lower()[:3].
MONTH_NUMBERS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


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
