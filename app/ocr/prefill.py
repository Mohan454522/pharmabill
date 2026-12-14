"""Small CLI helper to pre-fill expected.csv from current OCR output (PRD 5.5).

Usage:
    python -m app.ocr.prefill --folder sample
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from app.core.money import fmt_rupees
from app.ocr.engine import extract_files, warmup_ocr_engine
from app.ocr.parser import parse_bill

SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".pdf"}
PREFILL_COLUMNS = (
    "file",
    "bill_group",
    "pages",
    "supplier",
    "supplier_gstin",
    "bill_no",
    "bill_date",
    "taxable",
    "tax_total",
    "total",
)


def prefill_expected_csv(folder: Path, *, force: bool = False) -> Path:
    """Run current OCR+parser on each image/PDF in folder and write pre-filled expected.csv."""
    if not folder.exists() or not folder.is_dir():
        raise FileNotFoundError(f"Folder not found: {folder}")

    out_path = folder / "expected.csv"
    if out_path.exists() and not force:
        raise FileExistsError(f"{out_path} already exists; pass --force to overwrite.")

    files = sorted(
        p for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS
    )
    if not files:
        raise FileNotFoundError(f"No supported bill files found in {folder}")

    warmup_ocr_engine()
    rows: list[dict[str, object]] = []
    for idx, path in enumerate(files, start=1):
        doc_res = extract_files([path])
        parsed = parse_bill(doc_res)
        rows.append(
            {
                "file": path.name,
                "bill_group": f"G{idx:02d}",
                "pages": len(doc_res.pages) or 1,
                "supplier": parsed.supplier_name or "",
                "supplier_gstin": parsed.supplier_gstin or "",
                "bill_no": parsed.bill_no or "",
                "bill_date": parsed.bill_date or "",
                "taxable": fmt_rupees(parsed.taxable_minor),
                "tax_total": fmt_rupees(parsed.tax_total_minor),
                "total": fmt_rupees(parsed.total_minor),
            }
        )

    with out_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(PREFILL_COLUMNS))
        writer.writeheader()
        writer.writerows(rows)
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Pre-fill expected.csv from current OCR output.")
    parser.add_argument("--folder", required=True, type=Path, help="Folder containing bill images/PDFs")
    parser.add_argument("--force", action="store_true", help="Overwrite existing expected.csv")
    args = parser.parse_args()

    out_path = prefill_expected_csv(args.folder, force=args.force)
    print(f"Pre-filled {out_path} cleanly.")


if __name__ == "__main__":
    main()
