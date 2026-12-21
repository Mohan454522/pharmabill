"""A supplier's statement: opening balance, bills, payments and credit notes in date order with a running balance."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bills.models import Bill
from app.core.errors import InputError
from app.core.ids import validate_iso_date
from app.core.money import fmt_rupees
from app.core.pdf import fmt_rs_pdf, render_table_pdf
from app.payments.models import CreditNote, Payment
from app.payments.settlement import net_paid_minor
from app.suppliers.models import Supplier


def build_supplier_statement(
    db: Session,
    *,
    supplier_id: str,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    """Build chronological FR-LED-06 Supplier Statement (opening, bills, payments, credit notes, closing)."""
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise InputError("Supplier not found.")

    clean_from = validate_iso_date(date_from, "From date") if date_from and date_from.strip() else None
    clean_to = validate_iso_date(date_to, "To date") if date_to and date_to.strip() else None

    bills = list(
        db.scalars(
            select(Bill).where(Bill.supplier_id == supplier_id, Bill.status == "confirmed")
        ).all()
    )
    payments = list(
        db.scalars(select(Payment).where(Payment.supplier_id == supplier_id, Payment.status == "confirmed")).all()
    )
    credit_notes = list(
        db.scalars(
            select(CreditNote).where(CreditNote.supplier_id == supplier_id, CreditNote.status == "confirmed")
        ).all()
    )

    events: list[dict[str, Any]] = []
    for b in bills:
        ev_date = b.bill_date or b.created_at[:10]
        events.append(
            {
                "date": ev_date,
                "rank": 1,
                "created_at": b.created_at,
                "id": b.id,
                "kind": "Bill",
                "ref": b.bill_no or b.id[:8],
                "details": f"File: {b.paper_file_no}" if b.paper_file_no else "",
                "debit_minor": int(b.total_minor or 0),
                "credit_minor": 0,
                "delta_minor": int(b.total_minor or 0),
                "bill_id": b.id,
            }
        )
    for p in payments:
        adj = int(p.adjustment_minor or 0)
        settled = net_paid_minor(p)
        detail_parts = []
        if adj != 0:
            sign_label = "Adj -" if adj < 0 else "Adj +"
            detail_parts.append(
                f"Paid Rs {fmt_rupees(p.amount_minor)} ({sign_label}Rs {fmt_rupees(abs(adj))})"
            )
        if p.notes:
            detail_parts.append(p.notes)
        events.append(
            {
                "date": p.payment_date,
                "rank": 2,
                "created_at": p.created_at,
                "id": p.id,
                "kind": f"Payment ({p.mode})",
                "ref": p.reference or p.id[:8],
                "details": " · ".join(detail_parts),
                "debit_minor": 0,
                "credit_minor": settled,
                "delta_minor": -settled,
                "bill_id": None,
            }
        )
    for cn in credit_notes:
        label = "Expiry Return" if cn.kind == "expiry_return" else "Credit Note"
        events.append(
            {
                "date": cn.note_date,
                "rank": 3,
                "created_at": cn.created_at,
                "id": cn.id,
                "kind": label,
                "ref": cn.number or cn.id[:8],
                "details": cn.reason or "",
                "debit_minor": 0,
                "credit_minor": int(cn.amount_minor),
                "delta_minor": -int(cn.amount_minor),
                "bill_id": None,
            }
        )

    events.sort(key=lambda e: (e["date"], e["rank"], e["created_at"], e["id"]))

    period_opening_minor = int(supplier.opening_balance_minor or 0)
    visible_rows: list[dict[str, Any]] = []
    for ev in events:
        if clean_from and ev["date"] < clean_from:
            period_opening_minor += ev["delta_minor"]
            continue
        if clean_to and ev["date"] > clean_to:
            continue
        visible_rows.append(ev)

    running = period_opening_minor
    total_billed = 0
    total_paid = 0
    total_cn = 0
    for ev in visible_rows:
        running += ev["delta_minor"]
        ev["running_minor"] = running
        if ev["kind"] == "Bill":
            total_billed += ev["debit_minor"]
        elif ev["kind"].startswith("Payment"):
            total_paid += ev["credit_minor"]
        else:
            total_cn += ev["credit_minor"]

    return {
        "supplier": supplier,
        "date_from": clean_from,
        "date_to": clean_to,
        "opening_minor": period_opening_minor,
        "rows": visible_rows,
        "total_billed_minor": total_billed,
        "total_paid_minor": total_paid,
        "total_credit_notes_minor": total_cn,
        "closing_minor": running,
    }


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
    return render_table_pdf(
        title=f"{shop_name or 'PharmaBill'} - Supplier Statement",
        subtitle=subtitle,
        headers=headers,
        rows=rows,
        footer_lines=footer,
    )
