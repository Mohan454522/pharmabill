"""Magic-byte file validation and preview PNG generation."""

from __future__ import annotations

import io
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageOps

ALLOWED_MIMES = {
    "image/jpeg",
    "image/png",
    "image/webp",
    "application/pdf",
}

MAX_PREVIEW_DIM = 1600


class UnsupportedFileError(ValueError):
    """Raised when uploaded file magic bytes are rejected."""


def detect_mime_from_bytes(content: bytes, filename: str = "") -> str:
    """Detect file type strictly by magic bytes (NFR-07)."""
    if len(content) < 12:
        raise UnsupportedFileError("File is empty or too small.")

    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    if content.startswith(b"%PDF-"):
        return "application/pdf"

    # Explicit friendly rejection for HEIC/HEIF ISO BMFF containers (D17)
    if content[4:8] == b"ftyp" and content[8:12] in {
        b"heic",
        b"heix",
        b"hevc",
        b"hevx",
        b"mif1",
        b"msf1",
    }:
        raise UnsupportedFileError("HEIC_UNSUPPORTED")

    ext = Path(filename).suffix.lower()
    if ext in {".heic", ".heif"}:
        raise UnsupportedFileError("HEIC_UNSUPPORTED")

    raise UnsupportedFileError("UNSUPPORTED_FILE_TYPE")


def _apply_cw_rotation_pil(img: Image.Image, rotation_deg: int) -> Image.Image:
    """Rotate a Pillow image clockwise by 0, 90, 180, or 270 degrees."""
    deg = rotation_deg % 360
    if deg == 90:
        return img.transpose(Image.Transpose.ROTATE_270)
    if deg == 180:
        return img.transpose(Image.Transpose.ROTATE_180)
    if deg == 270:
        return img.transpose(Image.Transpose.ROTATE_90)
    return img


def render_image_preview_png(content: bytes, *, rotation_deg: int = 0) -> tuple[bytes, int, int]:
    """Decode image with EXIF transpose + optional CW rotation and render normalized PNG preview."""
    with Image.open(io.BytesIO(content)) as img:
        img = ImageOps.exif_transpose(img)
        img = _apply_cw_rotation_pil(img, rotation_deg)
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGB")
        width, height = img.size
        scale = min(1.0, MAX_PREVIEW_DIM / max(width, height))
        if scale < 1.0:
            preview = img.resize(
                (max(1, int(width * scale)), max(1, int(height * scale))),
                Image.Resampling.LANCZOS,
            )
        else:
            preview = img
        buf = io.BytesIO()
        preview.save(buf, format="PNG", optimize=True)
        return buf.getvalue(), width, height


def render_rotated_image_copy_png(content: bytes, rotation_deg: int) -> bytes:
    """Render full-resolution rotated working PNG copy without modifying original bytes (FR-CAP-03)."""
    with Image.open(io.BytesIO(content)) as img:
        img = ImageOps.exif_transpose(img)
        img = _apply_cw_rotation_pil(img, rotation_deg)
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()


def render_pdf_previews_png(content: bytes, dpi: int = 160, *, rotation_deg: int = 0) -> list[tuple[bytes, int, int]]:
    """Render each PDF page to PNG bytes for unified mobile pinch-zoom viewing."""
    previews: list[tuple[bytes, int, int]] = []
    scale = float(dpi) / 72.0
    doc = pdfium.PdfDocument(content)
    try:
        for page_idx in range(len(doc)):
            page = doc[page_idx]
            try:
                bitmap = page.render(scale=scale)
                try:
                    img = _apply_cw_rotation_pil(bitmap.to_pil(), rotation_deg)
                    buf = io.BytesIO()
                    img.save(buf, format="PNG", optimize=True)
                    previews.append((buf.getvalue(), img.width, img.height))
                finally:
                    bitmap.close()
            finally:
                page.close()
    finally:
        doc.close()
    return previews


def split_pdf_single_page(content: bytes, page_index_0: int) -> bytes:
    """Extract one 0-indexed PDF page as a standalone single-page PDF keeping text layer (FR-CAP-19)."""
    src = pdfium.PdfDocument(content)
    try:
        if page_index_0 < 0 or page_index_0 >= len(src):
            raise ValueError(f"PDF page index {page_index_0} out of range (total {len(src)}).")
        dst = pdfium.PdfDocument.new()
        try:
            dst.import_pages(src, [page_index_0])
            buf = io.BytesIO()
            dst.save(buf)
            return buf.getvalue()
        finally:
            dst.close()
    finally:
        src.close()
