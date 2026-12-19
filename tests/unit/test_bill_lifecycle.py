"""Unit tests for Slice 1A bill lifecycle: save draft, confirm, duplicate check, reopen as draft."""

from __future__ import annotations

from app.ledger.reports_service import build_period_summary_report, resolve_period_dates

import pytest

from app.core.audit import AuditLog
from app.core.db import db_session
from app.core.ids import today_iso
from app.ledger.bill_service import (
    BillValidationError,
    DuplicateBillError,
    VersionConflictError,
    compute_total_mismatch,
    confirm_bill,
    create_draft_bill,
    edit_confirmed_bill,
    format_minor_rupees,
    list_bill_revisions,
    parse_rupees_to_minor,
    reopen_bill_as_draft,
    save_draft_bill,
    search_bill_register,
    void_bill,
)
from app.ledger.schemas import BillUpdateInput
from app.ledger.settings_service import ensure_default_settings
from app.ledger.staff_service import create_staff
from app.ledger.supplier_service import create_supplier


def test_money_conversion_precision() -> None:
    assert parse_rupees_to_minor("980.00") == 98000
    assert parse_rupees_to_minor("1,234.50") == 123450
    assert parse_rupees_to_minor("-0.32") == -32
    assert parse_rupees_to_minor("") is None
    assert format_minor_rupees(98000) == "980.00"
    assert format_minor_rupees(-32) == "-0.32"
    assert format_minor_rupees(None) == ""


def test_confirm_duplicate_reopen_and_register_search(isolated_env) -> None:
    with db_session() as db:
        ensure_default_settings(db)
        staff = create_staff(db, name="Mohan")
        sup = create_supplier(db, name="Amman Agencies", gstin="33AASFA3290J1Z8", staff_id=staff.id)

        bill = create_draft_bill(db, paper_file_no="Nov-05", staff_id=staff.id)
        # Empty draft save allowed (FR-REV-04)
        save_draft_bill(db, bill_id=bill.id, form_data=BillUpdateInput(bill_no="SAA 28599"), staff_id=staff.id)

        # Confirm fails if required fields missing
        with pytest.raises(BillValidationError):
            confirm_bill(
                db,
                bill_id=bill.id,
                form_data=BillUpdateInput(supplier_id=sup.id, bill_no="SAA 28599"),
                staff_id=staff.id,
            )

        # Confirm succeeds with all 4 required fields
        req_id = "REQ01ARZ3NDEKTSV4RRFFQ69G5"
        confirmed = confirm_bill(
            db,
            bill_id=bill.id,
            form_data=BillUpdateInput(
                supplier_id=sup.id,
                bill_no="SAA 28599",
                bill_date="2026-11-19",
                paper_file_no="Nov-05",
                taxable_minor=92851,
                tax_total_minor=5844,
                round_off_minor=-701,
                total_minor=98000,
            ),
            staff_id=staff.id,
            request_id=req_id,
        )
        assert confirmed.status == "confirmed"
        assert confirmed.confirmed_by == staff.id

        # Idempotent retry with same request_id returns the confirmed bill
        retried = confirm_bill(
            db,
            bill_id=bill.id,
            form_data=BillUpdateInput(
                supplier_id=sup.id,
                bill_no="SAA 28599",
                bill_date="2026-11-19",
                total_minor=98000,
            ),
            staff_id=staff.id,
            request_id=req_id,
        )
        assert retried.id == confirmed.id

        # Second bill with same normalized business key blocked
        bill2 = create_draft_bill(db, staff_id=staff.id)
        with pytest.raises(DuplicateBillError):
            confirm_bill(
                db,
                bill_id=bill2.id,
                form_data=BillUpdateInput(
                    supplier_id=sup.id,
                    bill_no="saa   28599",
                    bill_date="2026-11-19",
                    total_minor=98000,
                ),
                staff_id=staff.id,
            )

        # FR-REV-12: Reopen confirmed bill as draft, fix total, re-confirm
        reopened = reopen_bill_as_draft(
            db,
            bill_id=confirmed.id,
            staff_id=staff.id,
            reason="Wrong total typed",
        )
        assert reopened.status == "draft"
        assert reopened.confirmed_at is None
        assert reopened.confirmed_by is None

        reconfirmed = confirm_bill(
            db,
            bill_id=reopened.id,
            form_data=BillUpdateInput(
                supplier_id=sup.id,
                bill_no="SAA 28599",
                bill_date="2026-11-19",
                paper_file_no="Nov-05",
                total_minor=98100,
            ),
            staff_id=staff.id,
        )
        assert reconfirmed.status == "confirmed"
        assert reconfirmed.total_minor == 98100

        # Audit log recorded reopen_as_draft
        reopen_audits = db.query(AuditLog).filter(AuditLog.action == "bill.reopen_as_draft").all()
        assert len(reopen_audits) == 1
        assert reopen_audits[0].reason == "Wrong total typed"

        # Register search works by bill no, supplier, and paper_file_no
        assert len(search_bill_register(db, query="Nov-05", status_filter="confirmed")["entries"]) == 1
        assert len(search_bill_register(db, query="Amman", status_filter="all")["entries"]) == 1
        assert len(search_bill_register(db, query="", status_filter="all")["entries"]) == 2  # confirmed + draft bill2

        # Mismatch calculation
        mismatch, diff = compute_total_mismatch(
            db,
            taxable_minor=10000,
            tax_total_minor=500,
            round_off_minor=0,
            total_minor=12000,
        )
        assert mismatch is True and diff == 1500


