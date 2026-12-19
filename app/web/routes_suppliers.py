"""Slice 2 Suppliers, Record Payment, Payment Allocations, Credit Notes, and Statement routes."""

from __future__ import annotations

from urllib.parse import quote_plus

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.capture.image_ops import UnsupportedFileError
from app.core.db import get_db
from app.core.i18n import t
from app.core.ids import new_id, today_iso
from app.ledger.bank_service import (
    get_default_bank_account,
    list_bank_accounts,
    match_bank_account_hint,
)
from app.ledger.ledger_service import (
    BillValidationError,
    VersionConflictError,
    apply_on_account_credit,
    build_supplier_statement,
    create_credit_note,
    format_minor_rupees,
    get_bill_settlement_map,
    get_payment,
    get_payment_modes,
    get_supplier_balance_summary,
    list_open_items_for_supplier,
    list_payment_allocations,
    list_supplier_balance_summaries,
    list_supplier_credit_notes,
    list_supplier_payments,
    parse_rupees_to_minor,
    propose_oldest_first_allocations,
    rebalance_supplier_opening_allocations,
    record_payment,
    render_statement_pdf_bytes,
    update_payment_allocations,
    void_credit_note,
    void_payment,
)
from app.ledger.models import Bill
from app.ledger.settings_service import get_shop_name
from app.ledger.reports_service import build_dues_aging_report
from app.ledger.supplier_service import (
    add_supplier_alias,
    create_supplier,
    format_aliases_csv,
    get_supplier,
    match_supplier,
    parse_aliases_csv,
    update_supplier,
)
from app.web.deps import (
    build_base_context,
    extract_device_label,
    get_current_staff,
    guard_staff,
    store_and_read_proof_file,
    store_optional_proof_upload,
    templates,
)

router = APIRouter()


def _parse_manual_allocations_from_form(form_data) -> list[dict[str, object]]:
    allocs: list[dict[str, object]] = []
    open_val = parse_rupees_to_minor(str(form_data.get("opening_alloc_rupees") or ""))
    if open_val and open_val > 0:
        allocs.append({"target": "opening", "bill_id": None, "amount_minor": open_val})
    for key, val in form_data.items():
        if key.startswith("bill_alloc_") and str(val).strip():
            bid = key[len("bill_alloc_") :]
            amt = parse_rupees_to_minor(str(val))
            if amt and amt > 0:
                allocs.append({"target": "bill", "bill_id": bid, "amount_minor": amt})
    return allocs



def _parse_days(raw: str, *, blank: int | None = 0) -> int | None:
    """Credit days from a form box: junk means 0, never a 422 error page; blank gives `blank`."""
    raw = (raw or "").strip()
    if not raw:
        return blank
    return max(0, int(raw)) if raw.isdigit() else 0

