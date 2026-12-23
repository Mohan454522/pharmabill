"""All bills (register and its PDF), and medicines."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.bills.drafts import find_already_entered
from app.bills.medicines import (
    SameMedicineError,
    answer_mrp,
    change_mrp,
    dataset_csv,
    hidden_medicines,
    medicine_list,
    mrp_questions,
    rename_medicine,
    set_medicine_hidden,
)
from app.bills.register import render_bill_register_pdf_bytes, search_bill_register
from app.core.db import get_db
from app.core.errors import InputError
from app.core.ids import local_date_of, today_iso
from app.core.money import parse_rupees_to_minor
from app.core.periods import resolve_period_choice
from app.people.service import get_shop_name
from app.suppliers.service import list_suppliers
from app.web.deps import banner_message, build_base_context, extract_device_label, get_current_staff, guard_staff, templates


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


@router.get("/batch-search")
def old_batch_search(q: str = Query(default="")) -> Response:
    """Old bookmarks: Medicines finds batch numbers too."""
    return RedirectResponse(url="/medicines?" + urlencode({"q": q}), status_code=301)


@router.get("/medicines", response_class=HTMLResponse)
def medicines_page(
    request: Request,
    q: str = Query(default=""),
    by: str = Query(default="all"),
    banner: str | None = Query(default=None),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """Every medicine on confirmed bills, found by name or batch no.; open one to see each purchase."""
    guard = guard_staff(db, staff)
    if guard:
        return guard
    return _medicines_page(request, db, staff, q.strip(), by=by, banner=banner_message(banner))


def _medicines_page(request: Request, db: Session, staff, query: str, *, by: str = "all", status_code: int = 200, **extra) -> Response:
    medicines, found = medicine_list(db, query, by)
    ctx = build_base_context(request, db, staff)
    ctx.update({"query": query, "by": by, "medicines": medicines, "found": found, "hidden": hidden_medicines(db), "questions": mrp_questions(db), **extra})
    return templates.TemplateResponse(request=request, name="medicines.html", context=ctx, status_code=status_code)


@router.get("/medicines/export.csv")
def medicines_export(db: Session = Depends(get_db), staff=Depends(get_current_staff)) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    return Response(
        content=dataset_csv(db),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="medicine-prices-{today_iso()}.csv"'},
    )


@router.post("/medicines/mrp/{price_id}")
def medicine_mrp_answer(
    price_id: str,
    request: Request,
    update_list: bool = Form(...),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    try:
        answer_mrp(db, price_id=price_id, update_list=update_list, staff_id=staff.id, device_label=extract_device_label(request))
    except InputError as exc:
        db.rollback()
        return _medicines_page(request, db, staff, "", status_code=400, error=str(exc))
    db.commit()
    return RedirectResponse(url="/medicines?banner=" + ("medicine_saved" if update_list else "medicine_mrp_kept"), status_code=303)


@router.post("/medicines/{medicine_id}/name")
def medicine_rename(
    medicine_id: str,
    request: Request,
    name: str = Form(default=""),
    mrp: str = Form(default=""),
    join: bool = Form(default=False),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    try:
        med = rename_medicine(db, medicine_id=medicine_id, name=name, join=join, staff_id=staff.id,
                              device_label=extract_device_label(request))
        mrp_minor = parse_rupees_to_minor(mrp)
        if mrp_minor is not None and mrp_minor != med.mrp_minor:
            change_mrp(db, medicine_id=med.id, mrp_minor=mrp_minor, staff_id=staff.id, device_label=extract_device_label(request))
    except SameMedicineError as exc:  # ask first: joining cannot be undone on the screen
        return _medicines_page(request, db, staff, name.strip(), status_code=409,
                               join={"id": medicine_id, "name": name, "med": exc.med, "other": exc.other})
    except InputError as exc:
        db.rollback()
        return _medicines_page(request, db, staff, "", status_code=400, error=str(exc))
    db.commit()
    return RedirectResponse(url="/medicines?" + urlencode({"q": med.name, "banner": "medicine_saved"}), status_code=303)


@router.post("/medicines/{medicine_id}/remove-mrp")
def medicine_remove_mrp(
    medicine_id: str,
    request: Request,
    mrp_minor: int = Form(...),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    try:
        med = change_mrp(db, medicine_id=medicine_id, mrp_minor=mrp_minor, remove=True, staff_id=staff.id,
                         device_label=extract_device_label(request))
    except InputError as exc:
        db.rollback()
        return _medicines_page(request, db, staff, "", status_code=400, error=str(exc))
    db.commit()
    return RedirectResponse(url="/medicines?" + urlencode({"q": med.name, "banner": "medicine_saved"}), status_code=303)


@router.post("/medicines/{medicine_id}/hidden")
def medicine_hidden(
    medicine_id: str,
    request: Request,
    hidden: bool = Form(...),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    try:
        set_medicine_hidden(db, medicine_id=medicine_id, hidden=hidden, staff_id=staff.id,
                            device_label=extract_device_label(request))
    except InputError as exc:
        db.rollback()
        return _medicines_page(request, db, staff, "", status_code=400, error=str(exc))
    db.commit()
    return RedirectResponse(url="/medicines?banner=" + ("medicine_hidden" if hidden else "medicine_saved"), status_code=303)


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
