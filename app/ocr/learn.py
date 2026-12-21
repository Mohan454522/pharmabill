"""Analyze confirmed human corrections vs OCR drafts and suggest YAML supplier rules.

Compares Bill.ocr_draft_json against confirmed Bill + Supplier fields (FR-OCR-10),
prints an accuracy & top-mistakes report, and drafts data-driven supplier YAML rules
under app/ocr/rules/ without modifying parser code (PRD Rule 6 / D9).
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

import yaml
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import db_session
from app.core.money import fmt_rupees
from app.ocr.eval import EVAL_FIELDS, _field_matches
import json
from sqlalchemy import select
from app.bills.models import Bill
from app.suppliers.models import Supplier

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_LABEL_BEFORE_VAL_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9 .&/\-]{1,28}?)\s*[:=\-]*\s*$"
)
_NOISE_LABEL_RE = re.compile(r"^(?:RS\.?|INR|NO\.?|DATE|AMT|PAGE|OF|BY|FOR)$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class FieldAccuracy:
    field: str
    hits: int
    total: int
    accuracy_pct: float


@dataclass(frozen=True, slots=True)
class CorrectionMismatch:
    bill_id: str
    supplier_id: str | None
    supplier_name: str
    supplier_gstin: str
    field: str
    ocr_value: str
    confirmed_value: str


@dataclass(frozen=True, slots=True)
class SuggestedRule:
    slug: str
    name: str
    gstin: str | None
    aliases: list[str] = field(default_factory=list)
    supplier_name_override: str | None = None
    bill_no_labels: list[str] = field(default_factory=list)
    date_labels: list[str] = field(default_factory=list)
    total_labels: list[str] = field(default_factory=list)
    taxable_labels: list[str] = field(default_factory=list)
    tax_labels: list[str] = field(default_factory=list)
    mismatch_count: int = 0
    fields_corrected: list[str] = field(default_factory=list)

    def to_yaml_dict(self) -> dict[str, object]:
        data: dict[str, object] = {"name": self.name, "gstin": self.gstin}
        if self.aliases:
            data["aliases"] = self.aliases
        if self.supplier_name_override:
            data["supplier_name_override"] = self.supplier_name_override
        for key in ("bill_no_labels", "date_labels", "total_labels", "taxable_labels", "tax_labels"):
            vals = getattr(self, key)
            if vals:
                data[key] = vals
        return data


@dataclass(frozen=True, slots=True)
class CorrectionReport:
    bills_checked: int
    bills_perfect: int
    accuracy_by_field: dict[str, FieldAccuracy]
    mismatches: list[CorrectionMismatch]
    suggested_rules: list[SuggestedRule]


def _slugify(text: str, gstin: str | None = None) -> str:
    base = _SLUG_RE.sub("_", text.lower()).strip("_")[:40]
    if gstin:
        return f"{base}_{gstin.lower()}" if base else gstin.lower()
    return base or "supplier_rule"


def _value_search_tokens(field_name: str, confirmed_val: str) -> list[str]:
    if not confirmed_val:
        return []
    tokens = [confirmed_val]
    if field_name in {"taxable", "tax", "total"}:
        # Also match comma-grouped rupees ("5,239.00") or clipped ".00" integer printouts.
        try:
            num = float(confirmed_val)
            tokens.append(f"{num:,.2f}")
            if confirmed_val.endswith(".00"):
                tokens.append(confirmed_val[:-3])
        except ValueError:
            pass
    elif field_name == "bill_date":
        try:
            dt = date.fromisoformat(confirmed_val)
            tokens.extend([dt.strftime("%d/%m/%Y"), dt.strftime("%d-%m-%Y"), dt.strftime("%d/%m/%y")])
        except ValueError:
            pass
    return list(dict.fromkeys(tokens))


def _infer_label_before_value(raw_text: str, value_tokens: list[str]) -> str | None:
    """Find a short field label sitting immediately to the left of a confirmed value in OCR text."""
    if not raw_text or not value_tokens:
        return None
    for line in raw_text.splitlines():
        for tok in value_tokens:
            idx = line.find(tok)
            if idx <= 0:
                continue
            prefix = line[:idx].rstrip()
            if "  " in prefix:
                prefix = prefix.rsplit("  ", 1)[-1].strip()
            m = _LABEL_BEFORE_VAL_RE.search(prefix)
            if not m:
                continue
            cand = " ".join(m.group(1).strip(" .:-").split())
            if len(cand) < 3 or _NOISE_LABEL_RE.match(cand) or cand.isdigit():
                continue
            return cand
    return None


def _confirmed_field_map(bill, supplier) -> dict[str, str]:
    return {
        "supplier": (supplier.name if supplier else "").strip(),
        "gstin": (supplier.gstin or "").strip() if supplier else "",
        "bill_no": (bill.bill_no or "").strip(),
        "bill_date": (bill.bill_date or "").strip(),
        "taxable": fmt_rupees(bill.taxable_minor),
        "tax": fmt_rupees(bill.tax_total_minor),
        "total": fmt_rupees(bill.total_minor),
    }


def _draft_field_map(draft: dict[str, object]) -> dict[str, str]:
    return {
        "supplier": str(draft.get("supplier_name") or "").strip(),
        "gstin": str(draft.get("supplier_gstin") or "").strip(),
        "bill_no": str(draft.get("bill_no") or "").strip(),
        "bill_date": str(draft.get("bill_date") or "").strip(),
        "taxable": fmt_rupees(draft.get("taxable_minor")),  # type: ignore[arg-type]
        "tax": fmt_rupees(draft.get("tax_total_minor")),  # type: ignore[arg-type]
        "total": fmt_rupees(draft.get("total_minor")),  # type: ignore[arg-type]
    }


def _collect_supplier_suggestions(grouped: dict[str, dict[str, object]]) -> list[SuggestedRule]:
    suggestions: list[SuggestedRule] = []
    for data in grouped.values():
        mismatches: list[CorrectionMismatch] = data["mismatches"]  # type: ignore[assignment]
        if not mismatches:
            continue
        sup_name = str(data["name"])
        sup_gstin = str(data["gstin"]) or None
        raw_texts: list[str] = data["raw_texts"]  # type: ignore[assignment]
        confirmed_samples: list[dict[str, str]] = data["confirmed_samples"]  # type: ignore[assignment]

        labels: dict[str, list[str]] = {
            "bill_no": [],
            "bill_date": [],
            "total": [],
            "taxable": [],
            "tax": [],
        }
        for raw_txt, conf_map in zip(raw_texts, confirmed_samples):
            for fname in labels:
                inferred = _infer_label_before_value(raw_txt, _value_search_tokens(fname, conf_map[fname]))
                if inferred and inferred not in labels[fname]:
                    labels[fname].append(inferred)

        fields_corrected = sorted({m.field for m in mismatches})
        suggestions.append(
            SuggestedRule(
                slug=_slugify(sup_name, sup_gstin),
                name=sup_name,
                gstin=sup_gstin,
                aliases=[sup_name] if sup_name else [],
                supplier_name_override=sup_name or None,
                bill_no_labels=labels["bill_no"],
                date_labels=labels["bill_date"],
                total_labels=labels["total"],
                taxable_labels=labels["taxable"],
                tax_labels=labels["tax"],
                mismatch_count=len(mismatches),
                fields_corrected=fields_corrected,
            )
        )
    suggestions.sort(key=lambda r: r.mismatch_count, reverse=True)
    return suggestions


def build_correction_report(db: Session) -> CorrectionReport:
    """Compare OCR draft snapshots against confirmed bill records and derive YAML rule drafts."""
    pairs = list_confirmed_bills_with_ocr_drafts(db)
    hits = {f: 0 for f in EVAL_FIELDS}
    totals = {f: 0 for f in EVAL_FIELDS}
    mismatches: list[CorrectionMismatch] = []
    grouped: dict[str, dict[str, object]] = {}
    bills_checked = 0
    bills_perfect = 0

    for bill, supplier in pairs:
        try:
            draft = json.loads(bill.ocr_draft_json or "{}")
        except json.JSONDecodeError:
            continue
        if not isinstance(draft, dict) or not draft:
            continue

        bills_checked += 1
        conf_map = _confirmed_field_map(bill, supplier)
        draft_map = _draft_field_map(draft)
        draft_sup_id = draft.get("supplier_id")

        bill_had_mismatch = False
        sup_key = bill.supplier_id or conf_map["supplier"] or bill.id
        bucket = grouped.setdefault(
            sup_key,
            {
                "name": conf_map["supplier"],
                "gstin": conf_map["gstin"],
                "mismatches": [],
                "raw_texts": [],
                "confirmed_samples": [],
            },
        )
        bucket["raw_texts"].append(bill.ocr_raw_text or "")  # type: ignore[attr-defined]
        bucket["confirmed_samples"].append(conf_map)  # type: ignore[attr-defined]

        for f in EVAL_FIELDS:
            expected_val = conf_map[f]
            if not expected_val:
                continue
            totals[f] += 1
            actual_val = draft_map[f]
            if f == "supplier" and bill.supplier_id and draft_sup_id == bill.supplier_id:
                ok = True
            else:
                ok = _field_matches(f, expected_val, actual_val)
            if ok:
                hits[f] += 1
            else:
                bill_had_mismatch = True
                mm = CorrectionMismatch(
                    bill_id=bill.id,
                    supplier_id=bill.supplier_id,
                    supplier_name=conf_map["supplier"] or "(Unknown Supplier)",
                    supplier_gstin=conf_map["gstin"],
                    field=f,
                    ocr_value=actual_val or "(empty)",
                    confirmed_value=expected_val,
                )
                mismatches.append(mm)
                bucket["mismatches"].append(mm)  # type: ignore[attr-defined]

        if not bill_had_mismatch:
            bills_perfect += 1

    acc_by_field = {
        f: FieldAccuracy(
            field=f,
            hits=hits[f],
            total=totals[f],
            accuracy_pct=round((hits[f] / totals[f]) * 100.0, 1) if totals[f] else 100.0,
        )
        for f in EVAL_FIELDS
    }
    return CorrectionReport(
        bills_checked=bills_checked,
        bills_perfect=bills_perfect,
        accuracy_by_field=acc_by_field,
        mismatches=mismatches,
        suggested_rules=_collect_supplier_suggestions(grouped),
    )


def write_suggested_rules(
    rules_dir: Path,
    suggestions: list[SuggestedRule],
    *,
    overwrite: bool = False,
) -> tuple[list[Path], list[Path]]:
    """Persist suggested supplier YAML rules into rules_dir without clobbering existing files."""
    rules_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    skipped: list[Path] = []

    for rule in suggestions:
        out_path = rules_dir / f"{rule.slug}.yaml"
        if out_path.exists() and not overwrite:
            skipped.append(out_path)
            continue
        header = (
            "# Auto-generated from confirmed PharmaBill corrections via python -m app.ocr.learn\n"
            f"# Mismatches observed: {rule.mismatch_count} ({', '.join(rule.fields_corrected)})\n"
        )
        body = yaml.safe_dump(rule.to_yaml_dict(), sort_keys=False, allow_unicode=True)
        out_path.write_text(header + body, encoding="utf-8")
        written.append(out_path)

    return written, skipped


def _print_report(
    report: CorrectionReport,
    written: list[Path] | None = None,
    skipped: list[Path] | None = None,
) -> None:
    print(
        f"\n=== PharmaBill OCR Correction Report ({report.bills_checked} confirmed bills checked, "
        f"{report.bills_perfect} matched 100%) ==="
    )
    if report.bills_checked == 0:
        print("No confirmed bills with saved OCR drafts found yet. Confirm scanned bills first, then re-run.")
        return

    print("\n--- Live Accuracy vs Confirmed Values ---")
    for f in EVAL_FIELDS:
        stat = report.accuracy_by_field[f]
        if stat.total:
            print(f"  {f:10s}: {stat.hits}/{stat.total} ({stat.accuracy_pct}%)")

    if not report.mismatches:
        print("\nAll checked confirmed bills matched OCR drafts with zero corrections needed.")
        return

    print(f"\n--- Corrections Observed ({len(report.mismatches)}) ---")
    for mm in report.mismatches[:25]:
        print(
            f"  [{mm.supplier_name}] bill={mm.bill_id[:10]}.. field={mm.field}: "
            f"OCR={mm.ocr_value!r} -> Confirmed={mm.confirmed_value!r}"
        )

    print(f"\n--- Suggested Supplier YAML Rules ({len(report.suggested_rules)}) ---")
    for rule in report.suggested_rules:
        print(
            f"  * {rule.slug}.yaml | supplier={rule.name!r} | gstin={rule.gstin or '-'} | "
            f"fixed={','.join(rule.fields_corrected)}"
        )

    if written:
        print("\nWritten YAML rules:")
        for p in written:
            print(f"  + {p}")
    if skipped:
        print("\nSkipped existing YAML rules (pass --force to overwrite):")
        for p in skipped:
            print(f"  - {p}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Summarize saved OCR vs confirmed corrections and suggest YAML supplier rules."
    )
    parser.add_argument("--write-rules", action="store_true", help="Write suggested YAML rules into rules_dir")
    parser.add_argument("--force", action="store_true", help="Overwrite existing supplier YAML files")
    parser.add_argument("--rules-dir", type=Path, default=None, help="Override target YAML rules folder")
    parser.add_argument("--json-out", type=Path, default=None, help="Optional JSON output path")
    args = parser.parse_args()

    settings = get_settings()
    with db_session() as db:
        report = build_correction_report(db)

    written: list[Path] = []
    skipped: list[Path] = []
    if args.write_rules and report.suggested_rules:
        target_dir = args.rules_dir or settings.rules_dir
        written, skipped = write_suggested_rules(target_dir, report.suggested_rules, overwrite=args.force)

    _print_report(report, written=written, skipped=skipped)

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "bills_checked": report.bills_checked,
            "bills_perfect": report.bills_perfect,
            "accuracy_by_field": {k: asdict(v) for k, v in report.accuracy_by_field.items()},
            "mismatches": [asdict(m) for m in report.mismatches],
            "suggested_rules": [r.to_yaml_dict() for r in report.suggested_rules],
        }
        args.json_out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()


def list_confirmed_bills_with_ocr_drafts(db: Session) -> list[tuple[Bill, Supplier | None]]:
    """Return confirmed bills that have saved OCR draft payloads paired with their supplier."""
    stmt = (
        select(Bill, Supplier)
        .outerjoin(Supplier, Bill.supplier_id == Supplier.id)
        .where(Bill.status == "confirmed", Bill.ocr_draft_json.is_not(None))
        .order_by(Bill.confirmed_at.desc(), Bill.id.desc())
    )
    return [(bill, supplier) for bill, supplier in db.execute(stmt).all()]
