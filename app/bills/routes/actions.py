"""Bill buttons: save draft, confirm, edit a confirmed bill, void, reopen."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.bills.drafts import next_draft
from app.bills.lines import LineInput, save_bill_lines
from app.bills.medicines import accept_line_mrps
from app.bills.routes.review import _build_review_context
from app.bills.service import (
    AlreadyConfirmedError,
    BillUpdateInput,
    DuplicateBillError,
    confirm_bill,
    edit_confirmed_bill,
    get_bill,
    reopen_bill_as_draft,
    save_draft_bill,
    void_bill,
)
from app.core.db import get_db
from app.core.errors import InputError, VersionConflictError
from app.core.i18n import t
from app.core.money import parse_rupees_to_minor
from app.web.deps import extract_device_label, get_current_staff, guard_staff, templates


router = APIRouter()


def _lines_from_form(*cols: list[str]) -> list[LineInput]:
    """Zip the repeated line_* form fields into rows (the table posts one value per row)."""
    n = len(cols[0])
    padded = [list(c) + [""] * (n - len(c)) for c in cols]
    return [LineInput(*(c[i] for c in padded)) for i in range(n)]


def _form_to_bill_update(
    *,
    supplier_id: str | None,
    bill_no: str | None,
    bill_date: str | None,
    received_date: str | None,
    due_date: str | None,
    paper_file_no: str | None,
    subtotal_rupees: str | None,
    discount_rupees: str | None,
    taxable_rupees: str | None,
    tax_total_rupees: str | None,
    round_off_rupees: str | None,
    total_rupees: str | None,
    touched_fields_csv: str | None,
) -> BillUpdateInput:
    touched = [x.strip() for x in (touched_fields_csv or "").split(",") if x.strip()]
    return BillUpdateInput(
        supplier_id=supplier_id,
        bill_no=bill_no,
        bill_date=bill_date,
        received_date=received_date,
        due_date=due_date,
        paper_file_no=paper_file_no,
        subtotal_minor=parse_rupees_to_minor(subtotal_rupees),
        discount_minor=parse_rupees_to_minor(discount_rupees),
        taxable_minor=parse_rupees_to_minor(taxable_rupees),
        tax_total_minor=parse_rupees_to_minor(tax_total_rupees),
        round_off_minor=parse_rupees_to_minor(round_off_rupees),
        total_minor=parse_rupees_to_minor(total_rupees),
        touched_fields=touched,
    )


def _submitted_form_dict(
    *,
    supplier_id: str | None,
    bill_no: str | None,
    bill_date: str | None,
    received_date: str | None,
    due_date: str | None,
    paper_file_no: str | None,
    subtotal_rupees: str | None,
    discount_rupees: str | None,
    taxable_rupees: str | None,
    tax_total_rupees: str | None,
    round_off_rupees: str | None,
    total_rupees: str | None,
) -> dict[str, str]:
    return {
        "supplier_id": supplier_id or "",
        "bill_no": bill_no or "",
        "bill_date": bill_date or "",
        "received_date": received_date or "",
        "due_date": due_date or "",
        "paper_file_no": paper_file_no or "",
        "subtotal_rupees": subtotal_rupees or "",
        "discount_rupees": discount_rupees or "",
        "taxable_rupees": taxable_rupees or "",
        "tax_total_rupees": tax_total_rupees or "",
        "round_off_rupees": round_off_rupees or "",
        "total_rupees": total_rupees or "",
    }


@router.post("/bills/{bill_id}/save", response_class=HTMLResponse)
def save_draft_route(
    bill_id: str,
    request: Request,
    supplier_id: str | None = Form(default=None),
    bill_no: str | None = Form(default=None),
    bill_date: str | None = Form(default=None),
    received_date: str | None = Form(default=None),
    due_date: str | None = Form(default=None),
    paper_file_no: str | None = Form(default=None),
    subtotal_rupees: str | None = Form(default=None),
    discount_rupees: str | None = Form(default=None),
    taxable_rupees: str | None = Form(default=None),
    tax_total_rupees: str | None = Form(default=None),
    round_off_rupees: str | None = Form(default=None),
    total_rupees: str | None = Form(default=None),
    touched_fields_csv: str | None = Form(default=None),
    expected_version: int | None = Form(default=None),
    line_id: list[str] = Form(default=[]),
    line_desc: list[str] = Form(default=[]),
    line_batch: list[str] = Form(default=[]),
    line_exp: list[str] = Form(default=[]),
    line_mrp: list[str] = Form(default=[]),
    line_rate: list[str] = Form(default=[]),
    line_qty: list[str] = Form(default=[]),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard

    bill = get_bill(db, bill_id)
    if bill is None:
        raise HTTPException(status_code=404, detail=t("errors.bill_not_found"))

    submitted = _submitted_form_dict(
        supplier_id=supplier_id,
        bill_no=bill_no,
        bill_date=bill_date,
        received_date=received_date,
        due_date=due_date,
        paper_file_no=paper_file_no,
        subtotal_rupees=subtotal_rupees,
        discount_rupees=discount_rupees,
        taxable_rupees=taxable_rupees,
        tax_total_rupees=tax_total_rupees,
        round_off_rupees=round_off_rupees,
        total_rupees=total_rupees,
    )
    typed_lines = _lines_from_form(line_id, line_desc, line_batch, line_exp, line_mrp, line_rate, line_qty)
    try:
        form_data = _form_to_bill_update(touched_fields_csv=touched_fields_csv, **submitted)
        save_draft_bill(
            db,
            bill_id=bill.id,
            form_data=form_data,
            expected_version=expected_version,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        save_bill_lines(
            db,
            bill_id=bill.id,
            rows=typed_lines,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        db.commit()
    except VersionConflictError as exc:
        db.rollback()
        bill = get_bill(db, bill_id) or bill
        # Someone else saved first: show their version number but keep what this person typed.
        ctx = _build_review_context(request, db, staff, bill, error=str(exc), form_override=submitted, typed_lines=typed_lines)
        ctx["conflict"] = True
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=409)
    except InputError as exc:
        db.rollback()
        ctx = _build_review_context(request, db, staff, bill, error=str(exc), form_override=submitted, typed_lines=typed_lines)
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=400)

    return RedirectResponse(url=f"/bills/{bill.id}?banner=saved", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/bills/{bill_id}/confirm", response_class=HTMLResponse)
def confirm_bill_route(
    bill_id: str,
    request: Request,
    supplier_id: str | None = Form(default=None),
    bill_no: str | None = Form(default=None),
    bill_date: str | None = Form(default=None),
    received_date: str | None = Form(default=None),
    due_date: str | None = Form(default=None),
    paper_file_no: str | None = Form(default=None),
    subtotal_rupees: str | None = Form(default=None),
    discount_rupees: str | None = Form(default=None),
    taxable_rupees: str | None = Form(default=None),
    tax_total_rupees: str | None = Form(default=None),
    round_off_rupees: str | None = Form(default=None),
    total_rupees: str | None = Form(default=None),
    touched_fields_csv: str | None = Form(default=None),
    request_id: str | None = Form(default=None),
    expected_version: int | None = Form(default=None),
    line_id: list[str] = Form(default=[]),
    line_desc: list[str] = Form(default=[]),
    line_batch: list[str] = Form(default=[]),
    line_exp: list[str] = Form(default=[]),
    line_mrp: list[str] = Form(default=[]),
    line_rate: list[str] = Form(default=[]),
    line_qty: list[str] = Form(default=[]),
    mrp_new: list[str] = Form(default=[]),
    is_duplicate_override: bool = Form(default=False),
    duplicate_override_reason: str | None = Form(default=None),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    guard = guard_staff(db, staff)
    if guard:
        return guard

    bill = get_bill(db, bill_id)
    if bill is None:
        raise HTTPException(status_code=404, detail=t("errors.bill_not_found"))

    submitted = _submitted_form_dict(
        supplier_id=supplier_id,
        bill_no=bill_no,
        bill_date=bill_date,
        received_date=received_date,
        due_date=due_date,
        paper_file_no=paper_file_no,
        subtotal_rupees=subtotal_rupees,
        discount_rupees=discount_rupees,
        taxable_rupees=taxable_rupees,
        tax_total_rupees=tax_total_rupees,
        round_off_rupees=round_off_rupees,
        total_rupees=total_rupees,
    )
    typed_lines = _lines_from_form(line_id, line_desc, line_batch, line_exp, line_mrp, line_rate, line_qty)
    try:
        form_data = _form_to_bill_update(touched_fields_csv=touched_fields_csv, **submitted)
        confirm_bill(
            db,
            bill_id=bill.id,
            form_data=form_data,
            expected_version=expected_version,
            is_duplicate_override=is_duplicate_override,
            duplicate_override_reason=duplicate_override_reason,
            staff_id=staff.id,
            device_label=extract_device_label(request),
            request_id=request_id,
            lines=typed_lines,
        )
        accept_line_mrps(db, line_ids=mrp_new, staff_id=staff.id, device_label=extract_device_label(request))
        db.commit()
    except AlreadyConfirmedError:
        db.rollback()
        return RedirectResponse(url=f"/bills/{bill.id}?banner=already_confirmed", status_code=status.HTTP_303_SEE_OTHER)
    except VersionConflictError as exc:
        db.rollback()
        bill = get_bill(db, bill_id) or bill
        ctx = _build_review_context(request, db, staff, bill, error=str(exc), form_override=submitted, typed_lines=typed_lines)
        ctx["conflict"] = True
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=409)
    except DuplicateBillError as exc:
        db.rollback()
        ctx = _build_review_context(
            request,
            db,
            staff,
            bill,
            error=t("errors.duplicate_confirm_blocked"),
            duplicate_error_bill_id=exc.existing_bill_id,
            form_override=submitted, typed_lines=typed_lines,
        )
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=409)
    except InputError as exc:
        db.rollback()
        ctx = _build_review_context(
            request,
            db,
            staff,
            bill,
            error=str(exc),
            duplicate_error_bill_id=("override" if is_duplicate_override else None),
            form_override=submitted, typed_lines=typed_lines,
        )
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=400)

    # Straight on to the next bill waiting to be checked, so staff never hunt through the menu.
    nxt, _ = next_draft(db, exclude_id=bill.id)
    if nxt is not None:
        return RedirectResponse(url=f"/bills/{nxt.id}?banner=next&prev={bill.id}", status_code=status.HTTP_303_SEE_OTHER)
    return RedirectResponse(url=f"/bills/{bill.id}?banner=all_done", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/bills/{bill_id}/edit", response_class=HTMLResponse)
def edit_confirmed_bill_route(
    bill_id: str,
    request: Request,
    supplier_id: str | None = Form(default=None),
    bill_no: str | None = Form(default=None),
    bill_date: str | None = Form(default=None),
    received_date: str | None = Form(default=None),
    due_date: str | None = Form(default=None),
    paper_file_no: str | None = Form(default=None),
    subtotal_rupees: str | None = Form(default=None),
    discount_rupees: str | None = Form(default=None),
    taxable_rupees: str | None = Form(default=None),
    tax_total_rupees: str | None = Form(default=None),
    round_off_rupees: str | None = Form(default=None),
    total_rupees: str | None = Form(default=None),
    touched_fields_csv: str | None = Form(default=None),
    expected_version: int = Form(...),
    reason: str | None = Form(default=None),
    line_id: list[str] = Form(default=[]),
    line_desc: list[str] = Form(default=[]),
    line_batch: list[str] = Form(default=[]),
    line_exp: list[str] = Form(default=[]),
    line_mrp: list[str] = Form(default=[]),
    line_rate: list[str] = Form(default=[]),
    line_qty: list[str] = Form(default=[]),
    mrp_new: list[str] = Form(default=[]),
    is_duplicate_override: bool = Form(default=False),
    duplicate_override_reason: str | None = Form(default=None),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """Edit a confirmed bill with optimistic version lock & BillRevision."""
    guard = guard_staff(db, staff)
    if guard:
        return guard

    bill = get_bill(db, bill_id)
    if bill is None:
        raise HTTPException(status_code=404, detail=t("errors.bill_not_found"))
    if bill.status != "confirmed":
        ctx = _build_review_context(request, db, staff, bill, error=t("errors.edit_confirmed_only"))
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=400)

    submitted = _submitted_form_dict(
        supplier_id=supplier_id,
        bill_no=bill_no,
        bill_date=bill_date,
        received_date=received_date,
        due_date=due_date,
        paper_file_no=paper_file_no,
        subtotal_rupees=subtotal_rupees,
        discount_rupees=discount_rupees,
        taxable_rupees=taxable_rupees,
        tax_total_rupees=tax_total_rupees,
        round_off_rupees=round_off_rupees,
        total_rupees=total_rupees,
    )
    typed_lines = _lines_from_form(line_id, line_desc, line_batch, line_exp, line_mrp, line_rate, line_qty)
    try:
        form_data = _form_to_bill_update(touched_fields_csv=touched_fields_csv, **submitted)
        edited = edit_confirmed_bill(
            db,
            bill_id=bill.id,
            form_data=form_data,
            expected_version=expected_version,
            reason=reason,
            is_duplicate_override=is_duplicate_override,
            duplicate_override_reason=duplicate_override_reason,
            staff_id=staff.id,
            device_label=extract_device_label(request),
            lines=typed_lines,
        )
        moved_minor = int(getattr(edited, "_rebalanced_on_account_minor", 0) or 0)
        accept_line_mrps(db, line_ids=mrp_new, staff_id=staff.id, device_label=extract_device_label(request))
        db.commit()
    except VersionConflictError as exc:
        db.rollback()
        bill = get_bill(db, bill_id) or bill
        ctx = _build_review_context(request, db, staff, bill, error=str(exc), edit_mode=True, form_override=submitted,
                                    typed_lines=typed_lines, edit_reason=reason or "")
        ctx["conflict"] = True
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=409)
    except DuplicateBillError as exc:
        db.rollback()
        ctx = _build_review_context(
            request,
            db,
            staff,
            bill,
            error=t("errors.duplicate_confirm_blocked"),
            edit_mode=True,
            duplicate_error_bill_id=exc.existing_bill_id,
            form_override=submitted, typed_lines=typed_lines,
            edit_reason=reason or "",
        )
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=409)
    except InputError as exc:
        db.rollback()
        ctx = _build_review_context(
            request,
            db,
            staff,
            bill,
            error=str(exc),
            edit_mode=True,
            form_override=submitted, typed_lines=typed_lines,
            edit_reason=reason or "",
        )
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=400)

    extra_q = f"&moved_minor={moved_minor}" if moved_minor > 0 else ""
    return RedirectResponse(url=f"/bills/{bill.id}?banner=edited{extra_q}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/bills/{bill_id}/void", response_class=HTMLResponse)
def void_bill_route(
    bill_id: str,
    request: Request,
    reason: str = Form(default=""),
    confirm_void: str | None = Form(default=None),
    expected_version: int | None = Form(default=None),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """Two-step Void confirmation (audited, never hard-deleted)."""
    guard = guard_staff(db, staff)
    if guard:
        return guard

    bill = get_bill(db, bill_id)
    if bill is None:
        raise HTTPException(status_code=404, detail=t("errors.bill_not_found"))

    if confirm_void != "1":
        ctx = _build_review_context(request, db, staff, bill, error=t("errors.confirm_void_required"))
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=400)

    try:
        voided = void_bill(
            db,
            bill_id=bill.id,
            reason=reason,
            expected_version=expected_version,
            staff_id=staff.id,
            device_label=extract_device_label(request),
        )
        moved_minor = int(getattr(voided, "_rebalanced_on_account_minor", 0) or 0)
        db.commit()
    except VersionConflictError as exc:
        db.rollback()
        bill = get_bill(db, bill_id) or bill
        ctx = _build_review_context(request, db, staff, bill, error=str(exc))
        ctx["conflict"] = True
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=409)
    except InputError as exc:
        db.rollback()
        ctx = _build_review_context(request, db, staff, bill, error=str(exc))
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=400)

    extra_q = f"&moved_minor={moved_minor}" if moved_minor > 0 else ""
    return RedirectResponse(url=f"/bills/{bill.id}?banner=voided{extra_q}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/bills/{bill_id}/reopen", response_class=HTMLResponse)
def reopen_bill_route(
    bill_id: str,
    request: Request,
    reason: str | None = Form(default=None),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    """Reopen a mistakenly confirmed bill as draft."""
    guard = guard_staff(db, staff)
    if guard:
        return guard

    bill = get_bill(db, bill_id)
    if bill is None:
        raise HTTPException(status_code=404, detail=t("errors.bill_not_found"))

    try:
        reopened = reopen_bill_as_draft(
            db,
            bill_id=bill.id,
            staff_id=staff.id,
            device_label=extract_device_label(request),
            reason=reason.strip() if reason and reason.strip() else None,
        )
        moved_minor = int(getattr(reopened, "_rebalanced_on_account_minor", 0) or 0)
        db.commit()
    except InputError as exc:
        db.rollback()
        ctx = _build_review_context(request, db, staff, bill, error=str(exc))
        return templates.TemplateResponse(request=request, name="bill_review.html", context=ctx, status_code=400)

    extra_q = f"&moved_minor={moved_minor}" if moved_minor > 0 else ""
    return RedirectResponse(url=f"/bills/{bill.id}?banner=reopened{extra_q}", status_code=status.HTTP_303_SEE_OTHER)
