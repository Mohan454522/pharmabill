"""Suppliers: the list, one supplier's ledger, add and edit, use an advance, statement (page and PDF)."""

from __future__ import annotations

from urllib.parse import quote_plus, urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.bank.service import list_bank_accounts
from app.bills.models import Bill
from app.core.db import get_db
from app.core.errors import InputError
from app.core.i18n import t
from app.core.ids import today_iso
from app.core.money import parse_rupees_to_minor
from app.core.periods import resolve_period_choice
from app.payments.credit_notes import list_supplier_credit_notes
from app.payments.service import apply_on_account_credit, list_supplier_payments
from app.payments.settlement import (
    get_bill_settlement_map,
    get_supplier_balance_summary,
)
from app.people.service import get_shop_name
from app.reports.service import build_dues_aging_report
from app.suppliers.service import (
    create_supplier,
    format_aliases_csv,
    get_supplier,
    list_suppliers,
    parse_aliases_csv,
    update_supplier,
)
from app.suppliers.statement import build_supplier_statement, render_statement_pdf_bytes
from app.web.deps import (
    banner_message,
    build_base_context,
    extract_device_label,
    get_current_staff,
    guard_staff,
    rupees,
    templates,
)


router = APIRouter()


def _parse_days(raw: str) -> int | None:
    """Credit days from a form box: junk means 0, never a 422 error page; blank gives None (keep/default)."""
    raw = (raw or "").strip()
    if not raw:
        return None
    return max(0, int(raw)) if raw.isdigit() else 0


SUPPLIER_TABS = ("bills", "payments", "credit_notes")


def _alloc_parts(allocs, bill_no_by_id: dict[str, str]) -> list[tuple[str, int]]:
    """Where a payment or credit note went: [(label, amount_minor)] for chips like "INV-12 ₹500.00"."""
    return [
        (
            t("suppliers.alloc_opening") if a.target == "opening"
            else t("suppliers.alloc_advance") if a.target == "on_account"
            else bill_no_by_id.get(a.bill_id or "", t("suppliers.alloc_bill")),
            int(a.amount_minor),
        )
        for a in allocs
    ]