@router.get("/suppliers", response_class=HTMLResponse)
def suppliers_page(
    request: Request,
    supplier_id: str | None = Query(default=None),
    banner: str | None = None,
    moved_minor: int = Query(default=0, ge=0),
    error: str | None = None,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard

    summaries = list_supplier_balance_summaries(db)
    # No supplier chosen: the page is the table of all suppliers (pending, overdue). One chosen: its ledger.
    selected_summary = next((s for s in summaries if s.supplier.id == supplier_id), None) if supplier_id else None
    overdue_by_id = (
        {r["supplier"].id: r["overdue_minor"] for r in build_dues_aging_report(db, status_filter="all")["rows"]}
        if selected_summary is None
        else {}
    )

    bills_rows: list[dict[str, object]] = []
    payments_rows: list[dict[str, object]] = []
    credit_notes_rows: list[dict[str, object]] = []

    if selected_summary is not None:
        sel_id = selected_summary.supplier.id
        bills = list(
            db.scalars(
                select(Bill)
                .where(Bill.supplier_id == sel_id, Bill.status != "void")
                .order_by(
                    func.coalesce(Bill.bill_date, func.substr(Bill.created_at, 1, 10)).desc(),
                    Bill.created_at.desc(),
                )
            ).all()
        )
        smap = get_bill_settlement_map(db, supplier_id=sel_id)
        bill_no_by_id = {b.id: (b.bill_no or b.id[:8]) for b in bills}
        bills_rows = [{"bill": b, "settlement": smap.get(b.id)} for b in bills]

        for pay, allocs in list_supplier_payments(db, sel_id):
            alloc_labels = []
            for a in allocs:
                if a.target == "opening":
                    alloc_labels.append(f"Opening: ₹{format_minor_rupees(a.amount_minor)}")
                elif a.target == "on_account":
                    alloc_labels.append(f"On-Account: ₹{format_minor_rupees(a.amount_minor)}")
                else:
                    lbl = bill_no_by_id.get(a.bill_id or "", "Bill")
                    alloc_labels.append(f"{lbl}: ₹{format_minor_rupees(a.amount_minor)}")
            payments_rows.append({"payment": pay, "alloc_labels": alloc_labels})

        for cn, allocs in list_supplier_credit_notes(db, sel_id):
            alloc_labels = []
            for a in allocs:
                if a.target == "opening":
                    alloc_labels.append(f"Opening: ₹{format_minor_rupees(a.amount_minor)}")
                elif a.target == "on_account":
                    alloc_labels.append(f"On-Account: ₹{format_minor_rupees(a.amount_minor)}")
                else:
                    lbl = bill_no_by_id.get(a.bill_id or "", "Bill")
                    alloc_labels.append(f"{lbl}: ₹{format_minor_rupees(a.amount_minor)}")
            credit_notes_rows.append({"credit_note": cn, "alloc_labels": alloc_labels})

    banner_map = {
        "created": t("suppliers.saved_supplier_banner"),
        "updated": t("suppliers.saved_supplier_banner"),
        "payment_saved": t("suppliers.saved_payment_banner"),
        "split_saved": t("suppliers.saved_split_banner"),
        "payment_voided": t("suppliers.voided_payment_banner"),
        "cn_saved": t("suppliers.saved_cn_banner"),
        "cn_voided": t("suppliers.voided_cn_banner"),
        "credit_applied": t("suppliers.credit_applied_banner"),
    }
    banner_text = banner_map.get(banner or "")
    if moved_minor > 0:
        moved_msg = t("suppliers.moved_opening_banner", amount=format_minor_rupees(moved_minor))
        banner_text = moved_msg

    bank_name_by_id = {b.id: b.name for b in list_bank_accounts(db)}
    aliases_by_supplier_id = {
        s.supplier.id: format_aliases_csv(s.supplier.aliases_json) for s in summaries
    }
    selected_aliases_csv = aliases_by_supplier_id.get(selected_summary.supplier.id, "") if selected_summary else ""
    has_open_items = (
        bool(selected_summary.opening_pending_minor > 0 or selected_summary.unpaid_bill_count > 0)
        if selected_summary
        else False
    )

    ctx = build_base_context(request, db, staff)
    ctx.update(
        {
            "summaries": summaries,
            "overdue_by_id": overdue_by_id,
            "aliases_by_supplier_id": aliases_by_supplier_id,
            "selected": selected_summary,
            "selected_aliases_csv": selected_aliases_csv,
            "has_open_items": has_open_items,
            "bank_name_by_id": bank_name_by_id,
            "default_opening_date": today_iso(),
            "bills_rows": bills_rows,
            "payments_rows": payments_rows,
            "credit_notes_rows": credit_notes_rows,
            "banner": banner_text,
            "error": error,
        }
    )
    return templates.TemplateResponse(request=request, name="suppliers.html", context=ctx)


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
        ob_minor = parse_rupees_to_minor(opening_balance_rupees) or 0
        sup = create_supplier(
            db,
            name=name,
            gstin=gstin,
            phone=phone,
            email=email,
            address=address,
            licence_no=licence_no,
            credit_days=_parse_days(credit_days, blank=None),
            opening_balance_minor=ob_minor,
            opening_balance_date=opening_balance_date or today_iso(),
            aliases=parse_aliases_csv(aliases) if aliases else None,
            notes=notes,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except (ValueError, BillValidationError) as exc:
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
            opening_balance_minor=0 if ob_minor is None else ob_minor,
            opening_balance_date=opening_balance_date or "",
            aliases=parse_aliases_csv(aliases) if aliases is not None else None,
            notes=notes,
            expected_version=expected_version,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        moved = rebalance_supplier_opening_allocations(
            db,
            supplier_id=sup.id,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except (ValueError, BillValidationError) as exc:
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
    except (ValueError, BillValidationError) as exc:
        db.rollback()
        return RedirectResponse(
            url=f"/suppliers?supplier_id={supplier_id}&error={quote_plus(str(exc))}",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    return RedirectResponse(
        url=f"/suppliers?supplier_id={supplier_id}&banner=credit_applied",
        status_code=status.HTTP_303_SEE_OTHER,
    )


def _build_payment_form_context(
    request: Request,
    db: Session,
    staff,
    sup=None,
    *,
    bill_id: str | None = None,
    error: str | None = None,
    banner: str | None = None,
    default_date: str | None = None,
    default_amount: str = "",
    default_adjustment: str = "0.00",
    default_mode: str = "",
    default_reference: str = "",
    default_bank_id: str | None = None,
    proof_document_id: str = "",
    proof_preview_url: str = "",
    detected_payee: str = "",
    edit_payment=None,
) -> dict[str, object]:
    excl_id = edit_payment.id if edit_payment else None
    all_summaries = list_supplier_balance_summaries(db)
    supplier_picker_items = [
        {
            "id": item.supplier.id,
            "name": item.supplier.name,
            "gstin": item.supplier.gstin or "",
            "aliases": format_aliases_csv(item.supplier.aliases_json),
            "pending_minor": item.pending_minor,
            "on_account_minor": item.on_account_minor,
            "unpaid_bill_count": item.unpaid_bill_count,
        }
        for item in all_summaries
    ]

    summary = get_supplier_balance_summary(db, sup.id) if sup is not None else None
    opening_pending, open_bills = (
        list_open_items_for_supplier(db, supplier_id=sup.id, exclude_payment_id=excl_id)
        if sup is not None
        else (0, [])
    )
    latest_bill_id = ""
    if open_bills:
        latest_bill_id = max(
            open_bills,
            key=lambda pair: (pair[0].bill_date or pair[0].created_at[:10], pair[0].created_at, pair[0].id),
        )[0].id

    preselect_bill = next((b for b, _ in open_bills if b.id == bill_id), None) if bill_id else None
    eff_amt = default_amount
    if not eff_amt and preselect_bill is not None:
        st = next(s for b, s in open_bills if b.id == preselect_bill.id)
        eff_amt = format_minor_rupees(st.pending_minor)

    bank_accounts = list_bank_accounts(db)
    def_bank = get_default_bank_account(db)
    eff_bank_id = default_bank_id if default_bank_id is not None else (def_bank.id if def_bank else "")

    existing_open_alloc = 0
    existing_bill_allocs: dict[str, int] = {}
    if edit_payment is not None:
        existing_allocs = list_payment_allocations(db, edit_payment.id)
        existing_open_alloc = sum(a.amount_minor for a in existing_allocs if a.target == "opening")
        existing_bill_allocs = {
            a.bill_id: a.amount_minor for a in existing_allocs if a.target == "bill" and a.bill_id
        }

    suggest_alias = False
    if detected_payee:
        if sup is not None:
            known = {sup.name.lower()} | {a.lower() for a in parse_aliases_csv(format_aliases_csv(sup.aliases_json))}
            suggest_alias = detected_payee.strip().lower() not in known
        else:
            suggest_alias = True

    ctx = build_base_context(request, db, staff)
    ctx.update(
        {
            "supplier": sup,
            "supplier_picker_items": supplier_picker_items,
            "summary": summary,
            "opening_pending": opening_pending,
            "open_bills": open_bills,
            "latest_bill_id": latest_bill_id,
            "modes": get_payment_modes(db),
            "bank_accounts": bank_accounts,
            "default_bank_id": eff_bank_id,
            "default_date": default_date or today_iso(),
            "request_id": "" if edit_payment else new_id(),
            "preselect_bill_id": bill_id or "",
            "default_amount": eff_amt,
            "default_adjustment": default_adjustment,
            "default_mode": default_mode,
            "default_reference": default_reference,
            "proof_document_id": proof_document_id,
            "proof_preview_url": proof_preview_url,
            "detected_payee": detected_payee,
            "suggest_alias": suggest_alias,
            "edit_payment": edit_payment,
            "existing_open_alloc": existing_open_alloc,
            "existing_bill_allocs": existing_bill_allocs,
            "error": error,
            "banner": banner,
        }
    )
    return ctx


@router.get("/api/suppliers/{supplier_id}/open-items")
def supplier_open_items_json(
    supplier_id: str,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> JSONResponse:
    """Return supplier balance summary and open unpaid items for the unified Make Payment screen."""
    if not staff:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    sup = get_supplier(db, supplier_id)
    if sup is None:
        return JSONResponse({"error": "Supplier not found."}, status_code=404)
    summary = get_supplier_balance_summary(db, supplier_id)
    opening_pending, open_bills = list_open_items_for_supplier(db, supplier_id=supplier_id)
    latest_bill_id = ""
    if open_bills:
        latest_bill_id = max(
            open_bills,
            key=lambda pair: (pair[0].bill_date or pair[0].created_at[:10], pair[0].created_at, pair[0].id),
        )[0].id
    return JSONResponse(
        {
            "supplier": {
                "id": sup.id,
                "name": sup.name,
                "gstin": sup.gstin or "",
                "aliases": format_aliases_csv(sup.aliases_json),
                "opening_balance_date": sup.opening_balance_date or "",
            },
            "summary": {
                "pending_minor": summary.pending_minor,
                "on_account_minor": summary.on_account_minor,
                "opening_pending_minor": opening_pending,
                "unpaid_bill_count": summary.unpaid_bill_count,
            },
            "latest_bill_id": latest_bill_id,
            "open_bills": [
                {
                    "id": b.id,
                    "bill_no": b.bill_no or b.id[:8],
                    "bill_date": b.bill_date or "-",
                    "due_date": st.effective_due_date or "",
                    "total_minor": int(b.total_minor or 0),
                    "pending_minor": st.pending_minor,
                }
                for b, st in open_bills
            ],
        }
    )


@router.get("/payments/new", response_class=HTMLResponse)
def unified_payment_form(
    request: Request,
    supplier_id: str | None = Query(default=None),
    bill_id: str | None = Query(default=None),
    error: str | None = None,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """Unified Make Payment entry: accepts optional supplier_id and/or bill_id, or lets user search."""
    guard = guard_staff(db, staff)
    if guard:
        return guard
    eff_sup_id = supplier_id.strip() if supplier_id and supplier_id.strip() else None
    eff_bill_id = bill_id.strip() if bill_id and bill_id.strip() else None
    if eff_bill_id and not eff_sup_id:
        bill_obj = db.get(Bill, eff_bill_id)
        if bill_obj and bill_obj.supplier_id:
            eff_sup_id = bill_obj.supplier_id
    sup = get_supplier(db, eff_sup_id) if eff_sup_id else None
    ctx = _build_payment_form_context(request, db, staff, sup, bill_id=eff_bill_id, error=error)
    return templates.TemplateResponse(request=request, name="payment_form.html", context=ctx)


@router.get("/suppliers/{supplier_id}/pay", response_class=HTMLResponse)
def record_payment_form(
    supplier_id: str,
    request: Request,
    bill_id: str | None = Query(default=None),
    error: str | None = None,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    sup = get_supplier(db, supplier_id)
    if sup is None:
        raise HTTPException(status_code=404, detail=t("errors.supplier_not_found"))

    ctx = _build_payment_form_context(request, db, staff, sup, bill_id=bill_id, error=error)
    return templates.TemplateResponse(request=request, name="payment_form.html", context=ctx)


@router.post("/suppliers/{supplier_id}/pay/read-proof", response_class=HTMLResponse)
async def read_payment_proof_route(
    supplier_id: str,
    request: Request,
    proof_file: UploadFile = File(...),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    sup = get_supplier(db, supplier_id)
    if sup is None:
        raise HTTPException(status_code=404, detail=t("errors.supplier_not_found"))

    try:
        doc, parsed = await store_and_read_proof_file(db, proof_file)
        db.commit()
    except (UnsupportedFileError, ValueError) as exc:
        db.rollback()
        return RedirectResponse(
            url=f"/payments/new?supplier_id={supplier_id}&error={quote_plus(str(exc))}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    matched_bank = match_bank_account_hint(
        db,
        bank_name_hint=parsed.bank_name_hint,
        account_number_hint=parsed.account_number_hint,
    )
    ctx = _build_payment_form_context(
        request,
        db,
        staff,
        sup,
        banner=t("suppliers.proof_read_banner"),
        default_date=parsed.tx_date or today_iso(),
        default_amount=format_minor_rupees(parsed.amount_minor) if parsed.amount_minor else "",
        default_mode=parsed.suggested_mode or "UPI",
        default_reference=parsed.reference or "",
        default_bank_id=matched_bank.id if matched_bank else "",
        proof_document_id=doc.id,
        proof_preview_url=f"/documents/{doc.id}/preview?page=1",
        detected_payee=parsed.payee_name or "",
    )
    return templates.TemplateResponse(request=request, name="payment_form.html", context=ctx)


@router.post("/payments/new-from-proof", response_class=HTMLResponse)
async def new_payment_from_proof_route(
    request: Request,
    proof_file: UploadFile = File(...),
    fallback_supplier_id: str | None = Form(default=None),
    bill_id: str | None = Form(default=None),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """Read an uploaded GPay/Cheque image, match Payee Alias -> Supplier if possible, and open unified Make Payment."""
    guard = guard_staff(db, staff)
    if guard:
        return guard
    try:
        doc, parsed = await store_and_read_proof_file(db, proof_file)
        db.commit()
    except (UnsupportedFileError, ValueError) as exc:
        db.rollback()
        return RedirectResponse(url=f"/payments/new?error={quote_plus(str(exc))}", status_code=status.HTTP_303_SEE_OTHER)

    sup, _score = match_supplier(db, gstin=None, name=parsed.payee_name)
    if sup is None and fallback_supplier_id and fallback_supplier_id.strip():
        sup = get_supplier(db, fallback_supplier_id.strip())

    matched_bank = match_bank_account_hint(
        db,
        bank_name_hint=parsed.bank_name_hint,
        account_number_hint=parsed.account_number_hint,
    )
    banner_msg = t("suppliers.proof_read_banner")
    if sup is None:
        banner_msg = (
            f"Proof read ({parsed.payee_name}). Pick or type the supplier below — your amount, date & UTR stay filled."
            if parsed.payee_name
            else "Proof read cleanly. Pick or type the supplier below to complete saving."
        )

    ctx = _build_payment_form_context(
        request,
        db,
        staff,
        sup,
        bill_id=bill_id or None,
        banner=banner_msg,
        default_date=parsed.tx_date or today_iso(),
        default_amount=format_minor_rupees(parsed.amount_minor) if parsed.amount_minor else "",
        default_mode=parsed.suggested_mode or "UPI",
        default_reference=parsed.reference or "",
        default_bank_id=matched_bank.id if matched_bank else "",
        proof_document_id=doc.id,
        proof_preview_url=f"/documents/{doc.id}/preview?page=1",
        detected_payee=parsed.payee_name or "",
    )
    return templates.TemplateResponse(request=request, name="payment_form.html", context=ctx)


async def _handle_payment_submit(
    db: Session,
    request: Request,
    staff,
    supplier_id: str,
    form,
    *,
    error_url: str,
) -> Response:
    if not supplier_id:
        return RedirectResponse(
            url=f"/payments/new?error={quote_plus('Please choose a supplier before saving the payment.')}",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    sup = get_supplier(db, supplier_id)
    if sup is None:
        raise HTTPException(status_code=404, detail=t("errors.supplier_not_found"))

    payment_date = str(form.get("payment_date") or today_iso())
    mode = str(form.get("mode") or "")
    reference = str(form.get("reference") or "")
    notes = str(form.get("notes") or "")
    split_mode = str(form.get("split_mode") or "auto")
    request_id = str(form.get("request_id") or "")
    bank_account_id = str(form.get("bank_account_id") or "").strip() or None
    proof_doc_id = str(form.get("proof_document_id") or "").strip() or None
    save_alias = str(form.get("save_payee_alias") or "") in {"1", "true", "on"}
    alias_val = str(form.get("payee_alias_value") or "").strip()

    try:
        amount_minor = parse_rupees_to_minor(str(form.get("amount_rupees") or "")) or 0
        adj_minor = parse_rupees_to_minor(str(form.get("adjustment_rupees") or "")) or 0
        proof_doc_id = await store_optional_proof_upload(db, form, "proof_file", existing_doc_id=proof_doc_id)

        allocs = None if split_mode == "auto" else _parse_manual_allocations_from_form(form)
        record_payment(
            db,
            supplier_id=supplier_id,
            payment_date=payment_date,
            amount_minor=amount_minor,
            adjustment_minor=adj_minor,
            mode=mode,
            bank_account_id=bank_account_id,
            document_id=proof_doc_id,
            reference=reference,
            notes=notes,
            allocations=allocs,
            request_id=request_id or None,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        if save_alias and alias_val:
            add_supplier_alias(
                db,
                supplier_id=supplier_id,
                alias=alias_val,
                staff_id=staff.id,
                device_label=extract_device_label(request),
            )
        db.commit()
    except (UnsupportedFileError, ValueError, BillValidationError) as exc:
        db.rollback()
        return RedirectResponse(
            url=f"{error_url}{'&' if '?' in error_url else '?'}error={quote_plus(str(exc))}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    return RedirectResponse(
        url=f"/suppliers?supplier_id={supplier_id}&banner=payment_saved",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/payments/new", response_class=HTMLResponse)
async def unified_payment_submit(
    request: Request,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    form = await request.form()
    supplier_id = str(form.get("supplier_id") or "").strip()
    err_target = f"/payments/new?supplier_id={supplier_id}" if supplier_id else "/payments/new"
    return await _handle_payment_submit(db, request, staff, supplier_id, form, error_url=err_target)


@router.post("/suppliers/{supplier_id}/pay", response_class=HTMLResponse)
async def record_payment_submit(
    supplier_id: str,
    request: Request,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    form = await request.form()
    return await _handle_payment_submit(
        db, request, staff, supplier_id, form, error_url=f"/suppliers/{supplier_id}/pay"
    )


@router.get("/payments/{payment_id}/edit", response_class=HTMLResponse)
def edit_payment_allocations_form(
    payment_id: str,
    request: Request,
    error: str | None = None,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    pay = get_payment(db, payment_id)
    if pay is None:
        raise HTTPException(status_code=404, detail=t("errors.payment_not_found"))
    sup = get_supplier(db, pay.supplier_id)
    if sup is None:
        raise HTTPException(status_code=404, detail=t("errors.supplier_not_found"))

    ctx = _build_payment_form_context(request, db, staff, sup, error=error, edit_payment=pay)
    return templates.TemplateResponse(request=request, name="payment_form.html", context=ctx)


@router.post("/payments/{payment_id}/allocations", response_class=HTMLResponse)
async def update_payment_allocations_submit(
    payment_id: str,
    request: Request,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    pay = get_payment(db, payment_id)
    if pay is None:
        raise HTTPException(status_code=404, detail=t("errors.payment_not_found"))

    form = await request.form()
    split_mode = str(form.get("split_mode") or "manual")
    expected_ver_raw = str(form.get("expected_version") or "").strip()
    expected_version = int(expected_ver_raw) if expected_ver_raw.isdigit() else None

    try:
        if split_mode == "auto":
            allocs = propose_oldest_first_allocations(
                db,
                supplier_id=pay.supplier_id,
                amount_minor=int(pay.amount_minor) - int(pay.adjustment_minor or 0),
                exclude_payment_id=pay.id,
            )
        else:
            allocs = _parse_manual_allocations_from_form(form)
        update_payment_allocations(
            db,
            payment_id=pay.id,
            allocations=allocs,
            expected_version=expected_version,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except (BillValidationError, VersionConflictError) as exc:
        db.rollback()
        return RedirectResponse(
            url=f"/payments/{pay.id}/edit?error={quote_plus(str(exc))}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    return RedirectResponse(
        url=f"/suppliers?supplier_id={pay.supplier_id}&banner=split_saved",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/payments/{payment_id}/void", response_class=HTMLResponse)
async def void_payment_submit(
    payment_id: str,
    request: Request,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    pay = get_payment(db, payment_id)
    if pay is None:
        raise HTTPException(status_code=404, detail=t("errors.payment_not_found"))
    form = await request.form()
    expected_ver_raw = str(form.get("expected_version") or "").strip()
    try:
        void_payment(
            db,
            payment_id=pay.id,
            reason=str(form.get("reason") or ""),
            expected_version=int(expected_ver_raw) if expected_ver_raw.isdigit() else None,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except (BillValidationError, VersionConflictError) as exc:
        db.rollback()
        return RedirectResponse(
            url=f"/suppliers?supplier_id={pay.supplier_id}&error={quote_plus(str(exc))}",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    return RedirectResponse(
        url=f"/suppliers?supplier_id={pay.supplier_id}&banner=payment_voided",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/suppliers/{supplier_id}/credit-notes/new", response_class=HTMLResponse)
def credit_note_form(
    supplier_id: str,
    request: Request,
    error: str | None = None,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    sup = get_supplier(db, supplier_id)
    if sup is None:
        raise HTTPException(status_code=404, detail=t("errors.supplier_not_found"))

    opening_pending, open_bills = list_open_items_for_supplier(db, supplier_id=supplier_id)
    ctx = build_base_context(request, db, staff)
    ctx.update(
        {
            "supplier": sup,
            "opening_pending": opening_pending,
            "open_bills": open_bills,
            "default_date": today_iso(),
            "request_id": new_id(),
            "error": error,
        }
    )
    return templates.TemplateResponse(request=request, name="credit_note_form.html", context=ctx)


@router.post("/suppliers/{supplier_id}/credit-notes", response_class=HTMLResponse)
async def credit_note_submit(
    supplier_id: str,
    request: Request,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    sup = get_supplier(db, supplier_id)
    if sup is None:
        raise HTTPException(status_code=404, detail=t("errors.supplier_not_found"))

    form = await request.form()
    note_date = str(form.get("note_date") or "")
    number = str(form.get("number") or "")
    kind = str(form.get("kind") or "credit_note")
    amount_minor = parse_rupees_to_minor(str(form.get("amount_rupees") or "")) or 0
    reason = str(form.get("reason") or "")
    split_mode = str(form.get("split_mode") or "auto")
    request_id = str(form.get("request_id") or "")

    try:
        if split_mode == "on_account":
            allocs = [{"target": "on_account", "bill_id": None, "amount_minor": amount_minor}]
        elif split_mode == "manual":
            allocs = _parse_manual_allocations_from_form(form)
        else:
            allocs = None
        create_credit_note(
            db,
            supplier_id=supplier_id,
            note_date=note_date,
            number=number,
            amount_minor=amount_minor,
            kind=kind,
            reason=reason,
            status="confirmed",
            allocations=allocs,
            request_id=request_id or None,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except BillValidationError as exc:
        db.rollback()
        return RedirectResponse(
            url=f"/suppliers/{supplier_id}/credit-notes/new?error={quote_plus(str(exc))}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    return RedirectResponse(
        url=f"/suppliers?supplier_id={supplier_id}&banner=cn_saved",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/credit-notes/{credit_note_id}/void")
def void_credit_note_route(
    credit_note_id: str,
    request: Request,
    supplier_id: str = Form(...),
    reason: str = Form(default=""),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    try:
        void_credit_note(
            db,
            credit_note_id=credit_note_id,
            reason=reason,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except BillValidationError as exc:
        db.rollback()
        return RedirectResponse(
            url=f"/suppliers?supplier_id={supplier_id}&error={quote_plus(str(exc))}",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    return RedirectResponse(
        url=f"/suppliers?supplier_id={supplier_id}&banner=cn_voided",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/suppliers/{supplier_id}/statement", response_class=HTMLResponse)
def supplier_statement_page(
    supplier_id: str,
    request: Request,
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
    try:
        statement = build_supplier_statement(
            db, supplier_id=supplier_id, date_from=date_from or None, date_to=date_to or None
        )
    except BillValidationError as exc:
        error = str(exc)
        statement = build_supplier_statement(db, supplier_id=supplier_id)

    ctx = build_base_context(request, db, staff)
    ctx.update({"statement": statement, "date_from": date_from, "date_to": date_to, "error": error})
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
