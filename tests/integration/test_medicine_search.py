"""Batch Search with Medicine / Batch / Both, rows refreshed while typing, and the medicine price list."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.db import db_session
from app.ledger.bill_service import create_draft_bill
from app.ledger.medicine_service import medicine_key, medicine_list, search_lines
from app.ledger.supplier_service import create_supplier
from app.main import create_app


def _confirm(client, sup_id, bill_no, bill_date, lines):
    with db_session() as db:
        bill = create_draft_bill(db)
        db.commit()
        bill_id, version = bill.id, bill.version
    data = {
        "supplier_id": sup_id, "bill_no": bill_no, "bill_date": bill_date, "total_rupees": "100.00",
        "expected_version": str(version), "request_id": f"req-{bill_no}",
        "line_id": [], "line_desc": [], "line_batch": [], "line_exp": [], "line_mrp": [], "line_rate": [], "line_qty": [],
    }
    for desc, batch, mrp in lines:
        for k, v in (("line_id", "new"), ("line_desc", desc), ("line_batch", batch), ("line_exp", "5/28"),
                     ("line_mrp", mrp), ("line_rate", ""), ("line_qty", "1")):
            data[k].append(v)
    r = client.post(f"/bills/{bill_id}/confirm", data=data, follow_redirects=False)
    assert r.status_code == 303, r.text[:400]
    return bill_id


def test_search_modes_live_rows_and_medicine_list(isolated_env) -> None:
    client = TestClient(create_app(run_startup_migrations=False))
    client.post("/bootstrap", data={"shop_name": "Shop", "staff_name": "Mohan"}, follow_redirects=False)
    with db_session() as db:
        a = create_supplier(db, name="Alpha Pharma", gstin=None)
        b = create_supplier(db, name="Beta Distributors", gstin=None)
        db.commit()
        a_id, b_id = a.id, b.id
    _confirm(client, a_id, "A1", "2026-11-01", [("PARACETAMOL 500MG TAB", "PCM-500", "20.00"), ("DOLO 650 TAB", "D650X", "30.00")])
    _confirm(client, b_id, "B1", "2026-12-01", [("Paracetamol 500mg tab.", "PCM-501", "22.00")])

    assert medicine_key("Paracetamol 500mg tab.") == medicine_key("PARACETAMOL  500MG-TAB") == "PARACETAMOL 500"
    # OCR and suppliers drop spaces and form words: these are one medicine.
    assert medicine_key("DOLO650") == medicine_key("Dolo 650 Tablet") == medicine_key("DOLO-650 TAB") == "DOLO 650"

    with db_session() as db:
        # Words in any order, partial words: "500 para" finds both paracetamol lines.
        assert len(search_lines(db, "500 para", mode="medicine")) == 2
        # A medicine word is not a batch: mode=batch finds nothing for it.
        assert search_lines(db, "para", mode="batch") == []
        # Batch mode ignores dashes; the exact batch comes first.
        hits = search_lines(db, "pcm50", mode="batch")
        assert len(hits) == 2
        hits = search_lines(db, "PCM 500", mode="both")
        assert hits[0]["exact_batch"] and hits[0]["line"].batch_no == "PCM-500"
        # Medicine mode never matches on batch numbers.
        assert search_lines(db, "D650X", mode="medicine") == []
        assert len(search_lines(db, "D650X", mode="batch")) == 1

        # One row per medicine; latest MRP from the newest bill, the earlier MRP shown as changed.
        [pcm] = medicine_list(db, "paracetamol")
        assert pcm["mrp_minor"] == 2200 and pcm["previous_mrp_minor"] == 2000
        assert pcm["bill_count"] == 2 and pcm["supplier_names"] == ["Alpha Pharma", "Beta Distributors"]
        [dolo] = medicine_list(db, "dolo")
        assert dolo["previous_mrp_minor"] is None and dolo["bill_count"] == 1

        # One letter matches the start of a word or batch, not every name containing it.
        assert {h["line"].description for h in search_lines(db, "d", mode="medicine")} == {"DOLO 650 TAB"}
        assert [h["line"].batch_no for h in search_lines(db, "d", mode="batch")] == ["D650X"]
        assert search_lines(db, "x", mode="batch") == []  # X is inside D650X, not at the start

    page = client.get("/batch-search", params={"q": "para", "mode": "medicine"})
    assert page.status_code == 200 and 'value="medicine" checked' in page.text and "PCM-501" in page.text
    # The price list lives on the Medicines page: every medicine, each purchase inside.
    page = client.get("/medicines")
    assert page.status_code == 200 and "2 medicine(s)" in page.text
    assert "Alpha Pharma, Beta Distributors" in page.text and "(was ₹20.00)" in page.text
    assert "PCM-500" in page.text and "PCM-501" in page.text and "D650X" in page.text
    page = client.get("/medicines", params={"q": "dolo"})
    assert "1 medicine(s)" in page.text and "PCM-500" not in page.text
    # Nothing in the chosen mode, but something in Both: offer it.
    page = client.get("/batch-search", params={"q": "dolo", "mode": "batch"})
    assert "Nothing found" in page.text and "Found 1 line(s) when searching Both" in page.text
    page = client.get("/batch-search", params={"q": "zz", "mode": "nonsense"})
    assert page.status_code == 200 and 'value="both" checked' in page.text

    # While typing the page fetches only the rows (no menu, no search box) and swaps them in.
    part = client.get("/batch-search", params={"q": "dol", "mode": "both", "partial": 1})
    assert part.status_code == 200 and "DOLO 650 TAB" in part.text
    assert "<form" not in part.text and "<html" not in part.text.lower()
    assert client.get("/batch-search/suggest", params={"q": "dol"}).status_code in (404, 405)


def test_batch_search_uses_the_one_batch_rule(isolated_env) -> None:
    """A batch typed with any punctuation ("AB_12", "AB:12") is found as "AB12", and marked exact."""
    client = TestClient(create_app(run_startup_migrations=False))
    client.post("/bootstrap", data={"shop_name": "Shop", "staff_name": "Mohan"}, follow_redirects=False)
    with db_session() as db:
        sup_id = create_supplier(db, name="Alpha Pharma", gstin=None).id
        db.commit()
    _confirm(client, sup_id, "A1", "2026-11-01", [("AZEE 500", "AB_12", "20.00"), ("PAN 40", "AB:12X", "30.00")])
    with db_session() as db:
        hits = search_lines(db, "ab12", mode="batch")
        assert [h["line"].batch_no for h in hits] == ["AB_12", "AB:12X"]
        assert hits[0]["exact_batch"] and not hits[1]["exact_batch"]
