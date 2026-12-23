"""The Medicines page: one list, found by name or batch no."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.bills.lines import LineInput, list_bill_lines, replace_ocr_lines, save_bill_lines
from app.bills.medicines import (
    SameMedicineError,
    answer_mrp,
    dataset_csv,
    dataset_path,
    fill_medicine_list,
    line_notes,
    medicine_list,
    mrp_questions,
    rename_medicine,
    save_dataset,
    set_medicine_hidden,
)
from app.bills.models import Bill, BillLine, Medicine, MedicineName, MedicinePrice
from app.bills.service import create_draft_bill, reopen_bill_as_draft, void_bill
from app.core.db import db_session
from app.core.keys import medicine_key
from app.main import create_app
from app.ocr.lines import ParsedLine
from app.suppliers.service import create_supplier
from tests.helpers import owner_client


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
    for desc, batch, mrp, *rate in lines:
        for k, v in (("line_id", "new"), ("line_desc", desc), ("line_batch", batch), ("line_exp", "5/28"),
                     ("line_mrp", mrp), ("line_rate", rate[0] if rate else ""), ("line_qty", "1")):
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
    a_bill = _confirm(client, a_id, "A1", "2026-11-01", [("PARACETAMOL 500MG TAB", "PCM-500", "20.00"), ("DOLO 650 TAB", "D650X", "30.00")])
    _confirm(client, b_id, "B1", "2026-12-01", [("Paracetamol 500mg tab.", "PCM-501", "22.00")])

    assert medicine_key("Paracetamol 500mg tab.") == medicine_key("PARACETAMOL  500MG-TAB") == "PARACETAMOL 500"
    # OCR and suppliers drop spaces and form words: these are one medicine.
    assert medicine_key("DOLO650") == medicine_key("Dolo 650 Tablet") == medicine_key("DOLO-650 TAB") == "DOLO 650"

    def found(query, by="all"):
        with db_session() as db:
            meds, total = medicine_list(db, query, by)
            assert total == len(meds)
            return {medicine_key(m["name"]): [p["line"].batch_no for p in m["purchases"]] for m in meds}

    both = {"PARACETAMOL 500": ["PCM-501", "PCM-500"]}
    assert found("") == {**both, "DOLO 650": ["D650X"]}
    assert found("500 para") == found("PARA") == both  # words in any order, partial words
    assert found("dolo650") == found("dolo 6") == {"DOLO 650": ["D650X"]}  # with or without the space
    assert found("pcm50") == both and found("PCM 500") == both  # a batch: the medicine with all its purchases
    assert found("pcm500", "batch") == both and found("pcm500", "name") == found("para", "batch") == {}  # the drop-down
    assert found("para", "name") == both and found("", "batch") == found("")
    assert found("d") == {"DOLO 650": ["D650X"]}  # one letter: the start of a word or batch
    assert found("x") == found("zz") == {}  # X is inside D650X, not at the start

    _say_yes()
    with db_session() as db:
        # One row per medicine; latest MRP from the newest bill, the earlier MRP shown as changed.
        [pcm] = medicine_list(db, "paracetamol")[0]
        assert pcm["mrp_minor"] == 2200 and pcm["previous_mrp_minor"] == 2000
        assert pcm["bill_count"] == 2 and pcm["supplier_names"] == ["Alpha Pharma", "Beta Distributors"]
        [by_batch] = medicine_list(db, "PCM-500")[0]
        assert by_batch["mrp_minor"] == 2200 and [p["batch_hit"] for p in by_batch["purchases"]] == [False, True]  # the price stays the latest
        assert pcm["main"]["line"].batch_no == "PCM-501" and by_batch["main"]["line"].batch_no == "PCM-500"  # the row opens that bill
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
    assert "DOLO 650 TAB" in page and "is-selected-row" in page and '<details class="bl-med">' in page  # never open by itself
    assert "2 bill(s) · Batch D650X" in page and f'<a class="list-main" href="/bills/{a_bill}">' in page
    assert "Nothing found" in client.get("/medicines", params={"q": "zz"}).text


def test_batch_search_is_gone_and_every_list_searches_with_each_letter(isolated_env) -> None:
    client = TestClient(create_app(run_startup_migrations=False))
    client.post("/bootstrap", data={"shop_name": "Shop", "staff_name": "Mohan"}, follow_redirects=False)
    r = client.get("/batch-search", params={"q": "AB 12"}, follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/medicines?q=AB+12"  # an old bookmark still works
    for url in ("/medicines", "/bills", "/suppliers", "/payments", "/gst"):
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


def _shop(*bills):
    """An owner's device and a supplier; each bill is (no, date, [(name, batch, mrp)])."""
    client = owner_client()
    with db_session() as db:
        sup_id = create_supplier(db, name="Alpha Pharma", gstin=None).id
        db.commit()
    return client, [_confirm(client, sup_id, no, day, lines) for no, day, lines in bills]


