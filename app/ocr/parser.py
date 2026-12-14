"""Rule-and-layout-based Indian GST pharmacy bill parser (PRD Section 5.1)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from difflib import SequenceMatcher

from app.core.money import to_paise
from app.ocr.engine import DocumentOcrResult, PageOcrResult, TextSpan
from app.ocr.lines import ParsedLine, extract_lines
from app.ocr.rules_loader import (
    SupplierRule,
    compile_rule_label_pattern,
    find_matching_rule,
    load_rules,
)

_GSTIN_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_GSTIN_STRICT_RE = re.compile(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b")
_GSTIN_LOOSE_RE = re.compile(r"\b([0-9OILSBZ]{2}[A-Z0-9]{10}[1-9A-Z][Z2][0-9A-Z])\b")
_GSTIN_TRUNC14_RE = re.compile(r"\b([0-9OILSBZ]{2}[A-Z0-9]{10}[1-9A-Z][Z2])\b")

_DATE_PATTERNS = [
    re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\b"),
    re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2})\b"),
    re.compile(
        r"\b(\d{1,2})[\s\-/](Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*[\s\-/,]*(\d{2,4})\b",
        re.IGNORECASE,
    ),
]

_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}

# Supports standard decimals (5266.00) and dot-matrix hyphenated decimals (5266-00)
_STRICT_DECIMAL_MONEY_RE = re.compile(r"(-?\d{1,3}(?:,\d{2,3})*[.\-]\d{2}|-?\d+[.\-]\d{2})(?![.\-\d%])")

_NON_SUPPLIER_RE = re.compile(
    r"\b(TAX INVOICE|GST INVOICE|CREDIT|CASH|ORIGINAL FOR BUYER|DUPLICATE|PAGE\s*\d+|STATE|FSSAI|PAN\s*NO|"
    r"GSTN|GSTIN|INVOICE\s*NO|BILL\s*NO|DATE|SALESMAN|BEAT|HUL|ORDER\s*NO|EWAY|VAN:|D\.?L\.?\s*NO|"
    r"PHONE|MOBILE|E-?MAIL|EMAIL|TIN|PARTY\s*NAME|BILL\s*TO|TO\s*:|BUYER|SL\b|HSN\b|MFR\b|PRODUCT)\b",
    re.IGNORECASE,
)
_COMPANY_HINT_RE = re.compile(
    r"\b(PHARMA|PHARRMA|AGENCIES|AGENCY|MEDICAL|MEDICALS|HEALTH\s*CARE|HEALTHCARE|TRADERS|"
    r"DISTRIBUT\w*|ENTERPRISES|PVT|LTD|LIMITED|LLP|SURGICAL\w*|VETERINARY|DRUG|DRUGS|BIO|LIFE|CHEMIST\w*)\b",
    re.IGNORECASE,
)
_BUYER_MARKER_RE = re.compile(
    r"\b(TO\s*:|PARTY\s*NAME|BILL\s*TO|BUYER|CUSTOMER(?:\s+CODE)?|RETAILER\s*(?:PH|NAME)?)\b",
    re.IGNORECASE,
)
_FOR_SIGNATORY_RE = re.compile(r"\bFOR\s+([A-Z][A-Z0-9 .&-]{3,65})", re.IGNORECASE)

_BILL_NO_EXCLUDE_RE = re.compile(
    r"\b(ORDER\s*NO|EWAY\s*NO|L\.?R\.?\s*NO|D\.?L\.?\s*NO|DL\s*NO|FSSAI|PAN|GSTN|GSTIN|"
    r"PHONE|MOBILE|ACCOUNT\s*NO|A/C\s*NO|IFSC|BATCH\s*NO|HSN\s*NO|TIN|REF\s*BY)\b",
    re.IGNORECASE,
)
_DATE_EXCLUDE_RE = re.compile(r"\b(DUE\s*DATE|ORDER\s*DATE|L\.?R\.?\s*DATE|DELIVERY\s*DATE|EXPIRY|EXP)\b", re.IGNORECASE)
_GENERIC_LABEL_STOP_RE = re.compile(
    r"\b(TOT\.?\s*QTY|TOTAL\s*QTY|GROSS\s*AMT|SUB\s*TOTAL|TAXABLE|SGST|CGST|IGST|DISC|ROUND|REMARK|OLD\s*OUTSTANDING|"
    r"OFFER|TAX\s*AMT|TAXAMT|GST\s*AMT|NET\s*AMT|LESS\s*T/D|VALUE)\b",
    re.IGNORECASE,
)


@dataclass
class ParsedBill:
    supplier_name: str | None = None
    supplier_gstin: str | None = None
    gstin_valid: bool = False
    bill_no: str | None = None
    bill_date: str | None = None
    due_date: str | None = None
    credit_days: int | None = None
    subtotal_minor: int | None = None
    discount_minor: int | None = None
    taxable_minor: int | None = None
    cgst_minor: int | None = None
    sgst_minor: int | None = None
    igst_minor: int | None = None
    tax_total_minor: int | None = None
    round_off_minor: int | None = None
    total_minor: int | None = None
    field_confidences: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    math_check_ok: bool = False
    matched_rule: str | None = None
    lines: list[ParsedLine] = field(default_factory=list)
    parser_trace: list[str] = field(default_factory=list)


def _compute_gstin_check_char(prefix14: str) -> str:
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
    if not _GSTIN_STRICT_RE.fullmatch(g):
        return False
    return _compute_gstin_check_char(g[:14]) == g[14]


def _normalise_gstin_prefix_chars(raw_prefix: str) -> str:
    digit_map = {"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8"}
    alpha_map = {"0": "O", "1": "I", "2": "Z", "5": "S", "8": "B"}
    chars = list(raw_prefix.upper())
    for i in (0, 1, 7, 8, 9, 10):
        chars[i] = digit_map.get(chars[i], chars[i])
    for i in (2, 3, 4, 5, 6, 11):
        chars[i] = alpha_map.get(chars[i], chars[i])
    chars[13] = "Z" if chars[13] == "2" else chars[13]
    return "".join(chars)


def _repair_gstin_ocr(raw: str) -> str | None:
    """Repair common OCR substitutions at fixed positions and verify checksum."""
    s = raw.strip().upper()
    if len(s) != 15:
        return None
    fixed = _normalise_gstin_prefix_chars(s[:14]) + s[14]
    if validate_gstin_checksum(fixed):
        return fixed
    return None


def _complete_truncated_gstin(raw14: str) -> str | None:
    """Complete a 14-char GSTIN whose trailing check char was clipped at box edge."""
    s = raw14.strip().upper()
    if len(s) != 14:
        return None
    prefix14 = _normalise_gstin_prefix_chars(s)
    if not re.fullmatch(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z", prefix14):
        return None
    cand = prefix14 + _compute_gstin_check_char(prefix14)
    return cand if validate_gstin_checksum(cand) else None


def _parse_money_to_minor(token: str) -> int | None:
    return to_paise(token)


def _parse_date_string(text: str) -> str | None:
    for pat in _DATE_PATTERNS:
        m = pat.search(text)
        if not m:
            continue
        g1, g2, g3 = m.groups()
        try:
            if g2.isdigit():
                day, month, year = int(g1), int(g2), int(g3)
            else:
                day = int(g1)
                month = _MONTHS.get(g2.lower()[:3], 0)
                year = int(g3)
            if year < 100:
                year += 2000 if year <= 69 else 1900
            parsed = date(year, month, day)
            return parsed.isoformat()
        except ValueError:
            continue
    return None


def _group_spans_into_rows(spans: list[TextSpan], y_tol: float = 0.011) -> list[list[TextSpan]]:
    if not spans:
        return []
    ordered = sorted(spans, key=lambda s: (s.cy, s.x1))
    rows: list[list[TextSpan]] = []
    for sp in ordered:
        if not rows:
            rows.append([sp])
            continue
        last = rows[-1]
        row_cy = sum(x.cy for x in last) / len(last)
        avg_h = sum(x.height for x in last) / len(last)
        # Do not merge vertically stacked lines that overlap in X into the same row
        overlaps_x = any((min(sp.x2, prev.x2) - max(sp.x1, prev.x1)) > 0.01 for prev in last)
        tol = min(y_tol, 0.35 * min(avg_h, sp.height)) if overlaps_x else max(y_tol, 0.50 * avg_h)
        if abs(sp.cy - row_cy) <= tol:
            last.append(sp)
        else:
            rows.append([sp])
    for r in rows:
        r.sort(key=lambda s: s.x1)
    return rows


def _extract_gstin(page1: PageOcrResult) -> tuple[str | None, bool, int, str]:
    buyer_markers = [sp for sp in page1.spans if _BUYER_MARKER_RE.search(sp.text)]
    candidates: list[tuple[float, str, bool, str]] = []

    for sp in page1.spans:
        upper = sp.text.upper()
        for m in _GSTIN_STRICT_RE.finditer(upper):
            val = m.group(1)
            valid = validate_gstin_checksum(val)
            score = 50.0 if valid else 15.0
            if sp.y1 < 0.35:
                score += 20.0
            for bm in buyer_markers:
                if abs(sp.cy - bm.cy) < 0.14 and abs(sp.cx - bm.cx) < 0.25 and sp.cy >= bm.cy - 0.02:
                    score -= 35.0
            candidates.append((score, val, valid, f"strict:{val}(valid={valid},y={sp.cy:.2f})"))

        if not _GSTIN_STRICT_RE.search(upper):
            repaired_hit = False
            for m in _GSTIN_LOOSE_RE.finditer(upper):
                repaired = _repair_gstin_ocr(m.group(1))
                if repaired:
                    score = 45.0 + (20.0 if sp.y1 < 0.35 else 0.0)
                    candidates.append((score, repaired, True, f"repaired:{m.group(1)}->{repaired}"))
                    repaired_hit = True
            if not repaired_hit and sp.y1 < 0.35:
                for m in _GSTIN_TRUNC14_RE.finditer(upper):
                    completed = _complete_truncated_gstin(m.group(1))
                    if completed:
                        score = 40.0 + (18.0 if sp.cx < 0.50 else 0.0)
                        candidates.append((score, completed, True, f"completed14:{m.group(1)}->{completed}"))

    if not candidates:
        return None, False, 0, "no GSTIN found"

    candidates.sort(key=lambda x: x[0], reverse=True)
    _, best_val, best_valid, note = candidates[0]
    conf = 96 if best_valid else 55
    return best_val, best_valid, conf, note


def _clean_supplier_text(text: str) -> str:
    s = re.sub(r"^\s*(?:FOR\s+|PAGE\s*\d+\s*(?:OF\s*\d+)?\s+)", "", text, flags=re.IGNORECASE)
    s = re.sub(r"\b(AUTHORISED|AUTHORIZED|SIGNATORY|GST\s*INVOICE|TAX\s*INVOICE)\b.*$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", s).strip(" :.-,")
    return s


def _matches_buyer_shop(candidate: str, buyer_name: str | None) -> bool:
    """Return True if candidate matches the logged-in buyer pharmacy shop name."""
    if not buyer_name:
        return False
    c_norm = re.sub(r"[^A-Z0-9 ]", "", candidate.upper()).strip()
    b_norm = re.sub(r"[^A-Z0-9 ]", "", buyer_name.upper()).strip()
    if len(c_norm) < 5 or len(b_norm) < 5:
        return False
    if c_norm in b_norm or b_norm in c_norm:
        return True
    if SequenceMatcher(None, c_norm, b_norm).ratio() >= 0.78:
        return True
    # Catch common branch-shortened names like "GANAPATHY MEDICAL" vs "Sri Ganapathy Medicals".
    c_tokens = [tok for tok in c_norm.split() if len(tok) >= 4]
    b_tokens = [tok for tok in b_norm.split() if len(tok) >= 4]
    if len(c_tokens) >= 2 and all(
        any(SequenceMatcher(None, ct, bt).ratio() >= 0.82 for bt in b_tokens)
        for ct in c_tokens
    ):
        return True
    return False


def _extract_supplier_name(
    page1: PageOcrResult,
    all_pages: list[PageOcrResult],
    *,
    buyer_name: str | None = None,
) -> tuple[str | None, int, str]:
    signatory_hints: list[str] = []
    for p in all_pages:
        rows = _group_spans_into_rows(p.spans)
        for idx, row in enumerate(rows):
            line = " ".join(s.text for s in row)
            m = _FOR_SIGNATORY_RE.search(line)
            if m:
                hint = _clean_supplier_text(m.group(1))
                if idx + 1 < len(rows):
                    next_line = " ".join(s.text for s in rows[idx + 1]).strip()
                    if _COMPANY_HINT_RE.search(next_line) and len(next_line) <= 28 and not re.search(r"\d", next_line):
                        hint = f"{hint} {_clean_supplier_text(next_line)}".strip()
                if len(hint) >= 5 and not _matches_buyer_shop(hint, buyer_name):
                    signatory_hints.append(hint)

    top_spans = [sp for sp in page1.spans if sp.y1 <= 0.34]
    top_rows = _group_spans_into_rows(top_spans, y_tol=0.011)

    buyer_markers = [sp for sp in top_spans if _BUYER_MARKER_RE.search(sp.text)]

    scored: list[tuple[float, str, str]] = []
    for idx, row in enumerate(top_rows):
        # Tight 0.045 horizontal gap keeps left supplier name separate from adjacent columns like State
        clusters: list[list[TextSpan]] = []
        for sp in row:
            if not clusters or (sp.x1 - clusters[-1][-1].x2) > 0.045:
                clusters.append([sp])
            else:
                clusters[-1].append(sp)

        for cl in clusters:
            text = " ".join(s.text for s in cl).strip()
            clean = _clean_supplier_text(text)
            if len(clean) < 4:
                continue
            if _NON_SUPPLIER_RE.search(clean) and not _COMPANY_HINT_RE.search(clean):
                continue
            if re.search(r"\b\d{6}\b", clean) or re.match(r"^(NO\.?|DOOR|PLOT|\d+[/,])", clean, re.IGNORECASE):
                continue
            if sum(c.isdigit() for c in clean) > 3:
                continue

            cy = sum(s.cy for s in cl) / len(cl)
            cx = sum(s.cx for s in cl) / len(cl)
            avg_h = sum(s.height for s in cl) / len(cl)
            score = 10.0 + max(0.0, (0.30 - cy) * 90.0) + min(avg_h * 300.0, 10.0)

            if _COMPANY_HINT_RE.search(clean):
                score += 26.0
            if cx < 0.58:
                score += 6.0
            if _matches_buyer_shop(clean, buyer_name):
                score -= 80.0
            for bm in buyer_markers:
                if cy >= bm.cy - 0.025 and cy <= bm.cy + 0.08 and abs(cx - bm.cx) < 0.32:
                    score -= 36.0
            # Penalize lines sitting below y=0.15 on the left (typically buyer name/city)
            if cy > 0.15 and cx < 0.45:
                score -= 18.0
            if clean.isupper():
                score += 4.0

            joined = clean
            if idx + 1 < len(top_rows):
                next_row = top_rows[idx + 1]
                next_cl = [s for s in next_row if abs(s.x1 - cl[0].x1) < 0.08 and s.x2 <= cl[-1].x2 + 0.12]
                if next_cl:
                    next_txt = _clean_supplier_text(" ".join(s.text for s in next_cl))
                    if (
                        next_txt
                        and _COMPANY_HINT_RE.search(next_txt)
                        and not _NON_SUPPLIER_RE.search(next_txt)
                        and not re.search(r"\d", next_txt)
                        and (next_cl[0].cy - cy) < 0.035
                    ):
                        joined = f"{clean} {next_txt}".strip()
                        score += 8.0

            joined_compact = re.sub(r"\s+", "", joined.upper())
            for hint in signatory_hints:
                hint_compact = re.sub(r"\s+", "", hint.upper())
                if (
                    hint_compact in joined_compact
                    or joined_compact in hint_compact
                    or SequenceMatcher(None, joined_compact, hint_compact).ratio() >= 0.78
                ):
                    score += 24.0
                    if len(hint) >= len(joined) or " " in hint:
                        joined = hint
                    break

            scored.append((score, joined, f"top_y={cy:.2f},score={score:.1f}"))

    if scored:
        scored.sort(key=lambda x: x[0], reverse=True)
        best_score, best_name, note = scored[0]
        conf = int(min(97, max(50, 55 + best_score * 0.7)))
        return best_name, conf, note

    if signatory_hints:
        return signatory_hints[0], 72, "from signatory"

    return None, 0, "no supplier name found"


def _find_value_near_label(
    spans: list[TextSpan],
    label_regex: re.Pattern[str],
    exclude_regex: re.Pattern[str] | None,
    *,
    value_validator,
    max_y: float = 1.0,
    min_y: float = 0.0,
    y_window: float = 0.022,
    stop_on_other_label: bool = False,
    allow_series_merge: bool = False,
) -> list[tuple[float, str, float, str]]:
    """Find candidate strings inline, to the right of, or directly below matching label spans."""
    results: list[tuple[float, str, float, str]] = []
    filtered = [s for s in spans if min_y <= s.cy <= max_y]
    rows = _group_spans_into_rows(filtered, y_tol=0.011)

    for r_idx, row in enumerate(rows):
        for s_idx, sp in enumerate(row):
            if exclude_regex:
                if exclude_regex.search(sp.text):
                    continue
                if s_idx > 0 and (sp.x1 - row[s_idx - 1].x2) < 0.03:
                    if exclude_regex.search(f"{row[s_idx - 1].text} {sp.text}"):
                        continue
                if s_idx + 1 < len(row) and (row[s_idx + 1].x1 - sp.x2) < 0.03:
                    if exclude_regex.search(f"{sp.text} {row[s_idx + 1].text}"):
                        continue
            m = label_regex.search(sp.text)
            if not m:
                continue

            # 1. Remainder inside same span after label
            tail = sp.text[m.end():].strip(" :.#-")
            if tail:
                val = value_validator(tail)
                if val is not None:
                    results.append((95.0, val, sp.confidence, f"inline:{sp.text}"))
                    continue

            # 2. Check spans to the right (same row first, then wider vertical cone for slight paper tilt)
            matched_right = False
            stopped_by_label = False
            right_spans = row[s_idx + 1:]
            for idx_r, right_sp in enumerate(right_spans):
                if right_sp.x1 - sp.x2 > 0.35:
                    break
                if exclude_regex and exclude_regex.search(right_sp.text):
                    stopped_by_label = True
                    break
                if stop_on_other_label and _GENERIC_LABEL_STOP_RE.search(right_sp.text):
                    stopped_by_label = True
                    break
                cand_txt = right_sp.text.strip(" :.#-")
                if not cand_txt:
                    continue
                if (
                    allow_series_merge
                    and idx_r + 1 < len(right_spans)
                    and re.fullmatch(r"[A-Za-z]{1,3}", cand_txt)
                    and (right_spans[idx_r + 1].x1 - right_sp.x2) <= 0.08
                ):
                    merged = f"{cand_txt.upper()} {right_spans[idx_r + 1].text.strip(' :.#-')}"
                    mval = value_validator(merged)
                    if mval is not None:
                        dist_pen = max(0.0, (right_sp.x1 - sp.x2) * 35.0)
                        results.append(
                            (91.0 - dist_pen, mval, right_spans[idx_r + 1].confidence, f"merge_right:{sp.text}->{merged}")
                        )
                        matched_right = True
                        break
                val = value_validator(cand_txt)
                if val is not None:
                    dist_pen = max(0.0, (right_sp.x1 - sp.x2) * 35.0)
                    results.append((90.0 - dist_pen, val, right_sp.confidence, f"right:{sp.text}->{right_sp.text}"))
                    matched_right = True
                    break

            # Wider vertical cone only if not immediately followed by another column header label
            if not matched_right and not stopped_by_label and y_window > 0.0:
                cone_cands: list[tuple[float, TextSpan, str]] = []
                for cand in filtered:
                    if cand is sp or cand.x1 <= sp.x2 - 0.01 or (cand.x1 - sp.x2) > 0.30:
                        continue
                    dy = abs(cand.cy - sp.cy)
                    if dy > y_window:
                        continue
                    if exclude_regex and exclude_regex.search(cand.text):
                        continue
                    if stop_on_other_label and _GENERIC_LABEL_STOP_RE.search(cand.text):
                        continue
                    if stop_on_other_label and any(
                        other is not sp
                        and other is not cand
                        and abs(other.cx - cand.cx) <= 0.06
                        and (cand.cy - 0.03) <= other.cy < cand.cy
                        and _GENERIC_LABEL_STOP_RE.search(other.text)
                        for other in filtered
                    ):
                        continue
                    val = value_validator(cand.text.strip(" :.#-"))
                    if val is not None:
                        cone_cands.append((dy * 500.0 + (cand.x1 - sp.x2) * 25.0, cand, val))
                if cone_cands:
                    cone_cands.sort(key=lambda item: item[0])
                    pen, best_cand, val = cone_cands[0]
                    results.append((86.0 - min(pen, 20.0), val, best_cand.confidence, f"cone:{sp.text}->{best_cand.text}"))
                    continue

            # 3. Span directly below (column-header style, e.g. "Value" above "5015.70")
            if not matched_right:
                below_cands = [
                    cand
                    for cand in filtered
                    if cand is not sp
                    and 0.005 < (cand.cy - sp.cy) <= 0.040
                    and abs(cand.cx - sp.cx) <= 0.06
                    and not (exclude_regex and exclude_regex.search(cand.text))
                ]
                below_cands.sort(key=lambda c: abs(c.cx - sp.cx) + (c.cy - sp.cy))
                for below_sp in below_cands:
                    val = value_validator(below_sp.text.strip(" :.#-"))
                    if val is not None:
                        results.append((82.0, val, below_sp.confidence, f"below:{sp.text}->{below_sp.text}"))
                        break

    # Two-word labels split across adjacent spans on a row (e.g. "Bill" + "NO")
    for row in rows:
        for i in range(len(row) - 1):
            pair_txt = f"{row[i].text} {row[i + 1].text}"
            if exclude_regex and exclude_regex.search(pair_txt):
                continue
            m = label_regex.search(pair_txt)
            if m and not label_regex.search(row[i].text) and not label_regex.search(row[i + 1].text):
                for right_sp in row[i + 2:]:
                    if right_sp.x1 - row[i + 1].x2 > 0.35:
                        break
                    if stop_on_other_label and _GENERIC_LABEL_STOP_RE.search(right_sp.text):
                        break
                    val = value_validator(right_sp.text.strip(" :.#-"))
                    if val is not None:
                        results.append((88.0, val, right_sp.confidence, f"pair_right:{pair_txt}->{right_sp.text}"))
                        break

    return results


def _validate_bill_no(candidate: str) -> str | None:
    s = candidate.strip(" :.#-\t")
    if not s:
        return None
    # Merge two-part series + digits (e.g., "SA 004040" -> "SA004040").
    series_match = re.match(r"^([A-Za-z]{1,3})\s+(\d[A-Za-z0-9/\-]{0,25})(?:\s|$)", s)
    if series_match:
        first_tok = f"{series_match.group(1).upper()}{series_match.group(2)}"
    else:
        first_tok = s.split()[0]
    if len(first_tok) < 2 or len(first_tok) > 30:
        return None
    if not re.search(r"\d", first_tok):
        return None
    if _GSTIN_STRICT_RE.fullmatch(first_tok.upper()):
        return None
    if _parse_date_string(first_tok) is not None and ("/" in first_tok or "-" in first_tok):
        return None
    if re.fullmatch(r"\d{10}", first_tok):
        return None
    return first_tok


def _extract_bill_no(page1: PageOcrResult, rule: SupplierRule | None) -> tuple[str | None, int, str]:
    default_labels = [
        r"[Il1]nv[o0][il1]ce\s*N[o0]\.?",
        r"[Il1]nv\.?\s*N[o0]\.?",
        r"B[il1]{2,3}\s*Number",
        r"B[il1]{2,3}\s*N[o0]\.?",
        r"[Il1]nv[o0][il1]ce\s*Number",
        r"Memo\s*N[o0]\.?",
        r"Voucher\s*N[o0]\.?",
    ]
    pat = re.compile(r"\b(?:" + "|".join(default_labels) + r")\b", re.IGNORECASE)
    cands = _find_value_near_label(
        page1.spans,
        pat,
        _BILL_NO_EXCLUDE_RE,
        value_validator=_validate_bill_no,
        max_y=0.45,
        y_window=0.024,
        allow_series_merge=True,
    )
    if rule and rule.bill_no_labels:
        rule_pat = compile_rule_label_pattern(rule.bill_no_labels)
        if rule_pat is not None:
            for s, v, sp_c, n in _find_value_near_label(
                page1.spans,
                rule_pat,
                _BILL_NO_EXCLUDE_RE,
                value_validator=_validate_bill_no,
                max_y=0.45,
                y_window=0.024,
                allow_series_merge=True,
            ):
                cands.append((s + 25.0, v, sp_c, f"rule:{n}"))
    if not cands:
        return None, 0, "no bill_no found"
    cands.sort(key=lambda x: x[0], reverse=True)
    score, val, span_conf, note = cands[0]
    conf = int(min(98, max(50, (score * 0.5) + (span_conf * 50))))
    return val, conf, note


def _extract_bill_date(page1: PageOcrResult, rule: SupplierRule | None) -> tuple[str | None, int, list[str], str]:
    warnings: list[str] = []
    default_labels = [r"[Il1]nv[o0][il1]ce\s*Date", r"[Il1]nv\.?\s*Date", r"B[il1]{2,3}\s*Date", r"Dated", r"Date"]
    pat = re.compile(r"\b(?:" + "|".join(default_labels) + r")\b", re.IGNORECASE)

    cands = _find_value_near_label(
        page1.spans,
        pat,
        _DATE_EXCLUDE_RE,
        value_validator=_parse_date_string,
        max_y=0.45,
        y_window=0.024,
    )
    if rule and rule.date_labels:
        rule_pat = compile_rule_label_pattern(rule.date_labels)
        if rule_pat is not None:
            for s, v, sp_c, n in _find_value_near_label(
                page1.spans,
                rule_pat,
                _DATE_EXCLUDE_RE,
                value_validator=_parse_date_string,
                max_y=0.45,
                y_window=0.024,
            ):
                cands.append((s + 25.0, v, sp_c, f"rule:{n}"))

    best_date: str | None = None
    conf = 0
    note = "no bill_date found"
    if cands:
        def _rank(item):
            s, _, _, n = item
            bonus = 10.0 if re.search(r"inv|bill", n, re.IGNORECASE) else 0.0
            return s + bonus

        cands.sort(key=_rank, reverse=True)
        score, best_date, span_conf, note = cands[0]
        conf = int(min(98, max(55, score * 0.5 + span_conf * 50)))
    else:
        for sp in page1.spans:
            if sp.y1 <= 0.40:
                parsed = _parse_date_string(sp.text)
                if parsed:
                    best_date = parsed
                    conf = int(sp.confidence * 70)
                    note = f"unlabeled_top:{sp.text}"
                    break

    if best_date:
        d = date.fromisoformat(best_date)
        today = date.today()
        if d > today + timedelta(days=1):
            warnings.append(f"Bill date {best_date} is in the future.")
        elif d < today - timedelta(days=365):
            warnings.append(f"Bill date {best_date} is more than 1 year old.")

    return best_date, conf, warnings, note


def _validate_money_str(text: str) -> str | None:
    if "%" in text:
        return None
    m = _STRICT_DECIMAL_MONEY_RE.search(text)
    if m:
        return m.group(1)
    # Strip trailing clipped decimal dot (e.g. "12133." at image margin).
    clean = text.strip().rstrip(".")
    if re.fullmatch(r"-?\d{1,7}", clean):
        return clean
    return None


_PAGE_FRAC_RE = re.compile(r"\b(?:page|pg)\s*(?:no\.?|#|:)?\s*(\d{1,2})\s*(?:of|/)\s*(\d{1,2})\b", re.IGNORECASE)
_ANNEXURE_HINT_RE = re.compile(r"\b(?:batch\s*(?:details|summary|annexure)|expiry\s*(?:schedule|annexure|sheet)|delivery\s*challan)\b", re.IGNORECASE)
_FINAL_TOTAL_HINT_RE = re.compile(
    r"\b(?:net\s*payable(?:\s*amt)?|grand\s*total|bill\s*amount|total\s*payable|invoice\s*value|net\s*amt|net\s*amount|this\s*bill\s*amount)\b",
    re.IGNORECASE,
)
_SUBTOTAL_ONLY_HINT_RE = re.compile(
    r"\b(?:page\s*total|carried\s*forward|carry\s*forward|c\s*/\s*f|sub\s*total|subtotal|continued\s*(?:on|to)\s*page)\b",
    re.IGNORECASE,
)


def _pick_header_page(pages: list[PageOcrResult]) -> PageOcrResult:
    """Choose the first genuine invoice header page in multi-page bills (FR-OCR-11)."""
    if len(pages) <= 1:
        return pages[0]
    best = pages[0]
    best_score = -1e9
    for idx, page in enumerate(pages):
        score = max(0.0, 20.0 - idx * 4.0)
        top_text = " ".join(s.text for s in page.spans if s.cy <= 0.45)
        if re.search(r"\bGST(?:IN|N)\b", top_text, re.IGNORECASE) or any(
            _GSTIN_LOOSE_RE.search(s.text.upper()) for s in page.spans if s.cy <= 0.45
        ):
            score += 35.0
        if re.search(r"\b(?:inv(?:oice)?|bill)\s*(?:no\.?|number|#)\b", top_text, re.IGNORECASE):
            score += 20.0
        if re.search(r"\bcontinued\s*from\b", top_text, re.IGNORECASE):
            score -= 25.0
        if _ANNEXURE_HINT_RE.search(top_text):
            score -= 40.0
        if score > best_score:
            best_score = score
            best = page
    return best


def _pick_summary_page(pages: list[PageOcrResult], rule: SupplierRule | None = None) -> PageOcrResult:
    """Choose the final bill summary page, avoiding intermediate subtotals and trailing annexures."""
    if len(pages) <= 1:
        return pages[-1]
    best = pages[-1]
    best_score = -1e9
    for idx, page in enumerate(pages):
        score = float(idx) * 8.0
        bottom_text = " ".join(s.text for s in page.spans if s.cy >= 0.45)
        full_text = page.text or bottom_text
        has_final_total = bool(_FINAL_TOTAL_HINT_RE.search(bottom_text))
        if rule and rule.total_labels:
            rule_pat = compile_rule_label_pattern(rule.total_labels)
            if rule_pat is not None and rule_pat.search(bottom_text):
                has_final_total = True
        if has_final_total:
            score += 45.0
        elif re.search(r"\b(?:taxable|cgst|sgst|igst|total\s*gst)\b", bottom_text, re.IGNORECASE):
            score += 18.0
        if _SUBTOTAL_ONLY_HINT_RE.search(bottom_text) and not has_final_total:
            score -= 35.0
        pm = _PAGE_FRAC_RE.search(full_text)
        if pm:
            cur_p, total_p = int(pm.group(1)), int(pm.group(2))
            if cur_p < total_p:
                score -= 25.0
            elif cur_p == total_p:
                score += 20.0
        if _ANNEXURE_HINT_RE.search(full_text) and not has_final_total:
            score -= 50.0
        if score >= best_score:
            best_score = score
            best = page
    return best


def _extract_amounts(
    pages: list[PageOcrResult],
    rule: SupplierRule | None,
    tolerance_minor: int = 200,
) -> dict[str, object]:
    """Extract total, taxable, tax breakdown, discount, round_off from summary page(s)."""
    trace: list[str] = []
    target_page = _pick_summary_page(pages, rule)
    if len(pages) > 1:
        trace.append(f"summary_page:{target_page.page_no}")
    spans = target_page.spans

    def _collect(
        label_list: list[str],
        exclude: re.Pattern[str] | None = None,
        min_y: float = 0.35,
        prefer_decimal: bool = True,
        y_window: float = 0.014,
        custom_labels: list[str] | None = None,
    ):
        pat = re.compile(r"\b(?:" + "|".join(label_list) + r")\b", re.IGNORECASE)
        hits = list(
            _find_value_near_label(
                spans,
                pat,
                exclude,
                value_validator=_validate_money_str,
                min_y=min_y,
                max_y=1.0,
                y_window=y_window,
                stop_on_other_label=True,
            )
        )
        if custom_labels:
            rule_pat = compile_rule_label_pattern(custom_labels)
            if rule_pat is not None:
                for s, val_s, sp_conf, note in _find_value_near_label(
                    spans,
                    rule_pat,
                    exclude,
                    value_validator=_validate_money_str,
                    min_y=min_y,
                    max_y=1.0,
                    y_window=y_window,
                    stop_on_other_label=True,
                ):
                    hits.append((s + 25.0, val_s, sp_conf, f"rule:{note}"))
        out: list[tuple[float, int, float, str]] = []
        for score, val_s, sp_conf, note in hits:
            minor = _parse_money_to_minor(val_s)
            if minor is None:
                continue
            adj_score = score
            if prefer_decimal and ("." not in val_s and "-" not in val_s.lstrip("-")):
                adj_score -= 18.0
            out.append((adj_score, minor, sp_conf, note))
        return out

    total_labels = [
        r"Net\s*Payable\s*Amt",
        r"Net\s*Payable",
        r"B[il1]{2,3}\s*Am[o0]unt",
        r"Grand\s*T[o0]tal",
        r"R\.?/?O\.?F\.?\s*Net\s*Amt",
        r"Net\s*Am[o0]unt",
        r"Net\s*Amt",
        r"[Il1]nv[o0][il1]ce\s*Value",
        r"T[o0]tal\s*Payable",
        r"This\s*B[il1]{2,3}\s*Am[o0]unt",
    ]
    taxable_labels = [
        r"Taxable\s*Amt",
        r"Taxable\s*Value",
        r"Taxable\s*Ant",
        r"Taxable",
        r"Assessable\s*Value",
        r"Goods\s*Value",
        r"Sale\s*Value",
        r"Sales",
        r"Value",
    ]
    tax_labels = [
        r"T[o0]tal\s*GST",
        r"GST\s*/\s*IGST",
        r"Tax\s*Amt",
        r"TaxAmt",
        r"GST\.?\s*Am[o0]unt",
        r"GST\.?\s*Amt",
        r"T[o0]tal\s*Tax",
    ]

    excl_total_parts = [
        r"Outstanding",
        r"Total\s*Outstand\w*",
        r"Old",
        r"Page\s*T[o0]tal",
        r"Carried\s*F[o0]rward",
        r"Carry\s*F[o0]rward",
        r"Br[o0]ught\s*F[o0]rward",
        r"C\s*/\s*F",
        r"B\s*/\s*F",
        r"Sub\s*T[o0]tal",
        r"Subt[o0]tal",
    ]
    if rule and rule.exclude_total_labels:
        excl_total_parts.extend(re.escape(x.strip()) for x in rule.exclude_total_labels if x.strip())
    total_exclude_re = re.compile(r"\b(?:" + "|".join(excl_total_parts) + r")\b", re.IGNORECASE)
    plain_total_exclude_re = re.compile(
        r"\b(?:" + "|".join(excl_total_parts + [r"Total\s*GST", r"Total\s*Tax", r"Total\s*Items?", r"Total\s*Qty", r"Sub\s*Total"]) + r")\b",
        re.IGNORECASE,
    )
    min_total_y = rule.min_total_y if (rule and rule.min_total_y is not None) else 0.45

    total_cands = _collect(
        total_labels,
        exclude=total_exclude_re,
        min_y=min_total_y,
        custom_labels=rule.total_labels if rule else None,
    )
    # Fallback plain "Total" in right-hand summary block (e.g., Eswari Pharmaceuticals).
    for s, v, sp_c, n in _collect([r"Total"], exclude=plain_total_exclude_re, min_y=max(0.72, min_total_y)):
        if "->" in n or "inline:" in n:
            total_cands.append((s - 22.0, v, sp_c, f"summary_{n}"))

    taxable_cands = _collect(
        taxable_labels,
        exclude=re.compile(r"\b(GST\s*%|HSN|MRP|Rate)\b", re.IGNORECASE),
        min_y=0.42,
        custom_labels=rule.taxable_labels if rule else None,
    )
    tax_cands = _collect(
        tax_labels,
        min_y=0.42,
        custom_labels=rule.tax_labels if rule else None,
    )
    gst_rate_or_slash_excl = re.compile(r"(?:(?:GST|CGST|SGST|UTGST)\s*/\s*IGST|\b(?:Rate|%)\b)", re.IGNORECASE)
    # If the header row has adjacent "CGST Amount" / "SGST Amount", don't collect raw % rates directly under "CGST"/"SGST".
    has_split_gst_amount_hdr = any(
        any("AMOUNT" in s.text.upper() or "AMT" in s.text.upper() for s in r)
        and any("CGST" in s.text.upper() or "SGST" in s.text.upper() for s in r)
        for r in _group_spans_into_rows([s for s in spans if s.cy >= 0.65], y_tol=0.012)
    )
    cgst_cands = [] if has_split_gst_amount_hdr else _collect([r"CGST\s*Payable", r"CGST\s*Amt", r"CGST"], exclude=gst_rate_or_slash_excl, min_y=0.42)
    sgst_cands = [] if has_split_gst_amount_hdr else _collect([r"S/UTGST\s*Amt", r"SGST\s*Payable", r"SGST\s*Amt", r"SGST", r"UTGST"], exclude=gst_rate_or_slash_excl, min_y=0.42)
    igst_cands = _collect([r"IGST\s*Payable", r"IGST\s*Amt", r"IGST"], exclude=gst_rate_or_slash_excl, min_y=0.42)
    disc_cands = _collect([r"Total\s*Discount", r"Sch\s*Disc", r"Less\s*T/D", r"Discount", r"Disc\.?"], min_y=0.42)
    ro_cands = _collect([r"Round\s*off", r"Rounded\s*Off", r"R/?O\.?F?", r"R/O", r"Credit\s*Adj(?:/Payout\s*Amt)?", r"CR/DR\s*NOTE"], exclude=re.compile(r"R/?OF\s*Net", re.IGNORECASE), min_y=0.42)
    sub_cands = _collect([r"Sub\s*Total", r"Gross\s*Amt"], min_y=0.42)

    # Disambiguate summary & multi-slab GST tables (e.g., Taxable | CGST% | AMT | SGST% | AMT | Total GST).
    rows = _group_spans_into_rows([s for s in spans if s.cy >= 0.40], y_tol=0.012)
    for idx, row in enumerate(rows):
        row_txt = " ".join(s.text for s in row).upper()
        has_left_hdr = any(k in row_txt for k in ("TAXABLE", "SUB TOTAL", "GROSS"))
        has_tax_hdr = any(k in row_txt for k in ("GST", "TAX", "CGST", "SGST", "NET"))
        hdr_row_end = idx
        extra_hdr_spans: list[TextSpan] = []
        if has_tax_hdr and not has_left_hdr and idx + 1 < len(rows):
            next_txt = " ".join(s.text for s in rows[idx + 1]).upper()
            next_y = sum(s.cy for s in rows[idx + 1]) / len(rows[idx + 1])
            row_y = sum(s.cy for s in row) / len(row)
            if any(k in next_txt for k in ("TAXABLE", "SUB TOTAL", "GROSS")) and (next_y - row_y) <= 0.028:
                has_left_hdr = True
                hdr_row_end = idx + 1
                extra_hdr_spans = list(rows[idx + 1])
        if not (has_left_hdr and has_tax_hdr):
            continue

        header_y = sum(s.cy for s in row) / len(row)
        band_spans = [
            s for s in spans
            if (header_y - 0.015) <= s.cy <= (header_y + 0.016)
            and "TOTAL ITEMS" not in s.text.upper()
            and "TOTAL QTY" not in s.text.upper()
        ]
        for esp in extra_hdr_spans:
            if esp not in band_spans and "TOTAL ITEMS" not in esp.text.upper() and "TOTAL QTY" not in esp.text.upper():
                if not _validate_money_str(esp.text) and "%" not in esp.text:
                    band_spans.append(esp)
        x_clusters: list[list[TextSpan]] = []
        for b in sorted(band_spans, key=lambda x: (x.x1, x.cy)):
            placed = False
            for cl in x_clusters:
                cl_x1 = min(item.x1 for item in cl)
                cl_x2 = max(item.x2 for item in cl)
                if (min(b.x2, cl_x2) - max(b.x1, cl_x1)) > 0.005 or abs(b.cx - 0.5 * (cl_x1 + cl_x2)) <= 0.022:
                    cl.append(b)
                    placed = True
                    break
            if not placed:
                x_clusters.append([b])

        col_headers: list[list[object]] = []
        for cl in x_clusters:
            cl.sort(key=lambda x: x.cy)
            x1 = min(item.x1 for item in cl)
            x2 = max(item.x2 for item in cl)
            cx = 0.5 * (x1 + x2)
            merged_label = " ".join(item.text.upper() for item in cl)
            col_headers.append([x1, x2, cx, merged_label])

        # Propagate CGST/SGST/NET roles onto adjacent AMT / AMOUNT headers (SAI AGENCIES / GRAND PHARMA).
        col_headers.sort(key=lambda c: float(c[2]))
        has_explicit_taxable_col = any("TAXABLE" in str(c[3]) for c in col_headers)
        for c_idx, col in enumerate(col_headers):
            lbl = str(col[3])
            if lbl in {"AMT", "AMOUNT"} and c_idx > 0:
                prev_lbl = str(col_headers[c_idx - 1][3])
                if "CGST" in prev_lbl:
                    col[3] = "CGST AMT"
                elif "SGST" in prev_lbl or "UTGST" in prev_lbl:
                    col[3] = "SGST AMT"
                elif "IGST" in prev_lbl:
                    col[3] = "IGST AMT"
                elif "NET" in prev_lbl:
                    col[3] = "TOTAL GST"

        slab_taxables: list[int] = []
        slab_cgsts: list[int] = []
        slab_sgsts: list[int] = []
        slab_taxes: list[int] = []
        slab_conf = 0.9

        for follow in rows[hdr_row_end + 1:]:
            follow_y = sum(s.cy for s in follow) / len(follow)
            if follow_y - header_y > 0.22:
                break
            ftxt = " ".join(s.text for s in follow).upper()
            if any(k in ftxt for k in ("TERMS", "BANK ", "FOR ", "RUPEES", "JURISDICTION")):
                break

            row_vals: dict[str, int] = {}
            for sp in follow:
                if "%" in sp.text:
                    continue
                mval = _validate_money_str(sp.text)
                if not mval or ("." not in mval and "-" not in mval.lstrip("-")):
                    continue
                minor = _parse_money_to_minor(mval)
                if minor is None:
                    continue
                nearest = min(
                    col_headers,
                    key=lambda c: 0.0 if (float(c[0]) - 0.02 <= sp.cx <= float(c[1]) + 0.02) else abs(float(c[2]) - sp.cx),
                )
                if not (float(nearest[0]) - 0.03 <= sp.cx <= float(nearest[1]) + 0.03) and abs(float(nearest[2]) - sp.cx) > 0.11:
                    continue
                h_label = str(nearest[3])
                if "%" in h_label and "AMT" not in h_label:
                    continue

                is_explicit_total = any(s.text.strip().upper() == "TOTAL" and s.cx < 0.25 for s in follow) or ftxt.startswith("TOTAL ")
                if "TAXABLE" in h_label or (not has_explicit_taxable_col and h_label.startswith("GROSS")):
                    row_vals["taxable"] = minor
                    if is_explicit_total:
                        taxable_cands.append((93.0, minor, sp.confidence, f"table:{h_label}->{sp.text}"))
                elif "TOTAL GST" in h_label or "TAX AMT" in h_label or h_label in {"TAX", "GST"}:
                    row_vals["tax"] = minor
                    if is_explicit_total:
                        tax_cands.append((93.0, minor, sp.confidence, f"table:{h_label}->{sp.text}"))
                elif "CGST" in h_label and (not has_split_gst_amount_hdr or "AMT" in h_label or "AMOUNT" in h_label):
                    row_vals["cgst"] = minor
                    if is_explicit_total:
                        cgst_cands.append((91.0, minor, sp.confidence, f"table:{h_label}->{sp.text}"))
                elif ("SGST" in h_label or "UTGST" in h_label) and (not has_split_gst_amount_hdr or "AMT" in h_label or "AMOUNT" in h_label):
                    row_vals["sgst"] = minor
                    if is_explicit_total:
                        sgst_cands.append((91.0, minor, sp.confidence, f"table:{h_label}->{sp.text}"))
                elif is_explicit_total and ("NET" in h_label or "PAYABLE" in h_label):
                    score_val = 90.0 if minor > 0 else 45.0
                    total_cands.append((score_val, minor, sp.confidence, f"table:{h_label}->{sp.text}"))
                elif is_explicit_total and ("CREDIT ADJ" in h_label or "CR/DR" in h_label or "ROUND" in h_label):
                    ro_cands.append((86.0, minor, sp.confidence, f"table:{h_label}->{sp.text}"))
                elif is_explicit_total and "DISC" in h_label:
                    disc_cands.append((86.0, minor, sp.confidence, f"table:{h_label}->{sp.text}"))

            if not row_vals:
                continue

            is_explicit_total = any(s.text.strip().upper() == "TOTAL" and s.cx < 0.25 for s in follow) or ftxt.startswith("TOTAL ")
            if is_explicit_total:
                break

            # If this row equals the sum of prior slab rows (by taxable or CGST+SGST), treat it as a summary row!
            is_taxable_sum = (
                slab_taxables
                and "taxable" in row_vals
                and row_vals["taxable"] > 0
                and abs(row_vals["taxable"] - sum(slab_taxables)) <= 10
            )
            is_gst_sum = (
                slab_cgsts
                and "cgst" in row_vals
                and row_vals["cgst"] > 0
                and abs(row_vals["cgst"] - sum(slab_cgsts)) <= 10
            )
            if is_taxable_sum or is_gst_sum:
                if "taxable" in row_vals and row_vals["taxable"] > 0:
                    taxable_cands.append((92.0, row_vals["taxable"], slab_conf, f"table_sumrow:{row_vals['taxable']}"))
                if "tax" in row_vals:
                    tax_cands.append((92.0, row_vals["tax"], slab_conf, f"table_sumrow_tax:{row_vals['tax']}"))
                if "cgst" in row_vals and "sgst" in row_vals:
                    tax_cands.append((91.0, row_vals["cgst"] + row_vals["sgst"], slab_conf, "table_sumrow_gst"))
                break

            if "taxable" in row_vals:
                slab_taxables.append(row_vals["taxable"])
            if "cgst" in row_vals:
                slab_cgsts.append(row_vals["cgst"])
            if "sgst" in row_vals:
                slab_sgsts.append(row_vals["sgst"])
            if "tax" in row_vals:
                slab_taxes.append(row_vals["tax"])

        if slab_taxables:
            sum_x = sum(slab_taxables)
            if sum_x > 0:
                taxable_cands.append((91.0, sum_x, slab_conf, f"table_slabs_taxable={sum_x}"))
        if slab_taxes:
            sum_t = sum(slab_taxes)
            if sum_t > 0:
                tax_cands.append((91.0, sum_t, slab_conf, f"table_slabs_tax={sum_t}"))
        elif slab_cgsts or slab_sgsts:
            sum_gs = sum(slab_cgsts) + sum(slab_sgsts)
            if sum_gs > 0:
                tax_cands.append((90.0, sum_gs, slab_conf, f"table_slabs_cgst_sgst={sum_gs}"))

    def _pick_best(cands):
        if not cands:
            return None, 0
        ordered = sorted(cands, key=lambda x: x[0], reverse=True)
        score, val, conf, note = ordered[0]
        trace.append(note)
        return val, int(min(98, max(50, score * 0.55 + conf * 45)))

    cgst_minor, _ = _pick_best(cgst_cands)
    sgst_minor, _ = _pick_best(sgst_cands)
    igst_minor, _ = _pick_best(igst_cands)
    disc_minor, _ = _pick_best(disc_cands)
    ro_minor, _ = _pick_best(ro_cands)
    sub_minor, _ = _pick_best(sub_cands)

    tax_pool = list(tax_cands)
    if (cgst_minor or 0) + (sgst_minor or 0) + (igst_minor or 0) > 0:
        tax_sum = (cgst_minor or 0) + (sgst_minor or 0) + (igst_minor or 0)
        tax_pool.append((91.0, tax_sum, 0.9, f"sum_gst={tax_sum}"))

    best_combo = None
    best_combo_score = -1.0
    for ts, t_val, t_conf, t_note in (total_cands or [(0.0, None, 0.0, "none")]):
        for xs, x_val, x_conf, x_note in (taxable_cands or [(0.0, None, 0.0, "none")]):
            for gs, g_val, g_conf, g_note in (tax_pool or [(0.0, None, 0.0, "none")]):
                combo_score = ts + xs + gs
                if x_val is not None and g_val is not None and g_val > 0 and g_val >= x_val:
                    # Tax cannot equal or exceed taxable value (also blocks 0 taxable + 100% tax).
                    combo_score -= 100.0
                math_ok = False
                if t_val is not None and x_val is not None and x_val > 0 and g_val is not None and g_val < x_val:
                    ro_eff = ro_minor or 0
                    diff = abs((x_val + g_val + ro_eff) - t_val)
                    diff_auto = abs((x_val + g_val) - t_val)
                    if diff <= tolerance_minor or diff_auto <= 100:
                        combo_score += 90.0
                        math_ok = True
                if combo_score > best_combo_score:
                    best_combo_score = combo_score
                    best_combo = (t_val, ts, t_conf, t_note, x_val, xs, x_conf, x_note, g_val, gs, g_conf, g_note, math_ok)

    total_minor = None
    total_conf = 0
    taxable_minor = None
    taxable_conf = 0
    tax_total_minor = None
    tax_conf = 0
    math_ok = False

    if best_combo is not None:
        t_val, ts, t_conf, t_note, x_val, xs, x_conf, x_note, g_val, gs, g_conf, g_note, math_ok = best_combo
        total_minor = t_val
        taxable_minor = x_val
        tax_total_minor = g_val
        if t_val is not None:
            total_conf = int(min(98, max(50, ts * 0.55 + t_conf * 45 + (10 if math_ok else 0))))
            trace.append(f"total:{t_note}")
        if x_val is not None:
            taxable_conf = int(min(98, max(50, xs * 0.55 + x_conf * 45 + (10 if math_ok else 0))))
            trace.append(f"taxable:{x_note}")
        if g_val is not None:
            tax_conf = int(min(98, max(50, gs * 0.55 + g_conf * 45 + (10 if math_ok else 0))))
            trace.append(f"tax:{g_note}")

    return {
        "subtotal_minor": sub_minor,
        "discount_minor": disc_minor,
        "taxable_minor": taxable_minor,
        "cgst_minor": cgst_minor,
        "sgst_minor": sgst_minor,
        "igst_minor": igst_minor,
        "tax_total_minor": tax_total_minor,
        "round_off_minor": ro_minor,
        "total_minor": total_minor,
        "taxable_conf": taxable_conf,
        "tax_conf": tax_conf,
        "total_conf": total_conf,
        "math_check_ok": math_ok,
        "trace": trace,
    }


def parse_bill(
    doc: DocumentOcrResult,
    *,
    rules: list[SupplierRule] | None = None,
    tolerance_minor: int = 200,
    buyer_name: str | None = None,
) -> ParsedBill:
    """Parse header fields and best-effort lines from extracted OCR document."""
    if not doc.pages:
        return ParsedBill(warnings=["No pages extracted."])

    loaded_rules = rules if rules is not None else load_rules()
    page1 = _pick_header_page(doc.pages)
    trace: list[str] = []
    if len(doc.pages) > 1:
        trace.append(f"header_page:{page1.page_no}")
    warnings: list[str] = []

    gstin, gstin_valid, gstin_conf, gstin_note = _extract_gstin(page1)
    trace.append(f"gstin: {gstin_note}")
    if gstin and not gstin_valid:
        warnings.append(f"GSTIN {gstin} failed check-digit validation.")

    matched_rule = find_matching_rule(loaded_rules, gstin=gstin, raw_text=doc.combined_text)
    if matched_rule:
        trace.append(f"rule_matched: {matched_rule.name}")

    supplier_name, sup_conf, sup_note = _extract_supplier_name(page1, doc.pages, buyer_name=buyer_name)
    if matched_rule and matched_rule.supplier_name_override:
        supplier_name = matched_rule.supplier_name_override
        sup_conf = max(sup_conf, 90)
        sup_note = f"rule_override:{matched_rule.name}"
    trace.append(f"supplier: {sup_note}")

    bill_no, bill_no_conf, bill_no_note = _extract_bill_no(page1, matched_rule)
    trace.append(f"bill_no: {bill_no_note}")

    bill_date, date_conf, date_warnings, date_note = _extract_bill_date(page1, matched_rule)
    trace.append(f"bill_date: {date_note}")
    warnings.extend(date_warnings)

    amts = _extract_amounts(doc.pages, matched_rule, tolerance_minor=tolerance_minor)
    trace.extend(amts["trace"])  # type: ignore[arg-type]
    if amts["total_minor"] is None and amts["subtotal_minor"] is not None:
        warnings.append("Only page subtotal/C/F found; final page total missing.")
    if (
        amts["taxable_minor"] is not None
        and amts["tax_total_minor"] is not None
        and amts["total_minor"] is not None
        and not amts["math_check_ok"]
    ):
        warnings.append("Taxable + tax + round-off does not match total within tolerance.")

    lines = extract_lines(doc.pages, _group_spans_into_rows)

    return ParsedBill(
        supplier_name=supplier_name,
        supplier_gstin=gstin,
        gstin_valid=gstin_valid,
        bill_no=bill_no,
        bill_date=bill_date,
        subtotal_minor=amts["subtotal_minor"],  # type: ignore[arg-type]
        discount_minor=amts["discount_minor"],  # type: ignore[arg-type]
        taxable_minor=amts["taxable_minor"],  # type: ignore[arg-type]
        cgst_minor=amts["cgst_minor"],  # type: ignore[arg-type]
        sgst_minor=amts["sgst_minor"],  # type: ignore[arg-type]
        igst_minor=amts["igst_minor"],  # type: ignore[arg-type]
        tax_total_minor=amts["tax_total_minor"],  # type: ignore[arg-type]
        round_off_minor=amts["round_off_minor"],  # type: ignore[arg-type]
        total_minor=amts["total_minor"],  # type: ignore[arg-type]
        field_confidences={
            "supplier": sup_conf,
            "gstin": gstin_conf,
            "bill_no": bill_no_conf,
            "bill_date": date_conf,
            "taxable": int(amts["taxable_conf"]),  # type: ignore[arg-type]
            "tax": int(amts["tax_conf"]),  # type: ignore[arg-type]
            "total": int(amts["total_conf"]),  # type: ignore[arg-type]
        },
        warnings=warnings,
        math_check_ok=bool(amts["math_check_ok"]),
        matched_rule=matched_rule.name if matched_rule else None,
        lines=lines,
        parser_trace=trace,
    )
