"""Unit tests for Slice 1C page classification, subtotal guards, and S1-S15 grouping rules."""

from __future__ import annotations

from app.ocr.engine import DocumentOcrResult, PageOcrResult, TextSpan
from app.ocr.pages import BatchPageRef, classify_page, group_batch_pages
from app.ocr.parser import parse_bill
from tests.golden.scenarios.fixtures import evaluate_synthetic_scenarios


def _span(text: str, x1: float, y1: float, x2: float | None = None, y2: float | None = None, conf: float = 0.96) -> TextSpan:
    return TextSpan(
        text=text,
        x1=x1,
        y1=y1,
        x2=x2 if x2 is not None else min(0.98, x1 + max(0.08, len(text) * 0.011)),
        y2=y2 if y2 is not None else min(0.98, y1 + 0.025),
        confidence=conf,
    )


def test_subtotal_vs_grand_total_and_trailing_annexure_guard() -> None:
    """FR-OCR-14: Page-1 Page Total / C/F never stored as bill total; multi-page picks final page skipping annexure."""
    p1_spans = [
        _span("KAVERI PHARMA DISTRIBUTORS", 0.05, 0.05),
        _span("GSTIN: 33AAACK1111A1ZP", 0.05, 0.10),
        _span("Invoice No: KP-550", 0.65, 0.10),
        _span("Invoice Date: 18/11/2026", 0.65, 0.15),
        _span("Page 1 of 2", 0.80, 0.05),
        _span("Page Total", 0.65, 0.78, x2=0.76),
        _span("4210.00", 0.82, 0.78, x2=0.92),
        _span("Carried Forward", 0.65, 0.84, x2=0.78),
        _span("4210.00", 0.82, 0.84, x2=0.92),
    ]
    p1 = PageOcrResult(
        page_no=1,
        text="\n".join(s.text for s in p1_spans),
        spans=p1_spans,
        engine="synthetic",
        source_kind="ocr_image",
        elapsed_ms=5,
        avg_confidence=0.96,
    )
    # Single intermediate page uploaded alone MUST NOT treat Page Total 4210.00 as Grand Total
    solo_parsed = parse_bill(DocumentOcrResult(pages=[p1], combined_text=p1.text, engine="synthetic", total_elapsed_ms=5, avg_confidence=0.96))
    assert solo_parsed.total_minor is None
    assert solo_parsed.subtotal_minor is None or solo_parsed.total_minor is None

    # Now add split span edge case: ["Page", "Total", "4210.00"]
    p1_split = PageOcrResult(
        page_no=1,
        text="KAVERI PHARMA\nPage Total 4210.00",
        spans=[
            _span("KAVERI PHARMA DISTRIBUTORS", 0.05, 0.05),
            _span("Page", 0.65, 0.80, x2=0.70),
            _span("Total", 0.71, 0.80, x2=0.76),
            _span("4210.00", 0.82, 0.80, x2=0.92),
        ],
        engine="synthetic",
        source_kind="ocr_image",
        elapsed_ms=5,
        avg_confidence=0.95,
    )
    assert parse_bill(DocumentOcrResult(pages=[p1_split], combined_text=p1_split.text, engine="synthetic", total_elapsed_ms=5, avg_confidence=0.95)).total_minor is None

    # Full 2-page bill + trailing Batch/Expiry Annexure (Page 3)
    p2_spans = [
        _span("KAVERI PHARMA DISTRIBUTORS", 0.05, 0.05),
        _span("Page 2 of 2", 0.80, 0.05),
        _span("Taxable Value", 0.65, 0.72, x2=0.78),
        _span("7000.00", 0.82, 0.72, x2=0.92),
        _span("Total GST", 0.65, 0.78, x2=0.76),
        _span("530.00", 0.82, 0.78, x2=0.92),
        _span("Grand Total", 0.65, 0.86, x2=0.78),
        _span("7530.00", 0.82, 0.86, x2=0.92),
    ]
    p2 = PageOcrResult(page_no=2, text="\n".join(s.text for s in p2_spans), spans=p2_spans, engine="synthetic", source_kind="ocr_image", elapsed_ms=5, avg_confidence=0.96)
    p3_annex = PageOcrResult(
        page_no=3,
        text="Batch Summary Annexure\nBatch B99 Exp 10/28 Qty 10",
        spans=[_span("Batch Summary Annexure", 0.25, 0.10), _span("Batch B99 Exp 10/28 Qty 10", 0.10, 0.35)],
        engine="synthetic",
        source_kind="ocr_image",
        elapsed_ms=5,
        avg_confidence=0.94,
    )

    combined = parse_bill(
        DocumentOcrResult(
            pages=[p1, p2, p3_annex],
            combined_text=f"{p1.text}\n{p2.text}\n{p3_annex.text}",
            engine="synthetic",
            total_elapsed_ms=15,
            avg_confidence=0.95,
        )
    )
    assert combined.bill_no == "KP-550"
    assert combined.total_minor == 753000
    assert combined.math_check_ok is True


