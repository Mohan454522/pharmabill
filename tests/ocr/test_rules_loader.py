"""Unit tests for YAML supplier rule loader (PRD Rule 6)."""

from __future__ import annotations

from pathlib import Path

from app.ocr.engine import DocumentOcrResult, PageOcrResult, TextSpan
from app.ocr.parser import parse_bill
from app.ocr.rules_loader import find_matching_rule, load_rules


def test_load_default_rules_and_yaml_override(tmp_path: Path) -> None:
    default_rules = load_rules()
    assert any(r.name == "default" for r in default_rules)

    custom_yaml = tmp_path / "acme.yaml"
    custom_yaml.write_text(
        """
name: Acme Distributors
gstin: 33AAACA0000A1Z5
aliases:
  - ACME PHARMA
bill_no_labels:
  - "Doc Ref"
total_labels:
  - "Amount Due"
""",
        encoding="utf-8",
    )
    rules = load_rules(tmp_path)
    matched = find_matching_rule(rules, gstin="33aaaca0000a1z5", raw_text="")
    assert matched is not None
    assert matched.name == "Acme Distributors"
    assert matched.bill_no_labels == ["Doc Ref"]

    matched_alias = find_matching_rule(rules, gstin=None, raw_text="Invoice from ACME PHARMA today")
    assert matched_alias is not None
    assert matched_alias.name == "Acme Distributors"


def test_rule_labels_override_generic_defaults_safely(tmp_path: Path) -> None:
    rule_yaml = tmp_path / "special.yaml"
    rule_yaml.write_text(
        """
name: Special Medical Supply
gstin: 33AABCS5555E1ZK
bill_no_labels:
  - "Doc. Ref (No.)"
date_labels:
  - "Issue Dt."
total_labels:
  - "Amount Due (INR)"
exclude_total_labels:
  - "Running Balance"
supplier_name_override: SPECIAL MEDICAL SUPPLY LLP
""",
        encoding="utf-8",
    )
    rules = load_rules(tmp_path)
    spans = [
        TextSpan("SPECIAL MEDICAL SUPPLY", 0.05, 0.05, 0.45, 0.08, 0.99),
        TextSpan("GSTIN", 0.05, 0.10, 0.12, 0.12, 0.99),
        TextSpan("33AABCS5555E1ZK", 0.14, 0.10, 0.35, 0.12, 0.99),
        TextSpan("Doc. Ref (No.)", 0.55, 0.10, 0.72, 0.12, 0.99),
        TextSpan("SPL-771", 0.75, 0.10, 0.88, 0.12, 0.99),
        TextSpan("Issue Dt.", 0.55, 0.14, 0.68, 0.16, 0.99),
        TextSpan("03/12/2026", 0.75, 0.14, 0.88, 0.16, 0.99),
        TextSpan("Running Balance", 0.55, 0.70, 0.75, 0.72, 0.99),
        TextSpan("99999.00", 0.78, 0.70, 0.92, 0.72, 0.99),
        TextSpan("Amount Due (INR)", 0.55, 0.80, 0.75, 0.82, 0.99),
        TextSpan("1450.00", 0.78, 0.80, 0.92, 0.82, 0.99),
    ]
    page = PageOcrResult(page_no=1, text="SPECIAL MEDICAL SUPPLY 33AABCS5555E1ZK", spans=spans)
    parsed = parse_bill(
        DocumentOcrResult(
            pages=[page],
            combined_text=page.text,
            engine="rapidocr",
            total_elapsed_ms=10,
            avg_confidence=0.99,
        ),
        rules=rules,
    )
    assert parsed.matched_rule == "Special Medical Supply"
    assert parsed.supplier_name == "SPECIAL MEDICAL SUPPLY LLP"
    assert parsed.bill_no == "SPL-771"
    assert parsed.bill_date == "2026-12-03"
    assert parsed.total_minor == 145000
