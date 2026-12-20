"""End-to-end web integration tests for Slice 2B (Bank Passbook, Proof OCR, Aliases, Adjustments, D23 Apply & Register PDF)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.capture.models import Document
from app.core.db import db_session
from app.core.ids import today_iso
from app.ledger.bank_service import get_bank_account_summary, list_bank_accounts
from app.ledger.bill_service import confirm_bill, create_draft_bill
from app.ledger.ledger_service import get_supplier_balance_summary
from app.ledger.models import Payment
from app.ledger.schemas import BillUpdateInput
from app.ledger.supplier_service import format_aliases_csv, list_suppliers
from app.main import create_app

SAMPLE_DIR = Path(__file__).resolve().parents[2] / "sample"
GPAY_IMG = SAMPLE_DIR / "Screenshot_2026-12-04-12-33-22-971_com.google.android.apps.nbu.paisa.user.jpg"
SLIP_IMG = SAMPLE_DIR / "IMG_20261204_123127.jpg"


def _bootstrap(client: TestClient) -> None:
    r = client.post(
        "/bootstrap",
        data={"shop_name": "Sri Ganapathy Medicals", "staff_name": "Mohan"},
        follow_redirects=False,
    )
    assert r.status_code == 303


def test_slice_2b_bank_passbook_apply_credit_adjustments_and_register_pdf(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    _bootstrap(client)

    # 1. Create the shop's current account via /bank/accounts
    r_acc = client.post(
        "/bank/accounts",
        data={
            "name": "Test Current A/c",
            "bank_name": "Test Bank",
            "account_number": "11112222333344",
            "ifsc": "TEST0001234",
            "opening_balance_rupees": "50000.00",
            "opening_balance_date": today_iso(),
            "is_default": "1",
        },
        follow_redirects=False,
    )
    assert r_acc.status_code == 303

    with db_session() as db:
        acc = list_bank_accounts(db)[0]
        acc_id = acc.id

    # Deposit Rs 23,000 + Bank adjustment -Rs 200 -> Rs 72,800
    r_dep = client.post(
        f"/bank/{acc_id}/tx",
        data={"tx_date": today_iso(), "kind": "deposit", "amount_rupees": "23000.00", "notes": "Counter cash"},
        follow_redirects=False,
    )
    assert r_dep.status_code == 303
    r_adj = client.post(
        f"/bank/{acc_id}/tx",
        data={"tx_date": today_iso(), "kind": "adjustment", "adj_sign": "-", "amount_rupees": "200.00", "notes": "Fee"},
        follow_redirects=False,
    )
    assert r_adj.status_code == 303

    # 2. Supplier with D23 advance -Rs 500 and alias "MOHANKUMAR"
    r_sup = client.post(
        "/suppliers",
        data={
            "name": "Sri Saravana Agencies",
            "gstin": "33AAACS2222B1Z2",
            "opening_balance_rupees": "-500.00",
            "aliases": "MOHANKUMAR, Rajendran",
        },
        follow_redirects=False,
    )
    assert r_sup.status_code == 303
    with db_session() as db:
        sup = list_suppliers(db)[0]
        sup_id = sup.id
        # Opening date defaults to today automatically when omitted!
        assert sup.opening_balance_date is not None or sup.opening_balance_minor == -50000
        assert "MOHANKUMAR" in format_aliases_csv(sup.aliases_json)

        b1 = create_draft_bill(db, source_channel="manual")
        confirm_bill(
            db,
            bill_id=b1.id,
            form_data=BillUpdateInput(supplier_id=sup_id, bill_no="INV-500", bill_date=today_iso(), total_minor=50000),
        )
        b2 = create_draft_bill(db, source_channel="manual")
        confirm_bill(
            db,
            bill_id=b2.id,
            form_data=BillUpdateInput(supplier_id=sup_id, bill_no="INV-1266", bill_date=today_iso(), total_minor=126600),
        )
        db.commit()

    # Apply On-Account Rs 500 credit onto open bills -> INV-500 becomes Paid!
    r_apply = client.post(f"/suppliers/{sup_id}/apply-credit", data={}, follow_redirects=False)
    assert r_apply.status_code == 303
    with db_session() as db:
        assert get_supplier_balance_summary(db, sup_id).on_account_minor == 0

    # Record Payment Rs 1,000 with -Rs 266 discount adjustment via UPI -> clears INV-1266 & deducts Rs 1,000 from Bank!
    r_pay = client.post(
        f"/suppliers/{sup_id}/pay",
        data={
            "payment_date": today_iso(),
            "amount_rupees": "1000.00",
            "adjustment_rupees": "-266.00",
            "mode": "UPI",
            "bank_account_id": acc_id,
            "reference": "670335980158",
            "split_mode": "auto",
            "save_payee_alias": "1",
            "payee_alias_value": "Saravana Proprietor",
        },
        follow_redirects=False,
    )
    assert r_pay.status_code == 303

    with db_session() as db:
        sup_sum = get_supplier_balance_summary(db, sup_id)
        assert sup_sum.pending_minor == 0
        assert "Saravana Proprietor" in format_aliases_csv(sup_sum.supplier.aliases_json)
        # 50000 + 23000 - 200 - 1000 = 71800
        assert get_bank_account_summary(db, acc_id).current_balance_minor == 7180000

    # 3. Check Home, Bank page, Register Sorting + Preset + Filtered PDF Export
    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "Test Current A/c" in r_home.text
    assert "71,800.00" in r_home.text or "71800.00" in r_home.text

    r_bank = client.get(f"/bank?account_id={acc_id}&preset=month")
    assert r_bank.status_code == 200
    assert "Passbook" in r_bank.text and "₹71,800.00" in r_bank.text
    assert "A/c ••3344" in r_bank.text  # the header shows only the last 4 digits

    r_reg = client.get("/bills?preset=month&sort_by=pending_desc")
    assert r_reg.status_code == 200
    assert "INV-1266" in r_reg.text

    r_pdf = client.get("/bills/pdf?preset=month&sort_by=pending_desc")
    assert r_pdf.status_code == 200
    assert r_pdf.headers["content-type"].startswith("application/pdf")
    assert r_pdf.content.startswith(b"%PDF-")


@pytest.mark.skipif(not (GPAY_IMG.exists() and SLIP_IMG.exists()), reason="Real sample proof images not present")
def test_real_proof_photo_upload_prefill_and_alias_matching(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    _bootstrap(client)

    client.post(
        "/bank/accounts",
        data={"name": "Test Current", "bank_name": "Test Bank", "opening_balance_rupees": "40000.00"},
        follow_redirects=False,
    )
    client.post(
        "/suppliers",
        data={"name": "Madras Wholesale", "aliases": "MOHANKUMAR"},
        follow_redirects=False,
    )
    with db_session() as db:
        acc_id = list_bank_accounts(db)[0].id
        sup_id = list_suppliers(db)[0].id

    # 1. Global /payments/new-from-proof matches Madras Wholesale via alias MOHANKUMAR from GPay screenshot!
    with GPAY_IMG.open("rb") as fh:
        r_gpay = client.post(
            "/payments/new-from-proof",
            files={"proof_file": ("gpay.jpg", fh.read(), "image/jpeg")},
        )
    assert r_gpay.status_code == 200
    assert "Madras Wholesale" in r_gpay.text
    assert "1000.00" in r_gpay.text
    assert "670335980158" in r_gpay.text
    assert "2026-12-03" in r_gpay.text

    # 2. Save Payment using extracted proof_document_id -> links Document cleanly with preview!
    with db_session() as db:
        doc = db.query(Document).order_by(Document.created_at.desc()).first()
        assert doc is not None
        doc_id = doc.id

    r_save_pay = client.post(
        f"/suppliers/{sup_id}/pay",
        data={
            "payment_date": "2026-12-03",
            "amount_rupees": "1000.00",
            "mode": "UPI",
            "bank_account_id": acc_id,
            "reference": "670335980158",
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
    _bootstrap(client)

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
    assert "Record Payment: Sri Balaji Pharma" in r_bill_pay.text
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
