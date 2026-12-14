"""Unit tests for capture validation, SHA-256 original preservation, and preview rendering."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from app.capture.image_ops import UnsupportedFileError, detect_mime_from_bytes
from app.capture.service import (
    find_duplicate_by_sha256,
    get_storage,
    list_active_documents,
    move_bill_document,
    reorder_bill_documents,
    rotate_bill_document,
    store_uploaded_file,
)
from app.core.db import db_session
from app.ledger.bill_service import create_draft_bill, discard_draft


def _sample_png_bytes() -> bytes:
    img = Image.new("RGB", (200, 120), (255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _sample_pdf_bytes() -> bytes:
    img = Image.new("RGB", (595, 842), "white")
    buf = io.BytesIO()
    img.save(buf, format="PDF", resolution=72.0)
    return buf.getvalue()


def test_magic_byte_detection_and_heic_rejection() -> None:
    png = _sample_png_bytes()
    assert detect_mime_from_bytes(png, "bill.png") == "image/png"
    assert detect_mime_from_bytes(_sample_pdf_bytes(), "bill.pdf") == "application/pdf"

    heic_header = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00"
    with pytest.raises(UnsupportedFileError, match="HEIC_UNSUPPORTED"):
        detect_mime_from_bytes(heic_header, "IMG.HEIC")

    with pytest.raises(UnsupportedFileError, match="UNSUPPORTED_FILE_TYPE"):
        detect_mime_from_bytes(b"MZ_NOT_AN_IMAGE_AT_ALL", "fake.png")


def test_store_uploaded_file_detects_hash_duplicate(isolated_env) -> None:
    png = _sample_png_bytes()
    with db_session() as db:
        b1, b2 = create_draft_bill(db), create_draft_bill(db)
        doc1, dup1 = store_uploaded_file(db, filename="page1.png", content=png, bill_id=b1.id)
        doc2, dup2 = store_uploaded_file(db, filename="page1_copy.png", content=png, bill_id=b2.id)
        assert dup1 is False
        assert dup2 is True
        assert find_duplicate_by_sha256(db, doc1.sha256, exclude_bill_id=b2.id).bill_id == b1.id
        discard_draft(db, bill_id=b1.id)  # a page on a discarded (void) bill no longer counts
        assert find_duplicate_by_sha256(db, doc1.sha256, exclude_bill_id=b2.id) is None
        assert doc1.sha256 == doc2.sha256
        assert doc1.preview_path is not None


def test_rotate_and_reorder_preserve_original_sha256(isolated_env) -> None:
    png1 = _sample_png_bytes()  # 200x120
    png2 = _sample_pdf_bytes()
    with db_session() as db:
        bill = create_draft_bill(db)
        doc1, _ = store_uploaded_file(db, filename="p1.png", content=png1, bill_id=bill.id)
        doc2, _ = store_uploaded_file(db, filename="p2.pdf", content=png2, bill_id=bill.id)
        orig_sha = doc1.sha256
        orig_path = doc1.storage_path
        db.flush()

        # Rotate doc1 90 deg CW -> swaps dimensions, creates derived rot90 copy, original untouched
        rotated = rotate_bill_document(db, bill_id=bill.id, doc_id=doc1.id, angle_deg=90)
        assert rotated.rotation_deg == 90
        assert (rotated.width, rotated.height) == (120, 200)
        assert rotated.sha256 == orig_sha
        store = get_storage()
        assert store.read_bytes(orig_path) == png1
        assert store.exists(f"derived/{doc1.id}_rot90.png")

        # Move doc2 left -> becomes page 1, doc1 becomes page 2
        moved = move_bill_document(db, bill_id=bill.id, doc_id=doc2.id, direction="left")
        assert [d.id for d in moved] == [doc2.id, doc1.id]
        assert [d.page_no for d in moved] == [1, 2]

        # Reorder back explicitly
        reordered = reorder_bill_documents(db, bill_id=bill.id, ordered_doc_ids=[doc1.id, doc2.id])
        assert [d.id for d in reordered] == [doc1.id, doc2.id]
        assert [d.id for d in list_active_documents(db, bill.id)] == [doc1.id, doc2.id]
