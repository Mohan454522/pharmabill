"""Date filters shared by every page: Today / Week / Month / FY ... buttons and typed From/To dates."""

from __future__ import annotations

from datetime import date, timedelta

from app.core.ids import today_iso, validate_iso_date


VALID_PRESETS = ("today", "yesterday", "week", "last_week", "month", "last_month", "fy", "all")


def resolve_period_dates(
    preset: str = "",
    date_from: str = "",
    date_to: str = "",
    *,
    as_of: date | None = None,
) -> tuple[str, str, str]:
    """Resolve Today/Yesterday/This Week/Last Week/This Month/Last Month/FY/All or custom ISO dates."""
    today_d = as_of or date.fromisoformat(today_iso())
    clean_p = (preset or "").strip().lower()
    if clean_p == "today":
        iso = today_d.isoformat()
        return iso, iso, "today"
    if clean_p == "yesterday":
        y = (today_d - timedelta(days=1)).isoformat()
        return y, y, "yesterday"
    if clean_p == "week":
        mon = today_d - timedelta(days=today_d.weekday())
        return mon.isoformat(), today_d.isoformat(), "week"
    if clean_p == "last_week":
        cur_mon = today_d - timedelta(days=today_d.weekday())
        return (cur_mon - timedelta(days=7)).isoformat(), (cur_mon - timedelta(days=1)).isoformat(), "last_week"
    if clean_p == "month":
        return today_d.replace(day=1).isoformat(), today_d.isoformat(), "month"
    if clean_p == "last_month":
        first_cur = today_d.replace(day=1)
        last_prev = first_cur - timedelta(days=1)
        return last_prev.replace(day=1).isoformat(), last_prev.isoformat(), "last_month"
    if clean_p == "fy":
        fy_year = today_d.year if today_d.month >= 4 else today_d.year - 1
        return date(fy_year, 4, 1).isoformat(), today_d.isoformat(), "fy"
    if clean_p == "all":
        return "", "", "all"

    eff_from = validate_iso_date(date_from, "From date") if date_from and date_from.strip() else ""
    eff_to = validate_iso_date(date_to, "To date") if date_to and date_to.strip() else ""
    if eff_from and eff_to and eff_from > eff_to:
        eff_from, eff_to = eff_to, eff_from
    return eff_from, eff_to, ""


PERIOD_KEYS = ("today", "yesterday", "week", "last_week", "month", "last_month", "fy", "all")


def resolve_period_choice(
    period: str = "",
    preset: str = "",
    date_from: str = "",
    date_to: str = "",
    *,
    default: str = "",
    as_of: date | None = None,
) -> tuple[str, str, str]:
    """The one rule for every date filter (Register, Reports, Bank).

    period    = the Today/Week/Month... button just pressed: always wins.
    preset    = the button that was active before (a hidden field), kept when Apply or Enter is
                pressed, unless the From/To boxes were changed to other dates (then they win).
    date_from/date_to = typed dates.
    default   = what to show when nothing is chosen.
    Returns (from, to, active_button); active_button is "" for typed dates.
    """
    clean_period = (period or "").strip().lower()
    if clean_period in PERIOD_KEYS:
        return resolve_period_dates(clean_period, as_of=as_of)
    clean_preset = (preset or "").strip().lower()
    typed_from, typed_to = (date_from or "").strip(), (date_to or "").strip()
    if clean_preset in PERIOD_KEYS:
        p_from, p_to, p_key = resolve_period_dates(clean_preset, as_of=as_of)
        if (not typed_from and not typed_to) or (typed_from, typed_to) == (p_from, p_to):
            return p_from, p_to, p_key
    if typed_from or typed_to:
        return resolve_period_dates("", typed_from, typed_to, as_of=as_of)
    if default in PERIOD_KEYS:
        return resolve_period_dates(default, as_of=as_of)
    return "", "", ""