@router.get("/suppliers", response_class=HTMLResponse)
def suppliers_page(
    request: Request,
    supplier_id: str | None = Query(default=None),
    tab: str = Query(default="bills"),
    q: str = Query(default=""),
    status_filter: str = Query(default="all"),
    min_amount: str = Query(default=""),
    sort_by: str = Query(default="pending_desc"),
    banner: str | None = None,
    moved_minor: int = Query(default=0, ge=0),
    error: str | None = None,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """No supplier chosen: all suppliers, or who to pay and how late. One chosen: its ledger (supplier_detail.html)."""
    guard = guard_staff(db, staff)
    if guard:
        return guard

    banner_text = banner_message(banner)
    if moved_minor > 0:
        banner_text = t("suppliers.moved_opening_banner", amount=rupees(moved_minor))

    ctx = build_base_context(request, db, staff)
    ctx.update({"banner": banner_text, "error": error})
    sup = get_supplier(db, supplier_id) if supplier_id else None
    if sup is None:
        params = {"q": q.strip(), "min_amount": min_amount.strip(), "sort_by": sort_by}
        try:
            min_minor = parse_rupees_to_minor(min_amount)
        except InputError as exc:
            min_minor, ctx["error"] = None, str(exc)
        data = build_dues_aging_report(db, status_filter=status_filter or "all", min_amount_minor=min_minor, query=q, sort_by=sort_by)
        suppliers = list_suppliers(db)
        ctx.update(
            {
                "data": data,
                "params": params,
                "export_qs": urlencode({"report": "dues", "status_filter": data["status_filter"], **{k: v for k, v in params.items() if v}}),
                "suppliers_count": len(suppliers),
                "aliases_by_supplier_id": {s.id: format_aliases_csv(s.aliases_json) for s in suppliers},
                "default_opening_date": today_iso(),
            }
        )
        return templates.TemplateResponse(request=request, name="suppliers_list.html", context=ctx)

    summary = get_supplier_balance_summary(db, sup.id)
    bills = list(
        db.scalars(
            select(Bill)
            .where(Bill.supplier_id == sup.id, Bill.status != "void")
            .order_by(
                func.coalesce(Bill.bill_date, func.substr(Bill.created_at, 1, 10)).desc(),
                Bill.created_at.desc(),
            )
        ).all()
    )
    smap = get_bill_settlement_map(db, supplier_id=sup.id)
    bill_no_by_id = {b.id: (b.bill_no or b.id[:8]) for b in bills}
    bills_rows = [{"bill": b, "settlement": smap.get(b.id)} for b in bills]
    # Unpaid first (stable sort keeps newest first inside each group).
    bills_rows.sort(key=lambda r: not (r["settlement"] and r["settlement"].pending_minor > 0))
    payments_rows = [
        {"payment": pay, "allocs": _alloc_parts(allocs, bill_no_by_id)} for pay, allocs in list_supplier_payments(db, sup.id)
    ]
    credit_notes_rows = [
        {"credit_note": cn, "allocs": _alloc_parts(allocs, bill_no_by_id)}
        for cn, allocs in list_supplier_credit_notes(db, sup.id)
    ]
    ctx.update(
        {
            "selected": summary,
            "selected_aliases_csv": format_aliases_csv(sup.aliases_json),
            "has_open_items": bool(summary.opening_pending_minor > 0 or summary.unpaid_bill_count > 0),
            "tab": tab if tab in SUPPLIER_TABS else "bills",
            "bills_rows": bills_rows,
            "payments_rows": payments_rows,
            "credit_notes_rows": credit_notes_rows,
            "bank_name_by_id": {b.id: b.name for b in list_bank_accounts(db)},
            "default_opening_date": today_iso(),
        }
    )
    return templates.TemplateResponse(request=request, name="supplier_detail.html", context=ctx)


@router.post("/suppliers")
def create_supplier_route(
    request: Request,
    name: str = Form(...),
    gstin: str | None = Form(default=None),
    phone: str | None = Form(default=None),
    email: str | None = Form(default=None),
    address: str | None = Form(default=None),
    licence_no: str | None = Form(default=None),
    credit_days: str = Form(default=""),
    opening_balance_rupees: str | None = Form(default=None),
    opening_balance_date: str | None = Form(default=None),
    aliases: str | None = Form(default=None),
    notes: str | None = Form(default=None),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    try:
        # Opening balances are the owner's to set (decision in docs/screens.md 3.1).
        ob_minor = parse_rupees_to_minor(opening_balance_rupees) or 0  # staff: pin_middleware refuses a non-zero one
        sup = create_supplier(
            db,
            name=name,
            gstin=gstin,
            phone=phone,
            email=email,
            address=address,
            licence_no=licence_no,
            credit_days=_parse_days(credit_days),
            opening_balance_minor=ob_minor,
            opening_balance_date=opening_balance_date or today_iso(),
            aliases=parse_aliases_csv(aliases) if aliases else None,
            notes=notes,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except (ValueError, InputError) as exc:
        db.rollback()
        return RedirectResponse(
            url=f"/suppliers?error={quote_plus(str(exc))}",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    return RedirectResponse(url=f"/suppliers?supplier_id={sup.id}&banner=created", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/suppliers/{supplier_id}/edit")
def edit_supplier_route(
    supplier_id: str,
    request: Request,
    name: str = Form(...),
    gstin: str | None = Form(default=None),
    phone: str | None = Form(default=None),
    email: str | None = Form(default=None),
    address: str | None = Form(default=None),
    licence_no: str | None = Form(default=None),
    credit_days: str = Form(default=""),
    opening_balance_rupees: str | None = Form(default=None),
    opening_balance_date: str | None = Form(default=None),
    aliases: str | None = Form(default=None),
    notes: str | None = Form(default=None),
    expected_version: int | None = Form(default=None),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    try:
        ob_minor = parse_rupees_to_minor(opening_balance_rupees)
        sup = update_supplier(
            db,
            supplier_id=supplier_id,
            name=name,
            gstin=gstin,
            phone=phone,
            email=email,
            address=address,
            licence_no=licence_no,
            credit_days=_parse_days(credit_days),
            opening_balance_minor=ob_minor,
            opening_balance_date=opening_balance_date or "",
            aliases=parse_aliases_csv(aliases) if aliases is not None else None,
            notes=notes,
            expected_version=expected_version,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        moved = int(getattr(sup, "_rebalanced_on_account_minor", 0))
        db.commit()
    except (ValueError, InputError) as exc:
        db.rollback()
        return RedirectResponse(
            url=f"/suppliers?supplier_id={supplier_id}&error={quote_plus(str(exc))}",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    extra = f"&moved_minor={moved}" if moved > 0 else ""
    return RedirectResponse(
        url=f"/suppliers?supplier_id={sup.id}&banner=updated{extra}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/suppliers/{supplier_id}/apply-credit")
def apply_supplier_credit_route(
    supplier_id: str,
    request: Request,
    bill_id: str | None = Form(default=None),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    try:
        apply_on_account_credit(
            db,
            supplier_id=supplier_id,
            bill_id=bill_id.strip() if bill_id and bill_id.strip() else None,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except (ValueError, InputError) as exc:
        db.rollback()
        return RedirectResponse(
            url=f"/suppliers?supplier_id={supplier_id}&error={quote_plus(str(exc))}",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    return RedirectResponse(
        url=f"/suppliers?supplier_id={supplier_id}&banner=credit_applied",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/suppliers/{supplier_id}/statement", response_class=HTMLResponse)
def supplier_statement_page(
    supplier_id: str,
    request: Request,
    period: str = Query(default=""),
    preset: str = Query(default=""),
    date_from: str = Query(default=""),
    date_to: str = Query(default=""),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    sup = get_supplier(db, supplier_id)
    if sup is None:
        raise HTTPException(status_code=404, detail=t("errors.supplier_not_found"))

    error: str | None = None
    active = ""
    try:
        date_from, date_to, active = resolve_period_choice(period, preset, date_from, date_to, default="all")
        statement = build_supplier_statement(
            db, supplier_id=supplier_id, date_from=date_from or None, date_to=date_to or None
        )
    except (ValueError, InputError) as exc:
        error = str(exc)
        date_from = date_to = ""
        statement = build_supplier_statement(db, supplier_id=supplier_id)

    ctx = build_base_context(request, db, staff)
    ctx.update({"statement": statement, "preset": active, "date_from": date_from, "date_to": date_to, "error": error})
    return templates.TemplateResponse(request=request, name="supplier_statement.html", context=ctx)


@router.get("/suppliers/{supplier_id}/statement.pdf")
def supplier_statement_pdf(
    supplier_id: str,
    date_from: str = Query(default=""),
    date_to: str = Query(default=""),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    if not staff:
        raise HTTPException(status_code=403, detail="Staff selection required.")
    sup = get_supplier(db, supplier_id)
    if sup is None:
        raise HTTPException(status_code=404, detail=t("errors.supplier_not_found"))

    statement = build_supplier_statement(
        db, supplier_id=supplier_id, date_from=date_from or None, date_to=date_to or None
    )
    pdf_bytes = render_statement_pdf_bytes(statement, shop_name=get_shop_name(db))
    safe_name = "".join(ch if ch.isalnum() else "_" for ch in sup.name)[:30]
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="statement_{safe_name}.pdf"'},
    )
