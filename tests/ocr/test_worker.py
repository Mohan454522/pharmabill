"""OCR worker: reading queued pages onto drafts, re-reading stored lines."""

from __future__ import annotations

import json
from pathlib import Path

from app.bills.lines import LineInput, list_bill_lines, save_bill_lines
from app.bills.medicines import medicine_list
from app.bills.service import BillUpdateInput, create_draft_bill, get_bill, save_draft_bill
from app.capture.service import list_active_documents, soft_delete_document, store_uploaded_file
from app.core.db import db_session
from app.ocr.drafts import apply_saved_ocr_draft_fields
from app.ocr.engine import PageOcrResult, TextSpan
from app.ocr.lines import extract_lines
from app.ocr.models import OcrJob
from app.ocr.worker import (
    enqueue_bill_ocr,
    get_bill_ocr_status,
    process_next_ocr_job,
    requeue_interrupted_jobs,
)
from app.people.service import create_staff, ensure_default_settings
from app.suppliers.service import create_supplier
from tests.helpers import confirmed_bill


def test_worker_processes_pdf_saves_ocr_draft_json_and_respects_touched_fields(isolated_env) -> None:
    pdf_path = Path(__file__).resolve().parent.parent / "golden" / "golden_05_digital_multipage.pdf"
    pdf_bytes = pdf_path.read_bytes()

    with db_session() as db:
        ensure_default_settings(db)
        staff = create_staff(db, name="Mohan")
        bill = create_draft_bill(db, staff_id=staff.id, source_channel="file_upload")
        doc, is_dup = store_uploaded_file(
            db,
            filename="golden_05_digital_multipage.pdf",
            content=pdf_bytes,
            bill_id=bill.id,
            staff_id=staff.id,
        )
        assert is_dup is False
        # Simulate user already editing bill_no before OCR finishes
        save_draft_bill(
            db,
            bill_id=bill.id,
            form_data=BillUpdateInput(bill_no="MANUAL-NO", touched_fields=["bill_no"]),
            staff_id=staff.id,
        )
        enqueue_bill_ocr(db, bill_id=bill.id)
        bill_id = bill.id
        doc_id = doc.id

    # Simulate restart recovery of an interrupted running job
    with db_session() as db:
        job = db.query(OcrJob).filter(OcrJob.bill_id == bill_id).first()
        assert job is not None
        job.status = "running"
    with db_session() as db:
        requeued = requeue_interrupted_jobs(db)
        assert requeued == 1

    processed = process_next_ocr_job()
    assert processed is True
    assert process_next_ocr_job() is False  # queue empty

    with db_session() as db:
        status_info = get_bill_ocr_status(db, bill_id)
        assert status_info["state"] == "done"
        assert status_info["running"] is False
        assert status_info["pending_apply"] is True

        refreshed = get_bill(db, bill_id)
        assert refreshed is not None
        # Touched bill_no was NOT clobbered
        assert refreshed.bill_no == "MANUAL-NO"
        # Untouched fields WERE filled
        assert refreshed.bill_date == "2026-11-25"
        assert refreshed.total_minor == 700000
        # ocr_draft_json captured the pure OCR values
        assert refreshed.ocr_draft_json is not None
        draft = json.loads(refreshed.ocr_draft_json)
        assert draft["bill_no"] == "SIS26-1104"
        assert draft["total_minor"] == 700000
        assert draft["supplier_name"] == "SOUTH INDIA SURGICALS LLP"

        # Best-effort line saved
        lines = list_bill_lines(db, bill_id)
        assert len(lines) >= 1

        # Multi-page PDF created 2 PNG previews
        from app.capture.service import get_active_document, get_document_preview_paths

        loaded_doc = get_active_document(db, doc_id)
        assert loaded_doc is not None
        assert len(get_document_preview_paths(loaded_doc)) == 2

        # Explicit Apply overwrites touched field
        apply_saved_ocr_draft_fields(db, bill_id=bill_id)
        assert get_bill(db, bill_id).bill_no == "SIS26-1104"  # type: ignore[union-attr]


