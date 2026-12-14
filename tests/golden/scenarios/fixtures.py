"""Synthetic Smart Batch scenario library covering PRD Appendix A (S1-S15).

Provides deterministic synthetic PageOcrResult suites and evaluation runner measuring
zero-edit bill grouping accuracy and zero confident-wrong merges (`Not sure` safety).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from app.ocr.engine import PageOcrResult, TextSpan
from app.ocr.pages import BatchPageRef, classify_page, group_batch_pages


@dataclass(frozen=True)
class ScenarioCase:
    scenario_id: str
    description: str
    pages: list[tuple[str, PageOcrResult, int]]  # (filename, page_ocr, last_modified_ms)
    expected_bill_clusters: list[list[str]]  # filename clusters in expected groups
    expected_duplicate_files: list[str]
    expected_non_bill_files: list[str]
    expect_all_unsure: bool = False


def _make_spans_from_lines(lines: list[tuple[str, float, float]]) -> list[TextSpan]:
    """Create normalized spans (text, cx_start, cy) matching parser layout expectations."""
    spans: list[TextSpan] = []
    for text, x1, cy in lines:
        w = min(0.45, max(0.08, len(text) * 0.011))
        spans.append(
            TextSpan(
                text=text,
                x1=x1,
                y1=max(0.0, cy - 0.012),
                x2=min(0.99, x1 + w),
                y2=min(0.99, cy + 0.012),
                confidence=0.96,
            )
        )
    return spans


def _bill_page(
    *,
    supplier: str,
    gstin: str,
    bill_no: str | None = None,
    bill_date: str | None = None,
    page_marker: str | None = None,
    contd_from: bool = False,
    contd_to: bool = False,
    page_total: str | None = None,
    bf_amt: str | None = None,
    taxable: str | None = None,
    tax: str | None = None,
    total_label: str = "Grand Total",
    total_val: str | None = None,
    serial_nos: tuple[int, ...] = (1, 2, 3),
    copy_label: str | None = None,
    title: str = "TAX INVOICE",
    extra_lines: list[str] | None = None,
    confidence: float = 0.96,
) -> PageOcrResult:
    lines: list[tuple[str, float, float]] = [
        (supplier, 0.05, 0.06),
        (f"GSTIN: {gstin}", 0.05, 0.10),
        (title, 0.45, 0.06),
    ]
    if copy_label:
        lines.append((copy_label, 0.72, 0.06))
    if bill_no:
        lines.append((f"Invoice No: {bill_no}", 0.58, 0.14))
    if bill_date:
        lines.append((f"Invoice Date: {bill_date}", 0.58, 0.18))
    if page_marker:
        lines.append((page_marker, 0.80, 0.10))
    if contd_from:
        lines.append(("Continued from Page 1", 0.05, 0.22))
    if bf_amt:
        lines.append((f"B/F : {bf_amt}", 0.65, 0.24))

    lines.append(("Sl  Product  HSN  Qty  MRP  Rate  Amount", 0.05, 0.30))
    y = 0.34
    for idx, sl in enumerate(serial_nos):
        lines.append((f"{sl}   Paracetamol Tab 500mg  3004  10  45.00  32.00  320.00", 0.05, y + idx * 0.04))

    if extra_lines:
        for idx, ex in enumerate(extra_lines):
            lines.append((ex, 0.05, 0.50 + idx * 0.04))

    if page_total:
        lines.append((f"Page Total : {page_total}", 0.62, 0.76))
    if contd_to:
        lines.append(("Continued on next page C/F", 0.05, 0.82))
    if taxable:
        lines.append((f"Taxable Value : {taxable}", 0.62, 0.76))
    if tax:
        lines.append((f"Total GST : {tax}", 0.62, 0.81))
    if total_val:
        lines.append((f"{total_label} : {total_val}", 0.62, 0.88))

    spans = [
        TextSpan(sp.text, sp.x1, sp.y1, sp.x2, sp.y2, confidence)
        for sp in _make_spans_from_lines(lines)
    ]
    return PageOcrResult(
        page_no=1,
        text="\n".join(txt for txt, _, _ in lines),
        spans=spans,
        engine="synthetic",
        source_kind="ocr_image",
        elapsed_ms=5,
        avg_confidence=confidence,
    )


def _special_doc_page(lines: list[tuple[str, float, float]], *, confidence: float = 0.94) -> PageOcrResult:
    spans = [
        TextSpan(sp.text, sp.x1, sp.y1, sp.x2, sp.y2, confidence)
        for sp in _make_spans_from_lines(lines)
    ]
    return PageOcrResult(
        page_no=1,
        text="\n".join(txt for txt, _, _ in lines),
        spans=spans,
        engine="synthetic",
        source_kind="ocr_image",
        elapsed_ms=4,
        avg_confidence=confidence,
    )


def build_scenario_suite() -> list[ScenarioCase]:
    """Return full synthetic scenario suite covering S1-S15 + scrambled S7 + mixed batch."""
    gst_a = "33AAACK1111A1ZP"
    gst_b = "33AAACN2222B1ZE"
    gst_c = "33AABCB3333C1ZH"

    return [
        ScenarioCase(
            scenario_id="S1_single_stack",
            description="Three unrelated 1-page bills in one upload batch",
            pages=[
                ("s1_bill1.jpg", _bill_page(supplier="KAVERI PHARMA", gstin=gst_a, bill_no="KP-101", bill_date="15/11/2026", taxable="1000.00", tax="120.00", total_val="1120.00"), 1000),
                ("s1_bill2.jpg", _bill_page(supplier="NILGIRI HEALTHCARE", gstin=gst_b, bill_no="NH-202", bill_date="16/11/2026", taxable="2000.00", tax="100.00", total_val="2100.00"), 2000),
                ("s1_bill3.jpg", _bill_page(supplier="BHARATH VET MEDICOS", gstin=gst_c, bill_no="BV-303", bill_date="17/11/2026", taxable="500.00", tax="25.00", total_val="525.00"), 3000),
            ],
            expected_bill_clusters=[["s1_bill1.jpg"], ["s1_bill2.jpg"], ["s1_bill3.jpg"]],
            expected_duplicate_files=[],
            expected_non_bill_files=[],
        ),
        ScenarioCase(
            scenario_id="S2_two_page_matching",
            description="2-page bill with Page 1 of 2 + Page 2 of 2 sharing bill_no and GSTIN",
            pages=[
                ("s2_p1.jpg", _bill_page(supplier="KAVERI PHARMA", gstin=gst_a, bill_no="KP-501", bill_date="18/11/2026", page_marker="Page 1 of 2", contd_to=True, page_total="1500.00", serial_nos=(1, 2, 3, 4)), 1000),
                ("s2_p2.jpg", _bill_page(supplier="KAVERI PHARMA", gstin=gst_a, bill_no="KP-501", bill_date="18/11/2026", page_marker="Page 2 of 2", bf_amt="1500.00", taxable="2500.00", tax="300.00", total_val="2800.00", serial_nos=(5, 6)), 2000),
            ],
            expected_bill_clusters=[["s2_p1.jpg", "s2_p2.jpg"]],
            expected_duplicate_files=[],
            expected_non_bill_files=[],
        ),
        ScenarioCase(
            scenario_id="S3_subtotal_continuation",
            description="Page 1 has Page Total + C/F only; Page 2 omits bill_no but carries B/F matching C/F and Grand Total",
            pages=[
                ("s3_p1.jpg", _bill_page(supplier="NILGIRI HEALTHCARE", gstin=gst_b, bill_no="NH-777", bill_date="19/11/2026", contd_to=True, page_total="4210.00", serial_nos=(1, 2, 3)), 1000),
                ("s3_p2.jpg", _bill_page(supplier="NILGIRI HEALTHCARE", gstin=gst_b, bill_no=None, contd_from=True, bf_amt="4210.00", taxable="7000.00", tax="530.00", total_val="7530.00", serial_nos=(4, 5)), 2000),
            ],
            expected_bill_clusters=[["s3_p1.jpg", "s3_p2.jpg"]],
            expected_duplicate_files=[],
            expected_non_bill_files=[],
        ),
        ScenarioCase(
            scenario_id="S4_four_page_long",
            description="Single 4-page long bill (Page 1..4 of 4)",
            pages=[
                ("s4_p1.jpg", _bill_page(supplier="KAVERI PHARMA", gstin=gst_a, bill_no="KP-900", bill_date="20/11/2026", page_marker="Page 1 of 4", contd_to=True, page_total="1000.00", serial_nos=(1, 2, 3)), 1000),
                ("s4_p2.jpg", _bill_page(supplier="KAVERI PHARMA", gstin=gst_a, bill_no="KP-900", page_marker="Page 2 of 4", contd_to=True, bf_amt="1000.00", page_total="2000.00", serial_nos=(4, 5, 6)), 2000),
                ("s4_p3.jpg", _bill_page(supplier="KAVERI PHARMA", gstin=gst_a, bill_no="KP-900", page_marker="Page 3 of 4", contd_to=True, bf_amt="2000.00", page_total="3000.00", serial_nos=(7, 8, 9)), 3000),
                ("s4_p4.jpg", _bill_page(supplier="KAVERI PHARMA", gstin=gst_a, bill_no="KP-900", page_marker="Page 4 of 4", bf_amt="3000.00", taxable="4000.00", tax="200.00", total_val="4200.00", serial_nos=(10, 11)), 4000),
            ],
            expected_bill_clusters=[["s4_p1.jpg", "s4_p2.jpg", "s4_p3.jpg", "s4_p4.jpg"]],
            expected_duplicate_files=[],
            expected_non_bill_files=[],
        ),
        ScenarioCase(
            scenario_id="S5_same_supplier_two_bills",
            description="Same supplier, 2 separate bills photographed back-to-back",
            pages=[
                ("s5_inv1.jpg", _bill_page(supplier="KAVERI PHARMA", gstin=gst_a, bill_no="INV-101", bill_date="20/11/2026", taxable="1000.00", tax="50.00", total_val="1050.00"), 1000),
                ("s5_inv2.jpg", _bill_page(supplier="KAVERI PHARMA", gstin=gst_a, bill_no="INV-102", bill_date="20/11/2026", taxable="2000.00", tax="100.00", total_val="2100.00"), 2000),
            ],
            expected_bill_clusters=[["s5_inv1.jpg"], ["s5_inv2.jpg"]],
            expected_duplicate_files=[],
            expected_non_bill_files=[],
        ),
        ScenarioCase(
            scenario_id="S6_reversed_order",
            description="Multi-page bill photographed page 2 first then page 1",
            pages=[
                ("s6_p2.jpg", _bill_page(supplier="BHARATH VET MEDICOS", gstin=gst_c, bill_no="BV-88", page_marker="Page 2 of 2", bf_amt="900.00", taxable="1500.00", tax="75.00", total_val="1575.00", serial_nos=(4, 5)), 1000),
                ("s6_p1.jpg", _bill_page(supplier="BHARATH VET MEDICOS", gstin=gst_c, bill_no="BV-88", bill_date="21/11/2026", page_marker="Page 1 of 2", contd_to=True, page_total="900.00", serial_nos=(1, 2, 3)), 2000),
            ],
            expected_bill_clusters=[["s6_p1.jpg", "s6_p2.jpg"]],
            expected_duplicate_files=[],
            expected_non_bill_files=[],
        ),
        ScenarioCase(
            scenario_id="S7_scrambled_interleaved",
            description="Scrambled photos from two different suppliers still group cleanly",
            pages=[
                ("s7_a1.jpg", _bill_page(supplier="KAVERI PHARMA", gstin=gst_a, bill_no="KP-11", page_marker="Page 1 of 2", contd_to=True, page_total="500.00", serial_nos=(1, 2)), 1000),
                ("s7_b1.jpg", _bill_page(supplier="NILGIRI HEALTHCARE", gstin=gst_b, bill_no="NH-22", taxable="900.00", tax="45.00", total_val="945.00"), 2000),
                ("s7_a2.jpg", _bill_page(supplier="KAVERI PHARMA", gstin=gst_a, bill_no="KP-11", page_marker="Page 2 of 2", bf_amt="500.00", taxable="800.00", tax="40.00", total_val="840.00", serial_nos=(3, 4)), 3000),
            ],
            expected_bill_clusters=[["s7_a1.jpg", "s7_a2.jpg"], ["s7_b1.jpg"]],
            expected_duplicate_files=[],
            expected_non_bill_files=[],
        ),
        ScenarioCase(
            scenario_id="S8_exact_duplicate_text",
            description="Same bill photographed twice cleanly flagged in Duplicate review",
            pages=[
                ("s8_orig.jpg", _bill_page(supplier="KAVERI PHARMA", gstin=gst_a, bill_no="KP-333", bill_date="21/11/2026", taxable="1000.00", tax="50.00", total_val="1050.00"), 1000),
                ("s8_retake.jpg", _bill_page(supplier="KAVERI PHARMA", gstin=gst_a, bill_no="KP-333", bill_date="21/11/2026", taxable="1000.00", tax="50.00", total_val="1050.00"), 2000),
            ],
            expected_bill_clusters=[["s8_orig.jpg"]],
            expected_duplicate_files=["s8_retake.jpg"],
            expected_non_bill_files=[],
        ),
        ScenarioCase(
            scenario_id="S9_original_and_duplicate_stamp",
            description="Original for Buyer + Duplicate for Transporter copies",
            pages=[
                ("s9_orig.jpg", _bill_page(supplier="NILGIRI HEALTHCARE", gstin=gst_b, bill_no="NH-404", bill_date="21/11/2026", copy_label="Original for Buyer", taxable="1200.00", tax="60.00", total_val="1260.00"), 1000),
                ("s9_dup.jpg", _bill_page(supplier="NILGIRI HEALTHCARE", gstin=gst_b, bill_no="NH-404", bill_date="21/11/2026", copy_label="Duplicate for Transporter", taxable="1200.00", tax="60.00", total_val="1260.00"), 2000),
            ],
            expected_bill_clusters=[["s9_orig.jpg"]],
            expected_duplicate_files=["s9_dup.jpg"],
            expected_non_bill_files=[],
        ),
        ScenarioCase(
            scenario_id="S10_blurry_blank_shot",
            description="Blurry unreadable shot alongside clean bill stays Not sure",
            pages=[
                ("s10_clean.jpg", _bill_page(supplier="KAVERI PHARMA", gstin=gst_a, bill_no="KP-505", taxable="600.00", tax="30.00", total_val="630.00"), 1000),
                ("s10_blur.jpg", _special_doc_page([("blurred text smudge", 0.1, 0.2)], confidence=0.22), 2000),
            ],
            expected_bill_clusters=[["s10_clean.jpg"], ["s10_blur.jpg"]],
            expected_duplicate_files=[],
            expected_non_bill_files=[],
        ),
        ScenarioCase(
            scenario_id="S11_non_bill_receipt",
            description="Payment receipt mixed in with invoice stack",
            pages=[
                ("s11_bill.jpg", _bill_page(supplier="KAVERI PHARMA", gstin=gst_a, bill_no="KP-606", taxable="1000.00", tax="50.00", total_val="1050.00"), 1000),
                ("s11_rcpt.jpg", _special_doc_page([("KAVERI PHARMA", 0.05, 0.06), ("PAYMENT RECEIPT", 0.40, 0.12), ("NEFT UTR No: HDFC998811", 0.10, 0.25), ("Received Amount: 1050.00", 0.10, 0.40)]), 2000),
            ],
            expected_bill_clusters=[["s11_bill.jpg"]],
            expected_duplicate_files=[],
            expected_non_bill_files=["s11_rcpt.jpg"],
        ),
        ScenarioCase(
            scenario_id="S12_credit_note",
            description="Credit Note / Sales Return handled distinctly in Non-bill review",
            pages=[
                ("s12_bill.jpg", _bill_page(supplier="NILGIRI HEALTHCARE", gstin=gst_b, bill_no="NH-707", taxable="2000.00", tax="100.00", total_val="2100.00"), 1000),
                ("s12_cn.jpg", _special_doc_page([("NILGIRI HEALTHCARE", 0.05, 0.06), ("GSTIN: 33AAACN2222B1ZE", 0.05, 0.10), ("CREDIT NOTE", 0.45, 0.12), ("Note No: CN-19", 0.60, 0.18), ("Grand Total: 350.00", 0.60, 0.85)]), 2000),
            ],
            expected_bill_clusters=[["s12_bill.jpg"]],
            expected_duplicate_files=[],
            expected_non_bill_files=["s12_cn.jpg"],
        ),
        ScenarioCase(
            scenario_id="S14_annexure_sheet",
            description="Invoice followed by Batch & Expiry Annexure stays attached as extra page",
            pages=[
                ("s14_bill.jpg", _bill_page(supplier="KAVERI PHARMA", gstin=gst_a, bill_no="KP-808", taxable="1500.00", tax="75.00", total_val="1575.00"), 1000),
                ("s14_annex.jpg", _special_doc_page([("KAVERI PHARMA", 0.05, 0.06), ("BATCH & EXPIRY SUMMARY ANNEXURE", 0.30, 0.12), ("Invoice No: KP-808", 0.58, 0.16), ("Batch: B123 Exp 09/28 Qty 10", 0.08, 0.35)]), 2000),
            ],
            expected_bill_clusters=[["s14_bill.jpg"]],
            expected_duplicate_files=[],
            expected_non_bill_files=[],
        ),
        ScenarioCase(
            scenario_id="S15_unknown_handwritten_unsure",
            description="Ambiguous layout without bill no or grand total MUST be labeled Not sure (D26)",
            pages=[
                ("s15_hand.jpg", _special_doc_page([("Cash slip rough note", 0.10, 0.15), ("Item A 5 pcs", 0.10, 0.35)], confidence=0.60), 1000),
                ("s15_unclear2.jpg", _special_doc_page([("Random medical memo", 0.10, 0.15), ("Check balance tomorrow", 0.10, 0.40)], confidence=0.58), 2000),
            ],
            expected_bill_clusters=[["s15_hand.jpg"], ["s15_unclear2.jpg"]],
            expected_duplicate_files=[],
            expected_non_bill_files=[],
            expect_all_unsure=True,
        ),
    ]


def _load_synth_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    from pathlib import Path

    for candidate in (
        "C:/Windows/Fonts/consola.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/cour.ttf",
    ):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size=size)
    return ImageFont.load_default()


def make_synthetic_pdf_bytes_multi_bill() -> bytes:
    """Create a 3-page PDF containing two separate crisp invoices (Bill1=2p, Bill2=1p) for S13."""
    import io

    f_hdr = _load_synth_font(28)
    f_body = _load_synth_font(22)

    def _draw_invoice_page(
        *,
        supplier: str,
        gstin: str,
        bill_no: str,
        bill_date: str,
        page_marker: str | None,
        rows: list[str],
        footer_left: list[str],
        footer_right: list[tuple[str, str]],
    ) -> Image.Image:
        img = Image.new("RGB", (1400, 1000), "white")
        draw = ImageDraw.Draw(img)
        draw.text((60, 45), supplier, fill=(15, 15, 15), font=f_hdr)
        draw.text((60, 88), f"GSTIN: {gstin}", fill=(15, 15, 15), font=f_body)
        draw.text((640, 45), "TAX INVOICE", fill=(15, 15, 15), font=f_hdr)
        draw.text((920, 45), f"Invoice No: {bill_no}", fill=(15, 15, 15), font=f_body)
        draw.text((920, 82), f"Invoice Date: {bill_date}", fill=(15, 15, 15), font=f_body)
        if page_marker:
            draw.text((920, 118), page_marker, fill=(15, 15, 15), font=f_body)
        draw.line([(60, 165), (1340, 165)], fill=(40, 40, 40), width=2)
        draw.text((60, 185), "Sl   Product                HSN     Qty   MRP      Rate     Amount", fill=(15, 15, 15), font=f_body)
        draw.line([(60, 220), (1340, 220)], fill=(40, 40, 40), width=1)
        y = 240
        for row_txt in rows:
            draw.text((60, y), row_txt, fill=(15, 15, 15), font=f_body)
            y += 42
        draw.line([(60, 680), (1340, 680)], fill=(40, 40, 40), width=2)
        ly = 710
        for ln in footer_left:
            draw.text((60, ly), ln, fill=(15, 15, 15), font=f_body)
            ly += 40
        ry = 710
        for lbl, val in footer_right:
            draw.text((860, ry), lbl, fill=(15, 15, 15), font=f_body)
            draw.text((1140, ry), val, fill=(15, 15, 15), font=f_body)
            ry += 44
        return img

    p1 = _draw_invoice_page(
        supplier="KAVERI PHARMA DISTRIBUTORS",
        gstin="33AAACK1111A1ZP",
        bill_no="KP-PDF1",
        bill_date="21/11/2026",
        page_marker="Page 1 of 2",
        rows=[
            "1    Paracetamol 500mg      3004    10    45.00    32.00    320.00",
            "2    Azithromycin 500mg     3004    20    90.00    44.00    880.00",
        ],
        footer_left=["Continued on next page C/F"],
        footer_right=[("Page Total :", "1200.00")],
    )
    p2 = _draw_invoice_page(
        supplier="KAVERI PHARMA DISTRIBUTORS",
        gstin="33AAACK1111A1ZP",
        bill_no="KP-PDF1",
        bill_date="21/11/2026",
        page_marker="Page 2 of 2",
        rows=[
            "3    Amoxicillin 250mg      3004    10    110.00   80.00    800.00",
        ],
        footer_left=["B/F : 1200.00", "Rupees Two Thousand One Hundred Only"],
        footer_right=[("Taxable Value :", "2000.00"), ("Total GST :", "100.00"), ("Grand Total :", "2100.00")],
    )
    p3 = _draw_invoice_page(
        supplier="NILGIRI HEALTHCARE PVT LTD",
        gstin="33AAACN2222B1ZE",
        bill_no="NH-PDF2",
        bill_date="22/11/2026",
        page_marker=None,
        rows=[
            "1    Cefixime 200mg         3004    30    120.00   100.00   3000.00",
        ],
        footer_left=["Rupees Three Thousand One Hundred Fifty Only"],
        footer_right=[("Taxable Value :", "3000.00"), ("Total GST :", "150.00"), ("Grand Total :", "3150.00")],
    )

    buf = io.BytesIO()
    p1.save(buf, format="PDF", resolution=150.0, save_all=True, append_images=[p2, p3])
    return buf.getvalue()


def evaluate_synthetic_scenarios() -> dict[str, Any]:
    """Run all synthetic scenarios and compute zero-edit grouping accuracy & confident-wrong count."""
    suite = build_scenario_suite()
    passed = 0
    total_bills_expected = 0
    bills_right_without_edits = 0
    confident_wrong_unsure_violations = 0
    details: list[dict[str, Any]] = []

    for idx, sc in enumerate(suite):
        refs: list[BatchPageRef] = []
        id_to_fname: dict[str, str] = {}
        for p_idx, (fname, p_ocr, ts_ms) in enumerate(sc.pages):
            pid = f"{sc.scenario_id}_p{p_idx}"
            id_to_fname[pid] = fname
            feat = classify_page(p_ocr)
            refs.append(
                BatchPageRef(
                    page_id=pid,
                    doc_id=f"doc_{p_idx}",
                    pdf_page_index=1,
                    filename=fname,
                    selection_order=p_idx,
                    last_modified_ms=ts_ms,
                    rotation_deg=0,
                    preview_url=f"/documents/doc_{p_idx}/preview?page=1",
                    features=feat,
                )
            )

        out = group_batch_pages(f"batch_{idx}", refs)
        got_clusters = [[id_to_fname[pid] for pid in g["page_ids"]] for g in out["groups"]]
        got_dups = sorted(id_to_fname[d["page_id"]] for d in out["duplicates"])
        got_nbs = sorted(id_to_fname[n["page_id"]] for n in out["non_bills"])

        # Count how many expected bill clusters matched cleanly without edits
        total_bills_expected += len(sc.expected_bill_clusters)
        for exp_cluster in sc.expected_bill_clusters:
            if exp_cluster in got_clusters:
                bills_right_without_edits += 1

        if sc.expect_all_unsure:
            for g in out["groups"]:
                if g["confidence"] in {"Sure", "Likely"} or g["pre_selected"]:
                    confident_wrong_unsure_violations += 1

        ok = (
            got_clusters == sc.expected_bill_clusters
            and got_dups == sorted(sc.expected_duplicate_files)
            and got_nbs == sorted(sc.expected_non_bill_files)
        )
        if sc.expect_all_unsure and confident_wrong_unsure_violations > 0:
            ok = False
        if ok:
            passed += 1

        details.append(
            {
                "scenario_id": sc.scenario_id,
                "ok": ok,
                "expected_clusters": sc.expected_bill_clusters,
                "got_clusters": got_clusters,
                "got_dups": got_dups,
                "got_non_bills": got_nbs,
            }
        )

    pct = round((bills_right_without_edits / total_bills_expected) * 100.0, 1) if total_bills_expected else 0.0
    return {
        "scenarios_passed": passed,
        "scenarios_total": len(suite),
        "bills_right_without_edits": bills_right_without_edits,
        "total_bills_expected": total_bills_expected,
        "bills_grouped_right_pct": pct,
        "confident_wrong_on_unsure": confident_wrong_unsure_violations,
        "details": details,
    }


if __name__ == "__main__":
    res = evaluate_synthetic_scenarios()
    print(f"Scenarios passed: {res['scenarios_passed']}/{res['scenarios_total']}")
    print(f"Bills grouped correctly without edits: {res['bills_right_without_edits']}/{res['total_bills_expected']} ({res['bills_grouped_right_pct']}%)")
    print(f"Confident-wrong (Sure/Likely) on unsure/ambiguous cases: {res['confident_wrong_on_unsure']}")
    for d in res["details"]:
        mark = "OK" if d["ok"] else "FAIL"
        print(f"  {mark:4s} {d['scenario_id']}: got={d['got_clusters']} dups={d['got_dups']} nb={d['got_non_bills']}")
