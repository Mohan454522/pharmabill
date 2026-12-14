"""Read medicine lines (name, batch, expiry, MRP, rate, qty) from a bill's item table.

How it works, for any supplier layout:
1. Find the table header row(s) by their words ("Product", "Batch", "Exp", "MRP", "Rate"...).
2. Each header word gives a column and its x position on the page.
3. Every row below the header is cut into those columns by x position, until a totals row.
4. If a value is missing from its column (a crooked photo), fall back to patterns:
   expiry looks like MM/YY, the batch is the code just before the expiry, MRP comes after it.

Lines never block Confirm. Staff correct a wrong value on the review screen, and a corrected
line is never overwritten by a later OCR run.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date

from app.core.ids import MONTH_NUMBERS
from app.core.money import to_paise
from app.ocr.engine import PageOcrResult, TextSpan

# Column kinds, checked in this order: the first match wins for a header cell.
_HEADER_RULES: list[tuple[str, re.Pattern[str]]] = [
    # Columns we don't read, known so their numbers stay out of MRP/Rate:
    # UPC (pieces per case), PKM (packed month, e.g. 0926), CS (cases), Base, SL (serial no).
    ("other", re.compile(r"^\s*(upc|pkm|pkd|cs|cases?|base|sl|s\.?\s*no\.?)\s*$", re.IGNORECASE)),
    ("batch", re.compile(r"batch|b\.?\s*code|\blot\b", re.IGNORECASE)),
    ("expiry", re.compile(r"\bexp|expiry", re.IGNORECASE)),
    ("mrp", re.compile(r"m\.?\s*r\.?\s*p", re.IGNORECASE)),
    ("free", re.compile(r"\bfree|sch\s*%?\s*/?\s*f", re.IGNORECASE)),
    ("qty", re.compile(r"\bqty|quantity|\bqnty|^ea$|\bpcs\b|\bunits?\b", re.IGNORECASE)),
    ("rate", re.compile(r"rate|price|\bptr\b|p\.t\.r", re.IGNORECASE)),
    ("hsn", re.compile(r"\bhsn", re.IGNORECASE)),
    ("amount", re.compile(r"amount|\bamt\b|value|total|net|gross", re.IGNORECASE)),
    ("pack", re.compile(r"^pack\b|^pack\.?$|\bpkg\b", re.IGNORECASE)),
    ("desc", re.compile(r"product|descr|particular|item|name|medicine", re.IGNORECASE)),
    ("mfr", re.compile(r"\bmfr\b|mfac|mkt|\bmnf\b|\bco\.?$|company", re.IGNORECASE)),
    ("gst", re.compile(r"gst|cgst|sgst|igst|tax", re.IGNORECASE)),
    ("disc", re.compile(r"disc|\bds%|\bdis\b", re.IGNORECASE)),
]
_KEY_KINDS = {"batch", "expiry", "mrp", "rate", "qty", "desc", "hsn"}

_STOP_RE = re.compile(
    r"\b(sub\s*total|totals?\b|class\b|net\s*payable|bill\s*amount|rupees\b|taxable\s*(amt|value)|"
    r"total\s*gst|rounded\s*off|round\s*off|total\s*items|tot\.?\s*qty|goods\s*value|grand\s*total|"
    r"e\.?\s*&\s*o\.?\s*e|terms\s*&|continued|c\s*/\s*f|carried\s*forward|thousand|hundred|\bonly\b)",
    re.IGNORECASE,
)
_EXPIRY_RE = re.compile(
    r"\b(0?[1-9]|1[0-2])\s*[/\-.]\s*(\d{4}|\d{2})\b"
    r"|\b(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|SEPT|OCT|NOV|DEC)[A-Z]*\s*[-/' ]?\s*(\d{4}|\d{2})\b",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(r"-?\d[\d,]*(?:\.\d+)?")
_BATCH_TOKEN_RE = re.compile(r"^(?=.*\d)[A-Z0-9][A-Z0-9\-/]{2,19}$", re.IGNORECASE)
_LETTERS_RE = re.compile(r"[A-Za-z]")


@dataclass
class ParsedLine:
    line_no: int
    raw_text: str
    description: str | None = None
    pack_text: str | None = None
    hsn: str | None = None
    batch_no: str | None = None
    expiry_raw: str | None = None
    expiry_date: str | None = None
    qty: float | None = None
    free_qty: float | None = None
    mrp_minor: int | None = None
    rate_minor: int | None = None
    tax_pct_bps: int | None = None
    amount_minor: int | None = None
    parse_confidence: float = 0.0
    filled: list[str] = field(default_factory=list)
    page_key: int = 0


@dataclass
class _Column:
    kind: str
    x: float
    label: str


def parse_expiry(token: str | None) -> tuple[str | None, str | None]:
    """'5/28', '05/2028', 'MAY-28' -> ('2028-05-31', raw). Expiry is stored as the month's last day."""
    if not token:
        return None, None
    m = _EXPIRY_RE.search(token.upper())
    if not m:
        return None, None
    if m.group(1):
        month, year_txt = int(m.group(1)), m.group(2)
    else:
        month, year_txt = MONTH_NUMBERS[m.group(3)[:3].lower()], m.group(4)
    year = int(year_txt)
    if year < 100:
        year += 2000
    if not 2015 <= year <= 2045:
        return None, None
    return date(year, month, calendar.monthrange(year, month)[1]).isoformat(), m.group(0).strip()


