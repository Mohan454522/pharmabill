"""Shared offline A4 PDF exporter using a single clean sans-serif font (Segoe UI / Arial)."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from app.core.money import fmt_rupees


def _load_sans_font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        ("C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeui.ttf")
        if bold
        else ("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf")
    )
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def fmt_rs_pdf(minor: int | None) -> str:
    """Rupees for PDFs: grouped, "Rs " prefix, "-" when empty."""
    return fmt_rupees(minor, empty="-", grouped=True, prefix="Rs ")


def _render_a4_table_pdf(
    *,
    title: str,
    subtitle: str,
    headers: list[tuple[str, int, str]],  # (label, x_pos, 'left'|'right')
    rows: list[list[str]],
    footer_lines: list[str],
) -> bytes:
    w, h = 1240, 1754
    margin = 55
    f_title = _load_sans_font(28, bold=True)
    f_sub = _load_sans_font(18)
    f_hdr = _load_sans_font(17, bold=True)
    f_row = _load_sans_font(16)
    f_foot = _load_sans_font(18, bold=True)

    def _new_page(page_no: int) -> tuple[Image.Image, ImageDraw.ImageDraw, int]:
        img = Image.new("RGB", (w, h), "white")
        draw = ImageDraw.Draw(img)
        draw.text((margin, 44), title, fill=(15, 23, 42), font=f_title)
        draw.text((w - 150, 52), f"Page {page_no}", fill=(90, 100, 115), font=f_sub)
        draw.text((margin, 88), subtitle[:115], fill=(71, 85, 105), font=f_sub)

        y_hdr = 132
        draw.rectangle([(margin, y_hdr), (w - margin, y_hdr + 36)], fill=(238, 242, 246))
        for lbl, xpos, align in headers:
            if align == "right":
                draw.text((xpos, y_hdr + 8), lbl, fill=(15, 23, 42), font=f_hdr, anchor="ra")
            else:
                draw.text((xpos, y_hdr + 8), lbl, fill=(15, 23, 42), font=f_hdr)
        draw.line([(margin, y_hdr + 36), (w - margin, y_hdr + 36)], fill=(148, 163, 184), width=2)
        return img, draw, y_hdr + 48

    pages: list[Image.Image] = []
    img, draw, y = _new_page(1)
    pages.append(img)

    for row_cells in rows:
        if y > h - 180:
            img, draw, y = _new_page(len(pages) + 1)
            pages.append(img)
        for idx, (_, xpos, align) in enumerate(headers):
            val = row_cells[idx] if idx < len(row_cells) else ""
            if align == "right":
                draw.text((xpos, y), val[:26], fill=(30, 41, 59), font=f_row, anchor="ra")
            else:
                draw.text((xpos, y), val[:36], fill=(30, 41, 59), font=f_row)
        y += 30
        draw.line([(margin, y - 6), (w - margin, y - 6)], fill=(226, 232, 240), width=1)

    if y + len(footer_lines) * 34 > h - 90:
        img, draw, y = _new_page(len(pages) + 1)
        pages.append(img)

    y += 10
    draw.line([(margin, y), (w - margin, y)], fill=(100, 116, 139), width=2)
    y += 14
    for fl in footer_lines:
        draw.text((margin, y), fl, fill=(15, 23, 42), font=f_foot)
        y += 32

    buf = io.BytesIO()
    pages[0].save(buf, format="PDF", resolution=150.0, save_all=True, append_images=pages[1:])
    return buf.getvalue()


def render_statement_pdf_bytes(statement: dict[str, Any], *, shop_name: str = "PharmaBill") -> bytes:
    """Render an offline multi-page A4 PDF Supplier Statement."""
    sup = statement["supplier"]
    headers = [
        ("Date", 60, "left"),
        ("Entry", 190, "left"),
        ("Ref / No.", 430, "left"),
        ("Billed (+)", 760, "right"),
        ("Paid / Adj / CN (-)", 975, "right"),
        ("Balance", 1180, "right"),
    ]
    rows: list[list[str]] = [
        [
            sup.opening_balance_date or "-",
            "Opening Balance",
            "-",
            "-",
            "-",
            fmt_rs_pdf(statement["opening_minor"]),
        ]
    ]
    for r in statement["rows"]:
        rows.append(
            [
                r["date"],
                r["kind"],
                r["ref"] or "-",
                fmt_rs_pdf(r["debit_minor"]) if r["debit_minor"] else "-",
                fmt_rs_pdf(r["credit_minor"]) if r["credit_minor"] else "-",
                fmt_rs_pdf(r["running_minor"]),
            ]
        )

    subtitle = f"Supplier: {sup.name}" + (f" | GSTIN: {sup.gstin}" if sup.gstin else "")
    subtitle += f" | Period: {statement['date_from'] or 'Start'} to {statement['date_to'] or 'Today'}"
    footer = [
        f"Total Billed: {fmt_rs_pdf(statement['total_billed_minor'])}   |   Paid: {fmt_rs_pdf(statement['total_paid_minor'])}   |   Credit Notes: {fmt_rs_pdf(statement['total_credit_notes_minor'])}",
        f"Closing Balance: {fmt_rs_pdf(statement['closing_minor'])}",
    ]
    return _render_a4_table_pdf(
        title=f"{shop_name or 'PharmaBill'} - Supplier Statement",
        subtitle=subtitle,
        headers=headers,
        rows=rows,
        footer_lines=footer,
    )


def render_bill_register_pdf_bytes(
    reg_data: dict[str, Any],
    *,
    filters_desc: str,
    shop_name: str = "PharmaBill",
) -> bytes:
    """Render a filtered & sorted A4 multi-page Bill Register PDF (all or filtered suppliers/dates)."""
    headers = [
        ("Date", 60, "left"),
        ("Supplier", 185, "left"),
        ("Bill No", 500, "left"),
        ("Status", 675, "left"),
        ("Total", 865, "right"),
        ("Settled", 1020, "right"),
        ("Pending", 1180, "right"),
    ]
    rows: list[list[str]] = []
    for item in reg_data["entries"]:
        b = item["bill"]
        s = item["supplier"]
        st = item["settlement"]
        rows.append(
            [
                b.bill_date or b.created_at[:10],
                (s.name if s else "Not set")[:28],
                (b.bill_no or "Untitled")[:16],
                st.computed_status.replace("_", " ").title(),
                fmt_rs_pdf(b.total_minor),
                fmt_rs_pdf(st.settled_minor) if b.status == "confirmed" else "-",
                fmt_rs_pdf(st.pending_minor) if b.status == "confirmed" else "-",
            ]
        )

    totals = reg_data["totals"]
    footer = [
        f"Bills: {totals['count']}   |   Total Billed: {fmt_rs_pdf(totals['billed_minor'])}   |   Total Settled: {fmt_rs_pdf(totals['settled_minor'])}   |   Total Pending: {fmt_rs_pdf(totals['pending_minor'])}"
    ]
    return _render_a4_table_pdf(
        title=f"{shop_name or 'PharmaBill'} - Bill Register Report",
        subtitle=filters_desc or "All Active Bills",
        headers=headers,
        rows=rows,
        footer_lines=footer,
    )


def render_report_pdf_bytes(
    report_type: str,
    data: dict[str, Any],
    *,
    filters_desc: str,
    shop_name: str = "PharmaBill",
) -> bytes:
    """Render any unified Reports & Exports report cleanly as an A4 multi-page PDF."""
    from app.ledger.reports_service import build_report_export_spec

    spec = build_report_export_spec(report_type, data)
    return _render_a4_table_pdf(
        title=f"{shop_name or 'PharmaBill'} - {spec['title']}",
        subtitle=filters_desc or "All Dates",
        headers=spec["pdf_headers"],
        rows=spec["pdf_rows"],
        footer_lines=spec["pdf_footer"],
    )