def test_multipage_delete_renumbers_and_handles_corrupt_ocr_failure(isolated_env) -> None:
    png_path = Path(__file__).resolve().parent.parent / "golden" / "golden_01_upright.png"
    png_bytes = png_path.read_bytes()

    with db_session() as db:
        ensure_default_settings(db)
        bill = create_draft_bill(db)
        d1, _ = store_uploaded_file(db, filename="p1.png", content=png_bytes, bill_id=bill.id)
        d2, dup2 = store_uploaded_file(db, filename="p2.png", content=png_bytes, bill_id=bill.id)
        # Same bill pages don't count as external duplicate; page_no increments cleanly
        assert dup2 is False
        assert d1.page_no == 1 and d2.page_no == 2

        soft_delete_document(db, doc_id=d1.id)
        remaining = list_active_documents(db, bill.id)
        assert len(remaining) == 1
        assert remaining[0].id == d2.id
        assert remaining[0].page_no == 1
        bill_id = bill.id
        doc2_path = remaining[0].storage_path

    # Corrupt original file on disk to test graceful OCR failure banner
    from app.capture.service import get_storage

    get_storage().resolve_path(doc2_path).write_bytes(b"corrupted-not-an-image")
    with db_session() as db:
        enqueue_bill_ocr(db, bill_id=bill_id)

    assert process_next_ocr_job() is True
    with db_session() as db:
        st = get_bill_ocr_status(db, bill_id)
        assert st["state"] == "failed"
        b = get_bill(db, bill_id)
        assert b is not None and b.ocr_draft_json is not None
        assert json.loads(b.ocr_draft_json)["ocr_failed"] is True


def _span(text: str, x1: float, y: float, x2: float | None = None) -> TextSpan:
    return TextSpan(text, x1, y, x2 if x2 is not None else x1 + 0.04, y + 0.015, 0.95)


def test_stored_bills_get_lines_reread_once_and_staff_edits_are_kept(isolated_env, monkeypatch) -> None:
    from app.ocr import worker

    spans = [
        _span("Product", 0.10, 0.30), _span("Batch", 0.40, 0.30), _span("Exp", 0.47, 0.30),
        _span("MRP", 0.51, 0.30), _span("Qty", 0.56, 0.30), _span("Rate", 0.66, 0.30),
        _span("DOLO 650", 0.10, 0.36), _span("DL123", 0.40, 0.36), _span("7/27", 0.47, 0.36),
        _span("33.60", 0.51, 0.36), _span("10", 0.56, 0.36), _span("25.00", 0.66, 0.36),
    ]
    page = PageOcrResult(page_no=1, text="", spans=spans, avg_confidence=0.9)
    monkeypatch.setattr(worker, "_collect_bill_pages", lambda db, bill_id: ([page], []))
    with db_session() as db:
        plain = create_draft_bill(db)
        edited = create_draft_bill(db)
        save_bill_lines(db, bill_id=edited.id, rows=[LineInput("new", "MY LINE", "X1", "", "", "", "")],
                        staff_id=None, device_label="test")
        assert worker.reparse_stored_lines(db) == 1
        assert [ln.batch_no for ln in list_bill_lines(db, plain.id)] == ["DL123"]
        assert [ln.description for ln in list_bill_lines(db, edited.id)] == ["MY LINE"]
        assert worker.reparse_stored_lines(db) == 0  # only once per parser version
        assert medicine_list(db, "dl-123")[0][0]["purchases"][0]["bill"].id == plain.id


def test_rereading_stored_lines_touches_drafts_only(isolated_env, monkeypatch) -> None:
    from app.ocr import worker
    from app.suppliers.service import create_supplier

    rewritten: list[str] = []
    monkeypatch.setattr(worker, "_collect_bill_pages", lambda db, bill_id: (["page"], []))
    monkeypatch.setattr(worker, "extract_lines", lambda pages, grouper: [])
    monkeypatch.setattr(worker, "replace_ocr_lines", lambda db, bill_id, lines: rewritten.append(bill_id))
    with db_session() as db:
        sup = create_supplier(db, name="Reread Co", gstin=None)
        done = confirmed_bill(db, sup.id, "R-1", 1000)
        draft = create_draft_bill(db)
        worker.reparse_stored_lines(db)
        assert rewritten == [draft.id] and done.id not in rewritten