def _photo_line(name, mrp=None):
    return ParsedLine(line_no=1, raw_text=name, description=name, mrp_minor=mrp)


def _say_yes():
    """Answer "Yes, update list" to every MRP question."""
    with db_session() as db:
        for q in mrp_questions(db):
            answer_mrp(db, price_id=q["id"], update_list=True)
        db.commit()


def _history(db, name):
    [med] = medicine_list(db, name)[0]
    return [(h["mrp_minor"], h["since"]) for h in med["mrp_history"]]


def test_mrp_history_follows_edit_reopen_and_void(isolated_env) -> None:
    client, (first, second, third) = _shop(
        ("1", "2026-10-01", [("DOLO 650", "A", "30")]), ("2", "2026-11-01", [("Dolo-650 Tab", "B", "30")]),
        ("3", "2026-12-01", [("DOLO650", "C", "33")]))
    with db_session() as db:
        assert _history(db, "dolo") == [(3000, "2026-10-01")]  # a new MRP waits for a yes
    _say_yes()
    with db_session() as db:
        assert _history(db, "dolo") == [(3300, "2026-12-01"), (3000, "2026-10-01")]  # the same MRP again is no change
        reopen_bill_as_draft(db, bill_id=third)
        assert _history(db, "dolo") == [(3000, "2026-10-01")]
        void_bill(db, bill_id=second, reason="wrong")
        void_bill(db, bill_id=first, reason="wrong")
        assert medicine_list(db)[0][0]["mrp_history"] == []  # the name stays


def test_app_asks_before_an_mrp_changes_and_batches_do_not_flip_it(isolated_env) -> None:
    client, _ = _shop(("1", "2026-10-01", [("DOLO 650", "OLD1", "30")]), ("2", "2026-11-01", [("DOLO 650", "NEW1", "33"), ("DOLO 650", "OLD2", "30")]),
                      ("3", "2026-11-02", [("DOLO 650", "NEW2", "33")]), ("4", "2026-11-03", [("DOLO 650", "BAD", "330")]))
    page = client.get("/medicines").text
    assert "MRP changed? (2)" in page and "₹30.00 now ₹33.00" in page and "₹30.00 now ₹330.00" in page  # 33 is asked once
    with db_session() as db:
        ids = {q["new_minor"]: q["id"] for q in mrp_questions(db)}
    for mrp, answer in ((3300, "true"), (33000, "false")):  # 330 was read wrong
        r = client.post(f"/medicines/mrp/{ids[mrp]}", data={"update_list": answer}, follow_redirects=False)
        assert r.status_code == 303
    assert client.post(f"/medicines/mrp/{ids[3300]}", data={"update_list": "false"}).status_code == 400  # answered already
    with db_session() as db:
        sup_id = db.query(Bill).first().supplier_id
    _confirm(client, sup_id, "5", "2026-11-10", [("DOLO 650", "OLD3", "30"), ("DOLO 650", "BAD2", "330")])  # an old batch again
    with db_session() as db:
        assert mrp_questions(db) == [] and _history(db, "dolo") == [(3300, "2026-11-01"), (3000, "2026-10-01")]
        assert dataset_csv(db).decode("utf-8-sig").splitlines()[1:] == [
            "DOLO 650,2026-10-01,30.00,,,", "DOLO 650,2026-11-01,33.00,,30.00,"]


