"""All bills (register and its PDF), medicines and batch search."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.orm import Session

from app.bills.medicines import SEARCH_MODES, medicine_list, search_lines
from app.bills.register import render_bill_register_pdf_bytes, search_bill_register
from app.bills.service import find_already_entered
from app.core.db import get_db
from app.core.errors import InputError
from app.core.ids import local_date_of
from app.core.money import parse_rupees_to_minor
from app.core.periods import resolve_period_choice
from app.people.service import get_shop_name
from app.suppliers.service import list_suppliers
from app.web.deps import build_base_context, get_current_staff, guard_staff, templates


router = APIRouter()


def _resolve_register_query(
    db: Session,
    *,
    q: str,
    status_filter: str,
    supplier_id: str,
    date_from: str,
    date_to: str,
    month: str,
    min_total: str,
    max_total: str,
    paper_file_no: str,
    group_by: str,
    sort_by: str,
    preset: str,
    period: str = "",
    date_field: str = "entered",
) -> tuple[dict[str, Any], dict[str, str], str | None]:
    allowed_statuses = {"all", "draft", "confirmed", "void", "unpaid", "part_paid", "paid", "overdue"}
    clean_status = status_filter if status_filter in allowed_statuses else "all"

    eff_from = date_from.strip()
    eff_to = date_to.strip()
    clean_preset = ""
    clean_date_field = date_field if date_field in {"entered", "bill", "confirmed"} else "entered"

    filter_error: str | None = None
    try:
        eff_from, eff_to, clean_preset = resolve_period_choice(period, preset, date_from, date_to)
        if clean_preset or eff_from or eff_to:
            month = ""  # a date button or typed dates always beat an old Month value (old links)
        min_minor = parse_rupees_to_minor(min_total)
        max_minor = parse_rupees_to_minor(max_total)
        reg = search_bill_register(
            db,
            query=q,
            status_filter=clean_status,
            supplier_id=supplier_id or None,
            date_from=eff_from or None,
            date_to=eff_to or None,
            month=month or None,
            min_total_minor=min_minor,
            max_total_minor=max_minor,
            paper_file_no=paper_file_no or None,
            group_by=group_by,
            sort_by=sort_by,
            date_field=clean_date_field,
        )
    except InputError as exc:
        filter_error = str(exc)
        reg = search_bill_register(db, query=q, status_filter=clean_status, sort_by=sort_by, date_field=clean_date_field)

    resolved = {
        "q": q,
        "status_filter": clean_status,
        "supplier_id": supplier_id,
        "date_from": eff_from,
        "date_to": eff_to,
        "month": month,
        "min_total": min_total,
        "max_total": max_total,
        "paper_file_no": paper_file_no,
        "group_by": reg["group_by"],
        "sort_by": reg["sort_by"],
        "preset": clean_preset,
        "date_field": clean_date_field,
    }
    return reg, resolved, filter_error


@router.get("/bills", response_class=HTMLResponse)
def bill_register_page(
    request: Request,
    q: str = Query(default=""),
    status_filter: str = Query(default="all"),
    supplier_id: str = Query(default=""),
    date_from: str = Query(default=""),
    date_to: str = Query(default=""),
    month: str = Query(default=""),
    min_total: str = Query(default=""),
    max_total: str = Query(default=""),
    paper_file_no: str = Query(default=""),
    group_by: str = Query(default="none"),
    sort_by: str = Query(default="date_desc"),
    preset: str = Query(default=""),
    period: str = Query(default=""),
    date_field: str = Query(default="entered"),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard

    reg, res, filter_error = _resolve_register_query(
        db,
        q=q,
        status_filter=status_filter,
        supplier_id=supplier_id,
        date_from=date_from,
        date_to=date_to,
        month=month,
        min_total=min_total,
        max_total=max_total,
        paper_file_no=paper_file_no,
        group_by=group_by,
        sort_by=sort_by,
        preset=preset,
        period=period,
        date_field=date_field,
    )

    entries = []
    for item in reg["entries"]:
        bill = item["bill"]
        entries.append(
            {
                "bill": bill,
                "supplier": item["supplier"],
                "settlement": item["settlement"],
                "entered_as": find_already_entered(db, bill),
                "entered_on": bill.received_date or local_date_of(bill.created_at),
            }
        )

    has_active_filters = any(
        [
            res["q"].strip(),
            res["status_filter"] != "all",
            res["supplier_id"].strip(),
            res["date_from"].strip(),
            res["date_to"].strip(),
            res["month"].strip(),
            res["min_total"].strip(),
            res["max_total"].strip(),
            res["paper_file_no"].strip(),
            res["group_by"] != "none",
            res["sort_by"] != "date_desc",
            res["date_field"] != "entered",
        ]
    )
    pdf_params = {k: v for k, v in res.items() if v and k != "preset" and not (k == "date_field" and v == "entered")}
    pdf_url = "/bills/pdf" + (f"?{urlencode(pdf_params)}" if pdf_params else "")

    ctx = build_base_context(request, db, staff)
    ctx.update(
        {
            "entries": entries,
            "totals": reg["totals"],
            "groups": reg["groups"],
            "group_by": res["group_by"],
            "sort_by": res["sort_by"],
            "suppliers": list_suppliers(db),
            "query": res["q"],
            "status_filter": res["status_filter"],
            "supplier_id": res["supplier_id"],
            "date_from": res["date_from"],
            "date_to": res["date_to"],
            "month": res["month"],
            "min_total": res["min_total"],
            "max_total": res["max_total"],
            "paper_file_no": res["paper_file_no"],
            "preset": res["preset"],
            "date_field": res["date_field"],
            "pdf_url": pdf_url,
            "has_active_filters": has_active_filters,
            "filter_error": filter_error,
        }
    )
    return templates.TemplateResponse(request=request, name="bill_register.html", context=ctx)


@router.get("/batch-search", response_class=HTMLResponse)
def batch_search_page(
    request: Request,
    q: str = Query(default=""),
    mode: str = Query(default="both"),
    partial: int = Query(default=0),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    mode = mode if mode in SEARCH_MODES else "both"
    query = q.strip()
    results = search_lines(db, query, mode=mode)
    found_in_both = len(search_lines(db, query, mode="both")) if query and not results and mode != "both" else 0
    ctx = build_base_context(request, db, staff)
    ctx.update(
        {
            "query": query,
            "mode": mode,
            "modes": SEARCH_MODES,
            "results": results,
            "found_in_both": found_in_both,
        }
    )
    # While typing, the page asks for just the result rows and swaps them in (no reload).
    name = "_batch_results.html" if partial else "batch_search.html"
    return templates.TemplateResponse(request=request, name=name, context=ctx)


@router.get("/medicines", response_class=HTMLResponse)
def medicines_page(
    request: Request,
    q: str = Query(default=""),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """Every medicine on confirmed bills; open one to see each purchase (supplier, bill, batch, expiry, price)."""
    guard = guard_staff(db, staff)
    if guard:
        return guard
    ctx = build_base_context(request, db, staff)
    ctx.update({"query": q.strip(), "medicines": medicine_list(db, q.strip())})
    return templates.TemplateResponse(request=request, name="medicines.html", context=ctx)


@router.get("/bills/pdf")
def bill_register_pdf(
    q: str = Query(default=""),
    status_filter: str = Query(default="all"),
    supplier_id: str = Query(default=""),
    date_from: str = Query(default=""),
    date_to: str = Query(default=""),
    month: str = Query(default=""),
    min_total: str = Query(default=""),
    max_total: str = Query(default=""),
    paper_file_no: str = Query(default=""),
    group_by: str = Query(default="none"),
    sort_by: str = Query(default="date_desc"),
    preset: str = Query(default=""),
    period: str = Query(default=""),
    date_field: str = Query(default="entered"),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard

    reg, res, _ = _resolve_register_query(
        db,
        q=q,
        status_filter=status_filter,
        supplier_id=supplier_id,
        date_from=date_from,
        date_to=date_to,
        month=month,
        min_total=min_total,
        max_total=max_total,
        paper_file_no=paper_file_no,
        group_by=group_by,
        sort_by=sort_by,
        preset=preset,
        period=period,
        date_field=date_field,
    )
    parts: list[str] = []
    if res["date_from"] or res["date_to"]:
        parts.append(f"Dates: {res['date_from'] or 'Start'} to {res['date_to'] or 'Today'}")
    elif res["month"]:
        parts.append(f"Month: {res['month']}")
    if res["supplier_id"]:
        sup_obj = next((s for s in list_suppliers(db) if s.id == res["supplier_id"]), None)
        if sup_obj:
            parts.append(f"Supplier: {sup_obj.name}")
    if res["status_filter"] != "all":
        parts.append(f"Status: {res['status_filter']}")
    if res["q"]:
        parts.append(f"Search: {res['q']}")
    parts.append(f"Sort: {res['sort_by']}")
    pdf_bytes = render_bill_register_pdf_bytes(
        reg,
        filters_desc=" | ".join(parts),
        shop_name=get_shop_name(db),
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="pharmabill-register.pdf"'},
    )
