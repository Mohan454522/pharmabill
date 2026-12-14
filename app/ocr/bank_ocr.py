"""Offline OCR extractor for GPay screenshots, Bank Cheques, and Bank Deposit Slips."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app.core.money import to_paise
from app.ocr.engine import extract_file

_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}

_DATE_TEXT_RE = re.compile(
    r"\b(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+(\d{4})\b",
    re.IGNORECASE,
)
_DATE_NUM_RE = re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})\b")
_UPI_ID_NEXT_RE = re.compile(r"\b(\d{10,18})\b")
_ACCT_RE = re.compile(r"(?:A/c\.?\s*No\.?|Account\s*No\.?)\s*[:.\-]?\s*(\d[\d ]{5,20}\d)", re.IGNORECASE)
_MICR_CHEQUE_RE = re.compile(r'["\']?(\d{6})["\']\s+\d{9}')
_PLAIN_AMOUNT_RE = re.compile(r"(?:₹|Rs\.?|INR)?\s*([\d,]{1,10}(?:\.\d{1,2})?)")


@dataclass(frozen=True)
class ParsedBankProof:
    proof_kind: str  # gpay_upi | cheque | deposit_slip | unknown
    suggested_mode: str | None
    amount_minor: int | None
    tx_date: str | None
    reference: str | None
    bank_name_hint: str | None
    account_number_hint: str | None
    payee_name: str | None
    raw_text: str


def _parse_rupee_token_to_minor(raw: str) -> int | None:
    minor = to_paise(raw, allow_negative=False, max_rupees=10_000_000)
    return minor if minor else None


def _extract_proof_date(lines: list[str], full_text: str) -> str | None:
    m_txt = _DATE_TEXT_RE.search(full_text)
    if m_txt:
        d, mon_s, y = int(m_txt.group(1)), m_txt.group(2).lower(), int(m_txt.group(3))
        mon = _MONTHS.get(mon_s)
        if mon:
            try:
                return date(y, mon, d).isoformat()
            except ValueError:
                pass
    for m_num in _DATE_NUM_RE.finditer(full_text):
        d_s, m_s, y_s = int(m_num.group(1)), int(m_num.group(2)), int(m_num.group(3))
        if y_s < 100:
            y_s += 2000
        # Ignore cheque print date at corner like 21-09-2026 only when it sits next to security print line
        span_ctx = full_text[max(0, m_num.start() - 25) : m_num.end() + 25]
        if "PRINT PVT" in span_ctx.upper():
            continue
        if 2020 <= y_s <= 2099:
            try:
                return date(y_s, m_s, d_s).isoformat()
            except ValueError:
                continue
    return None


_BANK_CANONICAL = {
    "BANK OF BARODA": "Bank of Baroda",
    "CANARA BANK": "Canara Bank",
    "STATE BANK OF INDIA": "State Bank of India",
    "HDFC BANK": "HDFC Bank",
    "ICICI BANK": "ICICI Bank",
    "AXIS BANK": "Axis Bank",
    "INDIAN BANK": "Indian Bank",
}


def _detect_bank_hint(full_text: str) -> tuple[str | None, str | None]:
    bank_hint: str | None = None
    acct_hint: str | None = None
    upper = full_text.upper()
    for known, label in _BANK_CANONICAL.items():
        if known in upper:
            bank_hint = label
            break
    m_acct = _ACCT_RE.search(full_text)
    if m_acct:
        acct_hint = re.sub(r"\s+", "", m_acct.group(1))
    elif bank_hint:
        m_tail = re.search(rf"{re.escape(bank_hint)}\s+(\d{{4}})\b", full_text, re.IGNORECASE)
        if m_tail:
            acct_hint = m_tail.group(1)
    return bank_hint, acct_hint


def _parse_gpay(lines: list[str], full_text: str) -> ParsedBankProof:
    bank_hint, acct_hint = _detect_bank_hint(full_text)
    tx_date = _extract_proof_date(lines, full_text)

    # UPI transaction ID (typically line immediately following "UPI transaction ID")
    ref: str | None = None
    for idx, ln in enumerate(lines):
        if "UPI TRANSACTION ID" in ln.upper():
            for nxt in lines[idx + 1 : idx + 3]:
                m_id = _UPI_ID_NEXT_RE.search(nxt.strip())
                if m_id:
                    ref = m_id.group(1)
                    break
            if ref:
                break

    # Amount sits right above "Completed" or first clean numeric amount before details card
    amt_minor: int | None = None
    completed_idx = next((i for i, ln in enumerate(lines) if "COMPLETED" in ln.upper()), -1)
    search_slice = lines[max(0, completed_idx - 4) : completed_idx] if completed_idx > 0 else lines[:10]
    for ln in reversed(search_slice):
        stripped = ln.strip()
        if any(ch in stripped for ch in (":", "%", "/", "@", "+", "KB", "MB")):
            continue
        if re.fullmatch(r"(?:₹|Rs\.?|INR)?\s*\d{1,3}(?:,\d{2,3})*(?:\.\d{1,2})?", stripped) or re.fullmatch(
            r"(?:₹|Rs\.?|INR)?\s*\d{2,7}(?:\.\d{1,2})?", stripped
        ):
            amt_minor = _parse_rupee_token_to_minor(stripped)
            if amt_minor:
                break

    # Payee ("To: MOHANKUMAR" or "To MOHANKUMAR") preferred over sender ("From: ...")
    payee: str | None = None
    to_match = re.search(r"\bTo:?\s+([A-Za-z][A-Za-z0-9 .&\-]{1,60}?)(?:\n|$)", full_text)
    if to_match:
        payee = to_match.group(1).strip()
    else:
        from_match = re.search(r"\bFrom:?\s*([A-Za-z][A-Za-z0-9 .&\-]{1,60}?)(?:\(|\n|$)", full_text)
        if from_match:
            payee = from_match.group(1).strip()

    return ParsedBankProof(
        proof_kind="gpay_upi",
        suggested_mode="UPI",
        amount_minor=amt_minor,
        tx_date=tx_date,
        reference=ref,
        bank_name_hint=bank_hint,
        account_number_hint=acct_hint,
        payee_name=payee,
        raw_text=full_text,
    )


def _parse_cheque(lines: list[str], full_text: str) -> ParsedBankProof:
    bank_hint, acct_hint = _detect_bank_hint(full_text)
    tx_date = _extract_proof_date(lines, full_text)

    cheque_no: str | None = None
    m_micr = _MICR_CHEQUE_RE.search(full_text)
    if m_micr:
        cheque_no = m_micr.group(1)

    # Cheque amount candidate: ignore pincodes/account nos/MICR digits/print dates
    skip_nums = set(re.findall(r"\b\d{6,}\b", full_text))
    if acct_hint:
        skip_nums.add(acct_hint)
    amt_minor: int | None = None
    for ln in lines:
        up = ln.upper()
        if any(k in up for k in ("IFSC", "BRANCH", "PIN", "A/C", "PRINT", "BARB")):
            continue
        for tok in re.findall(r"\b\d{2,6}(?:\.\d{1,2})?\b", ln):
            if tok in skip_nums or (len(tok) == 6 and tok.startswith(("6", "20", "19"))):
                continue
            cand = _parse_rupee_token_to_minor(tok)
            if cand and 1000 <= cand <= 50000000:
                amt_minor = cand
                break
        if amt_minor:
            break

    return ParsedBankProof(
        proof_kind="cheque",
        suggested_mode="Cheque",
        amount_minor=amt_minor,
        tx_date=tx_date,
        reference=cheque_no,
        bank_name_hint=bank_hint,
        account_number_hint=acct_hint,
        payee_name=None,
        raw_text=full_text,
    )


def _parse_deposit_slip(lines: list[str], full_text: str) -> ParsedBankProof:
    bank_hint, acct_hint = _detect_bank_hint(full_text)
    tx_date = _extract_proof_date(lines, full_text)

    # Pick largest non-account rupee total (e.g., 23000 above/around TOTAL)
    amt_minor: int | None = None
    cands: list[int] = []
    for ln in lines:
        up = ln.upper()
        if "ACCOUNT NO" in up or "1800" in ln or "F. NO" in up:
            continue
        for m in re.findall(r"\b(\d{3,7}(?:\.\d{1,2})?)\b", ln):
            if m.startswith(("2039", "1455", "1800")):
                continue
            val = _parse_rupee_token_to_minor(m)
            if val and 10000 <= val <= 100000000:
                cands.append(val)
    if cands:
        amt_minor = max(cands)

    return ParsedBankProof(
        proof_kind="deposit_slip",
        suggested_mode="Cash",
        amount_minor=amt_minor,
        tx_date=tx_date,
        reference=acct_hint,
        bank_name_hint=bank_hint,
        account_number_hint=acct_hint,
        payee_name=None,
        raw_text=full_text,
    )


def parse_bank_proof_text(text: str) -> ParsedBankProof:
    """Parse OCR text from a GPay screenshot, Bank Cheque, or Deposit Slip."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    upper = (text or "").upper()
    if "DEPOSIT SLIP" in upper or "COMMON DEPOSIT" in upper:
        return _parse_deposit_slip(lines, text)
    if "GOOGLE PAY" in upper or "UPI TRANSACTION ID" in upper or ("COMPLETED" in upper and "FROM:" in upper):
        return _parse_gpay(lines, text)
    if "OR BEARER" in upper or "IFSC CODE" in upper or _MICR_CHEQUE_RE.search(text or ""):
        return _parse_cheque(lines, text)
    bank_hint, acct_hint = _detect_bank_hint(text or "")
    return ParsedBankProof(
        proof_kind="unknown",
        suggested_mode=None,
        amount_minor=None,
        tx_date=_extract_proof_date(lines, text or ""),
        reference=None,
        bank_name_hint=bank_hint,
        account_number_hint=acct_hint,
        payee_name=None,
        raw_text=text or "",
    )


def extract_bank_proof(file_path: Path) -> ParsedBankProof:
    """Run RapidOCR on a proof image/PDF and parse bank/payment fields."""
    pages = extract_file(file_path)
    combined = "\n".join(p.text for p in pages if p.text)
    return parse_bank_proof_text(combined)