def _row_text(row: list[TextSpan]) -> str:
    return "  ".join(s.text for s in row).strip()


def _classify_header_cell(text: str) -> str | None:
    for kind, pat in _HEADER_RULES:
        if pat.search(text):
            return kind
    return None


def _header_columns(row: list[TextSpan]) -> list[_Column]:
    cols: list[_Column] = []
    for s in row:
        kind = _classify_header_cell(s.text)
        if kind:
            cols.append(_Column(kind, (s.x1 + s.x2) / 2, s.text))
    return cols


def _is_header_row(row: list[TextSpan]) -> bool:
    kinds = {c.kind for c in _header_columns(row)}
    return len(kinds & _KEY_KINDS) >= 3 and ("desc" in kinds or "mrp" in kinds or "batch" in kinds)


def _is_header_continuation(row: list[TextSpan]) -> bool:
    """A second header line has more header words than plain numbers (unlike an item row)."""
    n_header = len(_header_columns(row))
    n_numbers = sum(1 for s in row if _LETTERS_RE.search(s.text) is None and _NUMBER_RE.search(s.text))
    return n_header >= 2 and n_header > n_numbers


def _merge_header(first: list[_Column], second_row: list[TextSpan] | None) -> list[_Column]:
    """Add columns from a second header line (e.g. 'Batch No.' / 'Exp.' printed under the first)."""
    cols = list(first)
    if not second_row:
        return cols
    for c in _header_columns(second_row):
        near = [k for k in cols if abs(k.x - c.x) < 0.025]
        if not near:
            cols.append(c)
            continue
        k = near[0]
        if c.kind == "mrp" and k.kind != "mrp":  # "Old" / "MRP." and "New" / "MRP." stacked
            k.label = f"{k.label} {c.label}"
            k.kind = "mrp"
        elif k.kind in {"amount", "gst", "disc", "other"} and c.kind in {"batch", "expiry", "mrp", "rate", "qty"}:
            k.kind, k.label = c.kind, c.label
        elif k.kind == "desc" and c.kind == "amount":  # "Product" / "Value"
            k.kind, k.label = "amount", f"{k.label} {c.label}"
    # Two MRP columns ("Old MRP" / "New MRP"): keep the new one.
    mrps = [c for c in cols if c.kind == "mrp"]
    if len(mrps) > 1:
        keep = next((c for c in mrps if "NEW" in c.label.upper()), mrps[-1])
        for c in mrps:
            if c is not keep:
                c.kind = "ignore"
    return sorted(cols, key=lambda c: c.x)


