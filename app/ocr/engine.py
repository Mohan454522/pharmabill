"""Pluggable OcrEngine interface, RapidOCR primary, pypdfium2 PDF text, optional Tesseract."""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np
import pypdfium2 as pdfium

from app.ocr.preprocess import load_image_exif_bgr, prepare_image_for_ocr, rotate_90_steps

logger = logging.getLogger("pharmabill.ocr")


@dataclass(frozen=True)
class TextSpan:
    """Single recognized text fragment with normalized [0..1] bounding box."""

    text: str
    x1: float
    y1: float
    x2: float
    y2: float
    confidence: float

    @property
    def cx(self) -> float:
        return 0.5 * (self.x1 + self.x2)

    @property
    def cy(self) -> float:
        return 0.5 * (self.y1 + self.y2)

    @property
    def height(self) -> float:
        return max(1e-6, self.y2 - self.y1)


@dataclass
class PageOcrResult:
    """Text extraction output for a single page."""

    page_no: int
    text: str
    spans: list[TextSpan] = field(default_factory=list)
    engine: str = "rapidocr"
    source_kind: str = "ocr_image"
    elapsed_ms: int = 0
    orientation_deg: int = 0
    deskew_deg: float = 0.0
    avg_confidence: float = 0.0


@dataclass
class DocumentOcrResult:
    """Aggregated multi-page OCR output for one bill."""

    pages: list[PageOcrResult]
    combined_text: str
    engine: str
    total_elapsed_ms: int
    avg_confidence: float


class OcrEngine(Protocol):
    """Swappable OCR engine interface."""

    name: str

    def read_image(self, image_bgr: np.ndarray) -> tuple[list[TextSpan], float]:
        """Run OCR on an upright BGR image and return normalized TextSpans + avg confidence."""
        ...


_RAPID_SINGLETON = None
_RAPID_LOCK = threading.Lock()


def _get_rapidocr_instance():
    global _RAPID_SINGLETON
    if _RAPID_SINGLETON is None:
        from rapidocr import RapidOCR

        _RAPID_SINGLETON = RapidOCR()
    return _RAPID_SINGLETON


def _rapid_read(image_bgr: np.ndarray, *, det: bool, cls: bool, rec: bool):
    """One RapidOCR call at a time: the shared instance keeps use_det/use_cls/use_rec on itself, so a payment
    photo read during a bill photo would switch the other's steps off."""
    with _RAPID_LOCK:
        return _get_rapidocr_instance()(image_bgr, use_det=det, use_cls=cls, use_rec=rec)


def warmup_ocr_engine() -> None:
    """Preload RapidOCR ONNX sessions once at server startup to avoid first-bill cold delay."""
    with _RAPID_LOCK:
        _get_rapidocr_instance()


def read_single_line(image_bgr: np.ndarray) -> str:
    """Recognise a tight crop as one text line, skipping detection (finds no boxes in handwriting framed by printed boxes)."""
    result = _rapid_read(image_bgr, det=False, cls=False, rec=True)
    return " ".join(str(t) for t in (getattr(result, "txts", None) or ()))


