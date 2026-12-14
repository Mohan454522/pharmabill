"""Capture service: save originals safely, generate previews, check hash duplicates."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.capture.image_ops import (
    detect_mime_from_bytes,
    render_image_preview_png,
    render_pdf_previews_png,
    render_rotated_image_copy_png,
    split_pdf_single_page,
)
from app.capture.models import Document
from app.core.audit import record_audit
from app.core.config import get_settings
from app.core.ids import new_id, utc_now_iso
from app.core.storage import FileStorage, LocalFileStorage


def get_storage() -> FileStorage:
    settings = get_settings()
    settings.ensure_directories()
    return LocalFileStorage(settings.data_dir)


def find_duplicate_by_sha256(
    db: Session,
    sha256: str,
    *,
    exclude_bill_id: str | None = None,
) -> Document | None:
    """Return an existing non-deleted document with the same SHA-256."""
    stmt = select(Document).where(Document.sha256 == sha256, Document.deleted_at.is_(None))
    if exclude_bill_id:
        stmt = stmt.where((Document.bill_id.is_(None)) | (Document.bill_id != exclude_bill_id))
    return db.scalar(stmt.limit(1))


def next_page_no_for_bill(db: Session, bill_id: str) -> int:
    """Return next sequential page_no for active documents on bill_id."""
    max_page = db.scalar(
        select(func.max(Document.page_no)).where(
            Document.bill_id == bill_id,
            Document.deleted_at.is_(None),
        )
    )
    return int(max_page or 0) + 1


def list_active_documents(db: Session, bill_id: str) -> list[Document]:
    """Return non-deleted documents belonging to bill_id ordered by page_no."""
    stmt = (
        select(Document)
        .where(Document.bill_id == bill_id, Document.deleted_at.is_(None))
        .order_by(Document.page_no.asc(), Document.created_at.asc())
    )
    return list(db.scalars(stmt).all())


def get_active_document(db: Session, doc_id: str) -> Document | None:
    """Return non-deleted document by ULID."""
    doc = db.get(Document, doc_id)
    if doc is not None and doc.deleted_at is None:
        return doc
    return None


def get_document_preview_paths(
    doc: Document,
    storage: FileStorage | None = None,
) -> list[str]:
    """Return all server-rendered PNG preview paths for a document (handles multi-page PDFs)."""
    store = storage or get_storage()
    paths: list[str] = []
    if doc.preview_path and store.exists(doc.preview_path):
        paths.append(doc.preview_path)
    idx = 2
    while idx <= 50:
        extra = f"previews/{doc.id}_p{idx}.png"
        if not store.exists(extra):
            break
        paths.append(extra)
        idx += 1
    return paths


def has_hash_duplicates_for_bill(db: Session, bill_id: str) -> list[dict[str, str]]:
    """Return matching external bill/document references sharing a SHA-256 with bill_id's pages."""
    docs = list_active_documents(db, bill_id)
    warnings: list[dict[str, str]] = []
    for doc in docs:
        other = find_duplicate_by_sha256(db, doc.sha256, exclude_bill_id=bill_id)
        if other is not None and other.bill_id:
            warnings.append(
                {
                    "document_id": doc.id,
                    "other_bill_id": other.bill_id,
                    "sha256_short": doc.sha256[:12],
                }
            )
    return warnings


