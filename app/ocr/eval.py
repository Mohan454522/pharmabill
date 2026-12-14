"""Offline OCR evaluation runner (PRD Section 5.4 / FR-OCR-08).

Usage:
    python -m app.ocr.eval --folder sample
    python -m app.ocr.eval --folder tests/golden
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from pathlib import Path

from app.core.keys import bill_no_key
from app.core.money import fmt_rupees, to_paise
from app.ocr.engine import extract_files
from app.ocr.parser import parse_bill

EVAL_FIELDS = ("supplier", "gstin", "bill_no", "bill_date", "taxable", "tax", "total")


@dataclass
class BillEvalResult:
    filename: str
    elapsed_ms: int
    orientation_deg: int
    engine: str
    math_check_ok: bool
    extracted: dict[str, str]
    expected: dict[str, str]
    matches: dict[str, bool]


def _norm_str(val: str | None) -> str:
    return re.sub(r"\s+", " ", (val or "").strip().upper())




def _field_matches(field_name: str, expected: str, actual: str) -> bool:
    exp = expected.strip()
    act = actual.strip()
    if not exp:
        return True  # optional/unlabeled ground-truth field is not counted as a miss
    if not act:
        return False

    if field_name == "supplier":
        e_norm = _norm_str(exp)
        a_norm = _norm_str(act)
        if e_norm == a_norm or e_norm in a_norm or a_norm in e_norm:
            return True
        return SequenceMatcher(None, e_norm, a_norm).ratio() >= 0.85

    if field_name == "gstin":
        return _norm_str(exp) == _norm_str(act)

    if field_name == "bill_no":
        return bill_no_key(exp) == bill_no_key(act)

    if field_name == "bill_date":
        return exp == act

    if field_name in {"taxable", "tax", "total"}:
        e_p = to_paise(exp)
        a_p = to_paise(act)
        if e_p is None or a_p is None:
            return False
        return abs(e_p - a_p) <= 5  # within 5 paise rounding

    return _norm_str(exp) == _norm_str(act)


def _extract_expected_map(row: dict[str, str]) -> dict[str, str]:
    """Read expected header fields from either eval.py or prefill.py column conventions."""
    return {
        "supplier": (row.get("supplier") or "").strip(),
        "gstin": (row.get("gstin") or row.get("supplier_gstin") or "").strip(),
        "bill_no": (row.get("bill_no") or "").strip(),
        "bill_date": (row.get("bill_date") or "").strip(),
        "taxable": (row.get("taxable") or "").strip(),
        "tax": (row.get("tax") or row.get("tax_total") or "").strip(),
        "total": (row.get("total") or "").strip(),
    }


def _group_csv_rows(rows: list[dict[str, str]]) -> list[tuple[list[str], dict[str, str]]]:
    """Group CSV rows into bill batches (supports semicolon paths and prefill bill_group)."""
    grouped: list[tuple[list[str], dict[str, str]]] = []
    by_group: dict[str, list[tuple[int, list[str], dict[str, str]]]] = {}
    group_order: list[str] = []

    for row in rows:
        raw_name = (row.get("filename") or row.get("file") or "").strip()
        if not raw_name:
            continue
        names = [p.strip() for p in raw_name.split(";") if p.strip()]
        expected = _extract_expected_map(row)
        grp = (row.get("bill_group") or "").strip()
        if grp:
            if grp not in by_group:
                by_group[grp] = []
                group_order.append(grp)
            try:
                page_sort = int((row.get("pages") or "0").strip() or 0)
            except ValueError:
                page_sort = 0
            by_group[grp].append((page_sort, names, expected))
        else:
            grouped.append((names, expected))

    for grp in group_order:
        entries = sorted(by_group[grp], key=lambda x: x[0])
        all_names: list[str] = []
        merged_exp = {f: "" for f in EVAL_FIELDS}
        for _, names, exp in entries:
            all_names.extend(names)
            for f in EVAL_FIELDS:
                if exp[f]:
                    merged_exp[f] = exp[f]
        grouped.append((all_names, merged_exp))

    return grouped


def evaluate_folder(folder: Path, *, buyer_name: str | None = None) -> dict[str, object]:
    """Evaluate OCR + parser on every bill in folder/expected.csv."""
    expected_csv = folder / "expected.csv"
    if not expected_csv.exists():
        raise FileNotFoundError(f"Missing expected.csv in {folder}")

    with expected_csv.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))

    bill_batches = _group_csv_rows(rows)
    results: list[BillEvalResult] = []
    field_totals = {f: 0 for f in EVAL_FIELDS}
    field_hits = {f: 0 for f in EVAL_FIELDS}

    for filenames, expected_map in bill_batches:
        paths = [folder / name for name in filenames]
        t0 = time.perf_counter()
        doc_res = extract_files(paths)
        parsed = parse_bill(doc_res, buyer_name=buyer_name) if buyer_name else parse_bill(doc_res)
        elapsed_ms = int((time.perf_counter() - t0) * 1000)

        actual_map = {
            "supplier": parsed.supplier_name or "",
            "gstin": parsed.supplier_gstin or "",
            "bill_no": parsed.bill_no or "",
            "bill_date": parsed.bill_date or "",
            "taxable": fmt_rupees(parsed.taxable_minor),
            "tax": fmt_rupees(parsed.tax_total_minor),
            "total": fmt_rupees(parsed.total_minor),
        }
        matches: dict[str, bool] = {}

        for f in EVAL_FIELDS:
            if expected_map[f]:
                field_totals[f] += 1
                ok = _field_matches(f, expected_map[f], actual_map[f])
                matches[f] = ok
                if ok:
                    field_hits[f] += 1
            else:
                matches[f] = True

        orient = doc_res.pages[0].orientation_deg if doc_res.pages else 0
        results.append(
            BillEvalResult(
                filename=";".join(filenames),
                elapsed_ms=elapsed_ms,
                orientation_deg=orient,
                engine=doc_res.engine,
                math_check_ok=parsed.math_check_ok,
                extracted=actual_map,
                expected=expected_map,
                matches=matches,
            )
        )

    accuracy_by_field = {
        f: round((field_hits[f] / field_totals[f]) * 100.0, 1) if field_totals[f] else 100.0
        for f in EVAL_FIELDS
    }
    total_checks = sum(field_totals.values())
    total_hits = sum(field_hits.values())
    overall_acc = round((total_hits / total_checks) * 100.0, 1) if total_checks else 0.0
    avg_ms = int(sum(r.elapsed_ms for r in results) / len(results)) if results else 0

    return {
        "folder": str(folder),
        "bill_count": len(results),
        "overall_accuracy_pct": overall_acc,
        "avg_elapsed_ms": avg_ms,
        "field_hits": field_hits,
        "field_totals": field_totals,
        "accuracy_by_field_pct": accuracy_by_field,
        "results": [asdict(r) for r in results],
    }


def _print_report(report: dict[str, object]) -> None:
    print(f"\n=== PharmaBill OCR Evaluation: {report['folder']} ({report['bill_count']} bills) ===")
    for item in report["results"]:  # type: ignore[attr-defined]
        print(
            f"\n[{item['filename']}] time={item['elapsed_ms']}ms rot={item['orientation_deg']}deg "
            f"engine={item['engine']} math_ok={item['math_check_ok']}"
        )
        for f in EVAL_FIELDS:
            exp = item["expected"][f]
            act = item["extracted"][f]
            if not exp:
                continue
            mark = "OK  " if item["matches"][f] else "MISS"
            print(f"  {mark} {f:9s} | expected={exp!r} | got={act!r}")

    print("\n--- Per-Field Accuracy ---")
    hits = report["field_hits"]  # type: ignore[index]
    totals = report["field_totals"]  # type: ignore[index]
    accs = report["accuracy_by_field_pct"]  # type: ignore[index]
    for f in EVAL_FIELDS:
        print(f"  {f:10s}: {hits[f]}/{totals[f]} ({accs[f]}%)")
    print(f"\nOverall Header Field Accuracy: {report['overall_accuracy_pct']}%")
    print(f"Average Time per Bill:         {report['avg_elapsed_ms']} ms\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate PharmaBill OCR accuracy on a bill folder.")
    parser.add_argument("--folder", required=True, type=Path, help="Folder with images/PDFs and expected.csv")
    parser.add_argument("--buyer-name", type=str, default=None, help="Optional buyer shop name to exclude")
    parser.add_argument("--json-out", type=Path, default=None, help="Optional JSON report path")
    args = parser.parse_args()

    report = evaluate_folder(args.folder, buyer_name=args.buyer_name)
    _print_report(report)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