class RapidOcrEngine:
    """Primary local offline OCR engine backed by RapidOCR (ONNX Runtime)."""

    name = "rapidocr"

    def detect_boxes(self, image_bgr: np.ndarray) -> list[tuple[float, float, float, float]]:
        """Fast text-box detection only (used for 0/180 vs 90/270 orientation check)."""
        h, w = image_bgr.shape[:2]
        if h == 0 or w == 0:
            return []
        det_res = _rapid_read(image_bgr, det=True, cls=False, rec=False)
        boxes = getattr(det_res, "boxes", None)
        if boxes is None:
            return []
        out: list[tuple[float, float, float, float]] = []
        for box in boxes:
            xs = [float(pt[0]) for pt in box]
            ys = [float(pt[1]) for pt in box]
            out.append((min(xs) / w, min(ys) / h, max(xs) / w, max(ys) / h))
        return out

    def read_image(self, image_bgr: np.ndarray) -> tuple[list[TextSpan], float]:
        h, w = image_bgr.shape[:2]
        if h == 0 or w == 0:
            return [], 0.0

        result = _rapid_read(image_bgr, det=True, cls=True, rec=True)
        txts = getattr(result, "txts", None) or ()
        scores = getattr(result, "scores", None) or ()
        boxes = getattr(result, "boxes", None)

        spans: list[TextSpan] = []
        if boxes is None or len(txts) == 0:
            return spans, 0.0

        for box, txt, score in zip(boxes, txts, scores):
            clean = str(txt).strip()
            if not clean:
                continue
            xs = [float(pt[0]) for pt in box]
            ys = [float(pt[1]) for pt in box]
            spans.append(
                TextSpan(
                    text=clean,
                    x1=max(0.0, min(1.0, min(xs) / w)),
                    y1=max(0.0, min(1.0, min(ys) / h)),
                    x2=max(0.0, min(1.0, max(xs) / w)),
                    y2=max(0.0, min(1.0, max(ys) / h)),
                    confidence=max(0.0, min(1.0, float(score))),
                )
            )

        avg_conf = sum(s.confidence for s in spans) / len(spans) if spans else 0.0
        return spans, avg_conf


