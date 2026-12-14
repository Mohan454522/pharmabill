"""End-to-end integration tests for Slice 1C ('Smart batch') workflows."""

from __future__ import annotations

import io
import json
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

from app.capture.models import Document, GroupingLog, SmartBatch, SmartBatchItem
from app.core.db import db_session
from app.ledger.bill_service import get_bill, list_drafts
from app.main import create_app
from app.ocr.worker import process_next_ocr_job
from tests.golden.scenarios.fixtures import make_synthetic_pdf_bytes_multi_bill


def _bootstrap(client: TestClient) -> None:
    resp = client.post(
        "/bootstrap",
        data={"shop_name": "Sri Ganapathy Medicals", "staff_name": "Mohan"},
        follow_redirects=False,
    )
    assert resp.status_code == 303


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in ("C:/Windows/Fonts/consola.ttf", "C:/Windows/Fonts/arial.ttf"):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size=size)
    return ImageFont.load_default()


def _make_clean_bill_png(supplier: str, gstin: str, bill_no: str, total: str, *, extra_title: str | None = None) -> bytes:
    f_hdr = _load_font(28)
    f_body = _load_font(22)
    img = Image.new("RGB", (1400, 950), "white")
    draw = ImageDraw.Draw(img)
    draw.text((60, 45), supplier, fill=(15, 15, 15), font=f_hdr)
    draw.text((60, 88), f"GSTIN: {gstin}", fill=(15, 15, 15), font=f_body)
    draw.text((620, 45), extra_title or "TAX INVOICE", fill=(15, 15, 15), font=f_hdr)
    draw.text((920, 45), f"Invoice No: {bill_no}", fill=(15, 15, 15), font=f_body)
    draw.text((920, 85), "Invoice Date: 21/11/2026", fill=(15, 15, 15), font=f_body)
    draw.text((920, 820), f"Grand Total : {total}", fill=(15, 15, 15), font=f_body)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_compact_crisp_bill_png(supplier: str, bill_no: str, total: str) -> bytes:
    f_hdr = _load_font(24)
    f_body = _load_font(20)
    img = Image.new("RGB", (900, 620), "white")
    draw = ImageDraw.Draw(img)
    draw.text((40, 35), supplier, fill=(15, 15, 15), font=f_hdr)
    draw.text((40, 72), "GSTIN: 33AAACK1111A1ZP", fill=(15, 15, 15), font=f_body)
    draw.text((540, 35), f"Invoice No: {bill_no}", fill=(15, 15, 15), font=f_body)
    draw.text((540, 68), "Invoice Date: 21/11/2026", fill=(15, 15, 15), font=f_body)
    draw.text((540, 500), f"Grand Total : {total}", fill=(15, 15, 15), font=f_body)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_simple_blur_png(label: str) -> bytes:
    img = Image.new("RGB", (450, 250), "white")
    draw = ImageDraw.Draw(img)
    draw.text((25, 40), label, fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_slice_1c_twenty_file_batch_edits_create_bills_and_grouping_log(isolated_env) -> None:
    """FR-CAP-10..20: 20-file Smart batch, progress polling, all Group Review edits, Create bills, and report."""
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    _bootstrap(client)

    # Confirm Add Bill page exposes the 3rd 'Smart batch' radio option alongside existing options
    new_html = client.get("/bills/new").text
    assert 'value="smart_batch"' in new_html
    assert 'value="separate"' in new_html
    assert 'value="single_bill"' in new_html

    # Upload 20 files in one Smart batch (18 readable invoices + 1 duplicate copy + 1 blurry unclear shot)
    upload_files: list[tuple[str, tuple[str, bytes, str]]] = []
    last_mods: list[int] = []
    for i in range(1, 19):
        img_bytes = _make_compact_crisp_bill_png("KAVERI PHARMA DISTRIBUTORS", f"KP-{100 + i}", f"{500 + i}.00")
        upload_files.append(("files", (f"bill_{i:02d}.png", img_bytes, "image/png")))
        # Pass decreasing timestamps so timestamp sort (D27) actively reverses selection order cleanly
        last_mods.append(1_700_000_100_000 - i * 1000)

    # Item 19: receipt / non-bill slip
    receipt_bytes = _make_clean_bill_png(
        "KAVERI PHARMA DISTRIBUTORS",
        "33AAACK1111A1ZP",
        "REC-1",
        "500.00",
        extra_title="PAYMENT RECEIPT",
    )
    upload_files.append(("files", ("receipt_19.png", receipt_bytes, "image/png")))
    last_mods.append(1_700_000_200_000)

    # Item 20: tiny ambiguous note
    upload_files.append(("files", ("blurry_20.png", _make_simple_blur_png("smudge"), "image/png")))
    last_mods.append(1_700_000_201_000)

    resp = client.post(
        "/bills/new",
        data={
            "upload_mode": "smart_batch",
            "paper_file_no": "Dec-Batch",
            "last_modified_json": json.dumps(last_mods),
        },
        files=upload_files,
        follow_redirects=False,
    )
    assert resp.status_code == 303
    batch_url = resp.headers["location"]
    assert batch_url.startswith("/batches/")
    batch_id = batch_url.rsplit("/", 1)[-1]

    # Critical safety rule (FR-CAP-11): Zero drafts exist until user confirms Create bills
    with db_session() as db:
        assert len(list_drafts(db)) == 0
        batch_row = db.get(SmartBatch, batch_id)
        item_count = db.query(SmartBatchItem).filter_by(batch_id=batch_id).count()
        assert batch_row is not None and item_count == 20 and batch_row.status == "reading"

    # Progress endpoint reports 0/20 before OCR runs, then transitions to review after all 20 run
    st0 = client.get(f"{batch_url}/status").json()
    assert st0["total"] == 20 and st0["done"] == 0 and st0["ready_for_review"] is False
    reading_html = client.get(batch_url).text
    assert 'data-batch-poll="1"' in reading_html

    processed = 0
    while process_next_ocr_job():
        processed += 1
    assert processed == 20

    st_done = client.get(f"{batch_url}/status").json()
    assert st_done["done"] == 20 and st_done["ready_for_review"] is True

    review_html = client.get(batch_url).text
    assert "Group Review" in review_html
    assert "Create bills" in review_html

    # Fetch group IDs & page IDs from stored batch state and verify timestamps sorted docs reverse -> asc
    with db_session() as db:
        b_row = db.get(SmartBatch, batch_id)
        assert b_row is not None and b_row.status == "review"
        state = json.loads(b_row.final_json or "{}")
        groups = state["groups"]
        assert len(groups) >= 3
        g1, g2, g3 = groups[0], groups[1], groups[2]
        g1_id, g2_id, g3_id = g1["group_id"], g2["group_id"], g3["group_id"]
        g2_page = g2["page_ids"][0]
        last_grp = groups[-1]
        last_page = last_grp["page_ids"][0]
        nb_list = state.get("non_bills", [])
        receipt_pid = nb_list[0]["page_id"] if nb_list else None

    # Exercise Group Review edits (all <=3 taps): merge, reorder, rotate, split, separate, move, non-bill attach, delete
    assert client.post(f"{batch_url}/action", data={"action": "merge_groups", "group_id": g2_id, "target_group_id": g1_id}, follow_redirects=False).status_code == 303
    assert client.post(f"{batch_url}/action", data={"action": "move_left", "group_id": g1_id, "page_id": g2_page}, follow_redirects=False).status_code == 303
    assert client.post(f"{batch_url}/action", data={"action": "rotate_page", "page_id": g2_page}, follow_redirects=False).status_code == 303

    # Check split_here splits g1 cleanly back at second page
    with db_session() as db:
        s_now = json.loads(db.get(SmartBatch, batch_id).final_json or "{}")
        g1_pages = next(g["page_ids"] for g in s_now["groups"] if g["group_id"] == g1_id)
        assert len(g1_pages) == 2
        split_pid = g1_pages[1]
    assert client.post(f"{batch_url}/action", data={"action": "split_here", "group_id": g1_id, "page_id": split_pid}, follow_redirects=False).status_code == 303

    # Exercise move_page, separate_bill, non_bill_attach, and delete_page
    assert client.post(f"{batch_url}/action", data={"action": "move_page", "page_id": split_pid, "target_group_id": g3_id}, follow_redirects=False).status_code == 303
    assert client.post(f"{batch_url}/action", data={"action": "separate_bill", "page_id": split_pid}, follow_redirects=False).status_code == 303
    if receipt_pid:
        assert client.post(f"{batch_url}/action", data={"action": "non_bill_attach", "page_id": receipt_pid, "target_group_id": g1_id}, follow_redirects=False).status_code == 303
    assert client.post(f"{batch_url}/action", data={"action": "delete_page", "page_id": last_page}, follow_redirects=False).status_code == 303

    # Press Create bills with top 2 checked groups only
    create_resp = client.post(
        f"{batch_url}/create",
        data={"selected_group_ids": [g1_id, g3_id]},
        follow_redirects=False,
    )
    assert create_resp.status_code == 303
    assert create_resp.headers["location"].startswith("/drafts?queued=2")

    with db_session() as db:
        drafts = list_drafts(db)
        assert len(drafts) == 2
        b_final = db.get(SmartBatch, batch_id)
        assert b_final is not None and b_final.status == "created" and b_final.edits_count >= 7
        log_row = db.query(GroupingLog).filter_by(batch_id=batch_id).one()
        assert log_row.edits_count >= 7 and len(json.loads(log_row.final_json)["created_bill_ids"]) == 2

    # Grouping Report reflects telemetry (FR-CAP-20)
    report_html = client.get("/batches/report").text
    assert "Batch Grouping Report" in report_html
    assert "0.0%" in report_html
    assert "merge" in report_html


def test_slice_1c_pdf_multi_bill_split_and_real_sample_multipage(isolated_env) -> None:
    """S13 multi-bill PDF split (FR-CAP-19) AND real sample two-page bill test (134340+134347, 134401+134409)."""
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    _bootstrap(client)

    # Part 1: S13 3-page PDF containing two separate bills
    pdf_bytes = make_synthetic_pdf_bytes_multi_bill()
    r_pdf = client.post(
        "/bills/new",
        data={"upload_mode": "smart_batch"},
        files=[("files", ("feeder_stack.pdf", pdf_bytes, "application/pdf"))],
        follow_redirects=False,
    )
    assert r_pdf.status_code == 303
    pdf_batch_id = r_pdf.headers["location"].rsplit("/", 1)[-1]
    assert process_next_ocr_job() is True

    with db_session() as db:
        b_pdf = db.get(SmartBatch, pdf_batch_id)
        assert b_pdf is not None and b_pdf.status == "review"
        st_pdf = json.loads(b_pdf.final_json or "{}")
        g_pdf = st_pdf["groups"]
        assert len(g_pdf) == 2
        assert len(g_pdf[0]["page_ids"]) == 2
        assert g_pdf[0]["total_minor"] == 210000
        assert len(g_pdf[1]["page_ids"]) == 1
        assert g_pdf[1]["total_minor"] == 315000
        selected_ids = [g["group_id"] for g in g_pdf]

    c_pdf = client.post(
        f"/batches/{pdf_batch_id}/create",
        data={"selected_group_ids": selected_ids},
        follow_redirects=False,
    )
    assert c_pdf.status_code == 303

    with db_session() as db:
        created_pdf_ids = json.loads(db.get(SmartBatch, pdf_batch_id).final_json or "{}")["created_bill_ids"]
        assert len(created_pdf_ids) == 2
        b1 = get_bill(db, created_pdf_ids[0])
        b2 = get_bill(db, created_pdf_ids[1])
        assert b1 is not None and b1.total_minor == 210000 and b1.bill_no == "KP-PDF1"
        assert b2 is not None and b2.total_minor == 315000 and b2.bill_no == "NH-PDF2"
        split_docs = db.query(Document).filter(Document.bill_id.in_(created_pdf_ids)).all()
        assert len(split_docs) == 3
        assert all(d.is_original is False and d.derived_from_doc_id is not None for d in split_docs)
        # Zero edits on S13 PDF recorded accurately in GroupingLog
        log_pdf = db.query(GroupingLog).filter_by(batch_id=pdf_batch_id).one()
        assert log_pdf.edits_count == 0

    # Part 2: Real sample two-page bills (134340+134347 = CB-26-189543 5721.00; 134401+134409 = CB-26-186413 12133.00)
    sample_dir = Path(__file__).resolve().parents[2] / "sample"
    real_files = [
        ("IMG_20261203_134340.jpg", 1000),
        ("IMG_20261203_134347.jpg", 2000),
        ("IMG_20261203_134401.jpg", 3000),
        ("IMG_20261203_134409.jpg", 4000),
    ]
    if all((sample_dir / fname).exists() for fname, _ in real_files):
        r_real = client.post(
            "/bills/new",
            data={
                "upload_mode": "smart_batch",
                "last_modified_json": json.dumps([ts for _, ts in real_files]),
            },
            files=[("files", (fn, (sample_dir / fn).read_bytes(), "image/jpeg")) for fn, _ in real_files],
            follow_redirects=False,
        )
        assert r_real.status_code == 303
        real_batch_id = r_real.headers["location"].rsplit("/", 1)[-1]
        while process_next_ocr_job():
            pass

        with db_session() as db:
            st_real = json.loads(db.get(SmartBatch, real_batch_id).final_json or "{}")
            real_groups = st_real["groups"]
            assert len(real_groups) == 2
            assert all(len(g["page_ids"]) == 2 for g in real_groups)
            real_sel = [g["group_id"] for g in real_groups]

        assert client.post(
            f"/batches/{real_batch_id}/create",
            data={"selected_group_ids": real_sel},
            follow_redirects=False,
        ).status_code == 303

        with db_session() as db:
            c_ids = json.loads(db.get(SmartBatch, real_batch_id).final_json or "{}")["created_bill_ids"]
            bills_map = {b.bill_no: b for bid in c_ids if (b := get_bill(db, bid)) is not None}
            assert "CB-26-189543" in bills_map and bills_map["CB-26-189543"].total_minor == 572100
            assert "CB-26-186413" in bills_map and bills_map["CB-26-186413"].total_minor == 1213300
