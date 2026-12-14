"""Matching keys shared by capture, OCR and the ledger, so they always agree."""

from __future__ import annotations

import re

_NON_ALNUM_RE = re.compile(r"[^A-Z0-9]")


def bill_no_key(bill_no: str | None) -> str:
    """Bill number reduced to uppercase letters and digits ("INV/12" == "inv-12" == "INV 12")."""
    return _NON_ALNUM_RE.sub("", (bill_no or "").upper())


def batch_no_key(batch_no: str | None) -> str:
    """Batch number search key: same rule as bill numbers (OCR often drops or adds a dash)."""
    return _NON_ALNUM_RE.sub("", (batch_no or "").upper())