def test_photo_name_is_corrected_only_when_the_list_knows_that_spelling(isolated_env) -> None:
    client, _ = _shop(("1", "2026-11-01", [("DOLO 650 TAB", "A", "30"), ("BETNOVATE N CREAM", "B", "50")]))
    with db_session() as db:
        def read(name, mrp=None):
            bill = create_draft_bill(db)
            replace_ocr_lines(db, bill_id=bill.id, lines=[_photo_line(name, mrp)])
            [ln] = list_bill_lines(db, bill.id)
            return ln.description, line_notes(db, [ln])[ln.id]

        assert read("D0LO-650", 3300) == ("DOLO 650 TAB", {"list_mrp": 3000})  # letter O read as zero, and the MRP changed
        # Close is not the same medicine: ask, never change it.
        assert read("BETNOVATE C CREAM") == ("BETNOVATE C CREAM", {"suggest": "BETNOVATE N CREAM"})
        assert read("BETNOVATF N CREAM") == ("BETNOVATF N CREAM", {"suggest": "BETNOVATE N CREAM"})
        assert read("SOMETHING ELSE") == ("SOMETHING ELSE", {})


def test_a_space_the_photo_lost_does_not_make_a_second_medicine(isolated_env) -> None:
    _shop(("1", "2026-10-01", [("PAGEONECREAM 15GM", "A", "45"), ("LISINO 2.5", "B", "20")]),
          ("2", "2026-11-01", [("PAGEONE CREAM 15GM", "C", "45"), ("LISINO 25", "D", "60")]))
    with db_session() as db:
        assert [m["name"] for m in medicine_list(db)[0]] == ["LISINO 2.5", "LISINO 25", "PAGEONECREAM 15GM"]  # 2.5 is never 25
        bill = create_draft_bill(db)
        replace_ocr_lines(db, bill_id=bill.id, lines=[_photo_line("PAGE ONE CREAM 15GM")])
        assert list_bill_lines(db, bill.id)[0].description == "PAGEONECREAM 15GM"


def test_a_name_corrected_on_a_bill_is_right_on_the_next_photo(isolated_env) -> None:
    client, _ = _shop(("0", "2026-10-01", [("DOLO 500", "Z", "20")]))

    def confirm_photo(no, read, typed):
        with db_session() as db:
            sup_id = create_supplier(db, name=f"Sup {no}").id
            bill = create_draft_bill(db)
            replace_ocr_lines(db, bill_id=bill.id, lines=[_photo_line(read)])
            db.commit()
            bill_id, version, line_id = bill.id, bill.version, list_bill_lines(db, bill.id)[0].id
        r = client.post(f"/bills/{bill_id}/confirm", follow_redirects=False, data={
            "supplier_id": sup_id, "bill_no": no, "bill_date": "2026-11-01", "total_rupees": "1", "expected_version": str(version),
            "request_id": no, "line_id": line_id, "line_desc": typed, "line_batch": "", "line_exp": "", "line_mrp": "",
            "line_rate": "", "line_qty": ""})
        assert r.status_code == 303

    def names(*read):
        with db_session() as db:
            bill = create_draft_bill(db)
            replace_ocr_lines(db, bill_id=bill.id, lines=[ParsedLine(line_no=n, raw_text=r, description=r) for n, r in enumerate(read, 1)])
            return [ln.description for ln in list_bill_lines(db, bill.id)]

    confirm_photo("1", "GUTLVTE GS P0WDER", "GUTLYTE GS POWDER")
    confirm_photo("2", "DOLO 660", "DOLO 650")  # another strength, letter or word is another medicine: never learned
    confirm_photo("3", "BETNOVATE C", "BETNOVATE N")
    confirm_photo("4", "AZEE PLUS", "AZEE")
    confirm_photo("4b", "PREDNISONE 5", "PREDNISOLONE 5")
    confirm_photo("4c", "CLOPILET 75", "CLOPIVAS 75")
    assert names("GUTLVTE GS POWDER") == ["GUTLYTE GS POWDER"]
    for other in ("DOLO 660", "BETNOVATE C", "AZEE PLUS", "AZEE+", "PREDNISONE 5", "CLOPILET 75"):
        assert names(other) == [other]

    # Learned wrongly: putting the photo's name back once makes it a medicine of its own.
    confirm_photo("5", "LOSAR 50", "LOSAT 50")
    assert names("LOSAR 50") == ["LOSAT 50"]
    confirm_photo("6", "LOSAR 50", "LOSAR 50")
    assert names("LOSAR 50") == ["LOSAR 50"]
    with db_session() as db:
        assert {"LOSAR 50", "LOSAT 50"} <= {m["name"] for m in medicine_list(db, "los")[0]}


