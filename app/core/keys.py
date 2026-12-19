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


_WORD_RE = re.compile(r"[A-Z]+|[0-9]+")
# Words that only say "tablet/capsule" or "mg": OCR and suppliers add or drop them freely.
_FORM_WORDS = {"TAB", "TABS", "TABLET", "TABLETS", "CAP", "CAPS", "CAPSULE", "CAPSULES", "MG"}


def medicine_key(name: str | None) -> str:
    """One key per medicine: "Dolo-650 Tab", "DOLO650" and "DOLO 650 TABLET" all give "DOLO 650"."""
    return " ".join(w for w in _WORD_RE.findall((name or "").upper()) if w not in _FORM_WORDS)
