"""Medicine lines: staff corrections, history and protection from OCR."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.bills.lines import LineInput, list_bill_lines, save_bill_lines
from app.bills.medicines import medicine_list
from app.bills.models import BillRevision
from app.bills.service import BillUpdateInput, confirm_bill, create_draft_bill, get_bill
from app.core.db import db_session
from app.core.errors import InputError
from app.main import create_app
from app.ocr.drafts import apply_ocr_result_to_draft
from app.ocr.parser import ParsedBill
from app.payments.models import Payment
from app.suppliers.service import create_supplier
from tests.helpers import confirm_form, draft, owner_client


def test_typed_lines_survive_a_save_error(isolated_env) -> None:
    client = TestClient(create_app(run_startup_migrations=False))
    client.post("/bootstrap", data={"shop_name": "Shop", "staff_name": "Mohan"}, follow_redirects=False)
    with db_session() as db:
        bill = create_draft_bill(db)
        db.commit()
        bill_id, version = bill.id, bill.version
    r = client.post(
        f"/bills/{bill_id}/save",
        data={"bill_date": "not-a-date", "expected_version": str(version), "request_id": "req-x",
              "line_id": ["new", "new"], "line_desc": ["DOLO 650 TAB", ""], "line_batch": ["DL99", ""],
              "line_exp": ["5/28", ""], "line_mrp": ["33.50", ""], "line_rate": ["", ""], "line_qty": ["10", ""]},
        follow_redirects=False,
    )
    assert r.status_code == 400
    assert 'value="DOLO 650 TAB"' in r.text and 'value="DL99"' in r.text and 'value="33.50"' in r.text


def test_lines_medicine_search_void_payment_and_register(isolated_env) -> None:
    client = TestClient(create_app(run_startup_migrations=False))
    r = client.post("/bootstrap", data={"shop_name": "Sri Ganapathy Medicals", "staff_name": "Mohan"}, follow_redirects=False)
    assert r.status_code == 303
    with db_session() as db:
        sup = create_supplier(db, name="Subam Pharma", gstin=None)
        bill = create_draft_bill(db)
        db.commit()
        sup_id, bill_id, version = sup.id, bill.id, bill.version

    page = client.get(f"/bills/{bill_id}")
    assert page.status_code == 200 and 'name="line_desc"' in page.text  # editable table with blank rows

    r = client.post(
        f"/bills/{bill_id}/confirm",
        data={
            "supplier_id": sup_id, "bill_no": "A003753", "bill_date": "2026-01-11", "total_rupees": "3,369.00",
            "expected_version": str(version), "request_id": "req-1",
            "line_id": ["new", "new"], "line_desc": ["GUTLYTE GS POWDER", ""], "line_batch": ["gut-1002", ""],
            "line_exp": ["5/28", ""], "line_mrp": ["33.00", ""], "line_rate": ["26.19", ""], "line_qty": ["19", ""],
        },
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text[:500]
    with db_session() as db:
        [ln] = list_bill_lines(db, bill_id)
        assert (ln.batch_no, ln.expiry_date, ln.mrp_minor) == ("GUT-1002", "2028-05-31", 3300)

    hits = client.get("/medicines", params={"q": "GUT1002"})
    assert hits.status_code == 200
    assert "GUTLYTE GS POWDER" in hits.text and f"/bills/{bill_id}" in hits.text and "Subam Pharma" in hits.text

    # "Confirmed today" on the home page opens the register by confirm date: the bill is listed
    # even though its invoice date is in January.
    reg = client.get("/bills", params={"preset": "today", "date_field": "confirmed", "status_filter": "confirmed"})
    assert "A003753" in reg.text
    reg_added = client.get("/bills", params={"preset": "today"})  # default: the day it was added
    assert "A003753" in reg_added.text
    reg_bill_date = client.get("/bills", params={"preset": "today", "date_field": "bill", "status_filter": "confirmed"})
    assert "A003753" not in reg_bill_date.text

    # Pay, then void the payment from the supplier page.
    r = client.post(
        "/payments/new",
        data={"supplier_id": sup_id, "payment_date": "2026-01-20", "amount_rupees": "3,369.00", "mode": "Cash", "split_mode": "auto"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    with db_session() as db:
        pay = db.query(Payment).one()
        pay_id, pay_ver = pay.id, pay.version
    r = client.post(f"/payments/{pay_id}/void", data={"reason": "wrong amount", "expected_version": str(pay_ver)}, follow_redirects=False)
    assert r.status_code == 303 and "payment_voided" in r.headers["location"]
    page = client.get(r.headers["location"])
    assert "Payment voided" in page.text and "wrong amount" in page.text
    with db_session() as db:
        assert db.get(Payment, pay_id).status == "void"


def _fake_parsed(lines) -> ParsedBill:
    return ParsedBill(lines=lines)


def test_lines_save_protect_from_ocr_and_medicine_search(isolated_env) -> None:
    from app.ocr.lines import ParsedLine

    with db_session() as db:
        sup = create_supplier(db, name="Batch Pharma", gstin=None)
        bill = create_draft_bill(db)
        ocr_line = ParsedLine(line_no=1, raw_text="X", description="DOLO 650 TAB", batch_no="DL-1234", mrp_minor=3200)
        apply_ocr_result_to_draft(
            db, bill_id=bill.id, parsed=_fake_parsed([ocr_line]), raw_text="", avg_confidence=0.9,
            matched_supplier_id=sup.id, engine_name="test",
        )
        db.commit()
        [ln] = list_bill_lines(db, bill.id)

        # Staff fix the batch, add a line, and the expiry must look like MM/YY.
        with pytest.raises(InputError):
            save_bill_lines(db, bill_id=bill.id, rows=[LineInput(ln.id, "DOLO 650 TAB", "DL1235", "13/99", "", "", "")])
        db.rollback()
        changed = save_bill_lines(
            db,
            bill_id=bill.id,
            rows=[
                LineInput(ln.id, "DOLO 650 TAB", "dl1235", "05/28", "32.00", "25.50", "10"),
                LineInput("new", "PAN 40 TAB", "PN99", "1/27", "1,150.00", "", ""),
                LineInput("new", "", "", "", "", "", ""),
            ],
        )
        db.commit()
        assert changed == 2
        lines = list_bill_lines(db, bill.id)
        assert [(x.description, x.batch_no, x.expiry_date) for x in lines] == [
            ("DOLO 650 TAB", "DL1235", "2028-05-31"),
            ("PAN 40 TAB", "PN99", "2027-01-31"),
        ]
        assert lines[1].mrp_minor == 115000 and lines[0].rate_minor == 2550 and lines[0].qty == 10

        # A later OCR run does not overwrite staff corrections.
        apply_ocr_result_to_draft(
            db, bill_id=bill.id, parsed=_fake_parsed([ocr_line]), raw_text="", avg_confidence=0.9,
            matched_supplier_id=sup.id, engine_name="test",
        )
        db.commit()
        assert [x.batch_no for x in list_bill_lines(db, bill.id)] == ["DL1235", "PN99"]

        confirm_bill(
            db, bill_id=bill.id,
            form_data=BillUpdateInput(supplier_id=sup.id, bill_no="B-77", bill_date="2026-11-30", total_minor=1000),
        )
        db.commit()
        [[med], _] = medicine_list(db, "DL-1235")
        [hit] = med["purchases"]
        assert hit["batch_hit"] and hit["supplier"].name == "Batch Pharma" and hit["bill"].bill_no == "B-77"
        assert medicine_list(db, "pan 40")[1] == 1  # medicine name works too
        assert medicine_list(db, "x") == ([], 0)

        # Clearing the name removes the line.
        pan = list_bill_lines(db, bill.id)[1]
        save_bill_lines(db, bill_id=bill.id, rows=[LineInput(pan.id, "", "", "", "", "", "")])
        db.commit()
        assert len(list_bill_lines(db, bill.id)) == 1


def test_line_edits_on_a_confirmed_bill_keep_before_and_after_and_a_restorable_revision(isolated_env) -> None:
    import json

    from sqlalchemy import select

    from app.core.audit import AuditLog
    from app.bills.lines import LineInput, list_bill_lines
    from app.bills.service import edit_confirmed_bill
    from app.bills.models import BillRevision
    from app.suppliers.service import create_supplier

    with db_session() as db:
        sup = create_supplier(db, name="Lines Co", gstin=None)
        bill = create_draft_bill(db)
        form = BillUpdateInput(supplier_id=sup.id, bill_no="L-1", bill_date="2026-11-01", total_minor=1000)
        confirm_bill(db, bill_id=bill.id, form_data=form, lines=[LineInput("new", "DOLO", "B1", "", "", "", "10")])
        old = list_bill_lines(db, bill.id)[0]
        edit_confirmed_bill(
            db, bill_id=bill.id, form_data=form, expected_version=bill.version, reason="typo",
            lines=[LineInput(old.id, "", "", "", "", "", ""), LineInput("new", "DOLO 650", "B1", "", "", "", "10")],
        )
        db.commit()

        assert [ln.description for ln in list_bill_lines(db, bill.id)] == ["DOLO 650"]
        rev = db.scalars(select(BillRevision).where(BillRevision.bill_id == bill.id)).one()
        assert [ln["description"] for ln in json.loads(rev.snapshot_json)["lines"]] == ["DOLO"]
        log = db.scalars(select(AuditLog).where(AuditLog.action == "bill.lines_edit", AuditLog.entity_id == bill.id)).all()[-1]
        assert [ln["description"] for ln in json.loads(log.before_json)["lines"]] == ["DOLO"]
        assert [ln["description"] for ln in json.loads(log.after_json)["lines"]] == ["DOLO 650"]


def test_edit_page_keeps_the_old_lines_in_history(isolated_env) -> None:
    client = owner_client()
    sup_id, bill_id, version = draft()
    client.post(f"/bills/{bill_id}/confirm", data=confirm_form(sup_id, version, "req-1", descs=("DOLO",)))
    with db_session() as db:
        line_id, version = list_bill_lines(db, bill_id)[0].id, get_bill(db, bill_id).version
    form = confirm_form(sup_id, version, "", line_ids=(line_id,), descs=("DOLO 650",))
    assert client.post(f"/bills/{bill_id}/edit", data=form, follow_redirects=False).status_code == 303
    with db_session() as db:
        rev = db.scalars(select(BillRevision).where(BillRevision.bill_id == bill_id)).one()
        assert [ln["description"] for ln in json.loads(rev.snapshot_json)["lines"]] == ["DOLO"]
        assert [ln.description for ln in list_bill_lines(db, bill_id)] == ["DOLO 650"]