def test_rename_join_hide_and_put_back(isolated_env) -> None:
    client, (bill_id, _) = _shop(("1", "2026-10-01", [("DOLQ 650", "A", "30"), ("ADJUSTMENTS", "", "")]),
                                 ("2", "2026-11-01", [("DOLO 650", "B", "33")]))
    with db_session() as db:
        ids = {m["name"]: m["id"] for m in medicine_list(db)[0]}
        with pytest.raises(SameMedicineError):
            rename_medicine(db, medicine_id=ids["DOLQ 650"], name="Dolo 650")
    page = client.post(f"/medicines/{ids['DOLQ 650']}/name", data={"name": "Dolo 650"})
    assert page.status_code == 409 and "Yes, join them" in page.text
    r = client.post(f"/medicines/{ids['DOLQ 650']}/name", data={"name": "DOLO 650 TAB", "join": "true"}, follow_redirects=False)
    assert r.status_code == 303
    assert client.post(f"/medicines/{ids['ADJUSTMENTS']}/hidden", data={"hidden": "true"}, follow_redirects=False).status_code == 303
    assert client.post(f"/medicines/{ids['DOLO 650']}/name", data={"name": " - "}).status_code == 400
    with db_session() as db:
        [[dolo], total] = medicine_list(db)
        assert total == 1 and dolo["name"] == "DOLO 650 TAB" and len(dolo["purchases"]) == 2
        assert _history(db, "dolo") == [(3300, "2026-11-01"), (3000, "2026-10-01")]
        assert [ln.description for ln in list_bill_lines(db, bill_id)] == ["DOLQ 650", "ADJUSTMENTS"]  # a confirmed bill is not rewritten
    assert "Put back" in client.get("/medicines").text
    with db_session() as db:
        set_medicine_hidden(db, medicine_id=ids["ADJUSTMENTS"], hidden=False)
        assert medicine_list(db)[1] == 2


