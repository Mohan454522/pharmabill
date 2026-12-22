"""Checking drafts and confirming them on the bill page."""

from __future__ import annotations

import io
import re

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.bills.drafts import count_drafts
from app.bills.lines import list_bill_lines, replace_ocr_lines
from app.bills.models import Bill
from app.bills.routes.drafts import _ocr_label
from app.bills.service import (
    AlreadyConfirmedError,
    BillUpdateInput,
    confirm_bill,
    create_draft_bill,
    edit_confirmed_bill,
    get_bill,
    save_draft_bill,
)
from app.core.db import db_session
from app.core.ids import today_iso
from app.main import create_app
from app.ocr.drafts import apply_ocr_result_to_draft
from app.ocr.lines import ParsedLine
from app.ocr.parser import ParsedBill
from app.suppliers.service import create_supplier
from tests.helpers import bootstrap, confirm_form, draft, owner_client, staff_device


def test_manual_bill_confirm_reopen_and_register(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    bootstrap(client)

    # Create manual bill
    r_man = client.post("/bills/manual", data={"paper_file_no": "M-12"}, follow_redirects=False)
    assert r_man.status_code == 303
    bill_url = r_man.headers["location"]
    bill_id = bill_url.rsplit("/", 1)[-1]

    # Review page loads
    rev = client.get(bill_url)
    assert rev.status_code == 200
    assert "<h1 class=\"page-title\">Check bill</h1>" in rev.text

    # Add inline supplier via JSON API
    sup_resp = client.post(
        f"/bills/{bill_id}/suppliers/inline",
        headers={"Accept": "application/json"},
        data={"name": "Kaveri Distributors", "gstin": "33AAACK1111A1ZP"},
    )
    assert sup_resp.status_code == 200
    sup_id = sup_resp.json()["id"]

    # Confirm bill
    req_match = re.search(r'name="request_id" value="([^"]+)"', rev.text)
    assert req_match is not None
    r_conf = client.post(
        f"/bills/{bill_id}/confirm",
        data={
            "supplier_id": sup_id,
            "bill_no": "INV-900",
            "bill_date": "2026-11-20",
            "paper_file_no": "M-12",
            "total_rupees": "1250.50",
            "request_id": req_match.group(1),
        },
        follow_redirects=False,
    )
    assert r_conf.status_code == 303

    # Confirmed view shows Reopen as Draft button
    view_resp = client.get(bill_url)
    assert view_resp.status_code == 200
    assert "Reopen as draft" in view_resp.text
    assert "INV-900" in view_resp.text

    # Reopen as draft and verify it returns to editable draft
    r_reopen = client.post(
        f"/bills/{bill_id}/reopen",
        data={"reason": "Fix bill number"},
        follow_redirects=False,
    )
    assert r_reopen.status_code == 303
    reopened_page = client.get(r_reopen.headers["location"])
    assert "Bill reopened as draft" in reopened_page.text
    assert 'id="review-form"' in reopened_page.text

    # Re-confirm with corrected bill number
    client.post(
        f"/bills/{bill_id}/confirm",
        data={
            "supplier_id": sup_id,
            "bill_no": "INV-901",
            "bill_date": "2026-11-20",
            "paper_file_no": "M-12",
            "total_rupees": "1250.50",
        },
        follow_redirects=False,
    )

    # Bill Register finds by bill no and paper file no
    reg = client.get("/bills", params={"q": "INV-901", "status_filter": "confirmed"})
    assert reg.status_code == 200
    assert "Kaveri Distributors" in reg.text
    assert "₹1,250.50" in reg.text


def test_inline_edit_supplier_updates_dropdown_and_confirmed_bill(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    bootstrap(client)

    man = client.post("/bills/manual", follow_redirects=False)
    assert man.status_code == 303
    bill_id = man.headers["location"].rsplit("/", 1)[-1]

    created = client.post(
        f"/bills/{bill_id}/suppliers/inline",
        headers={"Accept": "application/json"},
        data={"name": "City Pharrma Typo", "gstin": "33AAMCC8131H1ZP", "phone": "111", "credit_days": "10"},
    )
    assert created.status_code == 200
    sup_id = created.json()["id"]

    # Review page renders the owner's Edit supplier button & sheet when a supplier is linked
    rev_html = client.get(f"/bills/{bill_id}").text
    assert 'id="toggle-edit-supplier"' in rev_html
    assert 'id="bc-sup-edit"' in rev_html

    # Invalid blank name returns JSON 400 cleanly
    bad_edit = client.post(
        f"/bills/{bill_id}/suppliers/inline-edit",
        headers={"Accept": "application/json"},
        data={"supplier_id": sup_id, "name": "   ", "gstin": "33AAMCC8131H1ZP"},
    )
    assert bad_edit.status_code == 400
    assert "empty" in bad_edit.json()["error"].lower()

    # Valid edit updates name, GSTIN, phone, credit_days cleanly
    edited = client.post(
        f"/bills/{bill_id}/suppliers/inline-edit",
        headers={"Accept": "application/json"},
        data={
            "supplier_id": sup_id,
            "name": "City Pharma Private Limited",
            "gstin": "33aamcc8131h1zp",
            "phone": "9876543210",
            "credit_days": "21",
        },
    )
    assert edited.status_code == 200
    assert edited.json() == {
        "id": sup_id,
        "name": "City Pharma Private Limited",
        "gstin": "33AAMCC8131H1ZP",
        "phone": "9876543210",
        "credit_days": 21,
    }

    # Confirming and searching Bill Register reflects corrected supplier name (single DB source of truth)
    conf = client.post(
        f"/bills/{bill_id}/confirm",
        data={
            "supplier_id": sup_id,
            "bill_no": "CP-100",
            "bill_date": "2026-12-03",
            "total_rupees": "500.00",
        },
        follow_redirects=False,
    )
    assert conf.status_code == 303
    reg_html = client.get("/bills?q=City+Pharma+Private+Limited").text
    assert "City Pharma Private Limited" in reg_html
    assert "City Pharrma Typo" not in reg_html


def _make_png(label: str, *, rotate_cw: int = 0) -> bytes:
    img = Image.new("RGB", (500, 300), "white")
    draw = ImageDraw.Draw(img)
    draw.text((30, 30), label, fill="black")
    if rotate_cw == 90:
        img = img.rotate(-90, expand=True)
    elif rotate_cw == 180:
        img = img.rotate(180, expand=True)
    elif rotate_cw == 270:
        img = img.rotate(90, expand=True)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_edit_revisions_void_duplicate_override_and_home_totals(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    bootstrap(client)

    this_month_date = f"{today_iso()[:7]}-03"

    # AJAX upload contract (used by the browser retry queue)
    ajax_bad = client.post(
        "/bills/new",
        headers={"x-pharmabill-ajax": "1"},
        files={"files": ("bad.heic", b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00", "image/heic")},
    )
    assert ajax_bad.status_code == 400
    assert "HEIC" in ajax_bad.json()["error"]

    ajax_ok = client.post(
        "/bills/new",
        headers={"x-pharmabill-ajax": "1"},
        files={"files": ("b1.png", _make_png("BILL 1"), "image/png")},
    )
    assert ajax_ok.status_code == 200
    b1_url = ajax_ok.json()["redirect_url"]
    b1_id = b1_url.rsplit("/", 1)[-1]

    sup = client.post(
        f"/bills/{b1_id}/suppliers/inline",
        headers={"Accept": "application/json"},
        data={"name": "Amman Agencies", "gstin": "33AASFA3290J1Z8"},
    ).json()

    rev_page = client.get(b1_url)
    req1 = re.search(r'name="request_id" value="([^"]+)"', rev_page.text).group(1)
    ver1 = re.search(r'name="expected_version" value="([^"]+)"', rev_page.text).group(1)

    c1 = client.post(
        f"/bills/{b1_id}/confirm",
        data={
            "supplier_id": sup["id"],
            "bill_no": "INV-1B-1",
            "bill_date": this_month_date,
            "total_rupees": "1200.00",
            "request_id": req1,
            "expected_version": ver1,
        },
        follow_redirects=False,
    )
    assert c1.status_code == 303

    # Read-only confirmed bill shows Edit Bill & Void Bill buttons + Start page shows monthly billed total
    confirmed_html = client.get(b1_url).text
    assert 'id="edit-confirmed-btn"' in confirmed_html
    assert 'action="/bills/' + b1_id + '/void"' in confirmed_html  # Void dialog (owner)
    assert "History (0)" in confirmed_html

    start_html = client.get("/").text
    assert "This month" in start_html and "Bills (1)" in start_html
    assert "₹1,200.00" in start_html

    # Open Edit mode (?edit=1) and test stale version conflict + valid edit creating Revision #1
    edit_page = client.get(f"{b1_url}?edit=1").text
    assert "Edit confirmed bill" in edit_page and 'id="bc-edit-dialog"' in edit_page

    stale_edit = client.post(
        f"/bills/{b1_id}/edit",
        data={
            "supplier_id": sup["id"],
            "bill_no": "INV-1B-1",
            "bill_date": this_month_date,
            "total_rupees": "1250.00",
            "expected_version": "0",
            "reason": "Stale attempt",
        },
    )
    assert stale_edit.status_code == 409
    assert "Reload the page before saving" in stale_edit.text

    with db_session() as db:
        curr_ver = str(get_bill(db, b1_id).version)

    ok_edit = client.post(
        f"/bills/{b1_id}/edit",
        data={
            "supplier_id": sup["id"],
            "bill_no": "INV-1B-1",
            "bill_date": this_month_date,
            "total_rupees": "1250.50",
            "expected_version": curr_ver,
            "reason": "Corrected grand total",
        },
        follow_redirects=False,
    )
    assert ok_edit.status_code == 303
    after_edit_html = client.get(b1_url).text
    assert "History (1)" in after_edit_html
    assert "Corrected grand total" in after_edit_html
    assert "₹1,250.50" in after_edit_html and "₹1,200.00" in after_edit_html  # new total + value before the edit

    # Duplicate bill blocked (409 + override box), then confirmed via is_duplicate_override=1 + reason
    b2 = client.post("/bills/manual", follow_redirects=False)
    b2_id = b2.headers["location"].rsplit("/", 1)[-1]
    dup_resp = client.post(
        f"/bills/{b2_id}/confirm",
        data={
            "supplier_id": sup["id"],
            "bill_no": "INV-1B-1",
            "bill_date": this_month_date,
            "total_rupees": "400.00",
        },
    )
    assert dup_resp.status_code == 409
    assert 'id="bc-dup-dialog"' in dup_resp.text and 'name="is_duplicate_override" value="1"' in dup_resp.text
    assert f'/bills/{b1_id}' in dup_resp.text

    dup_override_ok = client.post(
        f"/bills/{b2_id}/confirm",
        data={
            "supplier_id": sup["id"],
            "bill_no": "INV-1B-1",
            "bill_date": this_month_date,
            "total_rupees": "400.00",
            "is_duplicate_override": "1",
            "duplicate_override_reason": "Two parcels sharing supplier invoice number",
        },
        follow_redirects=False,
    )
    assert dup_override_ok.status_code == 303

    # Start page reflects 1250.50 + 400.00 = 1650.50 this month
    assert "₹1,650.50" in client.get("/").text

    # Two-step Void requires confirmation checkbox and reason
    bad_void = client.post(
        f"/bills/{b2_id}/void",
        data={"reason": "Test", "confirm_void": "0"},
    )
    assert bad_void.status_code == 400

    with db_session() as db:
        v_b2 = str(get_bill(db, b2_id).version)
    ok_void = client.post(
        f"/bills/{b2_id}/void",
        data={"reason": "Wrong entry", "confirm_void": "1", "expected_version": v_b2},
        follow_redirects=False,
    )
    assert ok_void.status_code == 303
    void_html = client.get(b2_url := f"/bills/{b2_id}").text
    assert "Voided " in void_html and "Wrong entry" in void_html  # banner: when, who, why
    assert 'id="edit-confirmed-btn"' not in void_html and "/void\"" not in void_html  # no owner actions left
    assert "History (1)" in void_html
    assert "INV-1B-1" in client.get("/bills?status_filter=void").text


def test_confirm_opens_next_draft_then_all_done(isolated_env) -> None:
    client = TestClient(create_app(run_startup_migrations=False))
    client.post("/bootstrap", data={"shop_name": "Shop", "staff_name": "Mohan"}, follow_redirects=False)
    with db_session() as db:
        sup = create_supplier(db, name="Queue Pharma", gstin=None)
        first, second = create_draft_bill(db), create_draft_bill(db)
        db.commit()
        sup_id, ids = sup.id, [(first.id, first.version), (second.id, second.version)]
        assert count_drafts(db) == 2

    page = client.get(f"/bills/{ids[0][0]}").text
    assert f'href="/bills/{ids[1][0]}"' in page and 'href="/bills/new"' not in page  # Next bill; Add bill is in the menu only

    def confirm(bill_id: str, version: int, no: str):
        return client.post(
            f"/bills/{bill_id}/confirm",
            data={"supplier_id": sup_id, "bill_no": no, "bill_date": "2026-12-01", "total_rupees": "100",
                  "expected_version": str(version), "request_id": f"req-{no}"},
            follow_redirects=False,
        )

    r = confirm(*ids[0], "Q-1")
    assert r.status_code == 303 and r.headers["location"] == f"/bills/{ids[1][0]}?banner=next&prev={ids[0][0]}"
    nxt = client.get(r.headers["location"]).text
    assert "Bill confirmed. Next bill" in nxt and f'href="/bills/{ids[0][0]}"' in nxt  # toast + Previous bill
    r = confirm(*ids[1], "Q-2")
    assert r.headers["location"] == f"/bills/{ids[1][0]}?banner=all_done"
    assert "No more bills waiting" in client.get(r.headers["location"]).text


def test_reading_chip_and_drafts_poll_use_shop_formats(isolated_env) -> None:
    st = {"state": "running", "done_pages": 1, "total_pages": 3, "failed_pages": 0, "running": True}
    assert _ocr_label(st) == "Reading 1 of 3"
    assert _ocr_label({**st, "state": "failed", "running": False}) == "Could not read"

    client = owner_client()
    _sup_id, bill_id, _version = draft()
    with db_session() as db:
        db.get(Bill, bill_id).total_minor = 18420000
        db.commit()
    item = client.get("/drafts/poll").json()["items"][0]
    assert item["total"] == "₹1,84,200.00" and item["label"] == "Typed"
    page = client.get("/drafts").text
    assert "₹1,84,200.00" in page and f'action="/bills/{bill_id}/discard"' in page  # Discard opens a dialog


def test_owner_actions_and_supplier_edit_are_hidden_for_staff(isolated_env) -> None:
    owner = owner_client()
    sup_id, bill_id, version = draft()
    phone = staff_device(owner)
    assert 'id="toggle-edit-supplier"' not in phone.get(f"/bills/{bill_id}").text
    assert owner.post(f"/bills/{bill_id}/confirm", data=confirm_form(sup_id, version, "req-1")).status_code == 200

    owner_view = owner.get(f"/bills/{bill_id}").text
    assert 'id="edit-confirmed-btn"' in owner_view
    assert f'action="/bills/{bill_id}/void"' in owner_view and f'action="/bills/{bill_id}/reopen"' in owner_view
    assert "₹3,369.00" in owner_view and "Pay this bill" in owner_view

    staff_view = phone.get(f"/bills/{bill_id}").text
    assert "₹3,369.00" in staff_view and "Pay this bill" in staff_view
    assert 'id="edit-confirmed-btn"' not in staff_view
    assert "/void" not in staff_view and "/reopen" not in staff_view


def test_stale_edit_offers_reload(isolated_env) -> None:
    owner = owner_client()
    sup_id, bill_id, version = draft()
    owner.post(f"/bills/{bill_id}/confirm", data=confirm_form(sup_id, version, "req-1"))
    stale = owner.post(f"/bills/{bill_id}/edit", data={**confirm_form(sup_id, 0, "req-2"), "reason": "typo"})
    assert stale.status_code == 409
    assert "Someone changed this on another phone." in stale.text
    assert f'href="/bills/{bill_id}?edit=1"' in stale.text  # Reload keeps the owner in edit mode


def test_confirm_pressed_twice_saves_lines_once(isolated_env) -> None:
    client = owner_client()
    sup_id, bill_id, version = draft()
    data = confirm_form(sup_id, version, "req-double")
    first = client.post(f"/bills/{bill_id}/confirm", data=data, follow_redirects=False)
    second = client.post(f"/bills/{bill_id}/confirm", data=data, follow_redirects=False)
    assert first.status_code == 303 and second.status_code == 303
    with db_session() as db:
        assert len(list_bill_lines(db, bill_id)) == 1  # was 2


def test_old_page_on_phone_cannot_wipe_a_confirmed_bill(isolated_env) -> None:
    client = owner_client()
    sup_id, bill_id, version = draft()
    r = client.post(f"/bills/{bill_id}/confirm", data=confirm_form(sup_id, version, "req-pc"), follow_redirects=False)
    assert r.status_code == 303
    with db_session() as db:
        [line] = list_bill_lines(db, bill_id)
        line_id = line.id
    # The phone still shows the draft and sends it with the line cleared (and a new request id).
    stale = confirm_form(sup_id, version, "req-phone", line_ids=(line_id,), descs=("",))
    r = client.post(f"/bills/{bill_id}/confirm", data=stale, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("banner=already_confirmed")
    with db_session() as db:
        assert len(list_bill_lines(db, bill_id)) == 1  # was 0
        assert db.get(Bill, bill_id).status == "confirmed"
    page = client.get(r.headers["location"])
    assert "already confirmed" in page.text


def test_next_bill_skips_rephotos_and_never_read_drafts(isolated_env) -> None:
    from app.capture.models import Document
    from app.bills.service import confirm_bill
    from app.bills.drafts import next_draft
    from app.bills.service import BillUpdateInput

    with db_session() as db:
        sup = create_supplier(db, name="Queue Pharma", gstin=None)
        done = create_draft_bill(db)
        confirm_bill(db, bill_id=done.id, form_data=BillUpdateInput(
            supplier_id=sup.id, bill_no="A-1", bill_date="2026-12-01", total_minor=1000))
        rephoto = create_draft_bill(db)  # the same paper photographed again
        rephoto.bill_no, rephoto.bill_no_normalised, rephoto.supplier_id = "A-1", "A1", sup.id
        never_read = create_draft_bill(db)
        db.add(Document(bill_id=never_read.id, storage_path="x.jpg", sha256="0" * 64, mime="image/jpeg"))
        typed_by_hand = create_draft_bill(db)  # no photo: a real bill typed in
        db.commit()
        nxt, waiting = next_draft(db)
        assert nxt is not None and nxt.id == typed_by_hand.id and waiting == 1


def test_save_draft_conflict_keeps_what_was_typed(isolated_env) -> None:
    """Two people save the same draft: the second sees the conflict with their own typing kept."""
    client = owner_client()
    sup_id, bill_id, version = draft()
    first = {"supplier_id": sup_id, "bill_no": "FIRST-1", "expected_version": str(version),
             "line_id": ["new"], "line_desc": ["DOLO 650"], "line_batch": [""], "line_exp": [""],
             "line_mrp": [""], "line_rate": [""], "line_qty": [""]}
    assert client.post(f"/bills/{bill_id}/save", data=first, follow_redirects=False).status_code == 303
    second = dict(first, bill_no="TYPED-BY-PHONE", line_desc=["AZEE 500 TYPED"], line_batch=["AZ9"])
    r = client.post(f"/bills/{bill_id}/save", data=second, follow_redirects=False)
    assert r.status_code == 409
    assert 'value="TYPED-BY-PHONE"' in r.text and "AZEE 500 TYPED" in r.text and "AZ9" in r.text


def _form(sup_id: str, no: str, day: str, total: int) -> BillUpdateInput:
    return BillUpdateInput(supplier_id=sup_id, bill_no=no, bill_date=day, total_minor=total)


def test_rephotographed_bill_is_tagged_in_drafts_register_and_can_be_discarded(isolated_env) -> None:
    client = owner_client()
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


def test_second_phone_cannot_confirm_a_draft_it_loaded_before_the_first_one(isolated_env) -> None:
    sup_id, bill_id, version = draft()
    with db_session() as slow, db_session() as fast:
        assert get_bill(slow, bill_id).status == "draft"  # loaded, then the other phone confirms first
        for db, total in ((fast, 100000), (slow, 50000)):
            form = BillUpdateInput(supplier_id=sup_id, bill_no="K1", bill_date="2026-11-11", total_minor=total)
            if db is slow:
                with pytest.raises(AlreadyConfirmedError):
                    confirm_bill(db, bill_id=bill_id, form_data=form, expected_version=version)
            else:
                confirm_bill(db, bill_id=bill_id, form_data=form, expected_version=version)
                db.commit()
    with db_session() as db:
        assert get_bill(db, bill_id).total_minor == 100000


def test_lines_read_again_on_another_phone_are_shown_not_doubled(isolated_env) -> None:
    client = owner_client()
    sup_id, bill_id, version = draft()
    with db_session() as db:
        replace_ocr_lines(db, bill_id=bill_id, lines=[ParsedLine(line_no=1, raw_text="x", description="OLD READ")])
        db.commit()
        old_id = list_bill_lines(db, bill_id)[0].id
        replace_ocr_lines(db, bill_id=bill_id, lines=[ParsedLine(line_no=1, raw_text="x", description="NEW READ")])
        db.commit()
    form = confirm_form(sup_id, version, "req-stale", line_ids=(old_id,), descs=("OLD READ",))
    r = client.post(f"/bills/{bill_id}/confirm", data=form)
    assert r.status_code == 400 and "read again" in r.text
    assert "NEW READ" in r.text and "OLD READ" not in r.text  # the fresh lines, so Confirm works next time
    assert 'value="A003753"' in r.text  # what was typed above stays
    with db_session() as db:
        assert [ln.description for ln in list_bill_lines(db, bill_id)] == ["NEW READ"]
        assert get_bill(db, bill_id).status == "draft"


def test_typed_values_stay_when_another_phone_saved_first(isolated_env) -> None:
    client = owner_client()
    sup_id, bill_id, version = draft()
    client.post(f"/bills/{bill_id}/save", data={"supplier_id": sup_id, "expected_version": str(version)})
    r = client.post(f"/bills/{bill_id}/confirm", data=confirm_form(sup_id, version, "req-late"))
    assert r.status_code == 409 and 'value="A003753"' in r.text and "GUTLYTE GS POWDER" in r.text


def test_automatic_due_date_follows_a_corrected_bill_date_and_a_typed_one_stays(isolated_env) -> None:
    with db_session() as db:
        sup = create_supplier(db, name="Due Pharma", credit_days=30)
        auto, typed = create_draft_bill(db), create_draft_bill(db)

        def form(no, day, due=None):
            return BillUpdateInput(supplier_id=sup.id, bill_no=no, bill_date=day, due_date=due, total_minor=1000)

        confirm_bill(db, bill_id=auto.id, form_data=form("D1", "2027-01-11"))
        confirm_bill(db, bill_id=typed.id, form_data=form("D2", "2027-01-11", "2027-01-20"))
        assert auto.due_date == "2027-02-10"
        for bill, no in ((auto, "D1"), (typed, "D2")):
            edit_confirmed_bill(db, bill_id=bill.id, form_data=form(no, "2026-11-11", bill.due_date), expected_version=bill.version)
        assert (auto.due_date, typed.due_date) == ("2026-12-11", "2027-01-20")


def test_badge_counts_only_what_next_bill_opens(isolated_env) -> None:
    with db_session() as db:
        sup = create_supplier(db, name="Repeat Pharma")
        for confirm in (True, False):
            bill = create_draft_bill(db)
            form = BillUpdateInput(supplier_id=sup.id, bill_no="R1", bill_date="2026-11-11", total_minor=1000)
            confirm_bill(db, bill_id=bill.id, form_data=form) if confirm else save_draft_bill(db, bill_id=bill.id, form_data=form)
        db.commit()
        assert count_drafts(db) == 0  # the only draft repeats a confirmed bill
