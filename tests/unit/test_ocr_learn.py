"""Unit tests for OCR correction learning report, YAML rule suggester, and eval/prefill compat."""

from __future__ import annotations

import json
from pathlib import Path

from app.core.db import db_session
from app.ledger.bill_service import confirm_bill, create_draft_bill
from app.ledger.schemas import BillUpdateInput
from app.ledger.staff_service import create_staff
from app.ledger.supplier_service import create_supplier
from app.ocr.eval import _group_csv_rows, _extract_expected_map
from app.ocr.learn import build_correction_report, write_suggested_rules
from app.ocr.rules_loader import find_matching_rule, load_rules


def test_learn_report_and_yaml_rule_generation(isolated_env, tmp_path: Path) -> None:
    with db_session() as db:
        staff = create_staff(db, name="Mohan")
        sup = create_supplier(db, name="DELTA PHARMA AGENCY", gstin="33AAACK1111A1ZP")
        bill = create_draft_bill(db, staff_id=staff.id, device_label="PC")
        bill.ocr_raw_text = (
            "DELTA PHARMA AGENCY\n"
            "Dispatch Ref: DLT-909\n"
            "GSTIN: 33AAACK1111A1ZP\n"
            "Payable Net Amt: 1590.00\n"
        )
        bill.ocr_draft_json = json.dumps(
            {
                "supplier_id": None,
                "supplier_name": "WRONG NAME",
                "supplier_gstin": "33AAACK1111A1ZP",
                "bill_no": "",
                "bill_date": "2026-12-01",
                "taxable_minor": 142000,
                "tax_total_minor": 17000,
                "total_minor": 99900,
            }
        )
        db.flush()
        confirm_bill(
            db,
            bill_id=bill.id,
            staff_id=staff.id,
            form_data=BillUpdateInput(
                supplier_id=sup.id,
                bill_no="DLT-909",
                bill_date="2026-12-01",
                taxable_minor=142000,
                tax_total_minor=17000,
                total_minor=159000,
            ),
            expected_version=bill.version,
        )

    with db_session() as db:
        report = build_correction_report(db)

    assert report.bills_checked == 1
    assert report.bills_perfect == 0
    assert report.accuracy_by_field["gstin"].accuracy_pct == 100.0
    assert report.accuracy_by_field["total"].hits == 0
    assert len(report.suggested_rules) == 1

    suggestion = report.suggested_rules[0]
    assert suggestion.gstin == "33AAACK1111A1ZP"
    assert "Dispatch Ref" in suggestion.bill_no_labels
    assert "Payable Net Amt" in suggestion.total_labels

    rules_dir = tmp_path / "rules"
    written, skipped = write_suggested_rules(rules_dir, report.suggested_rules)
    assert len(written) == 1
    assert not skipped

    # Never overwrites an existing rule unless overwrite=True
    written2, skipped2 = write_suggested_rules(rules_dir, report.suggested_rules)
    assert not written2
    assert len(skipped2) == 1

    loaded = load_rules(rules_dir)
    matched = find_matching_rule(loaded, gstin="33AAACK1111A1ZP")
    assert matched is not None
    assert matched.supplier_name_override == "DELTA PHARMA AGENCY"
    assert "Payable Net Amt" in matched.total_labels


def test_eval_supports_prefill_columns_and_bill_groups() -> None:
    rows = [
        {
            "file": "page1.jpg",
            "bill_group": "G01",
            "pages": "1",
            "supplier": "SUP A",
            "supplier_gstin": "33AAACK1111A1ZP",
            "bill_no": "B-1",
            "bill_date": "2026-12-01",
            "taxable": "",
            "tax_total": "",
            "total": "",
        },
        {
            "file": "page2.jpg",
            "bill_group": "G01",
            "pages": "2",
            "supplier": "",
            "supplier_gstin": "",
            "bill_no": "",
            "bill_date": "",
            "taxable": "100.00",
            "tax_total": "5.00",
            "total": "105.00",
        },
    ]
    exp1 = _extract_expected_map(rows[0])
    assert exp1["gstin"] == "33AAACK1111A1ZP"
    grouped = _group_csv_rows(rows)
    assert len(grouped) == 1
    files, merged = grouped[0]
    assert files == ["page1.jpg", "page2.jpg"]
    assert merged["supplier"] == "SUP A"
    assert merged["total"] == "105.00"