def test_slice_1b_duplicate_override_version_conflict_edit_void_and_month_summary(isolated_env) -> None:
    this_month_date = f"{today_iso()[:7]}-02"
    with db_session() as db:
        ensure_default_settings(db)
        mohan = create_staff(db, name="Mohan")
        anita = create_staff(db, name="Anita")
        sup = create_supplier(db, name="Palepu Pharma", gstin="33AAMCP7950M2ZR", staff_id=mohan.id)

        b1 = create_draft_bill(db, staff_id=mohan.id)
        confirm_bill(
            db,
            bill_id=b1.id,
            form_data=BillUpdateInput(
                supplier_id=sup.id,
                bill_no="CB-100",
                bill_date=this_month_date,
                total_minor=50000,
            ),
            staff_id=mohan.id,
        )

        # Duplicate bill blocked without override, and override requires non-empty reason
        b2 = create_draft_bill(db, staff_id=anita.id)
        with pytest.raises(BillValidationError):
            confirm_bill(
                db,
                bill_id=b2.id,
                form_data=BillUpdateInput(
                    supplier_id=sup.id,
                    bill_no="CB-100",
                    bill_date=this_month_date,
                    total_minor=55000,
                ),
                is_duplicate_override=True,
                duplicate_override_reason="   ",
                staff_id=anita.id,
            )

        b2_ok = confirm_bill(
            db,
            bill_id=b2.id,
            form_data=BillUpdateInput(
                supplier_id=sup.id,
                bill_no="CB-100",
                bill_date=this_month_date,
                total_minor=55000,
            ),
            is_duplicate_override=True,
            duplicate_override_reason="Separate parcel same invoice ref",
            staff_id=anita.id,
        )
        assert b2_ok.is_duplicate_override is True
        assert b2_ok.duplicate_override_reason == "Separate parcel same invoice ref"

        # Edit confirmed bill creates immutable BillRevision and checks version
        v_before = b1.version
        edited_b1 = edit_confirmed_bill(
            db,
            bill_id=b1.id,
            form_data=BillUpdateInput(
                supplier_id=sup.id,
                bill_no="CB-100",
                bill_date=this_month_date,
                total_minor=52500,
            ),
            expected_version=v_before,
            reason="Corrected rounding",
            staff_id=mohan.id,
        )
        assert edited_b1.version == v_before + 1
        assert edited_b1.total_minor == 52500

        # Stale version from Anita raises VersionConflictError naming Mohan
        with pytest.raises(VersionConflictError, match="Mohan"):
            edit_confirmed_bill(
                db,
                bill_id=b1.id,
                form_data=BillUpdateInput(
                    supplier_id=sup.id,
                    bill_no="CB-100",
                    bill_date=this_month_date,
                    total_minor=59000,
                ),
                expected_version=v_before,
                staff_id=anita.id,
            )

        revs = list_bill_revisions(db, b1.id)
        assert len(revs) == 1
        assert revs[0][0].revision_no == 1
        assert revs[0][0].reason == "Corrected rounding"
        assert revs[0][1] == "Mohan"

        # Monthly summary before void (525.00 + 550.00 = 1075.00)
        month_from, month_to, _ = resolve_period_dates("month")
        summary_before = build_period_summary_report(db, date_from=month_from, date_to=month_to)["totals"]
        assert summary_before["bills_count"] == 2
        assert summary_before["billed_minor"] == 107500

        # Void b1 (two-step reason required) removes from active monthly total & register all
        with pytest.raises(BillValidationError):
            void_bill(db, bill_id=b1.id, reason="   ", staff_id=anita.id)

        void_bill(db, bill_id=b1.id, reason="Entered wrong invoice", expected_version=edited_b1.version, staff_id=anita.id)
        assert b1.status == "void"
        assert len(list_bill_revisions(db, b1.id)) == 2
        assert len(search_bill_register(db, status_filter="void")["entries"]) == 1
        assert len(search_bill_register(db, status_filter="all")["entries"]) == 1

        summary_after = build_period_summary_report(db, date_from=month_from, date_to=month_to)["totals"]
        assert summary_after["bills_count"] == 1
        assert summary_after["billed_minor"] == 55000
