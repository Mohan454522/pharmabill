"""Pay a supplier, change a split, void, credit notes: the screens."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.bank.service import list_bank_accounts
from app.bills.service import BillUpdateInput, confirm_bill, create_draft_bill
from app.capture.models import Document
from app.core.db import db_session
from app.core.ids import today_iso
from app.main import create_app
from app.ocr.bank_ocr import ParsedBankProof, extract_bank_proof
from app.payments.credit_notes import create_credit_note
from app.payments.models import CreditNote, Payment
from app.payments.service import record_payment
from app.payments.settlement import get_supplier_balance_summary
from app.people.service import set_setting
from app.suppliers.models import Supplier
from app.suppliers.service import create_supplier, list_suppliers
from tests.helpers import bootstrap, owner_client, staff_device


def test_suppliers_payments_credit_notes_statement_register_and_home_totals(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    bootstrap(client)

    # 1. Create two suppliers via /suppliers (one positive opening balance, one negative advance)
    r_s1 = client.post(
        "/suppliers",
        data={
            "name": "Palepu Pharma Distributors",
            "gstin": "33AAMCP7950M2ZR",
            "phone": "9876543210",
            "email": "orders@palepu.example",
            "licence_no": "DL-TN-1001",
            "credit_days": "15",
            "opening_balance_rupees": "500.00",
            "opening_balance_date": "2026-10-01",
            "notes": "Main wholesale partner",
        },
        follow_redirects=False,
    )
    assert r_s1.status_code == 303
    r_s2 = client.post(
        "/suppliers",
        data={
            "name": "Amman Agencies",
            "opening_balance_rupees": "-200.00",
            "opening_balance_date": "2026-10-01",
            "credit_days": "10",
        },
        follow_redirects=False,
    )
    assert r_s2.status_code == 303

    with db_session() as db:
        sups = {s.name: s for s in list_suppliers(db)}
        sup1 = sups["Palepu Pharma Distributors"]
        sup2 = sups["Amman Agencies"]

        # Confirm two bills on sup1 (one overdue, one recent) and one on sup2
        b1 = create_draft_bill(db, paper_file_no="F-10")
        confirm_bill(
            db,
            bill_id=b1.id,
            form_data=BillUpdateInput(
                supplier_id=sup1.id,
                bill_no="PP-101",
                bill_date="2026-10-05",
                due_date="2026-10-20",
                total_minor=100000,
            ),
        )
        b2 = create_draft_bill(db, paper_file_no="F-11")
        confirm_bill(
            db,
            bill_id=b2.id,
            form_data=BillUpdateInput(
                supplier_id=sup1.id,
                bill_no="PP-102",
                bill_date="2026-11-28",
                due_date="2099-12-31",
                total_minor=150000,
            ),
        )
        b3 = create_draft_bill(db, paper_file_no="F-12")
        confirm_bill(
            db,
            bill_id=b3.id,
            form_data=BillUpdateInput(
                supplier_id=sup2.id,
                bill_no="AA-201",
                bill_date="2026-11-28",
                due_date="2099-12-31",
                total_minor=80000,
            ),
        )
        db.commit()
        b1_id, b2_id = b1.id, b2.id
        sup1_id, sup2_id = sup1.id, sup2.id

    # 2. Check Suppliers workspace shows both companies, bill counts, and opening/billed/pending
    sup_page = client.get(f"/suppliers?supplier_id={sup1_id}")
    assert sup_page.status_code == 200
    assert "Palepu Pharma Distributors" in sup_page.text
    assert "PP-101" in sup_page.text and "PP-102" in sup_page.text
    assert "₹3,000.00" in sup_page.text  # 500 opening + 2500 billed

    # 3. Record lump-sum payment of ₹1,800 via auto oldest-first split -> clears ₹500 opening + ₹1,000 PP-101 + ₹300 PP-102
    pay_form = client.get(f"/payments/new?supplier_id={sup1_id}")
    assert pay_form.status_code == 200
    req_pay = re.search(r'name="request_id" value="([^"]+)"', pay_form.text).group(1)

    p_resp = client.post(
        "/payments/new",
        data={
            "supplier_id": sup1_id,
            "payment_date": "2026-11-29",
            "amount_rupees": "1800.00",
            "mode": "UPI",
            "reference": "UTR-9911",
            "split_mode": "auto",
            "request_id": req_pay,
        },
        follow_redirects=False,
    )
    assert p_resp.status_code == 303

    with db_session() as db:
        pay_row = db.query(Payment).filter_by(supplier_id=sup1_id).one()
        pay_id = pay_row.id

    # 4. Change Payment Split (move PP-102 allocation down to 0 so ₹300 stays On Account)
    edit_pay_html = client.get(f"/payments/{pay_id}/edit").text
    assert "Change split" in edit_pay_html
    re_resp = client.post(
        f"/payments/{pay_id}/allocations",
        data={
            "expected_version": "1",
            "split_mode": "manual",
            "opening_alloc_rupees": "500.00",
            f"bill_alloc_{b1_id}": "1000.00",
            f"bill_alloc_{b2_id}": "0.00",
        },
        follow_redirects=False,
    )
    assert re_resp.status_code == 303
    assert "₹300.00 advance not used yet" in client.get(f"/suppliers?supplier_id={sup1_id}").text

    # 5. Record Credit Note on PP-102 (₹200) -> PP-102 pending becomes ₹1,300 (part_paid)
    cn_form = client.get(f"/suppliers/{sup1_id}/credit-notes/new").text
    req_cn = re.search(r'name="request_id" value="([^"]+)"', cn_form).group(1)
    cn_resp = client.post(
        f"/suppliers/{sup1_id}/credit-notes",
        data={
            "note_date": "2026-11-30",
            "kind": "expiry_return",
            "number": "CN-900",
            "amount_rupees": "200.00",
            "reason": "Damaged box",
            "split_mode": "manual",
            f"bill_alloc_{b2_id}": "200.00",
            "request_id": req_cn,
        },
        follow_redirects=False,
    )
    assert cn_resp.status_code == 303
    with db_session() as db:
        cn_row = db.query(CreditNote).filter_by(supplier_id=sup1_id).one()
        assert cn_row.kind == "expiry_return"

    # 6. Check Start Page totals (Total paid ₹1,800.00, Net Pending: sup1 (500+2500-1800-200=1000) + sup2 (-200+800=600) = ₹1,600.00)
    home_html = client.get("/").text
    assert "Paid to suppliers" in home_html
    assert "Total pending" in home_html
    assert "₹1,600.00" in home_html

    # 7. Check Bill Register filters + Totals Bar + Group By Date / Supplier
    reg_all = client.get("/bills?group_by=supplier").text
    assert re.search(r'Bills</span>\s*<span class="stat-value">3</span>', reg_all)
    assert "Palepu Pharma Distributors" in reg_all
    assert "Amman Agencies" in reg_all

    reg_part = client.get("/bills?status_filter=part_paid").text
    assert "PP-102" in reg_part
    assert "PP-101" not in reg_part

    reg_nov = client.get(f"/bills?date_field=bill&month=2026-11&supplier_id={sup1_id}&group_by=date&min_total=1000&max_total=2000").text
    assert "PP-102" in reg_nov
    assert "AA-201" not in reg_nov
    assert re.search(r'Bills</span>\s*<span class="stat-value">1</span>', reg_nov)

    # 8. Void PP-101 (which has ₹1,000 paid) -> warning shown cleanly
    b1_html = client.get(f"/bills/{b1_id}").text
    ver_b1 = re.search(r'name="expected_version" value="([^"]+)"', b1_html).group(1)
    v_resp = client.post(
        f"/bills/{b1_id}/void",
        data={"confirm_void": "1", "reason": "Wrong scan", "expected_version": ver_b1},
        follow_redirects=True,
    )
    assert v_resp.status_code == 200
    assert "moved to Supplier On-Account credit" in v_resp.text

    # 9. Printable Supplier Statement HTML & PDF bytes
    stmt_html = client.get(f"/suppliers/{sup1_id}/statement?date_from=2026-11-01").text
    assert "Statement</h1>" in stmt_html
    assert "CN-900" in stmt_html

    stmt_pdf = client.get(f"/suppliers/{sup1_id}/statement.pdf")
    assert stmt_pdf.status_code == 200
    assert stmt_pdf.headers["content-type"] == "application/pdf"
    assert stmt_pdf.content.startswith(b"%PDF-")

    # 10. Edit Supplier Opening Balance via /suppliers/{id}/edit cleanly
    ed_sup = client.post(
        f"/suppliers/{sup2_id}/edit",
        data={
            "name": "Amman Agencies Pvt",
            "credit_days": "20",
            "opening_balance_rupees": "-100.00",
            "opening_balance_date": "2026-10-01",
            "expected_version": "1",
        },
        follow_redirects=False,
    )
    assert ed_sup.status_code == 303


SAMPLE_DIR = Path(__file__).resolve().parents[2] / "sample"


GPAY_IMG = SAMPLE_DIR / "gpay.jpg"


SLIP_IMG = SAMPLE_DIR / "IMG_20261204_123127.jpg"


@pytest.mark.skipif(not (GPAY_IMG.exists() and SLIP_IMG.exists()), reason="Real sample proof images not present")
def test_real_proof_photo_upload_prefill_and_alias_matching(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    bootstrap(client)
    proof = extract_bank_proof(GPAY_IMG)  # the photo's real payee and UPI id are read here, never written in code
    assert proof.payee_name and proof.reference

    client.post(
        "/bank/accounts",
        data={"name": "Test Current", "bank_name": "Test Bank", "opening_balance_rupees": "40000.00"},
        follow_redirects=False,
    )
    client.post(
        "/suppliers",
        data={"name": "Madras Wholesale", "aliases": proof.payee_name},
        follow_redirects=False,
    )
    with db_session() as db:
        acc_id = list_bank_accounts(db)[0].id
        sup_id = list_suppliers(db)[0].id

    # 1. Global /payments/new-from-proof matches Madras Wholesale via the payee alias from the GPay screenshot
    with GPAY_IMG.open("rb") as fh:
        r_gpay = client.post(
            "/payments/new-from-proof",
            files={"proof_file": ("gpay.jpg", fh.read(), "image/jpeg")},
        )
    assert r_gpay.status_code == 200
    assert "Madras Wholesale" in r_gpay.text
    assert "1000.00" in r_gpay.text
    assert proof.reference in r_gpay.text
    assert "2026-12-03" in r_gpay.text

    # 2. Save Payment using extracted proof_document_id -> links Document cleanly with preview!
    with db_session() as db:
        doc = db.query(Document).order_by(Document.created_at.desc()).first()
        assert doc is not None
        doc_id = doc.id

    r_save_pay = client.post(
        "/payments/new",
        data={
            "supplier_id": sup_id,
            "payment_date": "2026-12-03",
            "amount_rupees": "1000.00",
            "mode": "UPI",
            "bank_account_id": acc_id,
            "reference": proof.reference,
            "proof_document_id": doc_id,
            "split_mode": "auto",
        },
        follow_redirects=False,
    )
    assert r_save_pay.status_code == 303
    with db_session() as db:
        pay = db.query(Payment).first()
        assert pay is not None and pay.document_id == doc_id

    r_prev = client.get(f"/documents/{doc_id}/preview?page=1")
    assert r_prev.status_code == 200
    assert r_prev.headers["content-type"] == "image/png"

    # 3. Read Deposit Slip on Bank account -> extracts Rs 23,000.00!
    with SLIP_IMG.open("rb") as fh:
        r_slip = client.post(
            f"/bank/{acc_id}/read-slip",
            files={"slip_file": ("slip.jpg", fh.read(), "image/jpeg")},
        )
    assert r_slip.status_code == 200
    assert "23000.00" in r_slip.text


def test_unified_make_payment_entries_and_searchable_supplier_api(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    bootstrap(client)

    client.post("/suppliers", data={"name": "Sri Balaji Pharma", "opening_balance_rupees": "250.00"}, follow_redirects=False)
    client.post("/suppliers", data={"name": "Amman Agencies"}, follow_redirects=False)

    with db_session() as db:
        sups = {s.name: s for s in list_suppliers(db)}
        sup_balaji = sups["Sri Balaji Pharma"]
        b_old = create_draft_bill(db, source_channel="manual")
        confirm_bill(
            db,
            bill_id=b_old.id,
            form_data=BillUpdateInput(supplier_id=sup_balaji.id, bill_no="SB-100", bill_date="2026-11-10", total_minor=100000),
        )
        b_new = create_draft_bill(db, source_channel="manual")
        confirm_bill(
            db,
            bill_id=b_new.id,
            form_data=BillUpdateInput(supplier_id=sup_balaji.id, bill_no="SB-101", bill_date="2026-12-01", total_minor=85000),
        )
        db.commit()
        balaji_id = sup_balaji.id
        b_new_id = b_new.id

    # 1. Main nav /payments/new (no supplier fixed) shows searchable combobox + both suppliers
    r_nav = client.get("/payments/new")
    assert r_nav.status_code == 200
    assert "Pay a supplier" in r_nav.text
    assert "Sri Balaji Pharma" in r_nav.text
    assert "Amman Agencies" in r_nav.text
    assert "pay-supplier-menu" in r_nav.text

    # 2. JSON API loads open items & latest_bill_id cleanly when picking supplier dynamically
    r_api = client.get(f"/api/suppliers/{balaji_id}/open-items")
    assert r_api.status_code == 200
    payload = r_api.json()
    assert payload["latest_bill_id"] == b_new_id
    assert payload["summary"]["opening_pending_minor"] == 25000
    assert len(payload["open_bills"]) == 2

    # 3. Opening from a specific bill (/payments/new?bill_id=...) auto-selects BOTH supplier AND bill!
    r_bill_pay = client.get(f"/payments/new?bill_id={b_new_id}")
    assert r_bill_pay.status_code == 200
    assert f'value="{balaji_id}" selected>Sri Balaji Pharma' in r_bill_pay.text
    assert 'value="850.00"' in r_bill_pay.text

    # 4. Submitting unified /payments/new pays SB-101 cleanly!
    r_post = client.post(
        "/payments/new",
        data={
            "supplier_id": balaji_id,
            "payment_date": today_iso(),
            "amount_rupees": "850.00",
            "mode": "Cash",
            "split_mode": "manual",
            f"bill_alloc_{b_new_id}": "850.00",
        },
        follow_redirects=False,
    )
    assert r_post.status_code == 303
    with db_session() as db:
        # Pending left: 250 opening + 1000 SB-100 = 1250
        assert get_supplier_balance_summary(db, balaji_id).pending_minor == 125000


def _supplier_with_payment_and_credit_note():
    with db_session() as db:
        sup = create_supplier(db, name="Next Pharma")
        bill = create_draft_bill(db)
        confirm_bill(db, bill_id=bill.id, form_data=BillUpdateInput(
            supplier_id=sup.id, bill_no="NX-1", bill_date=today_iso(), total_minor=100000))
        pay = record_payment(db, supplier_id=sup.id, payment_date=today_iso(), amount_minor=40000, mode="Cash")
        cn = create_credit_note(db, supplier_id=sup.id, note_date=today_iso(), number="CN-7", amount_minor=5000)
        db.commit()
        return sup.id, bill.id, pay.id, pay.version, cn.id


def test_void_and_split_go_back_to_a_local_next_page_only(isolated_env) -> None:
    owner = owner_client()
    sup_id, bill_id, pay_id, pay_ver, cn_id = _supplier_with_payment_and_credit_note()

    # Split saved from the Payments list: back to that list (with its filters), toast key added.
    r = owner.post(f"/payments/{pay_id}/allocations", data={
        "expected_version": str(pay_ver), "split_mode": "manual", f"bill_alloc_{bill_id}": "400.00",
        "next": "/payments?preset=month&q=NX"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/payments?preset=month&q=NX&banner=split_saved")
    page = owner.get(r.headers["location"]).text
    assert "Split saved." in page

    # Another site is never a target: "//evil.example" and missing next fall back to this app.
    with db_session() as db:
        pay_ver = db.get(Payment, pay_id).version
    r = owner.post(f"/payments/{pay_id}/void", data={
        "expected_version": str(pay_ver), "reason": "typed twice", "next": "//evil.example/x"}, follow_redirects=False)
    loc = r.headers["location"]
    assert r.status_code == 303 and loc.startswith("/") and not loc.startswith("//") and "evil" not in loc

    r = owner.post(f"/credit-notes/{cn_id}/void", data={"supplier_id": sup_id, "reason": "wrong note"}, follow_redirects=False)
    assert r.headers["location"] == f"/suppliers?supplier_id={sup_id}&tab=credit_notes&banner=cn_voided"
    with db_session() as db:
        assert db.get(Payment, pay_id).status == "void" and db.get(CreditNote, cn_id).status == "void"

    # A void that fails (no reason) goes back to the same page with the error.
    with db_session() as db:
        new_pay = record_payment(db, supplier_id=sup_id, payment_date=today_iso(), amount_minor=100, mode="Cash")
        db.commit()
        new_id, new_ver = new_pay.id, new_pay.version
    r = owner.post(f"/payments/{new_id}/void", data={"expected_version": str(new_ver), "reason": "",
                                                    "next": "/payments?report=payments"}, follow_redirects=False)
    assert r.headers["location"].startswith("/payments?report=payments&error=")


def test_payments_list_row_actions_are_for_the_owner_only(isolated_env) -> None:
    owner = owner_client()
    _sup_id, _bill_id, pay_id, _ver, cn_id = _supplier_with_payment_and_credit_note()
    staff = staff_device(owner)

    mine = owner.get("/payments").text
    assert f"/payments/{pay_id}/edit?next=" in mine and f"/payments/{pay_id}/void" in mine
    theirs = staff.get("/payments").text
    assert "Next Pharma" in theirs and f"/payments/{pay_id}/edit" not in theirs and f"/payments/{pay_id}/void" not in theirs

    mine_cn = owner.get("/payments", params={"report": "credit_notes"}).text
    assert f"/credit-notes/{cn_id}/void" in mine_cn
    theirs_cn = staff.get("/payments", params={"report": "credit_notes"}).text
    assert "CN-7" in theirs_cn and f"/credit-notes/{cn_id}/void" not in theirs_cn

    # + Credit note on that tab picks a supplier, then opens its form.
    r = staff.get("/credit-notes/new", params={"supplier_id": _sup_id}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/suppliers/{_sup_id}/credit-notes/new"


def test_staff_cannot_set_an_opening_balance_and_legacy_pay_routes_are_gone(isolated_env) -> None:
    owner = owner_client()
    staff = staff_device(owner)
    r = staff.post("/suppliers", data={"name": "Staff Refused", "opening_balance_rupees": "5000"}, follow_redirects=False)
    assert r.status_code == 403  # pin_middleware: an opening balance is owner-only
    r = staff.post("/suppliers", data={"name": "Staff Added"}, follow_redirects=False)
    assert r.status_code == 303
    owner.post("/suppliers", data={"name": "Owner Added", "opening_balance_rupees": "5000"}, follow_redirects=False)
    with db_session() as db:
        by_name = {s.name: s for s in db.query(Supplier).all()}
        assert "Staff Refused" not in by_name and by_name["Staff Added"].opening_balance_minor == 0
        assert by_name["Owner Added"].opening_balance_minor == 500000
        sup_id = by_name["Owner Added"].id
    # Only the owner sees the opening balance box.
    assert 'name="opening_balance_rupees"' in owner.get("/suppliers").text
    assert 'name="opening_balance_rupees"' not in staff.get("/suppliers").text

    assert owner.get(f"/suppliers/{sup_id}/pay").status_code in (404, 405)
    assert owner.post(f"/suppliers/{sup_id}/pay", data={}).status_code in (404, 405)
    assert owner.post(f"/suppliers/{sup_id}/pay/read-proof", data={}).status_code in (404, 405)


def test_payment_and_credit_note_errors_keep_what_was_typed(isolated_env) -> None:
    client = owner_client()
    with db_session() as db:
        sup = create_supplier(db, name="Typed Pharma")
        bill = create_draft_bill(db)
        confirm_bill(db, bill_id=bill.id, form_data=BillUpdateInput(supplier_id=sup.id, bill_no="T1", bill_date="2026-11-15", total_minor=90000))
        db.commit()
        sup_id, bill_id = sup.id, bill.id
    r = client.post("/payments/new", data={
        "supplier_id": sup_id, "amount_rupees": "500", "payment_date": "2026-12-01", "mode": "UPI", "reference": "REF77",
        "notes": "second try", "split_mode": "manual", f"bill_alloc_{bill_id}": "800"})
    assert r.status_code == 400 and "alert-error" in r.text
    for kept in ('value="500"', 'value="2026-12-01"', 'value="REF77"', 'value="second try"', 'value="800.00"', 'value="UPI" selected'):
        assert kept in r.text, kept
    assert client.post("/payments/new", data={"amount_rupees": "500"}).status_code == 400  # no supplier: form, not a lost page

    for amount in ("abc", "10.125"):
        r = client.post(f"/suppliers/{sup_id}/credit-notes", data={
            "amount_rupees": amount, "note_date": "2026-12-01", "number": "CN9", "reason": "expired strips", "kind": "expiry_return"})
        assert r.status_code == 400 and "Invalid amount" in r.text
        assert f'value="{amount}"' in r.text and 'value="CN9"' in r.text and 'value="expired strips"' in r.text


def test_bad_date_in_a_link_is_a_message_not_a_crash(isolated_env) -> None:
    client = owner_client()
    with db_session() as db:
        sup_id = create_supplier(db, name="Dates Pharma").id
        db.commit()
    for url in ("/bank?date_from=abc", f"/suppliers/{sup_id}/statement.pdf?date_from=abc"):
        r = client.get(url)
        assert r.status_code == 400 and "YYYY-MM-DD" in r.text, url


def test_mode_read_from_a_photo_stays_when_the_owner_took_it_off_the_list(isolated_env, monkeypatch) -> None:
    client = owner_client()
    with db_session() as db:
        set_setting(db, "payment_modes", ["Cash", "Cheque"])
        db.commit()
    monkeypatch.setattr("app.payments.routes.store_and_read_proof_file",
                        lambda _db, _file: (SimpleNamespace(id="doc"), ParsedBankProof("gpay_upi", "UPI", 5000, None, None, None, None, None, "")))
    r = client.post("/payments/new-from-proof", files={"proof_file": ("p.jpg", b"x", "image/jpeg")})
    assert r.status_code == 200 and 'value="UPI" selected' in r.text