def test_data_set_has_a_row_per_mrp_or_rate_change_and_is_a_file_of_its_own(isolated_env) -> None:
    client, _ = _shop(
        ("1", "2026-10-01", [("DOLO 650", "BATCH9", "1,030", "800"), ("=EVIL()", "", "")]),
        ("2", "2026-10-15", [("DOLO 650", "B", "1030", "800")]),  # nothing changed: no row
        ("3", "2026-10-20", [("DOLO 650", "C", "1030", "")]),  # rate not on the bill: no row
        ("4", "2026-11-01", [("DOLO 650", "D", "1030", "820.50")]),
        ("5", "2026-12-01", [("DOLO 650", "E", "1100", "850"), ("DOLO 650", "F", "1030", "700")]))  # new MRP, and an old batch
    rows = [
        "medicine,date,mrp,rate,old_mrp,old_rate",
        "'=EVIL(),,,,,",
        "DOLO 650,2026-10-01,1030.00,800.00,,",
        "DOLO 650,2026-11-01,1030.00,820.50,1030.00,800.00",
        "DOLO 650,2026-12-01,1030.00,700.00,1030.00,820.50",  # 1100 is not answered yet
    ]
    path = dataset_path()
    assert path.read_text("utf-8-sig").splitlines() == rows
    _say_yes()
    rows[4] = "DOLO 650,2026-12-01,1100.00,850.00,1030.00,820.50"
    with db_session() as db:
        evil = next(m["id"] for m in medicine_list(db)[0] if "EVIL" in m["name"])
    client.post(f"/medicines/{evil}/hidden", data={"hidden": "true"})  # stays in the data set
    assert path.read_text("utf-8-sig").splitlines() == rows == client.get("/medicines/export.csv").content.decode("utf-8-sig").splitlines()

    with db_session() as db:  # another, empty database: the file is not touched
        for table in (MedicinePrice, MedicineName, Medicine):
            db.execute(delete(table))
    save_dataset()
    assert path.read_text("utf-8-sig").splitlines() == rows
    with db_session() as db:  # a database with less in it: the old file stays beside the new one
        db.add(Medicine(name="AZEE"))
    save_dataset()
    [kept] = path.parent.glob("medicine_prices-before-*.csv")
    assert kept.read_text("utf-8-sig").splitlines() == rows and "AZEE" in path.read_text("utf-8-sig")


def test_a_bill_is_saved_even_when_the_data_set_file_is_locked(isolated_env, monkeypatch) -> None:
    def locked(*_):
        raise PermissionError("open in Excel")
    monkeypatch.setattr("app.bills.medicines.os.replace", locked)
    client, _ = _shop(("1", "2026-10-01", [("DOLO 650", "A", "30", "25")]))
    with db_session() as db:
        assert _history(db, "dolo") == [(3000, "2026-10-01")]
    monkeypatch.undo()
    save_dataset()
    assert "DOLO 650,2026-10-01,30.00,25.00,," in dataset_path().read_text("utf-8-sig")


def test_first_start_fills_the_list_from_old_bills_once(isolated_env) -> None:
    _shop(("1", "2026-10-01", [("DOLO 650", "A", "30")]))
    with db_session() as db:
        for table in (MedicinePrice, MedicineName, Medicine):  # as before this version
            db.execute(delete(table))
        fill_medicine_list(db)
        fill_medicine_list(db)
        assert _history(db, "dolo") == [(3000, "2026-10-01")] and dataset_csv(db).count(b"DOLO") == 1
        assert db.query(Bill).count() == 1


def _photo_bill(read, mrp):
    """A draft read from a photo: (bill id, version, line id)."""
    with db_session() as db:
        bill = create_draft_bill(db)
        replace_ocr_lines(db, bill_id=bill.id, lines=[_photo_line(read, mrp)])
        db.commit()
        return bill.id, bill.version, list_bill_lines(db, bill.id)[0].id


def _send(client, action, bill_id, version, line_id, sup_id, no, name, mrp, **more):
    r = client.post(f"/bills/{bill_id}/{action}", follow_redirects=False, data={
        "supplier_id": sup_id, "bill_no": no, "bill_date": "2026-11-01", "total_rupees": "1", "expected_version": str(version),
        "line_id": line_id, "line_desc": name, "line_batch": "B9", "line_exp": "", "line_mrp": mrp, "line_rate": "", "line_qty": "", **more})
    assert r.status_code == 303, r.text[:300]


