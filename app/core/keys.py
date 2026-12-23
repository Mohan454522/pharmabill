"""Matching keys and checks shared by OCR, bills and suppliers, so they always agree."""

from __future__ import annotations

import re

_GSTIN_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
GSTIN_RE = re.compile(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b")
_NON_ALNUM_RE = re.compile(r"[^A-Z0-9]")


def bill_no_key(bill_no: str | None) -> str:
    """Bill number reduced to uppercase letters and digits ("INV/12" == "inv-12" == "INV 12")."""
    return _NON_ALNUM_RE.sub("", (bill_no or "").upper())


def batch_no_key(batch_no: str | None) -> str:
    """Batch number search key: same rule as bill numbers (OCR often drops or adds a dash)."""
    return _NON_ALNUM_RE.sub("", (batch_no or "").upper())


_WORD_RE = re.compile(r"[A-Z]+|[0-9]+")
_ZERO_IN_WORD_RE = re.compile(r"(?<=[A-Z])0(?=[A-Z])")  # OCR reads the letter O as zero
# Words that only say "tablet/capsule" or "mg": OCR and suppliers add or drop them freely.
_FORM_WORDS = {"TAB", "TABS", "TABLET", "TABLETS", "CAP", "CAPS", "CAPSULE", "CAPSULES", "MG"}


def medicine_key(name: str | None) -> str:
    """One key per medicine: "Dolo-650 Tab", "DOLO650", "D0LO 650" and "DOLO 650 TABLET" all give "DOLO 650"."""
    text = _ZERO_IN_WORD_RE.sub("O", (name or "").upper()).replace("+", " PLUS ")  # "CALPOL+" is not "CALPOL"
    return " ".join(w for w in _WORD_RE.findall(text) if w not in _FORM_WORDS)


_FRONT_HSN_RE = re.compile(r"^\s*(?:\d{1,3}[.)]?\s+)*(\d{4}\s?\d{2}\s?\d{2})\s*(?=[A-Za-z])")


def split_front_hsn(name: str | None) -> tuple[str | None, str]:
    """The tax code (HSN, 8 digits) some bills print before the name: "17023020 W BOLT" -> ("17023020", "W BOLT")."""
    name = name or ""
    m = _FRONT_HSN_RE.match(name)
    return (re.sub(r"\s", "", m.group(1)), name[m.end():]) if m else (None, name)


def gstin_check_char(prefix14: str) -> str:
    """Compute the 15th Mod-36 GSTIN check character from its first 14 characters."""
    total = 0
    for idx, ch in enumerate(prefix14):
        val = _GSTIN_CHARSET.index(ch)
        factor = 1 if idx % 2 == 0 else 2
        prod = val * factor
        total += (prod // 36) + (prod % 36)
    expected = (36 - (total % 36)) % 36
    return _GSTIN_CHARSET[expected]


def validate_gstin_checksum(gstin: str) -> bool:
    """Validate 15-character Indian GSTIN format and Mod-36 checksum."""
    g = gstin.strip().upper()
    if not GSTIN_RE.fullmatch(g):
        return False
    return gstin_check_char(g[:14]) == g[14]