def _assign(row: list[TextSpan], cols: list[_Column]) -> dict[str, list[str]]:
    cells: dict[str, list[str]] = {}
    centers = [c.x for c in cols]
    desc_x = next((c.x for c in cols if c.kind == "desc"), None)
    for s in row:
        width = s.x2 - s.x1
        cx = (s.x1 + s.x2) / 2
        # Long names are left-aligned and spill across columns: use their left edge.
        if width > 0.12 and desc_x is not None and s.x1 < desc_x + 0.05:
            cells.setdefault("desc", []).append(s.text)
            continue
        idx = min(range(len(cols)), key=lambda i: abs(centers[i] - cx))
        kind = cols[idx].kind
        # A product name that sits under a narrow Batch/Mfr heading (two-line layouts).
        if (
            kind in {"batch", "expiry"}
            and desc_x is not None
            and abs(desc_x - cx) < 0.12
            and len(_LETTERS_RE.findall(s.text)) >= 4
            and _clean_batch([s.text]) is None
            and parse_expiry(s.text)[0] is None
        ):
            kind = "desc"
        cells.setdefault(kind, []).append(s.text)
    return cells


def _first_number(texts: list[str] | None) -> str | None:
    for t in texts or []:
        m = _NUMBER_RE.search(t.replace(" ", ""))
        if m:
            return m.group(0)
    return None


_MONEY_RE = re.compile(r"^-?\d[\d,]*(?:\.\d{1,2})?$")
_DECIMAL_RE = re.compile(r"\.\d{1,2}$")


def _money_number(texts: list[str] | None) -> str | None:
    """The MRP or rate in a cell. Neighbouring columns can spill in (a pack count '24',
    a packed month '0926', an expiry '02/28'), so a price with paise ('430.00') wins;
    dates are never a price."""
    found: list[str] = []
    for t in texts or []:
        t = t.strip()
        if re.fullmatch(r"\d+ \d{2}", t):  # "240 00": the dot was missed
            t = t.replace(" ", ".")
        t = re.sub(r"(\d):(\d{2})\b", r"\1.\2", t)  # "169:88": the dot read as a colon
        for tok in t.split():
            tok = tok.strip(".,;:|")
            if _MONEY_RE.match(tok):
                found.append(tok)
    if not found:
        return None
    return next((n for n in found if _DECIMAL_RE.search(n)), found[0])


def _clean_batch(texts: list[str] | None) -> str | None:
    for t in texts or []:
        for tok in t.replace(":", " ").split():
            tok = tok.strip(".,;")
            if _BATCH_TOKEN_RE.match(tok) and not _EXPIRY_RE.fullmatch(tok):
                return tok.upper()
    return None


def _clean_desc(texts: list[str] | None) -> str | None:
    if not texts:
        return None
    txt = " ".join(texts)
    for _ in range(3):  # leading serial numbers ("1 1 ASTCOF")
        txt = re.sub(r"^\s*\d{1,3}[.)]?\s+", "", txt)
    txt = re.sub(r"(\s+-?\d[\d,]*\.\d{2})+\s*$", "", txt)  # amounts glued on the end
    txt = re.sub(r"\s+\d{4}\s?\d{2}\s?\d{2}\s*$", "", txt)  # HSN code glued on the end
    txt = re.sub(r"\s{2,}", " ", txt).strip(" -|")
    return txt[:240] if len(_LETTERS_RE.findall(txt)) >= 3 else None


def _pattern_fallback(line: ParsedLine, tokens: list[str], *, dots_ok: bool = True) -> None:
    """Fill what the columns missed from the row's token order: BATCH  MM/YY  MRP."""
    exp_idx = next(
        (i for i, t in enumerate(tokens) if _EXPIRY_RE.fullmatch(t.strip()) and (dots_ok or "." not in t)),
        None,
    )
    if exp_idx is None:
        return
    if line.expiry_date is None:
        line.expiry_date, line.expiry_raw = parse_expiry(tokens[exp_idx])
        if line.expiry_date:
            line.filled.append("expiry")
    if line.batch_no is None and exp_idx > 0:
        cand = tokens[exp_idx - 1].strip(".,;").upper()
        if _BATCH_TOKEN_RE.match(cand):
            line.batch_no = cand
            line.filled.append("batch")
    if line.mrp_minor is None and exp_idx + 1 < len(tokens):
        mrp = to_paise(tokens[exp_idx + 1], allow_negative=False)
        if mrp:
            line.mrp_minor = mrp
            line.filled.append("mrp")


def _flipped(spans: list[TextSpan]) -> list[TextSpan]:
    """The same words as seen on a page turned upside down (180 degrees)."""
    return [TextSpan(s.text, 1 - s.x2, 1 - s.y2, 1 - s.x1, 1 - s.y1, s.confidence) for s in spans]


