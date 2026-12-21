"""Show a stored page: its preview image and the original file."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.capture.service import get_active_document, get_storage
from app.core.db import get_db
from app.web.deps import get_current_staff


router = APIRouter()


@router.get("/documents/{doc_id}/preview")
def serve_document_preview(
    doc_id: str,
    page: int = Query(default=1, ge=1, le=50),
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    if not staff:
        raise HTTPException(status_code=403, detail="Staff selection required.")
    doc = get_active_document(db, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found.")

    storage = get_storage()
    rel = doc.preview_path if page == 1 else f"previews/{doc.id}_p{page}.png"
    if not rel or not storage.exists(rel):
        raise HTTPException(status_code=404, detail="Preview not found.")

    return Response(
        content=storage.read_bytes(rel),
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=300"},
    )


_INLINE_ORIGINAL_MIMES = {"image/jpeg", "image/png", "image/webp", "application/pdf"}


@router.get("/documents/{doc_id}/original")
def serve_document_original(
    doc_id: str,
    db: Session = Depends(get_db),
    staff=Depends(get_current_staff),
) -> Response:
    if not staff:
        raise HTTPException(status_code=403, detail="Staff selection required.")
    doc = get_active_document(db, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    storage = get_storage()
    if not storage.exists(doc.storage_path):
        raise HTTPException(status_code=404, detail="File not found.")
    # Only bill photos and PDFs open in the browser; anything else is a download, and the browser
    # must never guess a type (a file passed off as an image could otherwise run as a page).
    inline = doc.mime in _INLINE_ORIGINAL_MIMES
    return Response(
        content=storage.read_bytes(doc.storage_path),
        media_type=doc.mime if inline else "application/octet-stream",
        headers={
            "Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{doc.id}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
