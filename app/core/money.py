"""The one place that turns rupee text into integer paise and back.

Every screen, report, export and OCR step uses these helpers so that "12,500.50"
always means 1250050 paise everywhere.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

_DOT_MATRIX_RE = re.compile(r"-?\d+-\d{2}")


def to_paise(raw: object, *, allow_negative: bool = True, max_rupees: int | None = None) -> int | None:
    """Parse rupee text such as "12,500.50", "₹ 500" or "5266-00" to integer paise.

    Returns None for empty or unreadable input. Rejects NaN/Infinity. Rounds half-up
    (₹10.125 -> 1013 paise), which is how Indian bills round.
    """
    if raw is None:
        return None
    text = str(raw).replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "").strip()
    if _DOT_MATRIX_RE.fullmatch(text):  # dot-matrix printers print 5266-00 for 5266.00
        head, tail = text.rsplit("-", 1)
        text = f"{head}.{tail}"
    if not text or text in {"-", "."}:
        return None
    try:
        dec = Decimal(text)
    except InvalidOperation:
        return None
    if not dec.is_finite():
        return None
    if dec < 0 and not allow_negative:
        return None
    if max_rupees is not None and abs(dec) > max_rupees:
        return None
    return int((dec * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _indian_group(whole: int) -> str:
    """1842000 -> "18,42,000": the last 3 digits, then pairs (lakh, crore)."""
    text = str(whole)
    if len(text) <= 3:
        return text
    head, tail = text[:-3], text[-3:]
    pairs = []
    while len(head) > 2:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([head, *pairs, tail])


def fmt_rupees(
    minor: int | None, *, empty: str = "", grouped: bool = False, prefix: str = "", minus: str = "-"
) -> str:
    """Format integer paise as rupees with 2 decimals (exact integer maths, no float).

    grouped=True uses Indian grouping: 18420000 paise -> "1,84,200.00".
    """
    if minor is None:
        return empty
    sign = minus if minor < 0 else ""
    whole, paise = divmod(abs(int(minor)), 100)
    whole_txt = _indian_group(whole) if grouped else str(whole)
    return f"{sign}{prefix}{whole_txt}.{paise:02d}"
