"""End-to-end web integration tests for Slice 1A Part 2 screens and APIs."""

from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.db import db_session
from app.ledger.bill_service import get_bill
from app.main import create_app
from app.ocr.worker import process_next_ocr_job


def _bootstrap_client(client: TestClient) -> None:
    r = client.post(
        "/bootstrap",
        data={"shop_name": "Sri Ganapathy Medicals", "staff_name": "Mohan"},
        follow_redirects=False,
    )
    assert r.status_code == 303


def test_manual_bill_confirm_reopen_and_register(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    _bootstrap_client(client)

    # Create manual bill
    r_man = client.post("/bills/manual", data={"paper_file_no": "M-12"}, follow_redirects=False)
    assert r_man.status_code == 303
    bill_url = r_man.headers["location"]
    bill_id = bill_url.rsplit("/", 1)[-1]

    # Review page loads
    rev = client.get(bill_url)
    assert rev.status_code == 200
    assert "Review &amp; Confirm Bill" in rev.text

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

    # Confirmed view shows Reopen as Draft button (FR-REV-12)
    view_resp = client.get(bill_url)
    assert view_resp.status_code == 200
    assert "Reopen as Draft" in view_resp.text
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
    assert "Confirm Bill" in reopened_page.text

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
    assert "1250.50" in reg.text


def test_upload_staging_ocr_polling_and_heic_rejection(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    _bootstrap_client(client)

    # HEIC upload gives clear error (D17)
    heic_bytes = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00"
    bad_up = client.post(
        "/bills/new",
        files={"files": ("photo.heic", heic_bytes, "image/heic")},
        data={"source_channel": "phone_camera"},
    )
    assert bad_up.status_code == 400
    assert "HEIC photos are not supported yet" in bad_up.text

    # 1-step Upload: 1 file goes straight to Review (/bills/{id}) with OCR already queued
    pdf_path = Path(__file__).resolve().parent.parent / "golden" / "golden_05_digital_multipage.pdf"
    r_up = client.post(
        "/bills/new",
        files={"files": ("invoice.pdf", pdf_path.read_bytes(), "application/pdf")},
        data={"source_channel": "file_upload", "paper_file_no": "P-77", "upload_mode": "separate"},
        follow_redirects=False,
    )
    assert r_up.status_code == 303
    bill_url = r_up.headers["location"]
    assert bill_url.startswith("/bills/") and "/capture" not in bill_url
    bill_id = bill_url.split("/bills/")[1].split("/")[0]

    # Before worker runs, status shows queued and apply box stays hidden in HTML + CSS
    st_before = client.get(f"/bills/{bill_id}/ocr-status").json()
    assert st_before["running"] is True
    rev_while_running = client.get(f"/bills/{bill_id}")
    assert rev_while_running.status_code == 200
    assert 'data-ocr-running="1"' in rev_while_running.text
    assert re.search(r'<div id="ocr-apply-box"[^>]*\bhidden\b', rev_while_running.text) is not None

    css_resp = client.get("/static/css/app.css")
    assert css_resp.status_code == 200
    assert "[hidden]" in css_resp.text and "display: none !important;" in css_resp.text

    # Process OCR job synchronously
    assert process_next_ocr_job() is True

    # Polling endpoints return done + extracted data + lines + raw text + warnings
    st_after = client.get(f"/bills/{bill_id}/ocr-status").json()
    assert st_after["state"] == "done"
    assert st_after["running"] is False

    data_after = client.get(f"/bills/{bill_id}/ocr-data").json()
    assert data_after["bill"]["bill_no"] == "SIS26-1104"
    assert data_after["bill"]["total_rupees"] == "7000.00"
    assert len(data_after["bill"]["ocr_raw_text"]) > 0
    assert data_after["line_count"] >= 1
    assert 'name="line_desc"' in data_after["lines_html"]
    assert "warnings" in data_after and "total_mismatch" in data_after["warnings"]

    # Both PDF page previews serve PNGs via document ULID and apply box remains hidden when no conflict
    rev_page = client.get(f"/bills/{bill_id}")
    assert rev_page.status_code == 200
    assert "SIS26-1104" in rev_page.text
    assert re.search(r'<div id="ocr-apply-box"[^>]*\bhidden\b', rev_page.text) is not None
    m_doc = re.search(r"/documents/([0-9A-HJKMNP-TV-Z]{26})/preview\?page=1", rev_page.text)
    assert m_doc is not None
    doc_id = m_doc.group(1)
    assert client.get(f"/documents/{doc_id}/preview?page=1").content.startswith(b"\x89PNG")
    assert client.get(f"/documents/{doc_id}/preview?page=2").content.startswith(b"\x89PNG")

    # Confirm using inline-created supplier and verify ocr_draft_json remains preserved (FR-OCR-10)
    sup_resp = client.post(
        f"/bills/{bill_id}/suppliers/inline",
        headers={"Accept": "application/json"},
        data={"name": "South India Surgicals LLP", "gstin": "33AABCS5555E1ZK"},
    )
    sup_id = sup_resp.json()["id"]
    r_conf = client.post(
        f"/bills/{bill_id}/confirm",
        data={
            "supplier_id": sup_id,
            "bill_no": "SIS26-1104",
            "bill_date": "2026-11-25",
            "total_rupees": "7000.00",
        },
        follow_redirects=False,
    )
    assert r_conf.status_code == 303

    with db_session() as db:
        confirmed = get_bill(db, bill_id)
        assert confirmed is not None
        assert confirmed.status == "confirmed"
        assert confirmed.ocr_draft_json is not None
        saved_ocr = json.loads(confirmed.ocr_draft_json)
        assert saved_ocr["bill_no"] == "SIS26-1104"
        assert saved_ocr["total_minor"] == 700000

    # Uploading same PDF onto a second bill triggers hash duplicate warning directly on Review
    r_dup = client.post(
        "/bills/new",
        files={"files": ("invoice_copy.pdf", pdf_path.read_bytes(), "application/pdf")},
        follow_redirects=False,
    )
    assert r_dup.status_code == 303
    dup_review = client.get(r_dup.headers["location"])
    assert "Warning: File matches an image already uploaded" in dup_review.text


def test_batch_separate_bills_vs_multipage_and_review_add_page(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    _bootstrap_client(client)

    img1 = (Path(__file__).resolve().parent.parent / "golden" / "golden_01_upright.png").read_bytes()
    img2 = (Path(__file__).resolve().parent.parent / "golden" / "golden_04_rot180_faded.png").read_bytes()

    # Uploading 2 files with upload_mode=separate creates 2 separate draft bills and redirects to /drafts
    r_sep = client.post(
        "/bills/new",
        files=[
            ("files", ("bill1.png", img1, "image/png")),
            ("files", ("bill2.png", img2, "image/png")),
        ],
        data={"source_channel": "file_upload", "upload_mode": "separate"},
        follow_redirects=False,
    )
    assert r_sep.status_code == 303
    assert r_sep.headers["location"] == "/drafts?queued=2"

    drafts_html = client.get(r_sep.headers["location"]).text
    assert "2 separate bills queued for OCR" in drafts_html
    poll_items = client.get("/drafts/poll").json()["items"]
    assert len(poll_items) == 2
    assert all(item["running"] is True for item in poll_items)

    # Uploading 2 files with upload_mode=single_bill combines into 1 multi-page draft bill directly in Review
    r_one = client.post(
        "/bills/new",
        files=[
            ("files", ("p1.png", img1, "image/png")),
            ("files", ("p2.png", img2, "image/png")),
        ],
        data={"source_channel": "file_upload", "upload_mode": "single_bill"},
        follow_redirects=False,
    )
    assert r_one.status_code == 303
    one_url = r_one.headers["location"]
    assert one_url.startswith("/bills/") and "/capture" not in one_url
    one_bill_id = one_url.rsplit("/", 1)[-1]
    rev_one = client.get(one_url)
    assert rev_one.status_code == 200
    assert "Bill Image (2)" in rev_one.text
    assert client.get(f"/bills/{one_bill_id}/ocr-status").json()["running"] is True

    # Adding a page on Review automatically queues OCR for the added page
    r_add_page = client.post(
        f"/bills/{one_bill_id}/pages",
        files=[("files", ("p3.png", img1, "image/png"))],
        data={"source_channel": "file_upload", "next_view": "review"},
        follow_redirects=False,
    )
    assert r_add_page.status_code == 303
    st_after_add = client.get(f"/bills/{one_bill_id}/ocr-status").json()
    assert st_after_add["total_pages"] == 3
    assert st_after_add["queued_pages"] == 3

    # Optional explicit stage mode still supports Bill Pages Ready screen
    r_stage = client.post(
        "/bills/new",
        files={"files": ("staged.png", img1, "image/png")},
        data={"source_channel": "file_upload", "action_mode": "stage"},
        follow_redirects=False,
    )
    assert r_stage.status_code == 303
    assert r_stage.headers["location"].endswith("/capture")
    assert "Bill Pages Ready (1)" in client.get(r_stage.headers["location"]).text


def test_desktop_vs_mobile_add_bill_and_live_biz_dup_warning(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    _bootstrap_client(client)

    desktop_html = client.get(
        "/bills/new",
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0"},
    ).text
    assert 'capture="environment"' not in desktop_html
    assert "Choose Photo / PDF &amp; Start OCR" in desktop_html

    mobile_html = client.get(
        "/bills/new",
        headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/130.0 Mobile"},
    ).text
    assert 'capture="environment"' in mobile_html
    assert "Take Photo (Camera)" in mobile_html

    # Confirm a bill from golden PDF first
    pdf_path = Path(__file__).resolve().parent.parent / "golden" / "golden_05_digital_multipage.pdf"
    r1 = client.post(
        "/bills/new",
        files={"files": ("b1.pdf", pdf_path.read_bytes(), "application/pdf")},
        follow_redirects=False,
    )
    b1_id = r1.headers["location"].rsplit("/", 1)[-1]
    assert process_next_ocr_job() is True
    sup = client.post(
        f"/bills/{b1_id}/suppliers/inline",
        headers={"Accept": "application/json"},
        data={"name": "South India Surgicals LLP", "gstin": "33AABCS5555E1ZK"},
    ).json()
    client.post(
        f"/bills/{b1_id}/confirm",
        data={
            "supplier_id": sup["id"],
            "bill_no": "SIS26-1104",
            "bill_date": "2026-11-25",
            "total_rupees": "7000.00",
        },
        follow_redirects=False,
    )

    # Upload a different file (golden_05 bytes with minor trailing comment change) matching same business key
    pdf2_bytes = pdf_path.read_bytes() + b"\n%copy"
    r2 = client.post(
        "/bills/new",
        files={"files": ("b2_copy.pdf", pdf2_bytes, "application/pdf")},
        follow_redirects=False,
    )
    b2_id = r2.headers["location"].rsplit("/", 1)[-1]
    # Before OCR runs, no biz_dup yet
    assert client.get(f"/bills/{b2_id}/ocr-data").json()["warnings"]["biz_dup_url"] == ""
    assert process_next_ocr_job() is True

    # After OCR runs, /ocr-data returns biz_dup warning for live polling banner
    data2 = client.get(f"/bills/{b2_id}/ocr-data").json()
    assert data2["warnings"]["biz_dup_url"] == f"/bills/{b1_id}"
    assert "Duplicate warning" in data2["warnings"]["biz_dup_message"]
    assert 'id="biz-dup-banner"' in client.get(f"/bills/{b2_id}").text


def test_inline_edit_supplier_updates_dropdown_and_confirmed_bill(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    _bootstrap_client(client)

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

    # Review page renders the Edit selected supplier toggle & panel when a supplier is linked
    rev_html = client.get(f"/bills/{bill_id}").text
    assert 'id="toggle-edit-supplier"' in rev_html
    assert 'id="inline-edit-supplier-panel"' in rev_html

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
