"""Unified Reports & Exports routes (PDF, Excel CSV, and On-Screen Period Analytics)."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.ledger.bank_service import list_bank_accounts
from app.ledger.ledger_service import BillValidationError, get_payment_modes, parse_rupees_to_minor
from app.ledger.pdf_export import render_report_pdf_bytes
from app.ledger.reports_service import (
    VALID_PRESETS,
    VALID_REPORT_TYPES,
    build_bank_report,
    build_bills_report,
    build_credit_notes_report,
    build_dues_aging_report,
    build_payments_report,
    build_period_summary_report,
    render_report_csv_bytes,
    resolve_period_choice,
)
from app.ledger.settings_service import get_shop_name
from app.ledger.supplier_service import list_suppliers
from app.web.deps import build_base_context, get_current_staff, guard_staff, templates

router = APIRouter()


def _run_report_query(
    db: Session,
    *,
    report: str,
    preset: str,
    period: str = "",
    date_from: str,
    date_to: str,
    supplier_id: str,
    mode: str,
    bank_account_id: str,
    status_filter: str,
    kind: str,
    min_amount: str,
    max_amount: str,
    paper_file_no: str,
    q: str,
    group_by: str,
    sort_by: str,
) -> tuple[dict[str, Any], dict[str, str], str | None]:
    report_type = report if report in VALID_REPORT_TYPES else "summary"

    error: str | None = None
    eff_from = ""
    eff_to = ""
    resolved_preset = ""
    min_minor: int | None = None
    max_minor: int | None = None

    try:
        eff_from, eff_to, resolved_preset = resolve_period_choice(
            period, preset, date_from, date_to, default="all" if report_type == "dues" else "month"
        )
        min_minor = parse_rupees_to_minor(min_amount)
        max_minor = parse_rupees_to_minor(max_amount)
    except (ValueError, BillValidationError) as exc:
        error = str(exc)

    clean_sup = supplier_id.strip() or None
    if report_type == "payments":
        data = build_payments_report(
            db,
            date_from=eff_from,
            date_to=eff_to,
            supplier_id=clean_sup,
            mode=mode,
            bank_account_id=bank_account_id,
            min_amount_minor=min_minor,
            max_amount_minor=max_minor,
            query=q,
            group_by=group_by,
            sort_by=sort_by,
        )
    elif report_type == "dues":
        data = build_dues_aging_report(
            db,
            supplier_id=clean_sup,
            status_filter=status_filter or "open",
            min_amount_minor=min_minor,
            query=q,
            sort_by=sort_by or "pending_desc",
            as_of_date=None,  # dues are always as of today; a period chosen on another tab must not leak in
        )
    elif report_type == "bills":
        data = build_bills_report(
            db,
            date_from=eff_from,
            date_to=eff_to,
            supplier_id=clean_sup,
            status_filter=status_filter or "confirmed",  # GST register: confirmed bills only
            min_amount_minor=min_minor,
            max_amount_minor=max_minor,
            paper_file_no=paper_file_no,
            query=q,
            group_by=group_by,
            sort_by=sort_by,
        )
    elif report_type == "credit_notes":
        data = build_credit_notes_report(
            db,
            date_from=eff_from,
            date_to=eff_to,
            supplier_id=clean_sup,
            kind=kind or "all",
            status_filter=status_filter or "confirmed",
            query=q,
            sort_by=sort_by,
        )
    elif report_type == "bank":
        data = build_bank_report(
            db,
            date_from=eff_from,
            date_to=eff_to,
            bank_account_id=bank_account_id,
            kind=kind or "all",
            query=q,
            sort_by=sort_by,
        )
    else:
        data = build_period_summary_report(
            db,
            date_from=eff_from,
            date_to=eff_to,
            supplier_id=clean_sup,
            query=q,
        )

    params = {
        "report": report_type,
        "preset": resolved_preset if resolved_preset in VALID_PRESETS else "",
        "date_from": eff_from,
        "date_to": eff_to,
        "supplier_id": supplier_id,
        "mode": mode,
        "bank_account_id": bank_account_id,
        "status_filter": status_filter,
        "kind": kind,
        "min_amount": min_amount,
        "max_amount": max_amount,
        "paper_file_no": paper_file_no,
        "q": q,
        "group_by": group_by,
        "sort_by": sort_by,
    }
    return data, params, error


def _build_filters_desc(db: Session, params: dict[str, str]) -> str:
    parts: list[str] = []
    if params["date_from"] or params["date_to"]:
        parts.append(f"Period: {params['date_from'] or 'Start'} to {params['date_to'] or 'Today'}")
    else:
        parts.append("Period: All Time")
    if params["supplier_id"]:
        s = next((x for x in list_suppliers(db) if x.id == params["supplier_id"]), None)
        if s:
            parts.append(f"Supplier: {s.name}")
    if params["mode"]:
        parts.append(f"Mode: {params['mode']}")
    if params["bank_account_id"]:
        if params["bank_account_id"] == "cash_only":
            parts.append("Bank: Cash Only")
        else:
            b = next((x for x in list_bank_accounts(db) if x.id == params["bank_account_id"]), None)
            if b:
                parts.append(f"Bank: {b.name}")
    if params["status_filter"] and params["status_filter"] not in {"all", "open"}:
        parts.append(f"Status: {params['status_filter']}")
    if params["q"]:
        parts.append(f"Search: {params['q']}")
    return " | ".join(parts)


@router.get("/reports", response_class=HTMLResponse)
def reports_hub_page(
    request: Request,
    report: str = Query(default="summary"),
    preset: str = Query(default=""),
    period: str = Query(default=""),
    date_from: str = Query(default=""),
    date_to: str = Query(default=""),
    supplier_id: str = Query(default=""),
    mode: str = Query(default=""),
    bank_account_id: str = Query(default=""),
    status_filter: str = Query(default=""),
    kind: str = Query(default=""),
    min_amount: str = Query(default=""),
    max_amount: str = Query(default=""),
    paper_file_no: str = Query(default=""),
    q: str = Query(default=""),
    group_by: str = Query(default="none"),
    sort_by: str = Query(default="date_desc"),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard

    data, params, error = _run_report_query(
        db,
        report=report,
        preset=preset,
        period=period,
        date_from=date_from,
        date_to=date_to,
        supplier_id=supplier_id,
        mode=mode,
        bank_account_id=bank_account_id,
        status_filter=status_filter,
        kind=kind,
        min_amount=min_amount,
        max_amount=max_amount,
        paper_file_no=paper_file_no,
        q=q,
        group_by=group_by,
        sort_by=sort_by,
    )
    export_qs = urlencode({k: v for k, v in params.items() if v})
    tab_base_qs = urlencode({k: v for k, v in params.items() if v and k in {"preset", "date_from", "date_to", "supplier_id", "q"}})

    ctx = build_base_context(request, db, staff)
    ctx.update(
        {
            "report_type": params["report"],
            "data": data,
            "params": params,
            "filters_desc": _build_filters_desc(db, params),
            "export_qs": export_qs,
            "tab_base_qs": tab_base_qs,
            "suppliers": list_suppliers(db),
            "modes": get_payment_modes(db),
            "bank_accounts": list_bank_accounts(db),
            "error": error,
        }
    )
    return templates.TemplateResponse(request=request, name="reports.html", context=ctx)


@router.get("/reports/export.pdf")
def reports_export_pdf(
    report: str = Query(default="summary"),
    preset: str = Query(default=""),
    period: str = Query(default=""),
    date_from: str = Query(default=""),
    date_to: str = Query(default=""),
    supplier_id: str = Query(default=""),
    mode: str = Query(default=""),
    bank_account_id: str = Query(default=""),
    status_filter: str = Query(default=""),
    kind: str = Query(default=""),
    min_amount: str = Query(default=""),
    max_amount: str = Query(default=""),
    paper_file_no: str = Query(default=""),
    q: str = Query(default=""),
    group_by: str = Query(default="none"),
    sort_by: str = Query(default="date_desc"),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard

    data, params, _ = _run_report_query(
        db,
        report=report,
        preset=preset,
        period=period,
        date_from=date_from,
        date_to=date_to,
        supplier_id=supplier_id,
        mode=mode,
        bank_account_id=bank_account_id,
        status_filter=status_filter,
        kind=kind,
        min_amount=min_amount,
        max_amount=max_amount,
        paper_file_no=paper_file_no,
        q=q,
        group_by=group_by,
        sort_by=sort_by,
    )
    pdf_bytes = render_report_pdf_bytes(
        params["report"],
        data,
        filters_desc=_build_filters_desc(db, params),
        shop_name=get_shop_name(db),
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="pharmabill-{params["report"]}.pdf"'},
    )


@router.get("/reports/export.csv")
def reports_export_csv(
    report: str = Query(default="summary"),
    preset: str = Query(default=""),
    period: str = Query(default=""),
    date_from: str = Query(default=""),
    date_to: str = Query(default=""),
    supplier_id: str = Query(default=""),
    mode: str = Query(default=""),
    bank_account_id: str = Query(default=""),
    status_filter: str = Query(default=""),
    kind: str = Query(default=""),
    min_amount: str = Query(default=""),
    max_amount: str = Query(default=""),
    paper_file_no: str = Query(default=""),
    q: str = Query(default=""),
    group_by: str = Query(default="none"),
    sort_by: str = Query(default="date_desc"),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard

    data, params, _ = _run_report_query(
        db,
        report=report,
        preset=preset,
        period=period,
        date_from=date_from,
        date_to=date_to,
        supplier_id=supplier_id,
        mode=mode,
        bank_account_id=bank_account_id,
        status_filter=status_filter,
        kind=kind,
        min_amount=min_amount,
        max_amount=max_amount,
        paper_file_no=paper_file_no,
        q=q,
        group_by=group_by,
        sort_by=sort_by,
    )
    csv_bytes = render_report_csv_bytes(params["report"], data)
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="pharmabill-{params["report"]}.csv"'},
    )
