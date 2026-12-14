"""Page-level classification and Smart batch grouping rules (PRD Appendix A, FR-OCR-13..15, FR-CAP-12..21)."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from typing import Any

from app.core.keys import bill_no_key
from app.ocr.engine import DocumentOcrResult, PageOcrResult, TextSpan
from app.ocr.parser import _group_spans_into_rows, _parse_money_to_minor, parse_bill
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


@dataclass(frozen=True, slots=True)
class BatchPageRef:
    """One logical page (image or split PDF page) inside a Smart batch upload."""

    page_id: str
    doc_id: str
    pdf_page_index: int
    filename: str
    selection_order: int
    last_modified_ms: int | None
    rotation_deg: int
    preview_url: str
    features: PageFeatures


def _norm_name(val: str | None) -> str:
    return re.sub(r"[^A-Z0-9 ]", "", (val or "").strip().upper())


def _same_supplier(f1: PageFeatures, f2: PageFeatures) -> bool:
    if f1.supplier_gstin and f2.supplier_gstin:
        return f1.supplier_gstin.strip().upper() == f2.supplier_gstin.strip().upper()
    n1 = _norm_name(f1.supplier_name)
    n2 = _norm_name(f2.supplier_name)
    if not n1 or not n2:
        return True
    if n1 == n2 or n1 in n2 or n2 in n1:
        return True
    return SequenceMatcher(None, n1, n2).ratio() >= 0.78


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
            val = _parse_money_to_minor(m.group(1))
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


def _page_sort_key(item: BatchPageRef) -> tuple[int, int, int, int]:
    """D27 priority: (has_marker, marker_cur/serial_first, last_modified_ms or selection_order)."""
    f = item.features
    ts = item.last_modified_ms if item.last_modified_ms is not None else (10**13 + item.selection_order)
    marker_pos = f.page_marker.current if f.page_marker else (f.serial_range.first if f.serial_range else 999)
    return (ts, item.selection_order, item.pdf_page_index, marker_pos)


def _cluster_sort_key(item: BatchPageRef) -> tuple[int, int, int, int, int]:
    """Sort pages belonging to the same bill per D27."""
    f = item.features
    marker = f.page_marker.current if f.page_marker else 999
    serial = f.serial_range.first if f.serial_range else 999
    extra_flag = 1 if f.is_annexure else 0
    ts = item.last_modified_ms if item.last_modified_ms is not None else (10**13 + item.selection_order)
    role_rank = 0 if f.has_header and not f.is_final_page else (2 if f.is_final_page else 1)
    return (extra_flag, marker, serial, role_rank, ts)


def _text_similarity(f1: PageFeatures, f2: PageFeatures) -> float:
    a, b = f1.text_fingerprint, f2.text_fingerprint
    if not a or not b:
        return 0.0
    toks_a = set(a.split())
    toks_b = set(b.split())
    jaccard = len(toks_a & toks_b) / max(1, len(toks_a | toks_b))
    seq = SequenceMatcher(None, a[:300], b[:300]).ratio()
    return max(jaccard, seq)


def _page_slot_compatible(f1: PageFeatures, f2: PageFeatures) -> bool:
    if f1.page_marker and f2.page_marker:
        if f1.page_marker.current != f2.page_marker.current:
            return False
    if f1.serial_range and f2.serial_range:
        if abs(f1.serial_range.first - f2.serial_range.first) > 2:
            return False
    return True


def _detect_duplicates(
    bill_pages: list[BatchPageRef],
) -> tuple[list[BatchPageRef], list[dict[str, Any]]]:
    """S8 / S9: Keep clearest page and mark retakes / Original-Duplicate-Triplicate copies."""
    kept: list[BatchPageRef] = []
    dups: list[dict[str, Any]] = []

    by_bill: dict[str, list[BatchPageRef]] = {}
    loose: list[BatchPageRef] = []
    for pg in bill_pages:
        bn = bill_no_key(pg.features.bill_no)
        if bn:
            by_bill.setdefault(bn, []).append(pg)
        else:
            loose.append(pg)

    for _bn, group in by_bill.items():
        if len(group) == 1:
            kept.append(group[0])
            continue
        # Rank keepers: prefer "Original", then non-Duplicate, then higher OCR confidence.
        def _keep_priority(p: BatchPageRef) -> tuple[int, float]:
            lbl = (p.features.copy_label or "").lower()
            lbl_score = 2 if lbl == "original" else (0 if lbl in {"duplicate", "triplicate"} else 1)
            return (lbl_score, p.features.ocr_confidence)

        remaining = list(sorted(group, key=_keep_priority, reverse=True))
        accepted: list[BatchPageRef] = []
        for cand in remaining:
            dup_target: BatchPageRef | None = None
            dup_reason = ""
            for existing in accepted:
                if not _same_supplier(cand.features, existing.features):
                    continue
                if not _page_slot_compatible(cand.features, existing.features):
                    continue
                sim = _text_similarity(cand.features, existing.features)
                diff_copy_lbl = (
                    cand.features.copy_label
                    and existing.features.copy_label
                    and cand.features.copy_label != existing.features.copy_label
                )
                same_printed_copy = bool(cand.features.copy_label and cand.features.copy_label in {"Duplicate", "Triplicate"})
                if diff_copy_lbl or (same_printed_copy and sim >= 0.45) or sim >= 0.60:
                    dup_target = existing
                    if diff_copy_lbl or same_printed_copy:
                        dup_reason = (
                            f"Printed {cand.features.copy_label or 'copy'} of Bill {cand.features.bill_no}; "
                            f"kept clearer {existing.features.copy_label or 'copy'}"
                        )
                    else:
                        dup_reason = (
                            f"Duplicate photo of Bill {cand.features.bill_no} ({int(sim * 100)}% text match); "
                            f"kept clearer image ({existing.features.ocr_confidence:.0f}% conf)"
                        )
                    break
            if dup_target is not None:
                dups.append(
                    {
                        "page_id": cand.page_id,
                        "duplicate_of_page_id": dup_target.page_id,
                        "reason": dup_reason,
                        "kept_confidence": dup_target.features.ocr_confidence,
                        "removed_confidence": cand.features.ocr_confidence,
                        "disposition": "ignore",
                    }
                )
            else:
                accepted.append(cand)
        kept.extend(accepted)

    kept.extend(loose)
    kept.sort(key=_page_sort_key)
    return kept, dups


def _cluster_needs_more_pages(pages: list[BatchPageRef]) -> bool:
    if any(p.features.is_final_page for p in pages):
        for p in pages:
            if p.features.page_marker and p.features.page_marker.total > len(pages):
                return True
        return False
    return True


def _match_orphan_to_cluster(
    orphan: BatchPageRef,
    clusters: list[list[BatchPageRef]],
) -> tuple[int | None, list[str], str]:
    """FR-CAP-12 Step 3 / D26: Attach headerless page only with strong continuity or arithmetic support."""
    of = orphan.features
    matches: list[tuple[int, str, list[str]]] = []

    for idx, cl in enumerate(clusters):
        if not _cluster_needs_more_pages(cl):
            continue
        last = sorted(cl, key=_cluster_sort_key)[-1]
        lf = last.features
        reasons: list[str] = []
        strength = "Likely"

        # 1. Printed page marker (S3 / S5)
        if of.page_marker and lf.page_marker and of.page_marker.total == lf.page_marker.total:
            if of.page_marker.current not in {p.features.page_marker.current for p in cl if p.features.page_marker}:
                reasons.append(f"Page markers match ({lf.page_marker.current} of {lf.page_marker.total} -> {of.page_marker.current} of {of.page_marker.total})")
                strength = "Sure"

        # 2. Item serial continuity (S2 / S3 / S6)
        if lf.serial_range and of.serial_range:
            gap = of.serial_range.first - lf.serial_range.last
            if 1 <= gap <= 2 and not lf.is_final_page:
                reasons.append(
                    f"Serial numbers continue ({lf.serial_range.first}–{lf.serial_range.last} -> {of.serial_range.first}–{of.serial_range.last})"
                )

        # 3. Carried-forward / Brought-forward or subtotal arithmetic reconciliation (S3 / S6)
        if lf.carried_forward_minor is not None and of.brought_forward_minor is not None:
            if abs(lf.carried_forward_minor - of.brought_forward_minor) <= 100:
                reasons.append("Carried-forward amount matches Brought-forward on next page")
                strength = "Sure"

        sub_sum = sum(p.features.page_subtotal or 0 for p in cl) + (of.page_subtotal or 0)
        if not reasons and not lf.is_final_page and (lf.has_contd or lf.page_subtotal is not None):
            if of.is_final_page and of.taxable_minor and sub_sum > 0 and abs(sub_sum - of.taxable_minor) <= 200:
                reasons.append("Page subtotals reconcile to final page taxable value")
            elif lf.page_subtotal and of.taxable_minor and of.taxable_minor > lf.page_subtotal and of.math_check_ok:
                reasons.append("Page 1 has subtotal without grand total; Page 2 arithmetic reconciles")

        if reasons:
            matches.append((idx, strength, reasons))

    if len(matches) == 1:
        idx, strength, reasons = matches[0]
        return idx, reasons, strength
    return None, [], "Not sure"


def _apply_consecutive_bill_no_warnings(groups: list[dict[str, Any]]) -> None:
    """S10: Flag pairs from same supplier whose bill numbers differ by 1 char with lower confidence."""
    for i in range(len(groups)):
        g1 = groups[i]
        b1 = bill_no_key(g1.get("bill_no"))
        if not b1:
            continue
        for j in range(i + 1, len(groups)):
            g2 = groups[j]
            b2 = bill_no_key(g2.get("bill_no"))
            if not b2 or len(b1) != len(b2) or b1 == b2:
                continue
            s1 = _norm_name(g1.get("supplier_name"))
            s2 = _norm_name(g2.get("supplier_name"))
            if g1.get("supplier_gstin") and g2.get("supplier_gstin"):
                same_sup = g1["supplier_gstin"] == g2["supplier_gstin"]
            elif s1 and s2:
                same_sup = SequenceMatcher(None, s1, s2).ratio() >= 0.78
            else:
                same_sup = False
            if not same_sup:
                continue
            diffs = sum(1 for c1, c2 in zip(b1, b2) if c1 != c2)
            if diffs == 1:
                min_conf = min(int(g1.get("bill_no_confidence", 100)), int(g2.get("bill_no_confidence", 100)))
                if min_conf < 85:
                    warn = f"Check bill numbers ({g1['bill_no']} vs {g2['bill_no']} differ by 1 character)"
                    if warn not in g1["warnings"]:
                        g1["warnings"].append(warn)
                    if warn not in g2["warnings"]:
                        g2["warnings"].append(warn)


def summarize_group_pages(
    batch_id: str,
    pages_in_batch: list[BatchPageRef],
    groups_raw: list[dict[str, Any]],
) -> None:
    """Recompute combined supplier/total/math preview metadata on every group dict."""
    by_id = {p.page_id: p for p in pages_in_batch}
    for g in groups_raw:
        ordered = [by_id[pid] for pid in g["page_ids"] if pid in by_id]
        if not ordered:
            continue
        hdr_page = next((p for p in ordered if p.features.has_header), ordered[0])
        fin_page = next((p for p in reversed(ordered) if p.features.is_final_page), ordered[-1])
        g["supplier_name"] = hdr_page.features.supplier_name or fin_page.features.supplier_name
        g["supplier_gstin"] = hdr_page.features.supplier_gstin or fin_page.features.supplier_gstin
        g["bill_no"] = hdr_page.features.bill_no or fin_page.features.bill_no
        g["bill_date"] = hdr_page.features.bill_date or fin_page.features.bill_date
        g["taxable_minor"] = fin_page.features.taxable_minor
        g["tax_total_minor"] = fin_page.features.tax_total_minor
        g["total_minor"] = fin_page.features.total_minor
        g["math_check_ok"] = bool(fin_page.features.math_check_ok)
        g["bill_no_confidence"] = max(p.features.bill_no_confidence for p in ordered)

        subs = [p.features.page_subtotal for p in ordered if p.features.page_subtotal is not None]
        if len(subs) >= 2 and fin_page.features.taxable_minor:
            g["subtotals_reconciled"] = abs(sum(subs) - fin_page.features.taxable_minor) <= 200
        else:
            g["subtotals_reconciled"] = None


def group_batch_pages(
    batch_id: str,
    batch_pages: list[BatchPageRef],
) -> dict[str, Any]:
    """Run FR-CAP-12 & S1–S15 grouping rules over classified pages in a batch."""
    ordered_input = sorted(batch_pages, key=_page_sort_key)

    bill_candidates: list[BatchPageRef] = []
    non_bills: list[dict[str, Any]] = []
    for pg in ordered_input:
        f = pg.features
        if f.doc_type != "purchase_bill":
            non_bills.append(
                {
                    "page_id": pg.page_id,
                    "doc_type": f.doc_type,
                    "reason": f"Not a purchase bill ({f.doc_type.replace('_', ' ')})",
                    "disposition": "ignore",
                    "target_group_id": None,
                }
            )
        else:
            bill_candidates.append(pg)

    unique_pages, duplicates = _detect_duplicates(bill_candidates)

    # Step 2: Identity clustering by shared bill_no (+ supplier match).
    clusters: list[list[BatchPageRef]] = []
    cluster_reasons: list[list[str]] = []
    cluster_forced_unsure: list[bool] = []
    orphans: list[BatchPageRef] = []

    for pg in unique_pages:
        bn = bill_no_key(pg.features.bill_no)
        if not bn:
            orphans.append(pg)
            continue
        placed = False
        for idx, cl in enumerate(clusters):
            if any(bill_no_key(m.features.bill_no) == bn and _same_supplier(m.features, pg.features) for m in cl):
                cl.append(pg)
                msg = f"Shared bill number {pg.features.bill_no}"
                if msg not in cluster_reasons[idx]:
                    cluster_reasons[idx].append(msg)
                placed = True
                break
        if not placed:
            clusters.append([pg])
            reasons = [f"Bill number {pg.features.bill_no} with header & totals"] if pg.features.is_final_page else [f"Bill number {pg.features.bill_no}"]
            cluster_reasons.append(reasons)
            cluster_forced_unsure.append(False)

    # Step 3: Attach header-less orphans only with explicit markers, serial continuity, or C/F-B/F arithmetic.
    for orph in orphans:
        match_idx, reasons, strength = _match_orphan_to_cluster(orph, clusters)
        if match_idx is not None:
            clusters[match_idx].append(orph)
            for r in reasons:
                if r not in cluster_reasons[match_idx]:
                    cluster_reasons[match_idx].append(r)
            if strength == "Not sure":
                cluster_forced_unsure[match_idx] = True
        else:
            clusters.append([orph])
            cluster_reasons.append(
                ["Not sure: No bill number, page marker, or continuing serial numbers found"]
            )
            cluster_forced_unsure.append(True)

    # Step 4 & 7: Separate S14 annexures, score confidence, and build groups.
    groups_out: list[dict[str, Any]] = []
    for idx, cl in enumerate(clusters):
        sorted_cl = sorted(cl, key=_cluster_sort_key)
        main_pages = [p for p in sorted_cl if not p.features.is_annexure]
        extra_pages = [p for p in sorted_cl if p.features.is_annexure]
        if not main_pages:
            main_pages = extra_pages
            extra_pages = []

        gid = f"grp_{idx + 1}"
        reasons = list(cluster_reasons[idx])
        warnings: list[str] = []

        if extra_pages:
            reasons.append("Batch/expiry annexure attached as extra page")

        has_final = any(p.features.is_final_page for p in main_pages)
        has_hdr = any(p.features.has_header for p in main_pages)
        hdr_p = next((p for p in main_pages if p.features.has_header), main_pages[0])
        fin_p = next((p for p in reversed(main_pages) if p.features.is_final_page), main_pages[-1])

        subs = [p.features.page_subtotal for p in main_pages if p.features.page_subtotal is not None]
        sub_ok = bool(len(subs) >= 2 and fin_p.features.taxable_minor and abs(sum(subs) - fin_p.features.taxable_minor) <= 200)
        if sub_ok:
            reasons.append("Page subtotals reconcile to bill taxable value")
        if fin_p.features.math_check_ok:
            reasons.append("Taxable + tax matches grand total")
        elif fin_p.features.total_minor is not None and fin_p.features.taxable_minor is not None:
            warnings.append("Totals do not add up within tolerance — check numbers")

        if not has_final:
            warnings.append("No grand total found (missing last page or unread total)")

        # Confidence tier (FR-CAP-12 Step 7 & D26: never mark unknown/weakly matched as Sure/Likely).
        if cluster_forced_unsure[idx]:
            confidence = "Not sure"
        elif not hdr_p.features.bill_no and not fin_p.features.total_minor:
            confidence = "Not sure"
            reasons.append("Not sure: Missing both bill number and total")
        elif len(main_pages) == 1:
            if has_hdr and has_final and (fin_p.features.math_check_ok or (hdr_p.features.bill_no and fin_p.features.total_minor)):
                confidence = "Sure"
            elif has_hdr and (hdr_p.features.bill_no or fin_p.features.total_minor):
                confidence = "Likely"
            else:
                confidence = "Not sure"
        else:
            same_bill_count = len({bill_no_key(p.features.bill_no) for p in main_pages if p.features.bill_no})
            markers = [p.features.page_marker for p in main_pages if p.features.page_marker]
            markers_complete = bool(
                len(markers) == len(main_pages)
                and len({m.total for m in markers}) == 1
                and {m.current for m in markers} == set(range(1, len(main_pages) + 1))
            )
            if has_hdr and has_final and (markers_complete or (same_bill_count == 1 and hdr_p.features.bill_no and (fin_p.features.math_check_ok or sub_ok))):
                confidence = "Sure"
            elif has_hdr and has_final:
                confidence = "Likely"
            else:
                confidence = "Not sure"

        pre_selected = confidence in {"Sure", "Likely"}
        groups_out.append(
            {
                "group_id": gid,
                "page_ids": [p.page_id for p in main_pages],
                "extra_page_ids": [p.page_id for p in extra_pages],
                "confidence": confidence,
                "pre_selected": pre_selected,
                "included": pre_selected,
                "reasons": reasons,
                "warnings": warnings,
                "supplier_name": hdr_p.features.supplier_name or fin_p.features.supplier_name,
                "supplier_gstin": hdr_p.features.supplier_gstin or fin_p.features.supplier_gstin,
                "bill_no": hdr_p.features.bill_no or fin_p.features.bill_no,
                "bill_date": hdr_p.features.bill_date or fin_p.features.bill_date,
                "taxable_minor": fin_p.features.taxable_minor,
                "tax_total_minor": fin_p.features.tax_total_minor,
                "total_minor": fin_p.features.total_minor,
                "bill_no_confidence": max(p.features.bill_no_confidence for p in main_pages),
                "math_check_ok": bool(fin_p.features.math_check_ok),
                "subtotals_reconciled": sub_ok if len(subs) >= 2 else None,
            }
        )

    _apply_consecutive_bill_no_warnings(groups_out)

    # Point duplicate suggestions to their matching group_id if present.
    page_to_gid = {pid: g["group_id"] for g in groups_out for pid in g["page_ids"]}
    for dup in duplicates:
        dup["target_group_id"] = page_to_gid.get(dup["duplicate_of_page_id"])

    return {
        "batch_id": batch_id,
        "groups": groups_out,
        "duplicates": duplicates,
        "non_bills": non_bills,
        "ignored_page_ids": [],
    }
