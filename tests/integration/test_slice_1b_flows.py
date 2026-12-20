"""End-to-end web integration tests for Slice 1B ('Make it safe') features."""

from __future__ import annotations

import io
import re
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.core.db import db_session
from app.core.ids import today_iso
from app.ledger.bill_service import get_bill
from app.main import create_app
from app.ocr.worker import process_next_ocr_job


def _bootstrap(client: TestClient) -> None:
    r = client.post(
        "/bootstrap",
        data={"shop_name": "Sri Ganapathy Medicals", "staff_name": "Mohan"},
        follow_redirects=False,
    )
    assert r.status_code == 303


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


def test_slice_1b_edit_revisions_void_duplicate_override_and_start_totals(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    _bootstrap(client)

    this_month_date = f"{today_iso()[:7]}-03"

    # AJAX upload contract (used by FR-CAP-09 browser retry queue)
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


def test_slice_1b_page_rotate_reorder_and_ocr_worker(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    _bootstrap(client)

    golden_upright = Path(__file__).resolve().parent.parent / "golden" / "golden_01_upright.png"
    up_resp = client.post(
        "/bills/new",
        files=[
            ("files", ("p1.png", _make_png("PAGE ONE"), "image/png")),
            ("files", ("p2.png", golden_upright.read_bytes(), "image/png")),
        ],
        data={"one_bill": "1"},
        follow_redirects=False,
    )
    assert up_resp.status_code == 303
    bill_id = up_resp.headers["location"].rsplit("/", 1)[-1]

    # Drain initial OCR
    assert process_next_ocr_job() is True
    assert process_next_ocr_job() is True

    # Rotate first page 90 deg and move second page left to page 1
    from app.capture.service import list_active_documents

    with db_session() as db:
        docs = list_active_documents(db, bill_id)
        d1_id, d2_id = docs[0].id, docs[1].id

    r_rot = client.post(
        f"/bills/{bill_id}/pages/{d1_id}/rotate",
        data={"angle_deg": "90", "next_view": "review"},
        follow_redirects=False,
    )
    assert r_rot.status_code == 303

    r_move = client.post(
        f"/bills/{bill_id}/pages/{d2_id}/move",
        data={"direction": "left", "next_view": "review"},
        follow_redirects=False,
    )
    assert r_move.status_code == 303

    with db_session() as db:
        reordered = list_active_documents(db, bill_id)
        assert [d.id for d in reordered] == [d2_id, d1_id]
        assert reordered[1].rotation_deg == 90

    # Re-run OCR and confirm rotated + reordered pages still extract golden_01 cleanly
    rerun = client.post(f"/bills/{bill_id}/rerun-ocr", follow_redirects=False)
    assert rerun.status_code == 303
    assert process_next_ocr_job() is True
    assert process_next_ocr_job() is True

    data = client.get(f"/bills/{bill_id}/ocr-data").json()
    assert data["bill"]["bill_no"] == "KPD-4401"
    assert data["bill"]["total_rupees"] == "1590.00"