class TesseractOcrEngine:
    """Optional Tesseract CLI fallback used only when tesseract.exe is installed."""

    name = "tesseract"

    @staticmethod
    def is_available() -> bool:
        return shutil.which("tesseract") is not None

    def read_image(self, image_bgr: np.ndarray) -> tuple[list[TextSpan], float]:
        exe = shutil.which("tesseract")
        if not exe:
            return [], 0.0
        h, w = image_bgr.shape[:2]
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            cv2.imwrite(str(tmp_path), image_bgr)
            proc = subprocess.run(
                [exe, str(tmp_path), "stdout", "--psm", "6", "tsv"],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode != 0:
                return [], 0.0
            spans: list[TextSpan] = []
            for idx, line in enumerate(proc.stdout.splitlines()):
                if idx == 0:
                    continue
                parts = line.split("\t")
                if len(parts) < 12:
                    continue
                text = parts[11].strip()
                if not text:
                    continue
                conf_raw = float(parts[10])
                if conf_raw < 0:
                    continue
                left, top, bw, bh = float(parts[6]), float(parts[7]), float(parts[8]), float(parts[9])
                spans.append(
                    TextSpan(
                        text=text,
                        x1=max(0.0, min(1.0, left / w)),
                        y1=max(0.0, min(1.0, top / h)),
                        x2=max(0.0, min(1.0, (left + bw) / w)),
                        y2=max(0.0, min(1.0, (top + bh) / h)),
                        confidence=max(0.0, min(1.0, conf_raw / 100.0)),
                    )
                )
            avg_conf = sum(s.confidence for s in spans) / len(spans) if spans else 0.0
            return spans, avg_conf
        finally:
            tmp_path.unlink(missing_ok=True)


def spans_to_lines_text(spans: list[TextSpan], y_tol: float = 0.011) -> str:
    """Group spatially close TextSpans into reading-order lines."""
    if not spans:
        return ""

    sorted_spans = sorted(spans, key=lambda s: (s.cy, s.x1))
    rows: list[list[TextSpan]] = []
    for sp in sorted_spans:
        if not rows:
            rows.append([sp])
            continue
        last_row = rows[-1]
        row_cy = sum(x.cy for x in last_row) / len(last_row)
        tol = max(y_tol, 0.55 * (sum(x.height for x in last_row) / len(last_row)))
        if abs(sp.cy - row_cy) <= tol:
            last_row.append(sp)
        else:
            rows.append([sp])

    lines: list[str] = []
    for row in rows:
        row.sort(key=lambda s: s.x1)
        lines.append("  ".join(s.text for s in row))
    return "\n".join(lines)


def _run_image_ocr(
    image_bgr: np.ndarray,
    *,
    page_no: int,
    source_kind: str,
    engine: OcrEngine,
    detect_orientation: bool = True,
) -> PageOcrResult:
    t0 = time.perf_counter()

    def _probe(img: np.ndarray) -> list[tuple[str, tuple[float, float, float, float], float]]:
        spans, _ = engine.read_image(img)
        return [(s.text, (s.x1, s.y1, s.x2, s.y2), s.confidence) for s in spans]

    det_fn = getattr(engine, "detect_boxes", None)
    prepared = prepare_image_for_ocr(
        image_bgr,
        probe_fn=_probe if detect_orientation else None,
        det_boxes_fn=det_fn if (detect_orientation and callable(det_fn)) else None,
    )
    spans, avg_conf = engine.read_image(prepared.image_bgr)
    used_engine = engine.name

    # Optional Tesseract fallback if RapidOCR yields empty or weak text
    if (len(spans) < 8 or avg_conf < 0.55) and TesseractOcrEngine.is_available():
        tess = TesseractOcrEngine()
        t_spans, t_conf = tess.read_image(prepared.image_bgr)
        if len(t_spans) > len(spans) and t_conf >= avg_conf:
            spans, avg_conf, used_engine = t_spans, t_conf, tess.name

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    text = spans_to_lines_text(spans)
    return PageOcrResult(
        page_no=page_no,
        text=text,
        spans=spans,
        engine=used_engine,
        source_kind=source_kind,
        elapsed_ms=elapsed_ms,
        orientation_deg=prepared.rotation_deg,
        deskew_deg=prepared.deskew_deg,
        avg_confidence=avg_conf,
    )


def _extract_pdf_word_spans(page: pdfium.PdfPage) -> list[TextSpan]:
    """Extract normalized top-down word spans from a PDFium page text layer."""
    bx1, by1, bx2, by2 = page.get_bbox()
    pw = max(1.0, float(bx2 - bx1))
    ph = max(1.0, float(by2 - by1))

    textpage = page.get_textpage()
    try:
        char_count = textpage.count_chars()
        if char_count <= 0:
            return []

        full_text = textpage.get_text_range(0, char_count)
        use_bulk_text = len(full_text) == char_count

        spans: list[TextSpan] = []
        word_chars: list[str] = []
        wx1 = wy1 = wx2 = wy2 = 0.0
        prev_right = 0.0
        prev_mid_y = 0.0
        prev_h = 0.0

        def _flush_word() -> None:
            text = "".join(word_chars).strip()
            word_chars.clear()
            if not text:
                return
            spans.append(
                TextSpan(
                    text=text,
                    x1=max(0.0, min(1.0, (wx1 - bx1) / pw)),
                    y1=max(0.0, min(1.0, (by2 - wy2) / ph)),
                    x2=max(0.0, min(1.0, (wx2 - bx1) / pw)),
                    y2=max(0.0, min(1.0, (by2 - wy1) / ph)),
                    confidence=1.0,
                )
            )

        for idx in range(char_count):
            ch = full_text[idx] if use_bulk_text else textpage.get_text_range(idx, 1)
            if not ch or ch.isspace():
                _flush_word()
                continue

            left, bottom, right, top = textpage.get_charbox(idx)
            char_h = max(1.0, abs(top - bottom))
            mid_y = 0.5 * (bottom + top)

            if word_chars:
                ref_h = max(char_h, prev_h)
                y_jump = abs(mid_y - prev_mid_y) > 0.7 * ref_h
                x_gap = (left - prev_right) > max(6.0, 0.85 * ref_h) or (left < prev_right - 2.0 * ref_h)
                if y_jump or x_gap:
                    _flush_word()

            if not word_chars:
                wx1, wy1, wx2, wy2 = left, bottom, right, top
            else:
                wx1 = min(wx1, left)
                wy1 = min(wy1, bottom)
                wx2 = max(wx2, right)
                wy2 = max(wy2, top)

            word_chars.append(ch)
            prev_right = right
            prev_mid_y = mid_y
            prev_h = char_h

        _flush_word()
        return spans
    finally:
        textpage.close()


def _rotate_spans_cw(spans: list[TextSpan], rotation_deg: int) -> list[TextSpan]:
    """Rotate normalized [0..1] top-down spans clockwise by 0/90/180/270 degrees."""
    deg = rotation_deg % 360
    if deg == 0:
        return spans
    out: list[TextSpan] = []
    for sp in spans:
        if deg == 90:
            nx1, ny1, nx2, ny2 = 1.0 - sp.y2, sp.x1, 1.0 - sp.y1, sp.x2
        elif deg == 180:
            nx1, ny1, nx2, ny2 = 1.0 - sp.x2, 1.0 - sp.y2, 1.0 - sp.x1, 1.0 - sp.y1
        else:  # 270
            nx1, ny1, nx2, ny2 = sp.y1, 1.0 - sp.x2, sp.y2, 1.0 - sp.x1
        out.append(
            TextSpan(
                text=sp.text,
                x1=max(0.0, min(1.0, nx1)),
                y1=max(0.0, min(1.0, ny1)),
                x2=max(0.0, min(1.0, nx2)),
                y2=max(0.0, min(1.0, ny2)),
                confidence=sp.confidence,
            )
        )
    return out


def extract_file(
    file_path: Path,
    *,
    engine: OcrEngine | None = None,
    start_page_no: int = 1,
    rotation_deg: int = 0,
) -> list[PageOcrResult]:
    """Extract text & normalized spans from an image or PDF file."""
    active_engine = engine or RapidOcrEngine()
    ext = file_path.suffix.lower()
    rot_norm = rotation_deg % 360

    if ext == ".pdf":
        results: list[PageOcrResult] = []
        doc = pdfium.PdfDocument(file_path)
        try:
            for idx in range(len(doc)):
                t0 = time.perf_counter()
                page = doc[idx]
                try:
                    spans = _extract_pdf_word_spans(page)
                    if len(spans) >= 12:
                        spans = _rotate_spans_cw(spans, rot_norm)
                        elapsed_ms = int((time.perf_counter() - t0) * 1000)
                        results.append(
                            PageOcrResult(
                                page_no=start_page_no + idx,
                                text=spans_to_lines_text(spans, y_tol=0.008),
                                spans=spans,
                                engine="pypdfium2",
                                source_kind="pdf_text",
                                elapsed_ms=elapsed_ms,
                                orientation_deg=rot_norm,
                                avg_confidence=1.0,
                            )
                        )
                    else:
                        bitmap = page.render(scale=200.0 / 72.0)
                        try:
                            bgr = bitmap.to_numpy().copy()
                        finally:
                            bitmap.close()
                        if rot_norm:
                            bgr = rotate_90_steps(bgr, rot_norm)
                        results.append(
                            _run_image_ocr(
                                bgr,
                                page_no=start_page_no + idx,
                                source_kind="ocr_pdf_scan",
                                engine=active_engine,
                                detect_orientation=True,
                            )
                        )
                finally:
                    page.close()
        finally:
            doc.close()
        return results

    image_bgr = load_image_exif_bgr(file_path)
    if rot_norm:
        image_bgr = rotate_90_steps(image_bgr, rot_norm)
    return [
        _run_image_ocr(
            image_bgr,
            page_no=start_page_no,
            source_kind="ocr_image",
            engine=active_engine,
            detect_orientation=True,
        )
    ]


def extract_files(paths: list[Path], *, engine: OcrEngine | None = None) -> DocumentOcrResult:
    """Extract and aggregate pages across one or more files of a bill."""
    active_engine = engine or RapidOcrEngine()
    all_pages: list[PageOcrResult] = []
    next_page = 1
    for p in paths:
        extracted = extract_file(p, engine=active_engine, start_page_no=next_page)
        all_pages.extend(extracted)
        next_page += len(extracted)

    combined = "\n\n--- PAGE BREAK ---\n\n".join(p.text for p in all_pages if p.text)
    total_ms = sum(p.elapsed_ms for p in all_pages)
    confs = [p.avg_confidence for p in all_pages if p.spans]
    avg_conf = sum(confs) / len(confs) if confs else 0.0
    engines_used = "+".join(dict.fromkeys(p.engine for p in all_pages)) or active_engine.name
    return DocumentOcrResult(
        pages=all_pages,
        combined_text=combined,
        engine=engines_used,
        total_elapsed_ms=total_ms,
        avg_confidence=avg_conf,
    )
