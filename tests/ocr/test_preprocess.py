"""Unit tests for orientation rotation and resize helpers in preprocess.py."""

from __future__ import annotations

import numpy as np

from app.ocr.preprocess import detect_upright_rotation, resize_max_dim, rotate_90_steps


def test_resize_and_rotate_90_steps() -> None:
    img = np.zeros((1000, 2000, 3), dtype=np.uint8)
    resized = resize_max_dim(img, 1000)
    assert resized.shape == (500, 1000, 3)

    rot90 = rotate_90_steps(resized, 90)
    assert rot90.shape == (1000, 500, 3)

    rot180 = rotate_90_steps(resized, 180)
    assert rot180.shape == (500, 1000, 3)

    rot270 = rotate_90_steps(resized, 270)
    assert rot270.shape == (1000, 500, 3)


def test_detect_upright_rotation_with_mock_probe() -> None:
    # Vertical-shaped image (height > width) representing a 90-degree rotated bill
    img = np.zeros((1000, 700, 3), dtype=np.uint8)

    def mock_det_boxes(candidate: np.ndarray):
        h, w = candidate.shape[:2]
        if h > w:
            return [(0.1, 0.1, 0.15, 0.5)] * 5  # vertical text boxes
        return [(0.1, 0.1, 0.5, 0.15)] * 5

    def mock_probe(candidate: np.ndarray):
        h, w = candidate.shape[:2]
        if w > h:
            # Suppose 90 deg CW (left-rotated source) yields upright header/footer
            return [
                ("TAX INVOICE", (0.3, 0.05, 0.6, 0.09), 0.95),
                ("GSTIN 33AASFA3290J1Z8", (0.1, 0.12, 0.4, 0.15), 0.95),
                ("INVOICE NO 123", (0.6, 0.12, 0.85, 0.15), 0.95),
                ("BILL AMOUNT 500.00", (0.6, 0.85, 0.9, 0.90), 0.95),
            ]
        return []

    deg = detect_upright_rotation(img, mock_probe, det_boxes_fn=mock_det_boxes)
    assert deg in (90, 270)


def test_a_screenshot_without_bill_words_stays_upright() -> None:
    reads = iter((0.90, 0.92, 0.91, 0.91))  # upside down reads a hair better, by chance

    def probe(_img: np.ndarray):
        return [("Completed", (0.1, 0.4, 0.5, 0.45), next(reads))]

    assert detect_upright_rotation(np.zeros((1280, 720, 3), dtype=np.uint8), probe) == 0