def store_uploaded_file(
    db: Session,
    *,
    filename: str,
    content: bytes,
    bill_id: str | None = None,
    page_no: int | None = None,
    source_channel: str = "file_upload",
    device_label: str = "unknown",
    staff_id: str | None = None,
    capture_ts_ms: int | None = None,
    is_original: bool = True,
    derived_from_doc_id: str | None = None,
    page_role: str | None = None,
    copy_label: str | None = None,
    storage: FileStorage | None = None,
) -> tuple[Document, bool]:
    """Validate, store unchanged original, render preview PNG(s), and create Document row."""
    settings = get_settings()
    max_bytes = settings.upload_max_mb * 1024 * 1024
    if len(content) > max_bytes:
        raise ValueError(f"File exceeds {settings.upload_max_mb} MB limit.")

    mime = detect_mime_from_bytes(content, filename)
    store = storage or get_storage()

    assigned_page = page_no if page_no is not None else (next_page_no_for_bill(db, bill_id) if bill_id else 1)

    doc_id = new_id()
    stored = store.save_original(doc_id, filename, content)
    is_dup = find_duplicate_by_sha256(db, stored.sha256, exclude_bill_id=bill_id) is not None

    preview_rel: str | None = None
    width: int | None = None
    height: int | None = None
    if mime == "application/pdf":
        pages = render_pdf_previews_png(content)
        for idx, (png_bytes, pw, ph) in enumerate(pages, start=1):
            rel = store.save_preview(doc_id, png_bytes, page_index=idx)
            if idx == 1:
                preview_rel = rel
                width, height = pw, ph
    else:
        png_bytes, width, height = render_image_preview_png(content)
        preview_rel = store.save_preview(doc_id, png_bytes, page_index=1)

    doc = Document(
        id=doc_id,
        bill_id=bill_id,
        page_no=assigned_page,
        storage_path=stored.relative_path,
        preview_path=preview_rel,
        sha256=stored.sha256,
        mime=mime,
        width=width,
        height=height,
        rotation_deg=0,
        source_channel=source_channel,
        device_label=device_label,
        is_original=is_original,
        derived_from_doc_id=derived_from_doc_id,
        page_role=page_role,
        copy_label=copy_label,
        capture_ts_ms=capture_ts_ms,
        created_by=staff_id,
        created_at=utc_now_iso(),
    )
    db.add(doc)
    db.flush()

    record_audit(
        db,
        action="document.upload",
        entity="document",
        entity_id=doc.id,
        staff_id=staff_id,
        device_label=device_label,
        after={"bill_id": bill_id, "sha256": doc.sha256, "mime": mime, "page_no": assigned_page},
    )
    return doc, is_dup


