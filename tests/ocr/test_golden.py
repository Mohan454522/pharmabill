"""Integration test running OCR evaluation on synthetic golden bills."""

from __future__ import annotations

from pathlib import Path

from app.ocr.eval import evaluate_folder


def test_golden_ocr_accuracy_meets_target() -> None:
    golden_dir = Path(__file__).resolve().parent.parent / "golden"
    report = evaluate_folder(golden_dir)
    assert report["bill_count"] == 6
    assert report["overall_accuracy_pct"] >= 90.0, f"Golden accuracy too low: {report}"
