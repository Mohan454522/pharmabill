"""OpenCV & Pillow image loading, EXIF normalization, orientation detection, and cleanup."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2
import numpy as np
from PIL import Image, ImageOps

MAX_OCR_DIM = 1650
PROBE_DIM = 820

_INVOICE_KEYWORDS_RE = re.compile(
    r"\b(INVOICE|TAX|GSTIN|GST|BILL|DATE|TOTAL|AMOUNT|NET|PAYABLE|CGST|SGST|HSN|MRP|BATCH|QTY|RATE|SUBTOTAL|DISCOUNT|RUPEES)\b",
    re.IGNORECASE,
)
_HEADER_KEYWORDS_RE = re.compile(r"\b(TAX INVOICE|GST INVOICE|INVOICE NO|BILL NO|GSTIN|GSTN)\b", re.IGNORECASE)
_FOOTER_KEYWORDS_RE = re.compile(r"\b(NET PAYABLE|BILL AMOUNT|GRAND TOTAL|NET AMT|AUTHORISED SIGNATORY|RUPEES)\b", re.IGNORECASE)


@dataclass
class PreparedImage:
    """Preprocessed image ready for final OCR."""

    image_bgr: np.ndarray
    rotation_deg: int
    deskew_deg: float
    width: int
    height: int


def load_image_exif_bgr(image_path_or_bytes: Path | bytes) -> np.ndarray:
    """Load an image applying EXIF orientation tags and return BGR numpy array."""
    if isinstance(image_path_or_bytes, Path):
        with Image.open(image_path_or_bytes) as img:
            img = ImageOps.exif_transpose(img).convert("RGB")
            rgb = np.array(img)
    else:
        with Image.open(io.BytesIO(image_path_or_bytes)) as img:
            img = ImageOps.exif_transpose(img).convert("RGB")
            rgb = np.array(img)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def resize_max_dim(image_bgr: np.ndarray, max_dim: int) -> np.ndarray:
    """Downscale image so longest side <= max_dim while preserving aspect ratio."""
    h, w = image_bgr.shape[:2]
    longest = max(h, w)
    if longest <= max_dim:
        return image_bgr
    scale = max_dim / float(longest)
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))
    return cv2.resize(image_bgr, (new_w, new_h), interpolation=cv2.INTER_AREA)


def rotate_90_steps(image_bgr: np.ndarray, deg_cw: int) -> np.ndarray:
    """Rotate image clockwise by 0, 90, 180, or 270 degrees."""
    deg = deg_cw % 360
    if deg == 90:
        return cv2.rotate(image_bgr, cv2.ROTATE_90_CLOCKWISE)
    if deg == 180:
        return cv2.rotate(image_bgr, cv2.ROTATE_180)
    if deg == 270:
        return cv2.rotate(image_bgr, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return image_bgr


def _score_probe_spans(spans: list[tuple[str, tuple[float, float, float, float], float]]) -> tuple[float, bool, int]:
    """Score orientation quality: (score, looks_upside_down, keyword_hits)."""
    if not spans:
        return -100.0, False, 0

    horiz_chars = 0
    vert_chars = 0
    keyword_hits = 0
    conf_sum = 0.0
    header_ys: list[float] = []
    footer_ys: list[float] = []

    for text, (x1, y1, x2, y2), conf in spans:
        w = max(1e-6, x2 - x1)
        h = max(1e-6, y2 - y1)
        n_chars = len(text.strip())
        if w >= h * 1.1:
            horiz_chars += n_chars
        elif h > w * 1.2:
            vert_chars += n_chars
        conf_sum += conf
        keyword_hits += len(_INVOICE_KEYWORDS_RE.findall(text))

        cy = 0.5 * (y1 + y2)
        if _HEADER_KEYWORDS_RE.search(text):
            header_ys.append(cy)
        if _FOOTER_KEYWORDS_RE.search(text):
            footer_ys.append(cy)

    avg_conf = conf_sum / len(spans)
    horiz_ratio = horiz_chars / max(1, horiz_chars + vert_chars)

    upside_down = False
    if header_ys and footer_ys:
        if float(np.median(header_ys)) > float(np.median(footer_ys)) + 0.15:
            upside_down = True

    score = (keyword_hits * 5.0) + (horiz_ratio * 20.0) + (avg_conf * 10.0) + min(len(spans), 60) * 0.25
    if upside_down:
        score -= 22.0
    return score, upside_down, keyword_hits


def detect_upright_rotation(
    image_bgr: np.ndarray,
    probe_fn: Callable[[np.ndarray], list[tuple[str, tuple[float, float, float, float], float]]],
    det_boxes_fn: Callable[[np.ndarray], list[tuple[float, float, float, float]]] | None = None,
) -> int:
    """Detect whether the image needs 0, 90, 180, or 270 degree CW rotation to sit upright."""
    thumb = resize_max_dim(image_bgr, PROBE_DIM)

    # Fast box-aspect check (det-only takes ~0.15s) to separate (0/180) vs (90/270)
    candidate_pair = [0, 180]
    if det_boxes_fn is not None:
        boxes = det_boxes_fn(thumb)
        if boxes:
            horiz_area = sum((x2 - x1) for x1, y1, x2, y2 in boxes if (x2 - x1) > (y2 - y1) * 1.15)
            vert_area = sum((y2 - y1) for x1, y1, x2, y2 in boxes if (y2 - y1) > (x2 - x1) * 1.15)
            if vert_area > horiz_area * 1.15:
                candidate_pair = [90, 270]

    best_deg = candidate_pair[0]
    best_score = -999.0

    for idx, deg in enumerate(candidate_pair):
        rotated = rotate_90_steps(thumb, deg)
        spans = probe_fn(rotated)
        score, upside_down, kw_hits = _score_probe_spans(spans)
        # Without bill words (a UPI screenshot) both ways score the same but for noise: then it is upright.
        if score > best_score + 1.0:
            best_score = score
            best_deg = deg
        # Early exit on first orientation if clearly right-side up with strong keywords
        if idx == 0 and not upside_down and kw_hits >= 4 and spans:
            avg_conf = sum(c for _, _, c in spans) / len(spans)
            if avg_conf >= 0.82:
                return deg

    # Fallback: if neither angle in pair yielded decent keywords, also check the other pair
    if best_score < 20.0:
        other_pair = [90, 270] if candidate_pair == [0, 180] else [0, 180]
        for deg in other_pair:
            rotated = rotate_90_steps(thumb, deg)
            spans = probe_fn(rotated)
            score, _, _ = _score_probe_spans(spans)
            if score > best_score:
                best_score = score
                best_deg = deg

    return best_deg


def estimate_small_skew(gray: np.ndarray) -> float:
    """Estimate small skew angle in [-6, +6] degrees from dominant horizontal text/table lines."""
    edges = cv2.Canny(gray, 50, 150, apertureSize=3)
    lines = cv2.HoughLinesP(
        edges,
        rho=1,
        theta=np.pi / 180.0,
        threshold=100,
        minLineLength=max(60, gray.shape[1] // 8),
        maxLineGap=20,
    )
    if lines is None:
        return 0.0

    angles: list[float] = []
    for line in lines[:, 0, :]:
        x1, y1, x2, y2 = line
        dx = float(x2 - x1)
        dy = float(y2 - y1)
        if abs(dx) < 1e-3:
            continue
        angle = float(np.degrees(np.arctan2(dy, dx)))
        if -6.0 <= angle <= 6.0:
            angles.append(angle)

    if len(angles) < 3:
        return 0.0
    median_angle = float(np.median(angles))
    if abs(median_angle) < 0.45:
        return 0.0
    return median_angle


def deskew_image(image_bgr: np.ndarray, angle_deg: float) -> np.ndarray:
    """Rotate image by a small deskew angle with white border replication."""
    if abs(angle_deg) < 0.45:
        return image_bgr
    h, w = image_bgr.shape[:2]
    center = (w / 2.0, h / 2.0)
    mat = cv2.getRotationMatrix2D(center, angle_deg, 1.0)
    return cv2.warpAffine(
        image_bgr,
        mat,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )


def enhance_contrast_if_faded(image_bgr: np.ndarray) -> np.ndarray:
    """Apply gentle CLAHE on luminance only when global contrast is low (e.g., dot-matrix/faded)."""
    lab = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2LAB)
    l_chan, a_chan, b_chan = cv2.split(lab)
    p5, p95 = np.percentile(l_chan, [5, 95])
    if (p95 - p5) < 95:
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        l_chan = clahe.apply(l_chan)
        merged = cv2.merge((l_chan, a_chan, b_chan))
        return cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)
    return image_bgr


def prepare_image_for_ocr(
    image_bgr: np.ndarray,
    probe_fn: Callable[[np.ndarray], list[tuple[str, tuple[float, float, float, float], float]]] | None = None,
    det_boxes_fn: Callable[[np.ndarray], list[tuple[float, float, float, float]]] | None = None,
) -> PreparedImage:
    """Resize, detect upright 90-degree step orientation, deskew slightly, and gently enhance."""
    working = resize_max_dim(image_bgr, MAX_OCR_DIM)
    rotation_deg = (
        detect_upright_rotation(working, probe_fn, det_boxes_fn=det_boxes_fn)
        if probe_fn is not None
        else 0
    )
    if rotation_deg:
        working = rotate_90_steps(working, rotation_deg)

    gray = cv2.cvtColor(working, cv2.COLOR_BGR2GRAY)
    skew = estimate_small_skew(gray)
    if abs(skew) >= 0.45:
        working = deskew_image(working, skew)

    working = enhance_contrast_if_faded(working)
    h, w = working.shape[:2]
    return PreparedImage(
        image_bgr=working,
        rotation_deg=rotation_deg,
        deskew_deg=round(skew, 2),
        width=w,
        height=h,
    )
