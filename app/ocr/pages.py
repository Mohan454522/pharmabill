"""Page-level classification: page markers, copy labels, subtotals and document type (FR-OCR-13..15)."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

from app.core.money import to_paise
from app.ocr.engine import DocumentOcrResult, PageOcrResult, TextSpan
from app.ocr.parser import _group_spans_into_rows, parse_bill
from app.ocr.rules_loader import SupplierRule

_PAGE_MARKER_EXPLICIT_RE = re.compile(
    r"\bPage\s*(?:No\.?)?\s*[:.\-]?\s*(\d{1,2})\s*(?:of|/)\s*(\d{1,2})\b",
    re.IGNORECASE,
)
_PAGE_MARKER_COMPACT_RE = re.compile(r"(?:^|\s)([1-9]\d?)\s*/\s*([1-9]\d?)(?:\s|$)")
_CONTD_RE = re.compile(r"\b(?:Contd\.?|Continued(?:\s+on\s+next\s+page)?|Continue\s+Next\s+Page)\b", re.IGNORECASE)

_SUBTOTAL_CF_RE = re.compile(r"\b(?:Carried\s*Forward|C\s*/\s*F)\b", re.IGNORECASE)
_SUBTOTAL_BF_RE = re.compile(r"\b(?:Brought\s*Forward|B\s*/\s*F)\b", re.IGNORECASE)
_SUBTOTAL_PAGE_RE = re.compile(r"\b(?:Page\s*Total|Sub\s*Total)\b", re.IGNORECASE)

_GRAND_TOTAL_LABEL_RE = re.compile(
    r"\b(?:Grand\s*Total|Net\s*Payable(?:\s*Amt)?|Net\s*Amount|Net\s*Amt|"
    r"Bill\s*Amount|Total\s*Payable|This\s*Bill\s*Amount|R\.?/?O\.?F\.?\s*Net\s*Amt)\b",
    re.IGNORECASE,
)
_AMT_IN_WORDS_RE = re.compile(r"\b(?:Amount\s+in\s+Words|Rupees?\s+[A-Za-z][A-Za-z\s\-]+Only)\b", re.IGNORECASE)
_TAX_SUMMARY_RE = re.compile(r"\b(?:Total\s*GST|CGST\s*(?:Payable|Amt)?|SGST\s*(?:Payable|Amt)?|IGST)\b", re.IGNORECASE)

_CREDIT_DEBIT_TITLE_RE = re.compile(r"\b(?:Credit\s*Note|Debit\s*Note|Sales\s*Return)\b", re.IGNORECASE)
_CHALLAN_TITLE_RE = re.compile(r"\b(?:Delivery\s*Challan|Goods\s*Challan|Challan)\b", re.IGNORECASE)
_PAYMENT_RECEIPT_RE = re.compile(
    r"\b(?:Payment\s*Receipt|Money\s*Receipt|Collection\s*Receipt|Cheque\s*Slip|Receipt\s*Voucher)\b",
    re.IGNORECASE,
)
_INVOICE_TITLE_RE = re.compile(r"\b(?:Tax\s*Invoice|GST\s*Invoice|Cash\s*Memo)\b", re.IGNORECASE)
_ANNEXURE_RE = re.compile(
    r"\b(?:Annexure|Batch\s*(?:&|and)?\s*Expiry\s*(?:Summary|Details)|Expiry\s*Summary|Batch\s*Summary)\b",
    re.IGNORECASE,
)
_TERMS_ONLY_RE = re.compile(r"\bTerms\s*(?:&|and)\s*Conditions\b", re.IGNORECASE)
_COPY_LABEL_RE = re.compile(
    r"\b(Original(?:\s+for\s+\w+)?|Duplicate(?:\s+for\s+\w+)?|Triplicate(?:\s+for\s+\w+)?)\b",
    re.IGNORECASE,
)
_MONEY_NUM_RE = re.compile(r"(-?\d{1,3}(?:,\d{2,3})*\.\d{2}|-?\d+\.\d{2}|-?\d+-\d{2})(?![.\-\d%])")


@dataclass(frozen=True, slots=True)
class PageMarker:
    current: int
    total: int


@dataclass(frozen=True, slots=True)
class SerialRange:
    first: int
    last: int


@dataclass(frozen=True, slots=True)
class PageFeatures:
    """Extracted page-level signals stored inside OcrJob.result_json (FR-OCR-13 & FR-CAP-14)."""

    page_no: int
    page_role: str
    page_marker: PageMarker | None = None
    serial_range: SerialRange | None = None
    page_subtotal: int | None = None
    carried_forward_minor: int | None = None
    brought_forward_minor: int | None = None
    has_contd: bool = False
    has_tax_summary: bool = False
    has_grand_total: bool = False
    is_final_page: bool = False
    copy_label: str | None = None
    doc_type: str = "purchase_bill"
    has_header: bool = False
    is_annexure: bool = False
    supplier_name: str | None = None
    supplier_gstin: str | None = None
    bill_no: str | None = None
    bill_date: str | None = None
    taxable_minor: int | None = None
    tax_total_minor: int | None = None
    round_off_minor: int | None = None
    total_minor: int | None = None
    bill_no_confidence: int = 0
    math_check_ok: bool = False
    ocr_confidence: float = 0.0
    text_fingerprint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> PageFeatures:
        pm = raw.get("page_marker")
        sr = raw.get("serial_range")
        return cls(
            page_no=int(raw.get("page_no", 1)),
            page_role=str(raw.get("page_role", "single_page_bill")),
            page_marker=PageMarker(current=int(pm["current"]), total=int(pm["total"])) if pm else None,
            serial_range=SerialRange(first=int(sr["first"]), last=int(sr["last"])) if sr else None,
            page_subtotal=raw.get("page_subtotal"),
            carried_forward_minor=raw.get("carried_forward_minor"),
            brought_forward_minor=raw.get("brought_forward_minor"),
            has_contd=bool(raw.get("has_contd", False)),
            has_tax_summary=bool(raw.get("has_tax_summary", False)),
            has_grand_total=bool(raw.get("has_grand_total", False)),
            is_final_page=bool(raw.get("is_final_page", False)),
            copy_label=raw.get("copy_label"),
            doc_type=str(raw.get("doc_type", "purchase_bill")),
            has_header=bool(raw.get("has_header", False)),
            is_annexure=bool(raw.get("is_annexure", False)),
            supplier_name=raw.get("supplier_name"),
            supplier_gstin=raw.get("supplier_gstin"),
            bill_no=raw.get("bill_no"),
            bill_date=raw.get("bill_date"),
            taxable_minor=raw.get("taxable_minor"),
            tax_total_minor=raw.get("tax_total_minor"),
            round_off_minor=raw.get("round_off_minor"),
            total_minor=raw.get("total_minor"),
            bill_no_confidence=int(raw.get("bill_no_confidence", 0) or 0),
            math_check_ok=bool(raw.get("math_check_ok", False)),
            ocr_confidence=float(raw.get("ocr_confidence", 0.0) or 0.0),
            text_fingerprint=str(raw.get("text_fingerprint", "")),
        )


def _extract_page_marker(page: PageOcrResult) -> PageMarker | None:
    spans = page.spans or []
    for sp in spans:
        m = _PAGE_MARKER_EXPLICIT_RE.search(sp.text)
        if m:
            cur, tot = int(m.group(1)), int(m.group(2))
            if 1 <= cur <= tot <= 25:
                return PageMarker(current=cur, total=tot)

    text = page.text or ""
    m = _PAGE_MARKER_EXPLICIT_RE.search(text)
    if m:
        cur, tot = int(m.group(1)), int(m.group(2))
        if 1 <= cur <= tot <= 25:
            return PageMarker(current=cur, total=tot)

    # Compact "1/2" / "2/2" markers only near top/bottom margin without leading zeros or date keywords.
    for sp in spans:
        if not (sp.y1 <= 0.25 or sp.y1 >= 0.85):
            continue
        if re.search(r"Date|Exp|DL|Inv|Order", sp.text, re.IGNORECASE):
            continue
        m2 = _PAGE_MARKER_COMPACT_RE.search(sp.text)
        if m2:
            cur, tot = int(m2.group(1)), int(m2.group(2))
            if 1 <= cur <= tot <= 15 and tot >= 2:
                return PageMarker(current=cur, total=tot)
    return None


def _extract_serial_range(page: PageOcrResult) -> SerialRange | None:
    """Detect longest sequential item serial run on the left edge of the line-item table."""
    if not page.spans:
        return None
    rows = _group_spans_into_rows(page.spans, y_tol=0.012)
    left_nums: list[int] = []
    for row in rows:
        cy = row[0].cy
        if not (0.16 <= cy <= 0.88):
            continue
        first_sp = row[0]
        if first_sp.x1 > 0.14:
            continue
        m = re.match(r"^\s*(\d{1,3})\.?\s*(?:\s|$)", first_sp.text)
        if not m:
            continue
        num = int(m.group(1))
        if 1 <= num <= 300:
            left_nums.append(num)

    if not left_nums:
        return None

    best_run: list[int] = []
    cur_run: list[int] = [left_nums[0]]
    for n in left_nums[1:]:
        if 1 <= (n - cur_run[-1]) <= 4:
            cur_run.append(n)
        else:
            if len(cur_run) > len(best_run):
                best_run = cur_run
            cur_run = [n]
    if len(cur_run) > len(best_run):
        best_run = cur_run

    if len(best_run) >= 2:
        return SerialRange(first=best_run[0], last=best_run[-1])
    if len(left_nums) == 1:
        return SerialRange(first=left_nums[0], last=left_nums[0])
    return None


def _extract_amount_for_row(row: list[TextSpan]) -> int | None:
    for sp in reversed(row):
        m = _MONEY_NUM_RE.search(sp.text)
        if m:
            val = to_paise(m.group(1))
            if val is not None:
                return val
    return None


def _extract_page_subtotals(
    page: PageOcrResult,
) -> tuple[int | None, int | None, int | None]:
    """Extract page_subtotal, carried_forward_minor, and brought_forward_minor."""
    rows = _group_spans_into_rows(page.spans, y_tol=0.012)
    page_sub: int | None = None
    cf_minor: int | None = None
    bf_minor: int | None = None

    for row in rows:
        txt = " ".join(s.text for s in row)
        if _SUBTOTAL_CF_RE.search(txt):
            amt = _extract_amount_for_row(row)
            if amt is not None:
                cf_minor = amt
                if page_sub is None:
                    page_sub = amt
        elif _SUBTOTAL_BF_RE.search(txt):
            amt = _extract_amount_for_row(row)
            if amt is not None:
                bf_minor = amt
        elif _SUBTOTAL_PAGE_RE.search(txt):
            amt = _extract_amount_for_row(row)
            if amt is not None:
                page_sub = amt
    return page_sub, cf_minor, bf_minor


def _detect_copy_label(page: PageOcrResult) -> str | None:
    top_text = " ".join(sp.text for sp in page.spans if sp.y1 <= 0.35) or (page.text or "")[:350]
    m = _COPY_LABEL_RE.search(top_text)
    if not m:
        return None
    token = m.group(1).strip().lower()
    if token.startswith("original"):
        return "Original"
    if token.startswith("duplicate"):
        return "Duplicate"
    if token.startswith("triplicate"):
        return "Triplicate"
    return None


def _detect_doc_type(page: PageOcrResult, parsed_total: int | None, parsed_bill_no: str | None) -> str:
    top_text = " ".join(sp.text for sp in page.spans if sp.y1 <= 0.35)
    full_text = page.text or top_text
    has_inv = bool(_INVOICE_TITLE_RE.search(top_text))
    if _CREDIT_DEBIT_TITLE_RE.search(top_text) and not has_inv:
        lower = top_text.lower()
        return "debit_note" if "debit" in lower else "credit_note"
    if _CHALLAN_TITLE_RE.search(top_text) and not has_inv:
        return "delivery_challan"
    if _PAYMENT_RECEIPT_RE.search(full_text) and not has_inv and not _TAX_SUMMARY_RE.search(full_text):
        return "payment_receipt"
    if (
        _TERMS_ONLY_RE.search(top_text)
        or (not parsed_bill_no and parsed_total is None and _TERMS_ONLY_RE.search(full_text) and not _TAX_SUMMARY_RE.search(full_text))
    ):
        return "other"
    return "purchase_bill"


def _make_text_fingerprint(text: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9 ]+", " ", text.upper())
    cleaned = re.sub(r"\b(?:ORIGINAL|DUPLICATE|TRIPLICATE|FOR BUYER|FOR RECIPIENT)\b", "", cleaned)
    tokens = [tok for tok in cleaned.split() if len(tok) >= 2]
    return " ".join(tokens[:160])


def classify_page(
    page: PageOcrResult,
    *,
    rules: list[SupplierRule] | None = None,
    buyer_name: str | None = None,
) -> PageFeatures:
    """Classify one OCR'd page into its PageFeatures contract (FR-OCR-13 / Appendix A.3)."""
    single_doc = DocumentOcrResult(
        pages=[page],
        combined_text=page.text,
        engine=page.engine,
        total_elapsed_ms=page.elapsed_ms,
        avg_confidence=page.avg_confidence,
    )
    parsed = parse_bill(single_doc, rules=rules, buyer_name=buyer_name)

    page_marker = _extract_page_marker(page)
    serial_range = _extract_serial_range(page)
    page_sub, cf_minor, bf_minor = _extract_page_subtotals(page)
    copy_label = _detect_copy_label(page)
    full_text = page.text or " ".join(sp.text for sp in page.spans)

    lower_spans = " ".join(sp.text for sp in page.spans if sp.cy >= 0.42) or full_text
    has_contd = bool(_CONTD_RE.search(full_text))
    has_tax_summary = bool(_TAX_SUMMARY_RE.search(lower_spans)) or (parsed.tax_total_minor is not None)
    has_explicit_gt_text = bool(_GRAND_TOTAL_LABEL_RE.search(lower_spans)) or bool(_AMT_IN_WORDS_RE.search(full_text))
    is_annexure = bool(_ANNEXURE_RE.search(full_text)) and not has_explicit_gt_text and not has_tax_summary

    doc_type = _detect_doc_type(page, parsed.total_minor, parsed.bill_no)
    has_header = bool(parsed.bill_no or (parsed.supplier_name and (parsed.supplier_gstin or parsed.bill_date)))

    # FR-OCR-14: Never treat an intermediate page (x < y, or Contd./subtotal only without grand total) as final.
    if doc_type != "purchase_bill":
        has_grand_total = False
        is_final_page = False
        page_role = "non_bill_page"
    elif is_annexure:
        has_grand_total = False
        is_final_page = False
        page_role = "continuation_page"
    elif page_marker is not None and page_marker.current < page_marker.total:
        has_grand_total = False
        is_final_page = False
        page_role = "header_page" if has_header else "continuation_page"
    elif has_contd and not has_explicit_gt_text:
        has_grand_total = False
        is_final_page = False
        page_role = "header_page" if has_header else "continuation_page"
    elif parsed.total_minor is not None and (has_explicit_gt_text or has_tax_summary):
        has_grand_total = True
        is_final_page = True
        if page_marker is not None and page_marker.current > 1:
            page_role = "final_page"
        elif not has_header:
            page_role = "final_page"
        else:
            page_role = "single_page_bill"
    elif page_marker is not None and page_marker.current == page_marker.total and page_marker.total > 1:
        has_grand_total = parsed.total_minor is not None
        is_final_page = True
        page_role = "final_page"
    else:
        has_grand_total = bool(parsed.total_minor is not None and has_explicit_gt_text)
        is_final_page = has_grand_total
        page_role = "single_page_bill" if (has_header and is_final_page) else ("header_page" if has_header else "continuation_page")

    effective_total = parsed.total_minor if is_final_page else None

    return PageFeatures(
        page_no=page.page_no,
        page_role=page_role,
        page_marker=page_marker,
        serial_range=serial_range,
        page_subtotal=page_sub,
        carried_forward_minor=cf_minor,
        brought_forward_minor=bf_minor,
        has_contd=has_contd,
        has_tax_summary=has_tax_summary,
        has_grand_total=has_grand_total,
        is_final_page=is_final_page,
        copy_label=copy_label,
        doc_type=doc_type,
        has_header=has_header,
        is_annexure=is_annexure,
        supplier_name=parsed.supplier_name,
        supplier_gstin=parsed.supplier_gstin,
        bill_no=parsed.bill_no,
        bill_date=parsed.bill_date,
        taxable_minor=parsed.taxable_minor if is_final_page else None,
        tax_total_minor=parsed.tax_total_minor if is_final_page else None,
        round_off_minor=parsed.round_off_minor if is_final_page else None,
        total_minor=effective_total,
        bill_no_confidence=int(parsed.field_confidences.get("bill_no", 0) or 0),
        math_check_ok=bool(parsed.math_check_ok and is_final_page),
        ocr_confidence=round(float(page.avg_confidence) * 100.0, 1),
        text_fingerprint=_make_text_fingerprint(full_text),
    )
