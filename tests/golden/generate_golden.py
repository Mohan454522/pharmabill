"""Generate synthetic golden Indian pharmacy GST bills (PNGs + PDFs + expected.csv).

All suppliers, GSTINs, addresses, and items are 100% synthetic for deterministic CI testing.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

_GSTIN_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def make_valid_gstin(prefix14: str) -> str:
    """Compute Mod-36 GSTIN check character for a 14-char prefix."""
    total = 0
    for idx, ch in enumerate(prefix14):
        val = _GSTIN_CHARSET.index(ch)
        factor = 1 if idx % 2 == 0 else 2
        prod = val * factor
        total += (prod // 36) + (prod % 36)
    check = (36 - (total % 36)) % 36
    return prefix14 + _GSTIN_CHARSET[check]


@dataclass(frozen=True)
class SyntheticBillSpec:
    filename: str
    supplier: str
    gstin: str
    bill_no: str
    bill_date_display: str
    bill_date_iso: str
    taxable: str
    cgst: str
    sgst: str
    tax: str
    round_off: str
    total: str
    layout: str = "standard"  # standard, compact, dotmatrix, multipage_pdf, scanned_pdf
    rotate_cw: int = 0
    faded: bool = False


SPECS = [
    SyntheticBillSpec(
        filename="golden_01_upright.png",
        supplier="KAVERI PHARMA DISTRIBUTORS",
        gstin=make_valid_gstin("33AAACK1111A1Z"),
        bill_no="KPD-4401",
        bill_date_display="15/11/2026",
        bill_date_iso="2026-11-15",
        taxable="1420.00",
        cgst="85.20",
        sgst="85.20",
        tax="170.40",
        round_off="-0.40",
        total="1590.00",
        layout="standard",
    ),
    SyntheticBillSpec(
        filename="golden_02_rot90cw.png",
        supplier="NILGIRI HEALTHCARE PVT LTD",
        gstin=make_valid_gstin("33AAACN2222B1Z"),
        bill_no="NH26/891",
        bill_date_display="18-11-2026",
        bill_date_iso="2026-11-18",
        taxable="2500.00",
        cgst="62.50",
        sgst="62.50",
        tax="125.00",
        round_off="0.00",
        total="2625.00",
        layout="standard",
        rotate_cw=90,
    ),
    SyntheticBillSpec(
        filename="golden_03_rot270cw.png",
        supplier="BHARATH VET MEDICOS",
        gstin=make_valid_gstin("33AABCB3333C1Z"),
        bill_no="BVM0093",
        bill_date_display="20/11/26",
        bill_date_iso="2026-11-20",
        taxable="840.50",
        cgst="21.01",
        sgst="21.01",
        tax="42.02",
        round_off="0.48",
        total="883.00",
        layout="compact",
        rotate_cw=270,
    ),
    SyntheticBillSpec(
        filename="golden_04_rot180_faded.png",
        supplier="MEENAKSHI DRUG HOUSE",
        gstin=make_valid_gstin("33AAACM4444D1Z"),
        bill_no="MDH7712",
        bill_date_display="22-Nov-2026",
        bill_date_iso="2026-11-22",
        taxable="4100.00",
        cgst="102.50",
        sgst="102.50",
        tax="205.00",
        round_off="0.00",
        total="4305.00",
        layout="dotmatrix",
        rotate_cw=180,
        faded=True,
    ),
    SyntheticBillSpec(
        filename="golden_05_digital_multipage.pdf",
        supplier="SOUTH INDIA SURGICALS LLP",
        gstin=make_valid_gstin("33AABCS5555E1Z"),
        bill_no="SIS26-1104",
        bill_date_display="25/11/2026",
        bill_date_iso="2026-11-25",
        taxable="6250.00",
        cgst="375.00",
        sgst="375.00",
        tax="750.00",
        round_off="0.00",
        total="7000.00",
        layout="multipage_pdf",
    ),
    SyntheticBillSpec(
        filename="golden_06_scanned_pdf.pdf",
        supplier="COIMBATORE MEDI AGENCIES",
        gstin=make_valid_gstin("33AAACC6666F1Z"),
        bill_no="CMA908",
        bill_date_display="26/11/2026",
        bill_date_iso="2026-11-26",
        taxable="1150.00",
        cgst="28.75",
        sgst="28.75",
        tax="57.50",
        round_off="-0.50",
        total="1207.00",
        layout="scanned_pdf",
    ),
]


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in (
        "C:/Windows/Fonts/consola.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/cour.ttf",
    ):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size=size)
    return ImageFont.load_default()


def _render_invoice_image(spec: SyntheticBillSpec) -> Image.Image:
    w, h = 1400, 1000
    bg = (232, 234, 232) if spec.faded else (255, 255, 255)
    fg = (75, 78, 82) if spec.faded else (15, 15, 15)
    img = Image.new("RGB", (w, h), bg)
    draw = ImageDraw.Draw(img)
    f_title = _load_font(28)
    f_body = _load_font(21)
    f_small = _load_font(18)

    # Outer border
    draw.rectangle([30, 30, w - 30, h - 30], outline=fg, width=2)
    draw.text((620, 42), "GST INVOICE", fill=fg, font=f_body)

    # Supplier header block (top-left)
    draw.text((55, 85), spec.supplier, fill=fg, font=f_title)
    draw.text((55, 128), "120, Gandhi Road, Coimbatore - 641001", fill=fg, font=f_small)
    draw.text((55, 156), f"GSTIN : {spec.gstin}", fill=fg, font=f_body)
    draw.text((55, 186), "D.L No : TN/CBE/20B/001122", fill=fg, font=f_small)

    # Invoice box (top-right)
    draw.rectangle([830, 80, w - 50, 225], outline=fg, width=2)
    draw.text((850, 95), f"Invoice No   : {spec.bill_no}", fill=fg, font=f_body)
    draw.text((850, 132), f"Invoice Date : {spec.bill_date_display}", fill=fg, font=f_body)
    draw.text((850, 169), "Type         : CREDIT", fill=fg, font=f_small)

    # Buyer block
    draw.rectangle([50, 230, 800, 325], outline=fg, width=1)
    draw.text((65, 240), "Party Name: SRI LAKSHMI RETAIL PHARMACY", fill=fg, font=f_small)
    draw.text((65, 268), "Main Road, Karadivavi - 641658", fill=fg, font=f_small)

    # Line item table
    draw.line([50, 350, w - 50, 350], fill=fg, width=2)
    draw.text((60, 360), "Product Description", fill=fg, font=f_body)
    draw.text((480, 360), "HSN", fill=fg, font=f_body)
    draw.text((620, 360), "Batch", fill=fg, font=f_body)
    draw.text((770, 360), "Exp", fill=fg, font=f_body)
    draw.text((880, 360), "Qty", fill=fg, font=f_body)
    draw.text((980, 360), "MRP", fill=fg, font=f_body)
    draw.text((1110, 360), "Rate", fill=fg, font=f_body)
    draw.text((1240, 360), "Amount", fill=fg, font=f_body)
    draw.line([50, 392, w - 50, 392], fill=fg, width=2)

    items = [
        ("PARACETAMOL 500MG TAB 15S", "30049099", "PT2601", "08/28", "10", "45.00", "32.00", "320.00"),
        ("AMOXICILLIN 250MG CAP 10S", "30041020", "AX902", "11/28", "20", "92.00", "55.00", "1100.00"),
    ]
    y = 415
    for row in items:
        draw.text((60, y), row[0], fill=fg, font=f_small)
        draw.text((480, y), row[1], fill=fg, font=f_small)
        draw.text((620, y), row[2], fill=fg, font=f_small)
        draw.text((770, y), row[3], fill=fg, font=f_small)
        draw.text((880, y), row[4], fill=fg, font=f_small)
        draw.text((980, y), row[5], fill=fg, font=f_small)
        draw.text((1110, y), row[6], fill=fg, font=f_small)
        draw.text((1240, y), row[7], fill=fg, font=f_small)
        y += 38

    draw.line([50, 660, w - 50, 660], fill=fg, width=2)

    # Bottom-left tax summary
    draw.text((60, 685), "Taxable", fill=fg, font=f_small)
    draw.text((220, 685), "CGST", fill=fg, font=f_small)
    draw.text((360, 685), "SGST", fill=fg, font=f_small)
    draw.text((500, 685), "Total GST", fill=fg, font=f_small)
    draw.text((60, 725), f"Total  {spec.taxable}", fill=fg, font=f_small)
    draw.text((220, 725), spec.cgst, fill=fg, font=f_small)
    draw.text((360, 725), spec.sgst, fill=fg, font=f_small)
    draw.text((500, 725), spec.tax, fill=fg, font=f_small)

    # Bottom-right amounts block
    draw.rectangle([900, 675, w - 50, 920], outline=fg, width=2)
    draw.text((925, 690), f"Taxable Amt  : {spec.taxable}", fill=fg, font=f_body)
    draw.text((925, 728), f"CGST Payable : {spec.cgst}", fill=fg, font=f_body)
    draw.text((925, 766), f"SGST Payable : {spec.sgst}", fill=fg, font=f_body)
    draw.text((925, 804), f"Rounded Off  : {spec.round_off}", fill=fg, font=f_body)
    draw.line([910, 842, w - 60, 842], fill=fg, width=2)
    draw.text((925, 858), f"Bill Amount  : {spec.total}", fill=fg, font=f_title)

    draw.text((55, 880), f"For {spec.supplier}", fill=fg, font=f_small)
    draw.text((55, 920), "Authorised Signatory", fill=fg, font=f_small)

    if spec.faded:
        rng = np.random.default_rng(42)
        arr = np.array(img, dtype=np.int16)
        noise = rng.integers(-14, 15, size=arr.shape)
        arr = np.clip(arr + noise, 0, 255).astype(np.uint8)
        img = Image.fromarray(arr)

    if spec.rotate_cw == 90:
        img = img.rotate(-90, expand=True)
    elif spec.rotate_cw == 180:
        img = img.rotate(180, expand=True)
    elif spec.rotate_cw == 270:
        img = img.rotate(90, expand=True)

    return img


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_digital_pdf_bytes(pages_ops: list[tuple[int, int, list[tuple[int, int, int, str]]]]) -> bytes:
    """Build a minimal PDF 1.4 document using Standard-14 Helvetica (no native PDF writer required)."""
    objects: list[bytes] = []
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")

    page_obj_ids: list[int] = []
    content_obj_ids: list[int] = []
    next_id = 4
    for _ in pages_ops:
        page_obj_ids.append(next_id)
        content_obj_ids.append(next_id + 1)
        next_id += 2

    kids = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_ids)} >>\nendobj\n".encode("ascii"))
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    for (w, h, items), pid, cid in zip(pages_ops, page_obj_ids, content_obj_ids, strict=True):
        stream_lines = ["BT"]
        for x, y_top, size, txt in items:
            y_pdf = h - y_top
            stream_lines.append(f"/F1 {size} Tf 1 0 0 1 {x} {y_pdf} Tm ({_pdf_escape(txt)}) Tj")
        stream_lines.append("ET")
        stream_bytes = ("\n".join(stream_lines) + "\n").encode("latin-1")
        page_obj = (
            f"{pid} 0 obj\n"
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w} {h}] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {cid} 0 R >>\n"
            f"endobj\n"
        ).encode("ascii")
        content_obj = (
            f"{cid} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"endstream\nendobj\n"
        )
        objects.append(page_obj)
        objects.append(content_obj)

    chunks = [b"%PDF-1.4\n"]
    offsets = [0]
    for obj in objects:
        offsets.append(sum(len(c) for c in chunks))
        chunks.append(obj)
    xref_pos = sum(len(c) for c in chunks)
    chunks.append(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        chunks.append(f"{off:010d} 00000 n \n".encode("ascii"))
    chunks.append(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return b"".join(chunks)


def _write_multipage_digital_pdf(spec: SyntheticBillSpec, out_path: Path) -> None:
    p1_items = [
        (40, 40, 14, "TAX INVOICE (Page 1 of 2)"),
        (40, 72, 16, spec.supplier),
        (40, 96, 11, f"GSTIN : {spec.gstin}"),
        (500, 72, 12, f"Invoice No : {spec.bill_no}"),
        (500, 96, 12, f"Invoice Date : {spec.bill_date_display}"),
        (40, 150, 11, "Product Description        HSN       Qty     MRP     Rate    Amount"),
        (40, 180, 10, "CEFIXIME 200MG TAB 10S     30042019   20   125.00   85.00   1700.00"),
    ]
    p2_items = [
        (40, 40, 12, "TAX INVOICE (Page 2 of 2)"),
        (480, 320, 12, f"Taxable Value : {spec.taxable}"),
        (480, 345, 12, f"CGST Payable  : {spec.cgst}"),
        (480, 370, 12, f"SGST Payable  : {spec.sgst}"),
        (480, 395, 12, f"Total GST     : {spec.tax}"),
        (480, 430, 14, f"Net Payable   : {spec.total}"),
        (40, 480, 11, f"For {spec.supplier}"),
    ]
    out_path.write_bytes(_build_digital_pdf_bytes([(842, 595, p1_items), (842, 595, p2_items)]))


def _write_scanned_pdf(spec: SyntheticBillSpec, out_path: Path) -> None:
    img = _render_invoice_image(spec).convert("RGB")
    img.save(out_path, format="PDF", resolution=72.0)


def generate_all(out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "expected.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["filename", "supplier", "gstin", "bill_no", "bill_date", "taxable", "tax", "total"])
        for spec in SPECS:
            target = out_dir / spec.filename
            if spec.layout == "multipage_pdf":
                _write_multipage_digital_pdf(spec, target)
            elif spec.layout == "scanned_pdf":
                _write_scanned_pdf(spec, target)
            else:
                img = _render_invoice_image(spec)
                img.save(target, format="PNG")
            writer.writerow(
                [
                    spec.filename,
                    spec.supplier,
                    spec.gstin,
                    spec.bill_no,
                    spec.bill_date_iso,
                    spec.taxable,
                    spec.tax,
                    spec.total,
                ]
            )
    return csv_path


if __name__ == "__main__":
    out = Path(__file__).resolve().parent
    csv_file = generate_all(out)
    print(f"Generated {len(SPECS)} synthetic golden bills and {csv_file}")