def test_a_corrected_name_survives_a_later_edit_of_the_bill(isolated_env) -> None:
    client, _ = _shop()
    with db_session() as db:
        sup_id = create_supplier(db, name="Beta").id
        db.commit()
    bill_id, version, line_id = _photo_bill("DOLQ 650", 3000)
    _send(client, "confirm", bill_id, version, line_id, sup_id, "1", "DOLQ 650", "30")  # only the batch was typed
    with db_session() as db:
        med_id = medicine_list(db)[0][0]["id"]
    client.post(f"/medicines/{med_id}/name", data={"name": "DOLO 650", "mrp": "30"})
    with db_session() as db:
        version = db.get(Bill, bill_id).version
    _send(client, "edit", bill_id, version, line_id, sup_id, "1-corrected", "DOLQ 650", "30")
    with db_session() as db:
        assert [m["name"] for m in medicine_list(db)[0]] == ["DOLO 650"] and _history(db, "dolo") == [(3000, "2026-11-01")]
    # A spelling learned with a typing mistake is learned again when the bill is put right.
    bill_id, version, line_id = _photo_bill("GUTLVTE GS", None)
    _send(client, "confirm", bill_id, version, line_id, sup_id, "2", "GUTLXTE GS", "")
    with db_session() as db:
        version = db.get(Bill, bill_id).version
    _send(client, "edit", bill_id, version, line_id, sup_id, "2", "GUTLYTE GS", "")
    _, _, line_id = _photo_bill("GUTLVTE GS", None)
    with db_session() as db:
        ln = db.get(BillLine, line_id)
        assert ln.description == "GUTLYTE GS" and line_notes(db, [ln])[ln.id] == {"read": "GUTLVTE GS"}  # what the photo said is shown


def test_a_wrong_name_corrected_on_the_bill_leaves_the_list(isolated_env) -> None:
    client, _ = _shop()
    with db_session() as db:
        sup_id = create_supplier(db, name="Beta").id
        db.commit()

    def bill(no, name, mrp=""):
        bill_id, version, line_id = _photo_bill(name, None)
        _send(client, "confirm", bill_id, version, line_id, sup_id, no, name, mrp)
        return bill_id, line_id

    def correct(bill_id, line_id, no, name, mrp=""):
        with db_session() as db:
            version = db.get(Bill, bill_id).version
        _send(client, "edit", bill_id, version, line_id, sup_id, no, name, mrp)

    def names():
        with db_session() as db:
            return [m["name"] for m in medicine_list(db)[0]]

    size, priced = bill("1", "7.5CM*3M"), bill("2", "10CM*3M", "50")
    correct(*size, "1", "GAUZE 7.5CM*3M")
    correct(*priced, "2", "GAUZE 10CM*3M", "50")  # its MRP came from this bill only, so it goes too
    assert names() == ["GAUZE 10CM*3M", "GAUZE 7.5CM*3M"]

    first, _second = bill("3", "ROLL 5CM"), bill("4", "ROLL 5CM")
    correct(*first, "3", "GAUZE ROLL 5CM")
    assert "ROLL 5CM" in names()  # another bill has it

    typed = bill("5", "BAND 6")
    with db_session() as db:
        med_id = next(m["id"] for m in medicine_list(db)[0] if m["name"] == "BAND 6")
    client.post(f"/medicines/{med_id}/name", data={"name": "BAND 6", "mrp": "12"})
    correct(*typed, "5", "CREPE BAND 6")
    assert "BAND 6" in names()  # staff typed an MRP for it

    # Left over from before this rule: gone at the next start, the others stay.
    before = names()
    with db_session() as db:
        db.add(med := Medicine(name="7.5CM*3M"))
        db.flush()
        db.add(MedicineName(key=medicine_key(med.name), medicine_id=med.id))
        db.commit()
    assert "7.5CM*3M" in names()
    with db_session() as db:
        fill_medicine_list(db)
        db.commit()
    assert names() == before


