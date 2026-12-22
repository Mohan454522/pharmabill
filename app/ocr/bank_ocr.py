"""Offline OCR extractor for GPay screenshots, Bank Cheques, and Bank Deposit Slips."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

import cv2
import numpy as np

from app.core.ids import MONTH_NUMBERS
from app.core.money import to_paise
from app.ocr.engine import PageOcrResult, extract_file, read_single_line, spans_to_lines_text
from app.ocr.preprocess import load_image_exif_bgr, rotate_90_steps

_DATE_TEXT_RE = re.compile(
    r"\b(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+(\d{4})\b",
    re.IGNORECASE,
)
_DATE_NUM_RE = re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})\b")
_UPI_ID_NEXT_RE = re.compile(r"\b(\d{10,18})\b")
_ACCT_RE = re.compile(r"(?:A/c\.?\s*No\.?|Account\s*No\.?)\s*[:.\-]?\s*(\d[\d ]{5,20}\d)", re.IGNORECASE)
_MICR_CHEQUE_RE = re.compile(r'["\']?(\d{6})["\']\s+\d{9}')

# Cheque amount: a whole figure (never part of a longer digit run, a code or a date), optional ₹/Rs before, paise and "/-" after.
_CHEQUE_AMOUNT_RE = re.compile(
    r"(?<![\w,./-])(?P<pre>(?:₹|Rs\.?|INR)\s*)?(?P<num>\d{1,3}(?:,\d{2,3})+|\d{1,7})"
    r"(?:[.=]\s*(?P<paise>\d{2}))?\s*(?P<suf>/-|/=|=/-)?(?![\w,])"
)
_CHEQUE_AMOUNT_ZONE_RE = re.compile(r"\b(?:PAY|RUPEES)\b", re.IGNORECASE)
_CHEQUE_SKIP_WORDS = ("IFSC", "BRANCH", "PIN", "A/C", "PRINT", "CTS")
# Handwritten date boxes: digits, OCR look-alikes, and box borders/gaps between them. "|" is a border, never a 1.
_BOX_RUN_RE = re.compile(r"[0-9OoIlBSZ](?:[ |]{0,3}[0-9OoIlBSZ])+")
_BOX_DIGITS = str.maketrans("OoIlBSZ", "0011852")
_NUMBER_WORDS = {
    w: i
    for i, w in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen"
        " sixteen seventeen eighteen nineteen".split()
    )
} | {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2)}
_SCALE_WORDS = {"thousand": 1000, "lakh": 100_000, "lakhs": 100_000, "lac": 100_000, "lacs": 100_000, "crore": 10**7}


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
        mon = MONTH_NUMBERS.get(mon_s[:3])
        if mon:
            try:
                return date(y, mon, d).isoformat()
            except ValueError:
                pass
    for m_num in _DATE_NUM_RE.finditer(full_text):
        d_s, m_s, y_s = int(m_num.group(1)), int(m_num.group(2)), int(m_num.group(3))
        if y_s < 100:
            y_s += 2000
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

    # Payee ("To: RAJENDRAN" or "To RAJENDRAN") preferred over sender ("From: ...")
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


def _box_date(d8: str, today: date) -> str | None:
    """DDMMYYYY from the date boxes, if it is a real date near today (cheques are valid three months)."""
    try:
        read = date(int(d8[4:]), int(d8[2:4]), int(d8[:2]))
    except ValueError:
        return None
    if -730 <= (read - today).days <= 183:
        return read.isoformat()
    # A misread last year digit (a 6 corrected into an 8): same day and month in the nearest year of the same decade.
    fixes = []
    for year in (today.year - 1, today.year, today.year + 1):
        if str(year)[:3] == d8[4:7]:
            try:
                fixes.append(read.replace(year=year))
            except ValueError:
                pass
    near = min(fixes, key=lambda d: abs((d - today).days), default=None)
    return near.isoformat() if near and abs((near - today).days) <= 183 else None


def _cheque_box_date(text: str, *, slide: bool, today: date | None = None) -> str | None:
    """Cheque date from the handwritten DDMMYYYY boxes. Printed dates with separators (the printer's date) never match.

    slide=True is for text read from the box crop alone, where printed labels ("CBS") can stick to the digits.
    """
    today = today or date.today()
    for run in _BOX_RUN_RE.findall(text):
        if sum(ch.isdigit() for ch in run) < 6:
            continue
        digits = re.sub(r"[ |]", "", run).translate(_BOX_DIGITS)
        if len(digits) != 8 and not slide:
            continue
        for i in range(len(digits) - 7):
            found = _box_date(digits[i : i + 8], today)
            if found:
                return found
    return None


def _words_to_rupees(text: str) -> int | None:
    """Amount in words after "Rupees" (Indian lakh/crore scale), e.g. "Two Thousand Four Hundred Ten Only" -> 2410."""
    m = re.search(r"\bRUPEES\b([^\n]*\n?[^\n]*)", text, re.IGNORECASE)  # the words line and its continuation
    if not m:
        return None
    total = current = 0
    seen = False
    for word in re.findall(r"[a-z]+", m.group(1).lower().split("only")[0]):
        if word in _NUMBER_WORDS:
            current += _NUMBER_WORDS[word]
        elif word == "hundred":
            current = (current or 1) * 100
        elif word in _SCALE_WORDS:
            total += (current or 1) * _SCALE_WORDS[word]
            current = 0
        elif word == "and" or not seen:
            continue
        else:
            break
        seen = True
    return (total + current) or None


def _cheque_amount(lines: list[str], full_text: str) -> int | None:
    """The figure in the ₹ box: one written with ₹/Rs or "/-" wins; else the largest figure between "Pay" and the MICR line."""
    start = next((i for i, ln in enumerate(lines) if _CHEQUE_AMOUNT_ZONE_RE.search(ln)), 0)
    end = next((i for i, ln in enumerate(lines) if _MICR_CHEQUE_RE.search(ln)), len(lines))
    strong: list[int] = []
    weak: list[int] = []
    for ln in lines[start:end]:
        # Spans on one OCR line are joined by two spaces; judge each span alone (the print-date strip shares the amount's row).
        for seg in re.split(r"\s{2,}", ln):
            if any(k in seg.upper() for k in _CHEQUE_SKIP_WORDS):
                continue
            for m in _CHEQUE_AMOUNT_RE.finditer(_DATE_NUM_RE.sub(" ", seg)):
                minor = int(m.group("num").replace(",", "")) * 100 + int(m.group("paise") or 0)
                if not 0 < minor <= 1_000_000_000:
                    continue
                if m.group("pre") or m.group("suf"):
                    strong.append(minor)
                elif minor >= 1000:
                    weak.append(minor)
    words = _words_to_rupees(full_text)
    if words and words * 100 in strong + weak:
        return words * 100
    if strong or weak:
        return max(strong or weak)
    return words * 100 if words else None


def _parse_cheque(lines: list[str], full_text: str) -> ParsedBankProof:
    bank_hint, acct_hint = _detect_bank_hint(full_text)
    tx_date = _cheque_box_date(full_text, slide=False)

    cheque_no: str | None = None
    m_micr = _MICR_CHEQUE_RE.search(full_text)
    if m_micr:
        cheque_no = m_micr.group(1)
    amt_minor = _cheque_amount(lines, full_text)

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
        # An account number (9+ digits, even when OCR splits it with spaces) is never the amount.
        if "ACCOUNT NO" in up or "1800" in ln or "F. NO" in up or re.search(r"\d{9,}", ln.replace(" ", "")):
            continue
        ln = _DATE_NUM_RE.sub(" ", _DATE_TEXT_RE.sub(" ", ln))  # the year is not an amount
        for m in re.findall(r"(?<![\d,.])(\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d{3,7}(?:\.\d{1,2})?)(?![\d,])", ln):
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
    parsed = parse_bank_proof_text(combined)
    # shortcut: cheque photos only; a scanned-PDF cheque keeps the text-only result. Upgrade if cheques arrive as PDFs.
    if parsed.proof_kind != "cheque" or file_path.suffix.lower() == ".pdf" or not pages or not pages[0].spans:
        return parsed
    page = pages[0]
    image = rotate_90_steps(load_image_exif_bgr(file_path), page.orientation_deg)
    h, w = image.shape[:2]
    # Text printed sideways (leaf numbers, the printer's strip) can share the amount's row: read the amount without it.
    upright = spans_to_lines_text(
        [s for s in page.spans if len(s.text) < 2 or (s.y2 - s.y1) * h <= 1.5 * (s.x2 - s.x1) * w]
    )
    lines = [ln.strip() for ln in upright.splitlines() if ln.strip()]
    return replace(
        parsed,
        amount_minor=_cheque_amount(lines, upright) or parsed.amount_minor,
        tx_date=parsed.tx_date or _read_date_boxes(image, page),
    )


def _read_date_boxes(image: np.ndarray, page: PageOcrResult) -> str | None:
    """Find the DDMMYYYY box grid in the cheque's top-right corner (CTS-2010 layout) and read it as one line."""
    h, w = image.shape[:2]
    # The cheque may not fill the photo: take its extent from the text found on the page.
    left, right = min(s.x1 for s in page.spans), max(s.x2 for s in page.spans)
    top, bottom = min(s.y1 for s in page.spans), max(s.y2 for s in page.spans)
    region = image[
        int(h * max(0.0, top - 0.02)) : int(h * (top + 0.35 * (bottom - top))),
        int(w * (left + right) / 2) : int(w * min(1.0, right + 0.02)),
    ]
    if region.size == 0:
        return None
    ink = cv2.adaptiveThreshold(
        cv2.cvtColor(region, cv2.COLOR_BGR2GRAY), 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 10
    )
    rh, rw = ink.shape
    horiz = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(10, rw // 12), 1)))
    vert = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(8, rh // 8))))
    contours, _ = cv2.findContours(
        cv2.dilate(horiz | vert, np.ones((5, 5), np.uint8)), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
    )
    # Eight square boxes in a row: a frame 4-12 times wider than tall.
    grids = [b for b in map(cv2.boundingRect, contours) if 4 <= b[2] / max(b[3], 1) <= 12 and b[2] >= rw // 5]
    if not grids:
        return None
    x, y, bw, bh = max(grids, key=lambda b: b[2])
    pad = max(4, bh // 15)
    crop = region[max(0, y - pad) : y + bh + pad, max(0, x - pad) : x + bw + pad]
    return _cheque_box_date(read_single_line(crop), slide=True)
