# ADR 0003: Replace PyMuPDF with pypdfium2 for Windows Application Control Compatibility

- **Date:** 2026-12-03
- **Status:** Accepted (Supersedes PDF library choice in `PRD.md` D8 / `ADR 0001`)

## Context
- `ADR 0001` pinned `pymupdf==1.27.2.3` for embedded PDF text extraction, scanned-PDF rasterization, and unified PNG preview rendering (`PRD.md` D8 & Section 5.1).
- On `2026-12-03`, Windows Application Control policy on this shop/development PC began blocking `pymupdf\_mupdf.pyd` with `ImportError: DLL load failed while importing _mupdf: An Application Control policy has blocked this file`, breaking PDF capture previews, PDF OCR, and the test suite (`tests/unit/test_capture.py`, `tests/golden/`, and app-boot tests).
- Per security rules and `NFR`, PharmaBill must never weaken or bypass host Windows Application Control policies.

## Decision
- Replace `pymupdf==1.27.2.3` with **`pypdfium2==5.15.2`** (Apache-2.0 / BSD-3-Clause) across `pyproject.toml`, `app/capture/image_ops.py` (`render_pdf_previews_png`), and `app/ocr/engine.py` (`extract_file` `.pdf` branch + `_extract_pdf_word_spans`).
- Replace `fitz` inside `tests/unit/test_capture.py` (Pillow PDF export) and `tests/golden/generate_golden.py` (Pillow PDF export for scanned PDF + pure-Python PDF 1.4 Type1 Helvetica writer for multi-page digital PDF).
- Keep the existing `D8` entry in `PRD.md` untouched (historical baseline; `ADR 0003` supersedes the PDF library implementation under the same architecture and 200 DPI / `[0..1]` normalized `TextSpan` contract).

## Verification Scope
- `pypdfium2==5.15.2` loads and runs cleanly under Windows Application Control.
- Digital PDF pages (`len(spans) >= 12`) emit normalized top-down `[0..1]` `TextSpan`s (`engine="pypdfium2"`, `source_kind="pdf_text"`) with zero OCR needed.
- Image-only scanned PDF pages fall back to `200 DPI` BGR rasterization + `RapidOcrEngine` (`source_kind="ocr_pdf_scan"`).
- Preview generation renders each PDF page at `160 DPI` RGB PNGs via Pillow for the unified pinch-zoom mobile viewer.
