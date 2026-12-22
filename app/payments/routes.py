"""Pay a supplier, change a payment's split, void it; credit notes and expiry returns."""

from __future__ import annotations

from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy.orm import Session
from starlette.datastructures import FormData

from app.bank.service import get_default_bank_account, list_bank_accounts, match_bank_account_hint
from app.bills.models import Bill
from app.capture.image_ops import UnsupportedFileError
from app.core.db import get_db
from app.core.errors import InputError, VersionConflictError
from app.core.i18n import t
from app.core.ids import new_id, today_iso
from app.core.money import fmt_rupees, parse_rupees_to_minor, to_paise
from app.payments.credit_notes import create_credit_note, void_credit_note
from app.payments.service import (
    get_payment,
    get_payment_modes,
    list_payment_allocations,
    record_payment,
    update_payment_allocations,
    void_payment,
)
from app.payments.settlement import (
    get_supplier_balance_summary,
    list_open_items_for_supplier,
    list_supplier_balance_summaries,
    propose_oldest_first_allocations,
)
from app.suppliers.service import (
    add_supplier_alias,
    format_aliases_csv,
    get_supplier,
    match_supplier,
    parse_aliases_csv,
)
from app.web.deps import (
    build_base_context,
    extract_device_label,
    get_current_staff,
    guard_staff,
    read_form,
    safe_next,
    store_and_read_proof_file,
    templates,
    with_banner,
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


def _typed_allocations(form_data) -> tuple[int, dict[str, int]]:
    """What staff typed in the "which bills" boxes, to show it again after an error: (opening, {bill_id: paise})."""
    bills = {k.removeprefix("bill_alloc_"): to_paise(v, strict=True) or 0 for k, v in form_data.items() if k.startswith("bill_alloc_")}
    return to_paise(form_data.get("opening_alloc_rupees"), strict=True) or 0, bills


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
    default_notes: str = "",
    default_bank_id: str | None = None,
    proof_document_id: str = "",
    proof_preview_url: str = "",
    detected_payee: str = "",
    edit_payment=None,
    next_url: str = "",
    typed_split: tuple[int, dict[str, int]] | None = None,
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

    # Paying one bill (from its page or a ledger row): that bill's pending fills the amount and its row.
    preselect_allocs = {b.id: st.pending_minor for b, st in open_bills if bill_id and b.id == bill_id}
    eff_amt = default_amount
    if not eff_amt and preselect_allocs:
        eff_amt = fmt_rupees(next(iter(preselect_allocs.values())))
    preselect_opening = 0
    if typed_split is not None:
        preselect_opening, preselect_allocs = typed_split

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

    modes = get_payment_modes(db)
    if default_mode and default_mode.lower() not in [m.lower() for m in modes]:
        modes.append(default_mode)  # read from the photo but taken off the owner's list: never fall back to Cash
    ctx = build_base_context(request, db, staff)
    ctx.update(
        {
            "supplier": sup,
            "supplier_picker_items": supplier_picker_items,
            "summary": summary,
            "opening_pending": opening_pending,
            "open_bills": open_bills,
            "latest_bill_id": latest_bill_id,
            "modes": modes,
            "bank_accounts": bank_accounts,
            "default_bank_id": eff_bank_id,
            "default_date": default_date or today_iso(),
            "request_id": "" if edit_payment else new_id(),
            "preselect_bill_id": bill_id or "",
            "preselect_allocs": preselect_allocs,
            "preselect_opening": preselect_opening,
            "split_manual": bool(typed_split is not None or preselect_allocs),
            "default_amount": eff_amt,
            "default_adjustment": default_adjustment,
            "default_mode": default_mode,
            "default_reference": default_reference,
            "default_notes": default_notes,
            "proof_document_id": proof_document_id,
            "proof_preview_url": proof_preview_url,
            "detected_payee": detected_payee,
            "suggest_alias": suggest_alias,
            "edit_payment": edit_payment,
            "existing_open_alloc": existing_open_alloc,
            "existing_bill_allocs": existing_bill_allocs,
            "next_url": next_url,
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


@router.post("/payments/new-from-proof", response_class=HTMLResponse)
def new_payment_from_proof_route(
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
        doc, parsed = store_and_read_proof_file(db, proof_file)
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
    banner_msg = t("payments.proof_read_banner") if sup else t("payments.proof_read_pick_supplier")

    ctx = _build_payment_form_context(
        request,
        db,
        staff,
        sup,
        bill_id=bill_id or None,
        banner=banner_msg,
        default_date=parsed.tx_date or today_iso(),
        default_amount=fmt_rupees(parsed.amount_minor) if parsed.amount_minor else "",
        default_mode=parsed.suggested_mode or "UPI",
        default_reference=parsed.reference or "",
        default_bank_id=matched_bank.id if matched_bank else "",
        proof_document_id=doc.id,
        proof_preview_url=f"/documents/{doc.id}/preview?page=1",
        detected_payee=parsed.payee_name or "",
    )
    return templates.TemplateResponse(request=request, name="payment_form.html", context=ctx)


def _handle_payment_submit(
    db: Session,
    request: Request,
    staff,
    supplier_id: str,
    form,
) -> Response:
    sup = get_supplier(db, supplier_id) if supplier_id else None
    if supplier_id and sup is None:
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
        if sup is None:
            raise InputError(t("payments.choose_supplier_error"))
        amount_minor = parse_rupees_to_minor(str(form.get("amount_rupees") or "")) or 0
        adj_minor = parse_rupees_to_minor(str(form.get("adjustment_rupees") or "")) or 0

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
    except (ValueError, InputError) as exc:
        db.rollback()
        # Show the form again with everything that was typed: nobody should enter a payment twice.
        ctx = _build_payment_form_context(
            request,
            db,
            staff,
            sup,
            error=str(exc),
            default_date=payment_date,
            default_amount=str(form.get("amount_rupees") or ""),
            default_adjustment=str(form.get("adjustment_rupees") or ""),
            default_mode=mode,
            default_reference=reference,
            default_notes=notes,
            default_bank_id=bank_account_id or "",
            proof_document_id=proof_doc_id or "",
            proof_preview_url=f"/documents/{quote_plus(proof_doc_id)}/preview?page=1" if proof_doc_id else "",
            detected_payee=alias_val,
            typed_split=None if split_mode == "auto" else _typed_allocations(form),
        )
        return templates.TemplateResponse(request=request, name="payment_form.html", context=ctx, status_code=400)

    return RedirectResponse(
        url=f"/suppliers?supplier_id={supplier_id}&tab=payments&banner=payment_saved",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/payments/new", response_class=HTMLResponse)
def unified_payment_submit(
    request: Request,
    form: FormData = Depends(read_form),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    supplier_id = str(form.get("supplier_id") or "").strip()
    return _handle_payment_submit(db, request, staff, supplier_id, form)


@router.get("/payments/{payment_id}/edit", response_class=HTMLResponse)
def edit_payment_allocations_form(
    payment_id: str,
    request: Request,
    error: str | None = None,
    next: str = Query(default=""),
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

    ctx = _build_payment_form_context(
        request, db, staff, sup, error=error, edit_payment=pay, next_url=safe_next(next, "")
    )
    return templates.TemplateResponse(request=request, name="payment_form.html", context=ctx)


@router.post("/payments/{payment_id}/allocations", response_class=HTMLResponse)
def update_payment_allocations_submit(
    payment_id: str,
    request: Request,
    form: FormData = Depends(read_form),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    pay = get_payment(db, payment_id)
    if pay is None:
        raise HTTPException(status_code=404, detail=t("errors.payment_not_found"))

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
    except (InputError, VersionConflictError) as exc:
        db.rollback()
        back = f"&next={quote_plus(str(form['next']))}" if form.get("next") else ""
        return RedirectResponse(
            url=f"/payments/{pay.id}/edit?error={quote_plus(str(exc))}{back}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    return RedirectResponse(
        url=with_banner(safe_next(form.get("next"), f"/suppliers?supplier_id={pay.supplier_id}&tab=payments"), "split_saved"),
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/payments/{payment_id}/void", response_class=HTMLResponse)
def void_payment_submit(
    payment_id: str,
    request: Request,
    form: FormData = Depends(read_form),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    pay = get_payment(db, payment_id)
    if pay is None:
        raise HTTPException(status_code=404, detail=t("errors.payment_not_found"))
    expected_ver_raw = str(form.get("expected_version") or "").strip()
    back = safe_next(form.get("next"), f"/suppliers?supplier_id={pay.supplier_id}&tab=payments")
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
    except (InputError, VersionConflictError) as exc:
        db.rollback()
        return RedirectResponse(url=with_banner(back, "error", str(exc)), status_code=status.HTTP_303_SEE_OTHER)
    return RedirectResponse(
        url=with_banner(back, "payment_voided"),
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/credit-notes/new")
def credit_note_pick_supplier(supplier_id: str = Query(default="")) -> Response:
    """The supplier picker on the Credit notes list sends here; the form lives under the supplier."""
    target = f"/suppliers/{quote_plus(supplier_id.strip())}/credit-notes/new" if supplier_id.strip() else "/payments?report=credit_notes"
    return RedirectResponse(url=target, status_code=status.HTTP_303_SEE_OTHER)


@router.get("/suppliers/{supplier_id}/credit-notes/new", response_class=HTMLResponse)
def credit_note_form(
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
    return _credit_note_page(request, db, staff, sup)


def _credit_note_page(request: Request, db: Session, staff, sup, *, error: str | None = None, typed=None) -> Response:
    """The credit note form; after an error it comes back with what was typed."""
    supplier_id, typed = sup.id, typed or {}
    typed_opening, typed_bills = _typed_allocations(typed)
    opening_pending, open_bills = list_open_items_for_supplier(db, supplier_id=supplier_id)
    ctx = build_base_context(request, db, staff)
    ctx.update(
        {
            "supplier": sup,
            "opening_pending": opening_pending,
            "open_bills": open_bills,
            "default_date": today_iso(),
            "request_id": new_id(),
            "typed": typed,
            "typed_opening": typed_opening,
            "typed_bills": typed_bills,
            "error": error,
        }
    )
    return templates.TemplateResponse(
        request=request, name="credit_note_form.html", context=ctx, status_code=400 if error else 200
    )


@router.post("/suppliers/{supplier_id}/credit-notes", response_class=HTMLResponse)
def credit_note_submit(
    supplier_id: str,
    request: Request,
    form: FormData = Depends(read_form),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    sup = get_supplier(db, supplier_id)
    if sup is None:
        raise HTTPException(status_code=404, detail=t("errors.supplier_not_found"))

    note_date = str(form.get("note_date") or "")
    number = str(form.get("number") or "")
    kind = str(form.get("kind") or "credit_note")
    reason = str(form.get("reason") or "")
    split_mode = str(form.get("split_mode") or "auto")
    request_id = str(form.get("request_id") or "")

    try:
        amount_minor = parse_rupees_to_minor(str(form.get("amount_rupees") or "")) or 0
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
    except InputError as exc:
        db.rollback()
        return _credit_note_page(request, db, staff, sup, error=str(exc), typed=form)

    return RedirectResponse(
        url=f"/suppliers?supplier_id={supplier_id}&tab=credit_notes&banner=cn_saved",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/credit-notes/{credit_note_id}/void")
def void_credit_note_route(
    credit_note_id: str,
    request: Request,
    supplier_id: str = Form(...),
    reason: str = Form(default=""),
    next: str = Form(default=""),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    back = safe_next(next, f"/suppliers?supplier_id={supplier_id}&tab=credit_notes")
    try:
        void_credit_note(
            db,
            credit_note_id=credit_note_id,
            reason=reason,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except InputError as exc:
        db.rollback()
        return RedirectResponse(url=with_banner(back, "error", str(exc)), status_code=status.HTTP_303_SEE_OTHER)
    return RedirectResponse(
        url=with_banner(back, "cn_voided"),
        status_code=status.HTTP_303_SEE_OTHER,
    )
