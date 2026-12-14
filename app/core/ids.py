"""ULID identifiers and ISO 8601 date/time helpers."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from ulid import ULID


def new_id() -> str:
    """Generate a new 26-character lexicographically sortable ULID string."""
    return str(ULID())


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO 8601 format."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def today_iso() -> str:
    """Return current local date in ISO 8601 YYYY-MM-DD format."""
    return date.today().isoformat()


def local_day_utc_bounds(day_iso: str) -> tuple[str, str]:
    """Return [start, end) UTC timestamps (as stored in *_at columns) for a local calendar day.

    Timestamps are saved in UTC but staff think in shop time (IST), so "confirmed today"
    must compare against the local day converted to UTC.
    """
    start_local = datetime.combine(date.fromisoformat(day_iso), datetime.min.time()).astimezone()
    end_local = start_local + timedelta(days=1)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return start_local.astimezone(UTC).strftime(fmt), end_local.astimezone(UTC).strftime(fmt)
