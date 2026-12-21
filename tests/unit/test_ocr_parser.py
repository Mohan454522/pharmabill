"""Unit tests for OCR parser utilities, GSTIN checksum, date parsing, and line parsing."""

from __future__ import annotations

from app.core.keys import validate_gstin_checksum
from app.ocr.engine import DocumentOcrResult, PageOcrResult, TextSpan
from app.ocr.parser import parse_bill


def test_gstin_checksum_validation() -> None:
    assert validate_gstin_checksum("33AASFA3290J1Z8") is True
    assert validate_gstin_checksum("33AADCT4154A1ZW") is True
    assert validate_gstin_checksum("33AAMCC8131H1ZP") is True
    assert validate_gstin_checksum("33AMUPS8745C1ZJ") is True
    # Invalid check digit
    assert validate_gstin_checksum("33AASFA3290J1Z9") is False


def test_parser_handles_empty_ocr_gracefully() -> None:
    doc = DocumentOcrResult(pages=[], combined_text="", engine="rapidocr", total_elapsed_ms=0, avg_confidence=0.0)
    parsed = parse_bill(doc)
    assert parsed.supplier_name is None
    assert parsed.total_minor is None
    assert parsed.warnings


def test_parser_flags_bad_gstin_and_extracts_lines() -> None:
    spans = [
        TextSpan("ACME PHARMA PVT LTD", 0.05, 0.05, 0.40, 0.09, 0.96),
        TextSpan("GSTIN : 33AASFA3290J1Z9", 0.05, 0.11, 0.35, 0.14, 0.92),
        TextSpan("Invoice No : ACM-101", 0.60, 0.06, 0.85, 0.09, 0.95),
        TextSpan("Invoice Date : 15/11/2026", 0.60, 0.10, 0.88, 0.13, 0.95),
        TextSpan("Product Description", 0.05, 0.30, 0.30, 0.33, 0.95),
        TextSpan("HSN", 0.40, 0.30, 0.48, 0.33, 0.95),
        TextSpan("MRP", 0.60, 0.30, 0.68, 0.33, 0.95),
        TextSpan("PARACETAMOL 500MG", 0.05, 0.36, 0.32, 0.39, 0.92),
        TextSpan("30049099", 0.40, 0.36, 0.50, 0.39, 0.92),
        TextSpan("08/28", 0.52, 0.36, 0.58, 0.39, 0.92),
        TextSpan("100.00", 0.80, 0.36, 0.90, 0.39, 0.92),
        TextSpan("Taxable Amt : 100.00", 0.60, 0.72, 0.88, 0.75, 0.95),
        TextSpan("Total GST : 5.00", 0.60, 0.77, 0.88, 0.80, 0.95),
        TextSpan("Bill Amount : 105.00", 0.60, 0.84, 0.88, 0.88, 0.97),
    ]
    page = PageOcrResult(page_no=1, text="", spans=spans, avg_confidence=0.94)
    doc = DocumentOcrResult(pages=[page], combined_text="", engine="rapidocr", total_elapsed_ms=50, avg_confidence=0.94)
    parsed = parse_bill(doc)

    assert parsed.supplier_name == "ACME PHARMA PVT LTD"
    assert parsed.supplier_gstin == "33AASFA3290J1Z9"
    assert parsed.gstin_valid is False
    assert any("check-digit" in w for w in parsed.warnings)
    assert parsed.bill_no == "ACM-101"
    assert parsed.bill_date == "2026-11-15"
    assert parsed.taxable_minor == 10000
    assert parsed.tax_total_minor == 500
    assert parsed.total_minor == 10500
    assert parsed.math_check_ok is True
    assert len(parsed.lines) == 1
    assert parsed.lines[0].expiry_date == "2028-08-31"
    assert parsed.lines[0].expiry_raw == "08/28"


def test_gstin_repair_14char_completion_buyer_exclusion_and_slab_table() -> None:
    spans = [
        # Clipped trailing check digit 'J' on 33HHAPM9345A1ZJ -> completed via Mod-36
        TextSpan("ALPHA PHARMA DISTRIBUTIONS", 0.03, 0.04, 0.42, 0.07, 0.96),
        TextSpan("GST No : 33HHAPM9345A1Z", 0.03, 0.09, 0.30, 0.12, 0.94),
        # Buyer shop name on right under "Party Name" must never be picked as supplier
        TextSpan("Party Name", 0.62, 0.03, 0.76, 0.06, 0.95),
        TextSpan("SRI GANAPATHY MEDICALS", 0.62, 0.07, 0.92, 0.10, 0.98),
        # Split series + digits bill number with "Bill Number" label
        TextSpan("Bill Number :", 0.62, 0.12, 0.74, 0.15, 0.95),
        TextSpan("SA", 0.75, 0.12, 0.78, 0.15, 0.95),
        TextSpan("004040", 0.79, 0.12, 0.88, 0.15, 0.95),
        TextSpan("Bill Date : 02/12/2026", 0.62, 0.16, 0.88, 0.19, 0.95),
        # Multi-slab GST summary table with CGST/IGST slash column and no TOTAL row
        TextSpan("Taxable", 0.10, 0.70, 0.20, 0.73, 0.95),
        TextSpan("SGST", 0.25, 0.70, 0.33, 0.73, 0.95),
        TextSpan("CGST/IGST", 0.38, 0.70, 0.50, 0.73, 0.95),
        TextSpan("600.00", 0.10, 0.75, 0.20, 0.78, 0.95),
        TextSpan("54.00", 0.25, 0.75, 0.33, 0.78, 0.95),
        TextSpan("54.00", 0.38, 0.75, 0.50, 0.78, 0.95),
        TextSpan("200.00", 0.10, 0.79, 0.20, 0.82, 0.95),
        TextSpan("5.00", 0.25, 0.79, 0.33, 0.82, 0.95),
        TextSpan("5.00", 0.38, 0.79, 0.50, 0.82, 0.95),
        TextSpan("Net Amount : 918.00", 0.62, 0.85, 0.90, 0.88, 0.96),
    ]
    page = PageOcrResult(page_no=1, text="", spans=spans, avg_confidence=0.95)
    parsed = parse_bill(
        DocumentOcrResult(pages=[page], combined_text="", engine="rapidocr", total_elapsed_ms=20, avg_confidence=0.95),
        rules=[],
        buyer_name="Sri Ganapathy Medicals",
    )
    assert parsed.supplier_name == "ALPHA PHARMA DISTRIBUTIONS"
    assert parsed.supplier_gstin == "33HHAPM9345A1ZJ"
    assert parsed.gstin_valid is True
    assert parsed.bill_no == "SA004040"
    assert parsed.bill_date == "2026-12-02"
    assert parsed.taxable_minor == 80000
    assert parsed.tax_total_minor == 11800
    assert parsed.total_minor == 91800
    assert parsed.math_check_ok is True


def test_gstin_ocr_position14_2_to_z_repair() -> None:
    spans = [
        TextSpan("NORTH MEDICO TRADERS", 0.04, 0.04, 0.40, 0.07, 0.95),
        TextSpan("GSTN NO : 33AASFA3290J128", 0.50, 0.08, 0.88, 0.11, 0.90),
    ]
    page = PageOcrResult(page_no=1, text="", spans=spans, avg_confidence=0.92)
    parsed = parse_bill(
        DocumentOcrResult(pages=[page], combined_text="", engine="rapidocr", total_elapsed_ms=10, avg_confidence=0.92),
        rules=[],
    )
    assert parsed.supplier_gstin == "33AASFA3290J1Z8"
    assert parsed.gstin_valid is True

