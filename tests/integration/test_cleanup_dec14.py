"""2026-12-14 clean-up: "Already entered" tag, Discard draft, OCR after confirm, duplicate override, shop time."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.core.db import db_session
from app.core.ids import local_day_utc_bounds, today_iso
from app.bills.service import (
    BillUpdateInput,
    confirm_bill,
    create_draft_bill,
    DuplicateBillError,
    edit_confirmed_bill,
    get_bill,
    save_draft_bill,
)
from app.ocr.drafts import apply_ocr_result_to_draft
from app.bills.lines import list_bill_lines
from app.suppliers.service import create_supplier
from app.main import create_app
from app.ocr.lines import ParsedLine
from app.ocr.parser import ParsedBill


def _client() -> TestClient:
    client = TestClient(create_app(run_startup_migrations=False))
    client.post("/bootstrap", data={"shop_name": "Sri Ganapathy Medicals", "staff_name": "Mohan"})
    return client


def _form(sup_id: str, no: str, day: str, total: int) -> BillUpdateInput:
    return BillUpdateInput(supplier_id=sup_id, bill_no=no, bill_date=day, total_minor=total)


def test_rephotographed_bill_is_tagged_in_drafts_register_and_can_be_discarded(isolated_env) -> None:
    client = _client()
    with db_session() as db:
        sup = create_supplier(db, name="MedIline agencies")
        first = create_draft_bill(db)
        confirm_bill(db, bill_id=first.id, form_data=_form(sup.id, "26-27/S/47411", "2026-12-03", 303909))
        again = create_draft_bill(db)
        # OCR misread the date, so the Confirm block would not catch it; the tag still does.
        save_draft_bill(db, bill_id=again.id, form_data=_form(sup.id, "26-27 S 47411", "2026-12-08", 303909))
        db.commit()
        first_id, again_id = first.id, again.id

    drafts = client.get("/drafts").text
    assert "Already entered" in drafts and f'href="/bills/{first_id}"' in drafts
    [item] = client.get("/drafts/poll").json()["items"]
    assert item["entered_as_url"] == f"/bills/{first_id}"
    register = client.get("/bills", params={"status_filter": "all"}).text
    assert "Already entered" in register
    assert "already confirmed" in client.get(f"/bills/{again_id}").text

    r = client.post(f"/bills/{again_id}/discard", follow_redirects=False)
    assert r.headers["location"] == "/drafts?discarded=1"
    assert "Draft discarded" in client.get(r.headers["location"]).text
    with db_session() as db:
        assert get_bill(db, again_id).status == "void"
        assert get_bill(db, first_id).status == "confirmed"
    # A confirmed bill cannot be discarded
    client.post(f"/bills/{first_id}/discard")
    with db_session() as db:
        assert get_bill(db, first_id).status == "confirmed"


def test_ocr_finishing_after_confirm_does_not_change_the_bill(isolated_env) -> None:
    with db_session() as db:
        sup = create_supplier(db, name="Subam Pharma")
        bill = create_draft_bill(db)
        confirm_bill(db, bill_id=bill.id, form_data=_form(sup.id, "A003753", "2026-11-11", 336900))
        line = ParsedLine(line_no=1, raw_text="GUTLYTE", description="GUTLYTE", batch_no="GUT1002", mrp_minor=3300)
        late = ParsedBill(bill_no="WRONG", total_minor=1, lines=[line])
        apply_ocr_result_to_draft(
            db, bill_id=bill.id, parsed=late, raw_text="x", avg_confidence=0.9,
            matched_supplier_id=None, engine_name="test",
        )
        bill = get_bill(db, bill.id)
        assert (bill.bill_no, bill.total_minor) == ("A003753", 336900)
        assert [ln.batch_no for ln in list_bill_lines(db, bill.id)] == ["GUT1002"]  # lines only, as none existed
        late.lines = []
        apply_ocr_result_to_draft(
            db, bill_id=bill.id, parsed=late, raw_text="x", avg_confidence=0.9,
            matched_supplier_id=None, engine_name="test",
        )
        assert len(list_bill_lines(db, bill.id)) == 1  # existing lines are kept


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


def test_supplier_form_with_blank_credit_days_is_saved(isolated_env) -> None:
    client = _client()
    r = client.post("/suppliers", data={"name": "Amman Agencies", "credit_days": ""}, follow_redirects=False)
    assert r.status_code == 303


def test_today_is_shop_time_not_pc_time() -> None:
    now_ist = datetime.now(UTC).timestamp() + 330 * 60
    assert today_iso() == datetime.fromtimestamp(now_ist, UTC).date().isoformat()
    assert local_day_utc_bounds("2026-12-14") == ("2026-12-13T18:30:00Z", "2026-12-14T18:30:00Z")
