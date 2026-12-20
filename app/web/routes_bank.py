"""Bank Accounts, Deposit Slip OCR & Shop Passbook Ledger routes (Slice 2B)."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.capture.image_ops import UnsupportedFileError
from app.core.db import get_db
from app.core.i18n import t
from app.core.ids import new_id, today_iso
from app.ledger.bank_service import (
    create_bank_account,
    get_bank_account,
    get_bank_passbook,
    list_bank_account_summaries,
    record_bank_transaction,
    update_bank_account,
    void_bank_transaction,
)
from app.ledger.ledger_service import BillValidationError, format_minor_rupees, parse_rupees_to_minor
from app.ledger.models import BankTransaction, Payment, Supplier
from app.web.deps import (
    build_base_context,
    extract_device_label,
    get_current_staff,
    guard_staff,
    resolve_date_preset,
    store_and_read_proof_file,
    templates,
)

router = APIRouter()


def _build_bank_page_context(
    request: Request,
    db: Session,
    staff,
    *,
    account_id: str = "",
    date_from: str = "",
    date_to: str = "",
    preset: str = "",
    period: str = "",
    banner: str | None = None,
    error: str | None = None,
    slip_prefill: dict[str, Any] | None = None,
) -> dict[str, Any]:
    eff_from, eff_to, active_preset = resolve_date_preset(period, preset, date_from, date_to)
    summaries = list_bank_account_summaries(db)
    selected = None
    if summaries:
        if account_id:
            selected = next((s for s in summaries if s.account.id == account_id), summaries[0])
        else:
            selected = summaries[0]

    passbook = None
    sup_by_tx_id: dict[str, tuple[str, str]] = {}
    if selected is not None:
        try:
            passbook = get_bank_passbook(
                db,
                bank_account_id=selected.account.id,
                date_from=eff_from or None,
                date_to=eff_to or None,
            )
        except ValueError as exc:
            error = error or str(exc)
            passbook = get_bank_passbook(db, bank_account_id=selected.account.id)
        links = db.execute(
            select(BankTransaction.id, Supplier.id, Supplier.name)
            .join(Payment, BankTransaction.payment_id == Payment.id)
            .join(Supplier, Payment.supplier_id == Supplier.id)
            .where(BankTransaction.bank_account_id == selected.account.id)
        ).all()
        sup_by_tx_id = {str(tid): (str(sid), str(sname)) for tid, sid, sname in links}

    banner_map = {
        "account_saved": t("bank.saved_account_banner"),
        "tx_saved": t("bank.saved_tx_banner"),
        "tx_voided": t("bank.voided_tx_banner"),
    }
    banner_text = banner_map.get(banner or "") or (slip_prefill.get("banner") if slip_prefill else None)

    ctx = build_base_context(request, db, staff)
    ctx.update(
        {
            "summaries": summaries,
            "selected": selected,
            "passbook": passbook,
            "sup_by_tx_id": sup_by_tx_id,
            "date_from": eff_from,
            "date_to": eff_to,
            "active_preset": active_preset,
            "default_date": today_iso(),
            "request_id": new_id(),
            "slip_prefill": slip_prefill or {},
            "banner": banner_text,
            "error": error,
        }
    )
    return ctx


@router.get("/bank", response_class=HTMLResponse)
def bank_passbook_page(
    request: Request,
    account_id: str = Query(default=""),
    date_from: str = Query(default=""),
    date_to: str = Query(default=""),
    preset: str = Query(default=""),
    period: str = Query(default=""),
    banner: str | None = None,
    error: str | None = None,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    ctx = _build_bank_page_context(
        request,
        db,
        staff,
        account_id=account_id,
        date_from=date_from,
        date_to=date_to,
        preset=preset,
        period=period,
        banner=banner,
        error=error,
    )
    return templates.TemplateResponse(request=request, name="bank.html", context=ctx)


@router.post("/bank/accounts")
def create_bank_account_route(
    request: Request,
    name: str = Form(...),
    bank_name: str = Form(...),
    account_number: str | None = Form(default=None),
    ifsc: str | None = Form(default=None),
    opening_balance_rupees: str | None = Form(default=None),
    opening_balance_date: str | None = Form(default=None),
    is_default: str | None = Form(default=None),
    notes: str | None = Form(default=None),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    try:
        ob_minor = parse_rupees_to_minor(opening_balance_rupees) or 0
        acc = create_bank_account(
            db,
            name=name,
            bank_name=bank_name,
            account_number=account_number,
            ifsc=ifsc,
            opening_balance_minor=ob_minor,
            opening_balance_date=opening_balance_date or today_iso(),
            is_default=(is_default in {"1", "true", "on", "yes"}),
            notes=notes,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except (ValueError, BillValidationError) as exc:
        db.rollback()
        return RedirectResponse(url=f"/bank?error={quote_plus(str(exc))}", status_code=status.HTTP_303_SEE_OTHER)

    return RedirectResponse(
        url=f"/bank?account_id={acc.id}&banner=account_saved",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/bank/accounts/{account_id}/edit")
def edit_bank_account_route(
    account_id: str,
    request: Request,
    name: str = Form(...),
    bank_name: str = Form(...),
    account_number: str | None = Form(default=None),
    ifsc: str | None = Form(default=None),
    opening_balance_rupees: str | None = Form(default=None),
    opening_balance_date: str | None = Form(default=None),
    is_default: str | None = Form(default=None),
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
        acc = update_bank_account(
            db,
            account_id=account_id,
            name=name,
            bank_name=bank_name,
            account_number=account_number,
            ifsc=ifsc,
            opening_balance_minor=0 if ob_minor is None else ob_minor,
            opening_balance_date=opening_balance_date or today_iso(),
            is_default=(is_default in {"1", "true", "on", "yes"}),
            notes=notes,
            expected_version=expected_version,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except (ValueError, BillValidationError) as exc:
        db.rollback()
        return RedirectResponse(
            url=f"/bank?account_id={account_id}&error={quote_plus(str(exc))}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    return RedirectResponse(
        url=f"/bank?account_id={acc.id}&banner=account_saved",
        status_code=status.HTTP_303_SEE_OTHER,
    )


def _slip_kind(proof_kind: str, raw_text: str) -> str:
    """Money out of the account (a UPI/GPay screen, a withdrawal slip) is a withdrawal; slips and cheques paid in are deposits."""
    if proof_kind == "deposit_slip":
        return "deposit"
    return "withdrawal" if proof_kind == "gpay_upi" or "WITHDRAW" in raw_text.upper() else "deposit"


@router.post("/bank/{account_id}/read-slip", response_class=HTMLResponse)
async def read_deposit_slip_route(
    account_id: str,
    request: Request,
    slip_file: UploadFile = File(...),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    acc = get_bank_account(db, account_id)
    if acc is None or not acc.active:
        raise HTTPException(status_code=404, detail="Bank account not found.")
    try:
        doc, parsed = await store_and_read_proof_file(db, slip_file)
        db.commit()
    except (UnsupportedFileError, ValueError) as exc:
        db.rollback()
        return RedirectResponse(
            url=f"/bank?account_id={account_id}&error={quote_plus(str(exc))}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    slip_prefill = {
        "tx_date": parsed.tx_date or today_iso(),
        "amount_rupees": format_minor_rupees(parsed.amount_minor) if parsed.amount_minor else "",
        "reference": parsed.reference or "",
        "kind": _slip_kind(parsed.proof_kind, parsed.raw_text),
        "document_id": doc.id,
        "preview_url": f"/documents/{doc.id}/preview?page=1",
        "notes": t("bank.slip_notes") if parsed.proof_kind == "deposit_slip" else "",
        "banner": t("bank.slip_read_banner"),
    }
    ctx = _build_bank_page_context(
        request,
        db,
        staff,
        account_id=account_id,
        slip_prefill=slip_prefill,
    )
    return templates.TemplateResponse(request=request, name="bank.html", context=ctx)


@router.post("/bank/{account_id}/tx")
async def record_bank_tx_route(
    account_id: str,
    request: Request,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    acc = get_bank_account(db, account_id)
    if acc is None or not acc.active:
        raise HTTPException(status_code=404, detail="Bank account not found.")

    form = await request.form()
    tx_date = str(form.get("tx_date") or today_iso())
    kind = str(form.get("kind") or "deposit").strip()
    adj_sign = str(form.get("adj_sign") or "+").strip()
    amount_raw = str(form.get("amount_rupees") or "")
    reference = str(form.get("reference") or "")
    notes = str(form.get("notes") or "")
    request_id = str(form.get("request_id") or "")
    # The slip photo was saved when it was read (read-slip); the entry only links it.
    doc_id = str(form.get("slip_document_id") or "").strip() or None

    try:
        amt_minor = parse_rupees_to_minor(amount_raw) or 0
        if amt_minor == 0:
            raise ValueError("Transaction amount cannot be zero.")
        if kind == "deposit":
            signed_minor = abs(amt_minor)
        elif kind == "withdrawal":
            signed_minor = -abs(amt_minor)
        elif kind == "adjustment":
            if amt_minor < 0:
                signed_minor = amt_minor
            else:
                signed_minor = -abs(amt_minor) if adj_sign == "-" else abs(amt_minor)
        else:
            raise ValueError("Invalid transaction type.")

        record_bank_transaction(
            db,
            bank_account_id=account_id,
            tx_date=tx_date,
            kind=kind,
            signed_amount_minor=signed_minor,
            document_id=doc_id,
            reference=reference,
            notes=notes,
            request_id=request_id or None,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except (ValueError, BillValidationError) as exc:
        db.rollback()
        return RedirectResponse(
            url=f"/bank?account_id={account_id}&error={quote_plus(str(exc))}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    return RedirectResponse(
        url=f"/bank?account_id={account_id}&banner=tx_saved",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/bank/tx/{tx_id}/void")
def void_bank_tx_route(
    tx_id: str,
    request: Request,
    account_id: str = Form(...),
    reason: str = Form(default=""),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard
    try:
        void_bank_transaction(
            db,
            tx_id=tx_id,
            reason=reason,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        return RedirectResponse(
            url=f"/bank?account_id={account_id}&error={quote_plus(str(exc))}",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    return RedirectResponse(
        url=f"/bank?account_id={account_id}&banner=tx_voided",
        status_code=status.HTTP_303_SEE_OTHER,
    )
