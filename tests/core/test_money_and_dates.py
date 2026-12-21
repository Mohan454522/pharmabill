"""Rupees in and out (paise), shop-time dates and the date filter rules."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.core.errors import InputError
from app.core.ids import fmt_date, fmt_datetime, local_day_utc_bounds, today_iso
from app.core.keys import bill_no_key
from app.core.money import fmt_rupees, parse_rupees_to_minor, to_paise
from app.core.periods import resolve_period_choice, resolve_period_dates


def test_period_choice_rules() -> None:
    ref = date(2026, 12, 15)
    # A pressed button wins over everything.
    assert resolve_period_choice("today", "month", "2026-01-01", "2026-01-31", as_of=ref) == ("2026-12-15", "2026-12-15", "today")
    # Apply / Enter keeps the active button when the dates were not changed...
    assert resolve_period_choice("", "month", "2026-12-01", "2026-12-15", as_of=ref) == ("2026-12-01", "2026-12-15", "month")
    # ...but typed dates win once they differ from it.
    assert resolve_period_choice("", "month", "2026-11-01", "2026-11-30", as_of=ref) == ("2026-11-01", "2026-11-30", "")
    # "All time" sticks after Apply (it used to fall back to This Month).
    assert resolve_period_choice("", "all", "", "", default="month", as_of=ref) == ("", "", "all")
    assert resolve_period_choice("", "", "", "", default="month", as_of=ref) == ("2026-12-01", "2026-12-15", "month")
    assert resolve_period_choice("bogus", "", "", "", as_of=ref) == ("", "", "")


def test_resolve_period_dates_presets() -> None:
    ref = date(2026, 12, 4)
    assert resolve_period_dates("today", "", "", as_of=ref) == ("2026-12-04", "2026-12-04", "today")
    assert resolve_period_dates("yesterday", "", "", as_of=ref) == ("2026-12-03", "2026-12-03", "yesterday")
    assert resolve_period_dates("week", "", "", as_of=ref) == ("2026-11-30", "2026-12-04", "week")
    assert resolve_period_dates("last_week", "", "", as_of=ref) == ("2026-11-23", "2026-11-29", "last_week")
    assert resolve_period_dates("month", "", "", as_of=ref) == ("2026-12-01", "2026-12-04", "month")
    assert resolve_period_dates("last_month", "", "", as_of=ref) == ("2026-11-01", "2026-11-30", "last_month")
    assert resolve_period_dates("fy", "", "", as_of=ref) == ("2026-04-01", "2026-12-04", "fy")
    assert resolve_period_dates("all", "", "", as_of=ref) == ("", "", "all")
    assert resolve_period_dates("", "2026-12-04", "2026-11-01", as_of=ref) == ("2026-11-01", "2026-12-04", "")


def test_today_is_shop_time_not_pc_time() -> None:
    now_ist = datetime.now(UTC).timestamp() + 330 * 60
    assert today_iso() == datetime.fromtimestamp(now_ist, UTC).date().isoformat()
    assert local_day_utc_bounds("2026-12-14") == ("2026-12-13T18:30:00Z", "2026-12-14T18:30:00Z")


def test_money_conversion_precision() -> None:
    assert parse_rupees_to_minor("980.00") == 98000
    assert parse_rupees_to_minor("1,234.50") == 123450
    assert parse_rupees_to_minor("-0.32") == -32
    assert parse_rupees_to_minor("") is None
    assert fmt_rupees(98000) == "980.00"
    assert fmt_rupees(-32) == "-0.32"
    assert fmt_rupees(None) == ""


def test_money_helper_parses_commas_symbols_and_rejects_nan() -> None:
    assert to_paise("12,500.50") == 1250050
    assert to_paise("₹ 500") == 50000
    assert to_paise("5266-00") == 526600
    assert to_paise("10.125") == 1013  # half-up, as bills round
    assert to_paise("NaN") is None and to_paise("Infinity") is None and to_paise("abc") is None
    assert to_paise("-5", allow_negative=False) is None
    assert fmt_rupees(1250050) == "12500.50"
    assert fmt_rupees(-5) == "-0.05"
    # Indian grouping: last 3 digits, then pairs (lakh, crore)
    assert fmt_rupees(123456789, grouped=True, prefix="Rs ") == "Rs 12,34,567.89"
    assert fmt_rupees(18420000, grouped=True) == "1,84,200.00"
    assert fmt_rupees(99900, grouped=True) == "999.00" and fmt_rupees(100000, grouped=True) == "1,000.00"
    assert fmt_rupees(-50000, grouped=True, prefix="₹", minus="−") == "−₹500.00"
    assert fmt_rupees(None, empty="-") == "-"
    # Dates on screen: "19 Dec 2020"; stored UTC timestamps shown in shop time (IST)
    assert fmt_date("2020-12-19") == "19 Dec 2020" and fmt_date(None) == "–"
    assert fmt_date(today_iso(), short=True).count(" ") == 1
    assert fmt_datetime("2020-12-19T10:35:00Z") == "19 Dec 2020, 4:05 pm"
    assert bill_no_key("inv/12") == bill_no_key("INV-12") == bill_no_key("INV 12") == "INV12"


def test_rupee_text_with_currency_marks_and_strict_form_input() -> None:
    import pytest

    from app.core.money import to_paise
    from app.core.errors import InputError
    from app.core.money import parse_rupees_to_minor

    for text, paise in [("500/-", 50000), ("Rs.500/-", 50000), ("INR 500", 50000), ("₹ 1,250.50/-", 125050), ("rs 12.5", 1250)]:
        assert to_paise(text) == paise and parse_rupees_to_minor(text) == paise
    assert to_paise("1e3") is None and to_paise("10.125") == 1013  # OCR keeps rounding bills' 3rd decimal
    for typed in ("1e3", "10.125", "1.5.0"):
        with pytest.raises(InputError):
            parse_rupees_to_minor(typed)
