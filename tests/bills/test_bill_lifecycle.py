"""A bill's life: confirm, duplicates, version conflicts, edit with history, void, reopen, discard."""

from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError

from app.bills.models import Bill, BillRevision
from app.bills.register import search_bill_register
from app.bills.service import (
    BillUpdateInput,
    DuplicateBillError,
    compute_total_mismatch,
    confirm_bill,
    create_draft_bill,
    edit_confirmed_bill,
    get_bill,
    list_bill_revisions,
    normalise_bill_no,
    reopen_bill_as_draft,
    save_draft_bill,
    void_bill,
)
from app.core.audit import AuditLog
from app.core.db import db_session
from app.core.errors import InputError, VersionConflictError
from app.core.ids import new_id, today_iso, utc_now_iso
from app.core.periods import resolve_period_dates
from app.payments.settlement import get_bill_settlement_map
from app.people.service import create_staff, ensure_default_settings
from app.reports.service import build_period_summary_report
from app.suppliers.service import create_supplier, match_supplier
from app.web.home import get_dashboard_summary
from tests.helpers import confirm_form, confirmed_bill, draft, owner_client


def test_confirmed_bill_cannot_be_cancelled_by_reopen_and_discard(isolated_env) -> None:
    from app.people.service import set_pin

    client = owner_client()
    sup_id, bill_id, version = draft()
    client.post(f"/bills/{bill_id}/confirm", data=confirm_form(sup_id, version, "req-1"), follow_redirects=False)
    with db_session() as db:
        set_pin(db, "4821")
        db.commit()
    # Without the PIN, Reopen is asked for the PIN like Void.
    r = client.post(f"/bills/{bill_id}/reopen", headers={"referer": f"http://testserver/bills/{bill_id}"},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/unlock")
    client.post("/unlock", data={"pin": "4821", "next": "/"})
    client.post(f"/bills/{bill_id}/reopen", data={"reason": "wrong supplier"})
    with db_session() as db:
        assert db.get(Bill, bill_id).status == "draft"
    # A reopened bill is not thrown away with Discard (no reason); it needs Void.
    client.post(f"/bills/{bill_id}/discard")
    with db_session() as db:
        assert db.get(Bill, bill_id).status == "draft"


def _form(sup_id: str, no: str, day: str, total: int) -> BillUpdateInput:
    return BillUpdateInput(supplier_id=sup_id, bill_no=no, bill_date=day, total_minor=total)


def test_duplicate_override_does_not_carry_over_to_a_new_bill_number(isolated_env) -> None:
    with db_session() as db:
        sup = create_supplier(db, name="Tanik Health Care")
        a, b, c = create_draft_bill(db), create_draft_bill(db), create_draft_bill(db)
        confirm_bill(db, bill_id=a.id, form_data=_form(sup.id, "IN1007", "2026-11-12", 526600))
        confirm_bill(db, bill_id=c.id, form_data=_form(sup.id, "IN2000", "2026-11-12", 100))
        confirm_bill(
            db, bill_id=b.id, form_data=_form(sup.id, "IN1007", "2026-11-12", 526600),
            is_duplicate_override=True, duplicate_override_reason="two copies on purpose",
        )
        b = get_bill(db, b.id)
        with pytest.raises(DuplicateBillError):
            edit_confirmed_bill(
                db, bill_id=b.id, form_data=_form(sup.id, "IN2000", "2026-11-12", 100),
                expected_version=b.version, reason="typo",
            )


def test_confirm_duplicate_reopen_and_register_search(isolated_env) -> None:
    with db_session() as db:
        ensure_default_settings(db)
        staff = create_staff(db, name="Mohan")
        sup = create_supplier(db, name="Amman Agencies", gstin="33AASFA3290J1Z8", staff_id=staff.id)

        bill = create_draft_bill(db, paper_file_no="Nov-05", staff_id=staff.id)
        # Empty draft save allowed (FR-REV-04)
        save_draft_bill(db, bill_id=bill.id, form_data=BillUpdateInput(bill_no="SAA 28599"), staff_id=staff.id)

        # Confirm fails if required fields missing
        with pytest.raises(InputError):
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


def test_duplicate_override_version_conflict_edit_void_and_month_summary(isolated_env) -> None:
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
        with pytest.raises(InputError):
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
        with pytest.raises(InputError):
            void_bill(db, bill_id=b1.id, reason="   ", staff_id=anita.id)

        void_bill(db, bill_id=b1.id, reason="Entered wrong invoice", expected_version=edited_b1.version, staff_id=anita.id)
        assert b1.status == "void"
        assert len(list_bill_revisions(db, b1.id)) == 2
        assert len(search_bill_register(db, status_filter="void")["entries"]) == 1
        assert len(search_bill_register(db, status_filter="all")["entries"]) == 1

        summary_after = build_period_summary_report(db, date_from=month_from, date_to=month_to)["totals"]
        assert summary_after["bills_count"] == 1
        assert summary_after["billed_minor"] == 55000


def test_confirmed_bill_constraints_and_duplicate_partial_index(isolated_env) -> None:
    with db_session() as db:
        sup = create_supplier(db, name="Amman Agencies", gstin="33AASFA3290J1Z8")
        db.commit()

    # Draft bill may have null header fields
    with db_session() as db:
        draft = Bill(
            id=new_id(),
            status="draft",
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
        )
        db.add(draft)
        db.commit()

    # Confirmed bill without required fields fails CHECK constraint
    with pytest.raises(IntegrityError):
        with db_session() as db:
            bad = Bill(
                id=new_id(),
                supplier_id=sup.id,
                bill_no=None,
                bill_date="2026-11-19",
                total_minor=98000,
                status="confirmed",
                created_at=utc_now_iso(),
                updated_at=utc_now_iso(),
            )
            db.add(bad)

    # Duplicate confirmed bill with same (supplier_id, bill_no_normalised, bill_date) blocked
    with db_session() as db:
        b1 = Bill(
            id=new_id(),
            supplier_id=sup.id,
            bill_no="SAA 28599",
            bill_no_normalised=normalise_bill_no("SAA 28599"),
            bill_date="2026-11-19",
            total_minor=98000,
            status="confirmed",
            confirmed_at=utc_now_iso(),
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
        )
        db.add(b1)
        db.commit()

    with pytest.raises(IntegrityError):
        with db_session() as db:
            b2 = Bill(
                id=new_id(),
                supplier_id=sup.id,
                bill_no="saa   28599",
                bill_no_normalised=normalise_bill_no("saa   28599"),
                bill_date="2026-11-19",
                total_minor=98000,
                status="confirmed",
                confirmed_at=utc_now_iso(),
                created_at=utc_now_iso(),
                updated_at=utc_now_iso(),
            )
            db.add(b2)

    with db_session() as db:
        matched, score = match_supplier(db, gstin="33aasfa3290j1z8", name=None)
        assert matched is not None and score == 1.0
        summary = get_dashboard_summary(db)
        assert summary.drafts_waiting == 1


def test_reopen_as_draft_keeps_a_revision(isolated_env) -> None:
    with db_session() as db:
        sup = create_supplier(db, name="Reopen Co", gstin=None)
        bill = confirmed_bill(db, sup.id, "R-1", 1000)
        db.commit()
        reopen_bill_as_draft(db, bill_id=bill.id)
        db.commit()
        assert db.query(BillRevision).filter(BillRevision.bill_id == bill.id).count() == 1


def test_bill_numbers_with_different_punctuation_are_duplicates(isolated_env) -> None:
    from app.bills.service import DuplicateBillError

    with db_session() as db:
        sup = create_supplier(db, name="Dup Co", gstin=None)
        confirmed_bill(db, sup.id, "INV/12", 1000)
        db.commit()
        with pytest.raises(DuplicateBillError):
            confirmed_bill(db, sup.id, "inv-12", 1000)


def test_due_date_is_stored_on_confirm_and_credit_day_changes_do_not_move_it(isolated_env) -> None:
    from app.bills.service import edit_confirmed_bill, get_bill
    from app.payments.settlement import get_bill_settlement_map
    from app.suppliers.service import create_supplier

    with db_session() as db:
        slow = create_supplier(db, name="Thirty Co", gstin=None, credit_days=30)
        cash = create_supplier(db, name="Cash Co", gstin=None, credit_days=0)
        b30 = confirmed_bill(db, slow.id, "T-1", 1000, bill_date="2026-11-01")
        b0 = confirmed_bill(db, cash.id, "C-1", 1000, bill_date="2026-11-01")
        assert (b30.due_date, b0.due_date) == ("2026-12-01", "2026-11-01")

        slow.credit_days = 90
        smap = get_bill_settlement_map(db, bill_ids=[b30.id, b0.id], as_of_date="2026-12-02")
        assert smap[b30.id].effective_due_date == "2026-12-01" and smap[b30.id].is_overdue
        assert smap[b0.id].is_overdue  # credit days 0: due on the bill date, not "never overdue"

        # Editing with the due-date box cleared stores a fresh one from today's credit days.
        edit_confirmed_bill(
            db, bill_id=b30.id, expected_version=get_bill(db, b30.id).version,
            form_data=BillUpdateInput(supplier_id=slow.id, bill_no="T-1", bill_date="2026-11-01", total_minor=1000),
        )
        assert b30.due_date == "2027-01-30"