def extract_lines(pages: list[PageOcrResult], group_rows) -> list[ParsedLine]:
    """Parse item lines from every page. group_rows is parser._group_spans_into_rows."""
    out: list[ParsedLine] = []
    for page in pages:
        found = _extract_page(page, page.spans, group_rows, start_no=len(out) + 1)
        if not found:
            # Photo taken upside down but read as text anyway: header is at the bottom, mirrored.
            found = _extract_page(page, _flipped(page.spans), group_rows, start_no=len(out) + 1)
        out.extend(found)
    return out


def _extract_page(page: PageOcrResult, spans: list[TextSpan], group_rows, *, start_no: int) -> list[ParsedLine]:
    out: list[ParsedLine] = []
    has_expiry_col = False
    if True:
        rows = group_rows(spans, y_tol=0.011)
        cols: list[_Column] | None = None
        i = 0
        while i < len(rows):
            row = rows[i]
            if cols is None:
                if _is_header_row(row):
                    nxt = rows[i + 1] if i + 1 < len(rows) else None
                    second = nxt if nxt is not None and _is_header_continuation(nxt) else None
                    cols = _merge_header(_header_columns(row), second)
                    has_expiry_col = any(c.kind == "expiry" for c in cols)
                    i += 2 if second is not None else 1
                    continue
                i += 1
                continue

            txt = _row_text(row)
            if _STOP_RE.search(txt):
                cols = None  # table ended; a second table on the page needs its own header
                i += 1
                continue
            if _is_header_row(row):
                i += 1
                continue
            cells = _assign(row, cols)
            line = ParsedLine(line_no=start_no + len(out), raw_text=txt)
            line.description = _clean_desc(cells.get("desc"))
            line.batch_no = _clean_batch(cells.get("batch"))
            exp_iso, exp_raw = parse_expiry(" ".join(cells.get("expiry", [])))
            line.expiry_date, line.expiry_raw = exp_iso, exp_raw
            line.mrp_minor = to_paise(_money_number(cells.get("mrp")), allow_negative=False)
            line.rate_minor = to_paise(_money_number(cells.get("rate")), allow_negative=False)
            line.amount_minor = to_paise(_first_number(list(reversed(cells.get("amount", [])))))
            hsn = _first_number(cells.get("hsn"))
            line.hsn = hsn.replace(",", "") if hsn and len(hsn.replace(",", "")) >= 4 else None
            qty = _first_number(cells.get("qty"))
            free = _first_number(cells.get("free"))
            try:
                line.qty = float(qty.replace(",", "")) if qty else None
                line.free_qty = float(free.replace(",", "")) if free else None
            except ValueError:
                pass
            # No Exp column (FMCG bills): "8.32" is money, so only "MM/YY" counts as a date there.
            _pattern_fallback(line, [tok for s in row for tok in s.text.split()], dots_ok=has_expiry_col)
            if line.description:
                # Batch and expiry printed inside the name cell: keep them out of the name.
                desc = line.description
                for tok in (line.batch_no, line.expiry_raw):
                    if tok:
                        desc = re.sub(r"\s*" + re.escape(tok) + r"\s*", " ", desc, flags=re.IGNORECASE).strip()
                line.description = desc if len(_LETTERS_RE.findall(desc)) >= 3 else None
            if line.mrp_minor and line.rate_minor and not line.rate_minor <= line.mrp_minor <= line.rate_minor * 10:
                # Misread MRP ("61.11" read as "61211", "70.00" read as "7.0"): blank beats wrong.
                line.mrp_minor = None

            if line.description is None and out and out[-1].page_key == id(page):
                # Batch and expiry printed on a second line under the product name.
                prev = out[-1]
                if prev.batch_no is None and line.batch_no:
                    prev.batch_no = line.batch_no
                if prev.expiry_date is None and line.expiry_date:
                    prev.expiry_date, prev.expiry_raw = line.expiry_date, line.expiry_raw
                prev.raw_text = f"{prev.raw_text}  {txt}"
                i += 1
                continue

            has_values = bool(line.mrp_minor or line.rate_minor or (line.batch_no and line.expiry_date))
            if line.description and has_values:
                line.parse_confidence = round(sum(s.confidence for s in row) / len(row) * 100.0, 1)
                line.page_key = id(page)
                out.append(line)
            i += 1
    return out