def test_synthetic_scenarios_s1_to_s15_benchmark() -> None:
    """Verify S1-S15 synthetic suite achieves 100% grouping and 0 confident wrong Sure/Likely groups."""
    res = evaluate_synthetic_scenarios()
    assert res["confident_wrong_on_unsure"] == 0
    assert res["scenarios_passed"] == res["scenarios_total"]
    assert res["bills_grouped_right_pct"] == 100.0


def test_timestamp_sorting_before_selection_order_d27() -> None:
    """D27: Pages selected out of order still cluster cleanly when File.lastModified timestamps reflect capture order."""
    p_a = PageOcrResult(
        page_no=1,
        text="KAVERI PHARMA\nGSTIN: 33AAACK1111A1ZP\nInvoice No: KP-9\nPage 1 of 2\nPage Total: 500.00\nContinued C/F",
        spans=[
            _span("KAVERI PHARMA DISTRIBUTORS", 0.05, 0.05),
            _span("GSTIN: 33AAACK1111A1ZP", 0.05, 0.10),
            _span("Invoice No: KP-9", 0.62, 0.10),
            _span("Page 1 of 2", 0.80, 0.05),
            _span("Page Total: 500.00", 0.65, 0.78),
            _span("Continued C/F", 0.05, 0.85),
        ],
        engine="synthetic",
        source_kind="ocr_image",
        elapsed_ms=5,
        avg_confidence=0.96,
    )
    p_b = PageOcrResult(
        page_no=1,
        text="KAVERI PHARMA\nGSTIN: 33AAACK1111A1ZP\nPage 2 of 2\nB/F: 500.00\nTaxable Value: 900.00\nTotal GST: 45.00\nGrand Total: 945.00",
        spans=[
            _span("KAVERI PHARMA DISTRIBUTORS", 0.05, 0.05),
            _span("GSTIN: 33AAACK1111A1ZP", 0.05, 0.10),
            _span("Page 2 of 2", 0.80, 0.05),
            _span("B/F: 500.00", 0.65, 0.25),
            _span("Taxable Value: 900.00", 0.65, 0.75),
            _span("Total GST: 45.00", 0.65, 0.80),
            _span("Grand Total: 945.00", 0.65, 0.86),
        ],
        engine="synthetic",
        source_kind="ocr_image",
        elapsed_ms=5,
        avg_confidence=0.96,
    )
    # Selection order has p_b (index 0) before p_a (index 1), while timestamps restore chronological order.
    refs = [
        BatchPageRef("p2", "d2", 1, "IMG_2.jpg", selection_order=0, last_modified_ms=2000, rotation_deg=0, preview_url="/p2", features=classify_page(p_b)),
        BatchPageRef("p1", "d1", 1, "IMG_1.jpg", selection_order=1, last_modified_ms=1000, rotation_deg=0, preview_url="/p1", features=classify_page(p_a)),
    ]
    grouped = group_batch_pages("b_ts", refs)
    assert len(grouped["groups"]) == 1
    assert grouped["groups"][0]["page_ids"] == ["p1", "p2"]
    assert grouped["groups"][0]["confidence"] == "Sure"
    assert grouped["groups"][0]["total_minor"] == 94500