def soft_delete_document(
    db: Session,
    *,
    doc_id: str,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> Document:
    """Soft-delete a page and re-number remaining active pages sequentially (1..N)."""
    doc = get_active_document(db, doc_id)
    if doc is None:
        raise ValueError("Document not found.")

    doc.deleted_at = utc_now_iso()
    db.flush()

    if doc.bill_id:
        remaining = list_active_documents(db, doc.bill_id)
        for idx, item in enumerate(remaining, start=1):
            item.page_no = idx
        db.flush()

    record_audit(
        db,
        action="document.delete",
        entity="document",
        entity_id=doc.id,
        staff_id=staff_id,
        device_label=device_label,
        before={"bill_id": doc.bill_id, "page_no": doc.page_no},
        after={"deleted_at": doc.deleted_at},
    )
    return doc


def create_split_pdf_page_document(
    db: Session,
    *,
    source_doc: Document,
    pdf_page_index_1based: int,
    bill_id: str,
    page_no: int,
    page_role: str | None = None,
    copy_label: str | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
    storage: FileStorage | None = None,
) -> Document:
    """Create a derived single-page PDF Document referencing an untouched multi-page source PDF (FR-CAP-19)."""
    store = storage or get_storage()
    src_bytes = store.read_bytes(source_doc.storage_path)
    page_bytes = split_pdf_single_page(src_bytes, pdf_page_index_1based - 1)
    doc_id = new_id()
    stored = store.save_original(doc_id, f"split_p{pdf_page_index_1based}.pdf", page_bytes)
    rendered = render_pdf_previews_png(page_bytes, rotation_deg=source_doc.rotation_deg)
    preview_rel: str | None = None
    width: int | None = None
    height: int | None = None
    if rendered:
        png_bytes, width, height = rendered[0]
        preview_rel = store.save_preview(doc_id, png_bytes, page_index=1)

    split_doc = Document(
        id=doc_id,
        bill_id=bill_id,
        page_no=page_no,
        storage_path=stored.relative_path,
        preview_path=preview_rel,
        sha256=stored.sha256,
        mime="application/pdf",
        width=width,
        height=height,
        rotation_deg=source_doc.rotation_deg,
        source_channel=source_doc.source_channel,
        device_label=source_doc.device_label,
        is_original=False,
        derived_from_doc_id=source_doc.id,
        page_role=page_role,
        copy_label=copy_label,
        capture_ts_ms=source_doc.capture_ts_ms,
        created_by=staff_id,
        created_at=utc_now_iso(),
    )
    db.add(split_doc)
    db.flush()
    record_audit(
        db,
        action="document.split_pdf_page",
        entity="document",
        entity_id=split_doc.id,
        staff_id=staff_id,
        device_label=device_label,
        after={"source_doc_id": source_doc.id, "pdf_page": pdf_page_index_1based, "bill_id": bill_id},
    )
    return split_doc


def rotate_document(
    db: Session,
    *,
    doc_id: str,
    bill_id: str | None = None,
    angle_deg: int = 90,
    staff_id: str | None = None,
    device_label: str = "unknown",
    storage: FileStorage | None = None,
) -> Document:
    """FR-CAP-02 / FR-CAP-03 / FR-CAP-13: Rotate derived preview + copy while keeping original unchanged."""
    doc = get_active_document(db, doc_id)
    if doc is None or (bill_id is not None and doc.bill_id != bill_id):
        raise ValueError("Document not found.")
    if angle_deg % 90 != 0:
        raise ValueError("Rotation angle must be a multiple of 90 degrees.")

    old_deg = doc.rotation_deg
    new_deg = (old_deg + angle_deg) % 360
    store = storage or get_storage()
    orig_bytes = store.read_bytes(doc.storage_path)

    derived_path: str | None = None
    if doc.mime == "application/pdf":
        pages = render_pdf_previews_png(orig_bytes, rotation_deg=new_deg)
        for idx, (png_bytes, pw, ph) in enumerate(pages, start=1):
            rel = store.save_preview(doc.id, png_bytes, page_index=idx)
            if idx == 1:
                doc.preview_path = rel
                doc.width, doc.height = pw, ph
    else:
        png_bytes, pw, ph = render_image_preview_png(orig_bytes, rotation_deg=new_deg)
        doc.preview_path = store.save_preview(doc.id, png_bytes, page_index=1)
        doc.width, doc.height = pw, ph
        if new_deg != 0:
            derived_png = render_rotated_image_copy_png(orig_bytes, new_deg)
            derived_path = store.save_derived(doc.id, f"rot{new_deg}.png", derived_png)

    doc.rotation_deg = new_deg
    db.flush()

    record_audit(
        db,
        action="document.rotate",
        entity="document",
        entity_id=doc.id,
        staff_id=staff_id,
        device_label=device_label,
        before={"bill_id": doc.bill_id, "rotation_deg": old_deg},
        after={"bill_id": doc.bill_id, "rotation_deg": new_deg, "derived_path": derived_path},
    )
    return doc


def rotate_bill_document(
    db: Session,
    *,
    bill_id: str,
    doc_id: str,
    angle_deg: int = 90,
    staff_id: str | None = None,
    device_label: str = "unknown",
    storage: FileStorage | None = None,
) -> Document:
    """FR-CAP-02 / FR-CAP-03 [1B]: Rotate bill document while validating bill ownership."""
    return rotate_document(
        db,
        doc_id=doc_id,
        bill_id=bill_id,
        angle_deg=angle_deg,
        staff_id=staff_id,
        device_label=device_label,
        storage=storage,
    )


def reorder_bill_documents(
    db: Session,
    *,
    bill_id: str,
    ordered_doc_ids: list[str],
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> list[Document]:
    """FR-CAP-02 [1B]: Reorder active pages of a bill sequentially (1..N)."""
    docs = list_active_documents(db, bill_id)
    if not docs:
        return []

    by_id = {d.id: d for d in docs}
    if len(ordered_doc_ids) != len(docs) or set(ordered_doc_ids) != set(by_id):
        raise ValueError("Ordered document list must match active bill pages.")

    before_order = [d.id for d in docs]
    for new_page_no, doc_id in enumerate(ordered_doc_ids, start=1):
        by_id[doc_id].page_no = new_page_no
    db.flush()

    record_audit(
        db,
        action="document.reorder",
        entity="bill",
        entity_id=bill_id,
        staff_id=staff_id,
        device_label=device_label,
        before={"doc_order": before_order},
        after={"doc_order": ordered_doc_ids},
    )
    return list_active_documents(db, bill_id)


def move_bill_document(
    db: Session,
    *,
    bill_id: str,
    doc_id: str,
    direction: str,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> list[Document]:
    """Move a page one position earlier (left/up) or later (right/down) within a bill."""
    docs = list_active_documents(db, bill_id)
    ids = [d.id for d in docs]
    if doc_id not in ids:
        raise ValueError("Document not found on bill.")

    idx = ids.index(doc_id)
    norm_dir = direction.strip().lower()
    if norm_dir in {"left", "up", "prev"} and idx > 0:
        ids[idx - 1], ids[idx] = ids[idx], ids[idx - 1]
    elif norm_dir in {"right", "down", "next"} and idx + 1 < len(ids):
        ids[idx + 1], ids[idx] = ids[idx], ids[idx + 1]
    else:
        return docs

    return reorder_bill_documents(
        db,
        bill_id=bill_id,
        ordered_doc_ids=ids,
        staff_id=staff_id,
        device_label=device_label,
    )
