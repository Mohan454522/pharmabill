"""Every report as a table: CSV (opens in Excel) and A4 PDF."""

from __future__ import annotations

import csv
import io
import io
from typing import Any

from app.bills.models import Bill
from app.core.money import fmt_rupees
from app.core.pdf import fmt_rs_pdf, render_table_pdf
from app.payments.models import Payment
from app.reports.service import VALID_REPORT_TYPES
from app.suppliers.models import Supplier


def build_report_export_spec(report_type: str, data: dict[str, Any]) -> dict[str, Any]:
    """Map any report result cleanly to uniform PDF table geometry + Excel-friendly CSV schema."""
    t = report_type if report_type in VALID_REPORT_TYPES else "summary"
    totals = data["totals"]

    if t == "summary":
        return {
            "title": "Business Period Summary",
            "pdf_headers": [
                ("Supplier", 55, "left"),
                ("Bills", 435, "right"),
                ("Billed", 615, "right"),
                ("Paid", 785, "right"),
                ("Credit Notes", 965, "right"),
                ("Dues Left", 1185, "right"),
            ],
            "pdf_rows": [
                [
                    r["supplier"].name[:30],
                    str(r["bills_count"]),
                    fmt_rs_pdf(r["billed_minor"]),
                    fmt_rs_pdf(r["paid_minor"]),
                    fmt_rs_pdf(r["credit_notes_minor"]),
                    fmt_rs_pdf(r["current_pending_minor"]),
                ]
                for r in data["rows"]
            ],
            "pdf_footer": [
                f"Bills: {totals['bills_count']} ({fmt_rs_pdf(totals['billed_minor'])})  |  Taxable: {fmt_rs_pdf(totals['taxable_minor'])}  |  GST: {fmt_rs_pdf(totals['tax_minor'])}",
                f"Paid: {fmt_rs_pdf(totals['paid_minor'])}  |  Credit Notes: {fmt_rs_pdf(totals['credit_notes_minor'])}  |  Paid Out {fmt_rs_pdf(totals['paid_cash_minor'])} (Cash {fmt_rs_pdf(totals['cash_mode_minor'])} / Bank {fmt_rs_pdf(totals['bank_mode_minor'])})  |  Dues Left: {fmt_rs_pdf(totals['current_pending_minor'])}",
            ],
            "csv_headers": [
                "Supplier",
                "GSTIN",
                "Bills Count",
                "Taxable",
                "Tax",
                "Billed Total",
                "Payments Count",
                "Paid Out (Cash/Bank)",
                "Payment Adjustment",
                "Paid (net of adjustment)",
                "Credit Notes",
                "Settled (Paid + Credit Notes)",
                "Current Dues Left",
                "On-Account Credit",
            ],
            "csv_rows": [
                [
                    r["supplier"].name,
                    r["supplier"].gstin or "",
                    str(r["bills_count"]),
                    fmt_rupees(r["taxable_minor"]),
                    fmt_rupees(r["tax_minor"]),
                    fmt_rupees(r["billed_minor"]),
                    str(r["payments_count"]),
                    fmt_rupees(r["paid_cash_minor"]),
                    fmt_rupees(r["adjustments_minor"]),
                    fmt_rupees(r["paid_minor"]),
                    fmt_rupees(r["credit_notes_minor"]),
                    fmt_rupees(r["settled_minor"]),
                    fmt_rupees(r["current_pending_minor"]),
                    fmt_rupees(r["current_on_account_minor"]),
                ]
                for r in data["rows"]
            ],
        }

    if t == "payments":
        return {
            "title": "Payments Made Report",
            "pdf_headers": [
                ("Date", 55, "left"),
                ("Supplier", 180, "left"),
                ("Mode / Bank", 480, "left"),
                ("Ref / UTR", 695, "left"),
                ("Paid Out", 930, "right"),
                ("Adj", 1045, "right"),
                ("Settled", 1185, "right"),
            ],
            "pdf_rows": [
                [
                    r["payment"].payment_date,
                    (r["supplier"].name if r["supplier"] else "-")[:26],
                    f"{r['payment'].mode} ({r['bank_name'][:12]})"[:22],
                    (r["payment"].reference or "-")[:18],
                    fmt_rs_pdf(r["payment"].amount_minor),
                    fmt_rs_pdf(r["adjustment_minor"]) if r["adjustment_minor"] else "-",
                    fmt_rs_pdf(r["effective_settled_minor"]),
                ]
                for r in data["rows"]
            ],
            "pdf_footer": [
                f"Payments: {totals['count']}  |  Cash Paid Out: {fmt_rs_pdf(totals['paid_cash_minor'])} (Cash {fmt_rs_pdf(totals['cash_mode_minor'])} / Bank {fmt_rs_pdf(totals['bank_mode_minor'])})  |  Net Settled: {fmt_rs_pdf(totals['settled_minor'])}"
            ],
            "csv_headers": [
                "Date",
                "Supplier",
                "Supplier GSTIN",
                "Mode",
                "Bank Account",
                "Reference / UTR / Cheque No",
                "Cash/Bank Paid",
                "Adjustment",
                "Net Settled",
                "Allocated To",
                "Notes",
            ],
            "csv_rows": [
                [
                    r["payment"].payment_date,
                    r["supplier"].name if r["supplier"] else "",
                    r["supplier"].gstin or "" if r["supplier"] else "",
                    r["payment"].mode,
                    r["bank_name"],
                    r["payment"].reference or "",
                    fmt_rupees(r["payment"].amount_minor),
                    fmt_rupees(r["adjustment_minor"]),
                    fmt_rupees(r["effective_settled_minor"]),
                    " | ".join(r["alloc_labels"]),
                    r["payment"].notes or "",
                ]
                for r in data["rows"]
            ],
        }

    if t == "dues":
        return {
            "title": "Supplier Dues & Overdue Aging",
            "pdf_headers": [
                ("Supplier", 55, "left"),
                ("Bills", 390, "right"),
                ("Not Due", 555, "right"),
                ("1-30d Ov", 730, "right"),
                ("31+d Ov", 900, "right"),
                ("On-Acct", 1045, "right"),
                ("Net Dues", 1185, "right"),
            ],
            "pdf_rows": [
                [
                    r["supplier"].name[:28],
                    str(r["open_bills_count"]),
                    fmt_rs_pdf(r["current_minor"] + r["opening_pending_minor"]),
                    fmt_rs_pdf(r["bucket_1_15_minor"] + r["bucket_16_30_minor"]),
                    fmt_rs_pdf(r["bucket_31_60_minor"] + r["bucket_60_plus_minor"]),
                    fmt_rs_pdf(r["on_account_minor"]) if r["on_account_minor"] else "-",
                    fmt_rs_pdf(r["net_pending_minor"]),
                ]
                for r in data["rows"]
            ],
            "pdf_footer": [
                f"Suppliers: {totals['supplier_count']}  |  Open Bills: {totals['open_bills_count']}  |  Overdue: {fmt_rs_pdf(totals['overdue_minor'])}  |  Total Dues Left: {fmt_rs_pdf(totals['net_pending_minor'])}"
            ],
            "csv_headers": [
                "Supplier",
                "GSTIN",
                "Phone",
                "Credit Days",
                "Open Bills",
                "Open Bill Nos",
                "Opening Dues",
                "Not Yet Due",
                "Overdue 1-15d",
                "Overdue 16-30d",
                "Overdue 31-60d",
                "Overdue 60+d",
                "Total Overdue",
                "On-Account Credit",
                "Net Dues Left",
            ],
            "csv_rows": [
                [
                    r["supplier"].name,
                    r["supplier"].gstin or "",
                    r["supplier"].phone or "",
                    str(r["supplier"].credit_days),
                    str(r["open_bills_count"]),
                    r["open_bill_nos"],
                    fmt_rupees(r["opening_pending_minor"]),
                    fmt_rupees(r["current_minor"]),
                    fmt_rupees(r["bucket_1_15_minor"]),
                    fmt_rupees(r["bucket_16_30_minor"]),
                    fmt_rupees(r["bucket_31_60_minor"]),
                    fmt_rupees(r["bucket_60_plus_minor"]),
                    fmt_rupees(r["overdue_minor"]),
                    fmt_rupees(r["on_account_minor"]),
                    fmt_rupees(r["net_pending_minor"]),
                ]
                for r in data["rows"]
            ],
        }

    if t == "bills":
        return {
            "title": "Purchase Bills & CA GST Register",
            "pdf_headers": [
                ("Date", 55, "left"),
                ("Supplier", 175, "left"),
                ("Bill No", 475, "left"),
                ("Status", 645, "left"),
                ("Total", 865, "right"),
                ("Settled", 1020, "right"),
                ("Pending", 1185, "right"),
            ],
            "pdf_rows": [
                [
                    e["bill"].bill_date or e["bill"].created_at[:10],
                    (e["supplier"].name if e["supplier"] else "Not set")[:26],
                    (e["bill"].bill_no or "Untitled")[:15],
                    e["settlement"].computed_status.replace("_", " ").title(),
                    fmt_rs_pdf(e["bill"].total_minor),
                    fmt_rs_pdf(e["settlement"].settled_minor) if e["bill"].status == "confirmed" else "-",
                    fmt_rs_pdf(e["settlement"].pending_minor) if e["bill"].status == "confirmed" else "-",
                ]
                for e in data["entries"]
            ],
            "pdf_footer": [
                f"Bills: {totals['count']}  |  Taxable: {fmt_rs_pdf(totals['taxable_minor'])}  |  GST: {fmt_rs_pdf(totals['tax_minor'])}  |  Billed: {fmt_rs_pdf(totals['billed_minor'])}  |  Pending: {fmt_rs_pdf(totals['pending_minor'])}"
            ],
            "csv_headers": [
                "Bill Date",
                "Supplier",
                "Supplier GSTIN",
                "Bill No",
                "Paper File No",
                "Due Date",
                "Status",
                "Taxable",
                "GST Tax Total",
                "Round Off",
                "Invoice Total",
                "Paid",
                "Credit Notes",
                "Pending Dues",
            ],
            "csv_rows": [
                [
                    e["bill"].bill_date or e["bill"].created_at[:10],
                    e["supplier"].name if e["supplier"] else "",
                    e["supplier"].gstin or "" if e["supplier"] else "",
                    e["bill"].bill_no or "",
                    e["bill"].paper_file_no or "",
                    e["settlement"].effective_due_date or "",
                    e["settlement"].computed_status,
                    fmt_rupees(e["bill"].taxable_minor),
                    fmt_rupees(e["bill"].tax_total_minor),
                    fmt_rupees(e["bill"].round_off_minor),
                    fmt_rupees(e["bill"].total_minor),
                    fmt_rupees(e["settlement"].paid_minor) if e["bill"].status == "confirmed" else "0.00",
                    fmt_rupees(e["settlement"].credited_minor) if e["bill"].status == "confirmed" else "0.00",
                    fmt_rupees(e["settlement"].pending_minor) if e["bill"].status == "confirmed" else "0.00",
                ]
                for e in data["entries"]
            ],
        }

    if t == "credit_notes":
        return {
            "title": "Credit Notes & Expiry Returns",
            "pdf_headers": [
                ("Date", 55, "left"),
                ("Supplier", 185, "left"),
                ("Type", 475, "left"),
                ("Number", 650, "left"),
                ("Status", 870, "left"),
                ("Amount", 1185, "right"),
            ],
            "pdf_rows": [
                [
                    r["credit_note"].note_date,
                    (r["supplier"].name if r["supplier"] else "-")[:26],
                    r["credit_note"].kind.replace("_", " ").title(),
                    (r["credit_note"].number or "-")[:18],
                    r["credit_note"].status.title(),
                    fmt_rs_pdf(r["credit_note"].amount_minor),
                ]
                for r in data["rows"]
            ],
            "pdf_footer": [
                f"Entries: {totals['count']}  |  Credit Notes: {fmt_rs_pdf(totals['cn_minor'])}  |  Expiry Returns: {fmt_rs_pdf(totals['expiry_return_minor'])}  |  Total: {fmt_rs_pdf(totals['total_minor'])}"
            ],
            "csv_headers": ["Date", "Supplier", "Type", "Number", "Reason", "Amount", "Allocated To", "Status"],
            "csv_rows": [
                [
                    r["credit_note"].note_date,
                    r["supplier"].name if r["supplier"] else "",
                    r["credit_note"].kind,
                    r["credit_note"].number or "",
                    r["credit_note"].reason or "",
                    fmt_rupees(r["credit_note"].amount_minor),
                    " | ".join(r["alloc_labels"]),
                    r["credit_note"].status,
                ]
                for r in data["rows"]
            ],
        }

    # bank
    return {
        "title": "Bank Passbook & Cash Flow",
        "pdf_headers": [
            ("Date", 55, "left"),
            ("Account", 175, "left"),
            ("Details", 385, "left"),
            ("Ref", 615, "left"),
            ("In (+)", 885, "right"),
            ("Out (-)", 1030, "right"),
            ("Balance", 1185, "right"),
        ],
        "pdf_rows": [
            [
                r["tx"].tx_date,
                r["bank_name"][:18],
                ("" if r["tx"].status == "confirmed" else "VOID ") + (r["supplier_name"] or r["tx"].kind.replace("_", " ").title())[:21],
                (r["tx"].reference or "-")[:16],
                fmt_rs_pdf(r["tx"].signed_amount_minor) if r["tx"].signed_amount_minor > 0 else "-",
                fmt_rs_pdf(-r["tx"].signed_amount_minor) if r["tx"].signed_amount_minor < 0 else "-",
                fmt_rs_pdf(r["running_minor"]) if r["running_minor"] is not None else "-",
            ]
            for r in data["rows"]
        ],
        "pdf_footer": [
            f"Entries: {totals['count']}  |  In (+): {fmt_rs_pdf(totals['inflows_minor'])}  |  Out (-): {fmt_rs_pdf(totals['outflows_minor'])}  |  Closing Balance: {fmt_rs_pdf(totals['closing_minor'])}"
        ],
        "csv_headers": ["Date", "Bank Account", "Type", "Supplier", "Reference", "In (+)", "Out (-)", "Running Balance", "Notes", "Status"],
        "csv_rows": [
            [
                r["tx"].tx_date,
                r["bank_name"],
                r["tx"].kind,
                r["supplier_name"],
                r["tx"].reference or "",
                fmt_rupees(r["tx"].signed_amount_minor) if r["tx"].signed_amount_minor > 0 else "",
                fmt_rupees(-r["tx"].signed_amount_minor) if r["tx"].signed_amount_minor < 0 else "",
                fmt_rupees(r["running_minor"]),
                r["tx"].notes or "",
                r["tx"].status,
            ]
            for r in data["rows"]
        ],
    }


def render_report_csv_bytes(report_type: str, data: dict[str, Any]) -> bytes:
    """Render UTF-8 BOM CSV bytes so Excel on Windows opens rupees and text cleanly."""
    spec = build_report_export_spec(report_type, data)
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(spec["csv_headers"])
    writer.writerows(spec["csv_rows"])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def render_report_pdf_bytes(
    report_type: str,
    data: dict[str, Any],
    *,
    filters_desc: str,
    shop_name: str = "PharmaBill",
) -> bytes:
    """Render any unified Reports & Exports report cleanly as an A4 multi-page PDF."""

    spec = build_report_export_spec(report_type, data)
    return render_table_pdf(
        title=f"{shop_name or 'PharmaBill'} - {spec['title']}",
        subtitle=filters_desc or "All Dates",
        headers=spec["pdf_headers"],
        rows=spec["pdf_rows"],
        footer_lines=spec["pdf_footer"],
    )
