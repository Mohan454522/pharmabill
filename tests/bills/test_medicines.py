"""The Medicines page: one list, found by name or batch no."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from app.bills.lines import LineInput, save_bill_lines
from app.bills.medicines import medicine_list
from app.bills.service import create_draft_bill
from app.core.db import db_session
from app.core.keys import medicine_key
from app.main import create_app
from app.suppliers.service import create_supplier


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


def test_medicines_found_by_name_or_batch(isolated_env) -> None:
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

    def found(query):
        with db_session() as db:
            meds, total = medicine_list(db, query)
            assert total == len(meds)
            return {medicine_key(m["name"]): [p["line"].batch_no for p in m["purchases"]] for m in meds}

    both = {"PARACETAMOL 500": ["PCM-501", "PCM-500"]}
    assert found("") == {**both, "DOLO 650": ["D650X"]}
    assert found("500 para") == found("PARA") == both  # words in any order, partial words
    assert found("dolo650") == found("dolo 6") == {"DOLO 650": ["D650X"]}  # with or without the space
    assert found("pcm50") == both and found("PCM 500") == {"PARACETAMOL 500": ["PCM-500"]}  # a batch: only its purchases
    assert found("d") == {"DOLO 650": ["D650X"]}  # one letter: the start of a word or batch
    assert found("x") == found("zz") == {}  # X is inside D650X, not at the start

    with db_session() as db:
        # One row per medicine; latest MRP from the newest bill, the earlier MRP shown as changed.
        [pcm] = medicine_list(db, "paracetamol")[0]
        assert pcm["mrp_minor"] == 2200 and pcm["previous_mrp_minor"] == 2000
        assert pcm["bill_count"] == 2 and pcm["supplier_names"] == ["Alpha Pharma", "Beta Distributors"]
        [by_batch] = medicine_list(db, "PCM-500")[0]
        assert by_batch["mrp_minor"] == 2200 and by_batch["supplier_names"] == ["Alpha Pharma"]  # the price stays the latest
        # A bill still to check is found by a search, but its price is not the latest one.
        draft = create_draft_bill(db)
        save_bill_lines(db, bill_id=draft.id, rows=[
            LineInput("new", "DOLO 650", "D777", "", "99.00", "", ""), LineInput("new", "", "LOST1", "", "", "", "1")])
        db.commit()
        [dolo] = medicine_list(db, "dolo")[0]
        assert dolo["mrp_minor"] == 3000 and [p["line"].batch_no for p in dolo["purchases"]] == ["D650X", "D777"]
        assert medicine_list(db)[1] == 2

    page = client.get("/medicines").text
    assert "2 medicine(s)" in page and "Alpha Pharma, Beta Distributors" in page and "was ₹20.00" in page
    page = client.get("/medicines", params={"q": "d650x"}).text
    assert "DOLO 650 TAB" in page and "is-selected-row" in page and '<details class="bl-med" open>' in page
    assert "Nothing found" in client.get("/medicines", params={"q": "zz"}).text


def test_batch_search_is_gone_and_every_list_searches_with_each_letter(isolated_env) -> None:
    client = TestClient(create_app(run_startup_migrations=False))
    client.post("/bootstrap", data={"shop_name": "Shop", "staff_name": "Mohan"}, follow_redirects=False)
    r = client.get("/batch-search", params={"q": "AB 12"}, follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/medicines?q=AB+12"  # an old bookmark still works
    for url in ("/medicines", "/bills", "/dues", "/payments", "/gst"):
        page = client.get(url).text
        assert "/batch-search" not in page and re.search(rf'<form method="get" action="{url}"[^>]* data-live>', page), url


def test_batch_no_is_found_with_any_punctuation_exact_first(isolated_env) -> None:
    """A batch typed with any punctuation ("AB_12", "AB:12") is found as "AB12"."""
    client = TestClient(create_app(run_startup_migrations=False))
    client.post("/bootstrap", data={"shop_name": "Shop", "staff_name": "Mohan"}, follow_redirects=False)
    with db_session() as db:
        sup_id = create_supplier(db, name="Alpha Pharma", gstin=None).id
        db.commit()
    _confirm(client, sup_id, "A1", "2026-11-01", [("AZEE 500", "AB:12X", "20.00"), ("PAN 40", "AB_12", "30.00")])
    with db_session() as db:
        meds, _ = medicine_list(db, "ab12")
        assert [m["name"] for m in meds] == ["PAN 40", "AZEE 500"]  # the exact batch first, not A to Z
