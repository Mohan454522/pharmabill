"""Unit tests for persistent OCR worker, multi-page aggregation, and non-clobbering edits."""

from __future__ import annotations

import json
from pathlib import Path

from app.capture.service import list_active_documents, soft_delete_document, store_uploaded_file
from app.core.db import db_session
from app.ledger.bill_service import (
    apply_saved_ocr_draft_fields,
    create_draft_bill,
    get_bill,
    list_bill_lines,
    save_draft_bill,
)
from app.ledger.schemas import BillUpdateInput
from app.ledger.settings_service import ensure_default_settings
from app.ledger.staff_service import create_staff
from app.ocr.models import OcrJob
from app.ocr.worker import (
    enqueue_bill_ocr,
    get_bill_ocr_status,
    process_next_ocr_job,
    requeue_interrupted_jobs,
)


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
        # FR-OCR-10: ocr_draft_json captured the pure OCR values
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