def test_new_mrp_ticked_on_the_bill_and_a_wrong_answer_put_right(isolated_env) -> None:
    client, _ = _shop(("1", "2026-10-01", [("DOLO 650", "A", "30")]))
    with db_session() as db:
        sup_id = db.query(Bill).first().supplier_id
    bill_id, version, line_id = _photo_bill("DOLO 650", 33000)
    page = client.get(f"/bills/{bill_id}").text
    assert "MRP in list: ₹30.00" in page and f'name="mrp_new" value="{line_id}"' in page
    _send(client, "confirm", bill_id, version, line_id, sup_id, "2", "DOLO 650", "330", mrp_new=line_id)  # ticked, but misread
    with db_session() as db:
        [med] = medicine_list(db)[0]
        assert med["mrp_minor"] == 33000 and mrp_questions(db) == []
    client.post(f"/medicines/{med['id']}/name", data={"name": "DOLO 650", "mrp": "33"})
    client.post(f"/medicines/{med['id']}/remove-mrp", data={"mrp_minor": "33000"})
    with db_session() as db:
        assert [h["mrp_minor"] for h in medicine_list(db)[0][0]["mrp_history"]] == [3300, 3000]
    _confirm(client, sup_id, "3", "2026-09-01", [("DOLO 650", "C", "33")])  # an older-dated bill does not turn the list back
    _confirm(client, sup_id, "4", "2026-12-01", [("DOLO 650", "D", "40")])
    assert "MRP changed on 1 medicine(s)" in client.get("/").text
    assert "Big change" in client.get("/medicines").text
    with db_session() as db:
        assert medicine_list(db)[0][0]["mrp_minor"] == 3300


def test_joining_keeps_the_mrp_and_fixing_the_only_bill_asks_nothing(isolated_env) -> None:
    client, (first, _) = _shop(("1", "2026-10-01", [("CILACAR 10", "A", "241")]), ("2", "2026-11-01", [("CILACOR 10", "B", "260")]))
    with db_session() as db:
        ids = {m["name"]: m["id"] for m in medicine_list(db)[0]}
        sup_id = db.get(Bill, first).supplier_id
        version, line_id = db.get(Bill, first).version, list_bill_lines(db, first)[0].id
    _send(client, "edit", first, version, line_id, sup_id, "1", "CILACAR 10", "240")  # its only MRP was misread
    with db_session() as db:
        assert mrp_questions(db) == [] and _history(db, "cilacar") == [(24000, "2026-11-01")]
    page = client.post(f"/medicines/{ids['CILACOR 10']}/name", data={"name": "CILACAR 10"}).text
    assert "CILACOR 10" in page and "₹260.00" in page and "₹240.00" in page
    client.post(f"/medicines/{ids['CILACOR 10']}/name", data={"name": "CILACAR 10", "join": "true"})
    with db_session() as db:
        assert medicine_list(db)[0][0]["mrp_minor"] == 24000 and mrp_questions(db) == []


def test_hsn_code_in_front_of_a_name_is_taken_off_the_list_once(isolated_env) -> None:
    """Bills read before the fix have "17023020 W BOLT ORG(250)". The bill keeps its text and still finds the medicine."""
    _, [bill_id] = _shop(("A1", "2026-11-01", [("17023020 W BOLT ORG(250)", "B1", "250.00"), ("33049910 GAL MV 9 GM", "B2", "110.00"),
                                              ("GAL MV 9 GM", "B3", "110.00")]))
    with db_session() as db:
        for _ in range(2):  # every start: the second time there is nothing to do
            fill_medicine_list(db)
            db.commit()
            assert sorted(m.name for m in db.scalars(select(Medicine))) == ["GAL MV 9 GM", "W BOLT ORG(250)"]
        meds, _ = medicine_list(db)
        assert [(m["name"], len(m["purchases"]), m["mrp_minor"]) for m in meds] == [("GAL MV 9 GM", 2, 11000), ("W BOLT ORG(250)", 1, 25000)]
        assert db.scalars(select(BillLine.description).where(BillLine.batch_no == "B1")).one() == "17023020 W BOLT ORG(250)"
