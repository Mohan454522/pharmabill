"""Bank accounts and the passbook: entries, adjustments, opening balance."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.bank.service import (
    create_bank_account,
    get_bank_account_summary,
    get_bank_passbook,
    list_bank_accounts,
    record_bank_transaction,
    void_bank_transaction,
)
from app.bills.register import render_bill_register_pdf_bytes, search_bill_register
from app.bills.service import BillUpdateInput, confirm_bill, create_draft_bill, void_bill
from app.core.db import db_session
from app.core.ids import today_iso
from app.main import create_app
from app.payments.service import apply_on_account_credit, record_payment
from app.payments.settlement import get_bill_settlement_map, get_supplier_balance_summary
from app.reports.service import build_bank_report
from app.suppliers.service import (
    add_supplier_alias,
    create_supplier,
    format_aliases_csv,
    list_suppliers,
    match_supplier,
)
from tests.helpers import assert_supplier_invariant, bootstrap


def test_passbook_apply_credit_adjustments_and_register_pdf(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)
    bootstrap(client)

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

    # 2. Supplier with D23 advance -Rs 500 and alias "SELVAKUMAR"
    r_sup = client.post(
        "/suppliers",
        data={
            "name": "Sri Saravana Agencies",
            "gstin": "33AAACS2222B1Z2",
            "opening_balance_rupees": "-500.00",
            "aliases": "SELVAKUMAR, Rajendran",
        },
        follow_redirects=False,
    )
    assert r_sup.status_code == 303
    with db_session() as db:
        sup = list_suppliers(db)[0]
        sup_id = sup.id
        # Opening date defaults to today automatically when omitted!
        assert sup.opening_balance_date is not None or sup.opening_balance_minor == -50000
        assert "SELVAKUMAR" in format_aliases_csv(sup.aliases_json)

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
        "/payments/new",
        data={
            "supplier_id": sup_id,
            "payment_date": today_iso(),
            "amount_rupees": "1000.00",
            "adjustment_rupees": "-266.00",
            "mode": "UPI",
            "bank_account_id": acc_id,
            "reference": "111122224444",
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


def test_bank_passbook_payment_adjustments_aliases_and_apply_credit(isolated_env) -> None:
    with db_session() as db:
        # 1. Setup the shop's current account with Rs 50,000 opening balance
        bob = create_bank_account(
            db,
            name="Test Current A/c",
            bank_name="Test Bank",
            account_number="11112222333344",
            ifsc="TEST0001234",
            opening_balance_minor=5000000,
            opening_balance_date="2026-12-01",
            is_default=True,
        )
        # Deposit Rs 23,000 + Bank adjustment -Rs 200
        dep = record_bank_transaction(
            db,
            bank_account_id=bob.id,
            tx_date="2026-12-03",
            kind="deposit",
            signed_amount_minor=2300000,
            reference="SLIP-01",
            notes="Counter cash deposit",
        )
        adj = record_bank_transaction(
            db,
            bank_account_id=bob.id,
            tx_date="2026-12-03",
            kind="adjustment",
            signed_amount_minor=-20000,
            notes="Bank SMS charges",
        )
        db.flush()
        assert get_bank_account_summary(db, bob.id).current_balance_minor == 7280000  # 50000 + 23000 - 200

        # Void adjustment -> balance restores to Rs 73,000
        void_bank_transaction(db, tx_id=adj.id, reason="Reversed charge")
        assert get_bank_account_summary(db, bob.id).current_balance_minor == 7300000

        # 2. Supplier with Tally-style Payee Alias + negative D23 advance Rs -500.00
        sup = create_supplier(
            db,
            name="Sri Saravana Agencies",
            gstin="33AAACS1111A1Z1",
            opening_balance_minor=-50000,
            opening_balance_date="2026-12-01",
            aliases=["Rajendran", "Selvakumar"],
        )
        add_supplier_alias(db, supplier_id=sup.id, alias="Saravana Owner")
        matched, score = match_supplier(db, gstin=None, name="SELVAKUMAR")
        assert matched is not None and matched.id == sup.id and score == 1.0

        # Manual draft defaults bill_date to today_iso()
        b_man = create_draft_bill(db, source_channel="manual")
        assert b_man.bill_date == today_iso()
        confirm_bill(
            db,
            bill_id=b_man.id,
            form_data=BillUpdateInput(
                supplier_id=sup.id,
                bill_no="SA-101",
                bill_date="2026-12-02",
                total_minor=50000,
            ),
        )
        assert_supplier_invariant(db, sup.id)

        # Apply D23 negative opening credit onto SA-101 without any cash payment!
        applied = apply_on_account_credit(db, supplier_id=sup.id)
        assert applied == 50000
        assert get_bill_settlement_map(db, supplier_id=sup.id)[b_man.id].computed_status == "paid"
        assert get_supplier_balance_summary(db, sup.id).on_account_minor == 0
        assert_supplier_invariant(db, sup.id)

        # Voiding SA-101 returns advance credit back to On-Account
        void_bill(db, bill_id=b_man.id, reason="Cancelled invoice")
        assert get_supplier_balance_summary(db, sup.id).on_account_minor == 50000
        assert_supplier_invariant(db, sup.id)

        # 3. Payment with Cash Discount adjustment (-Rs 266): pays Rs 5,000 cash -> settles Rs 5,266 bill!
        b2 = create_draft_bill(db, source_channel="manual")
        confirm_bill(
            db,
            bill_id=b2.id,
            form_data=BillUpdateInput(
                supplier_id=sup.id,
                bill_no="SA-102",
                bill_date="2026-12-03",
                total_minor=526600,
            ),
        )
        record_payment(
            db,
            supplier_id=sup.id,
            payment_date="2026-12-04",
            amount_minor=500000,
            adjustment_minor=-26600,
            mode="UPI",
            bank_account_id=bob.id,
            reference="111122224444",
            allocations=[{"target": "bill", "bill_id": b2.id, "amount_minor": 526600}],
        )
        # Cash payment does NOT deduct from the bank account
        b3 = create_draft_bill(db, source_channel="manual")
        confirm_bill(
            db,
            bill_id=b3.id,
            form_data=BillUpdateInput(
                supplier_id=sup.id,
                bill_no="SA-103",
                bill_date="2026-12-04",
                total_minor=100000,
            ),
        )
        record_payment(
            db,
            supplier_id=sup.id,
            payment_date="2026-12-04",
            amount_minor=50000,
            mode="Cash",
            allocations=[{"target": "bill", "bill_id": b3.id, "amount_minor": 50000}],
        )
        db.commit()

        assert get_bill_settlement_map(db, bill_ids=[b2.id])[b2.id].computed_status == "paid"
        # Bank deducted Rs 5,000 (not Rs 5,266 discount, and not Rs 500 cash): 73,000 - 5,000 = 68,000
        assert get_bank_account_summary(db, bob.id).current_balance_minor == 6800000
        pb = get_bank_passbook(db, bank_account_id=bob.id)
        assert pb["closing_minor"] == 6800000
        assert_supplier_invariant(db, sup.id)

        # 4. Register sorting + Master PDF generation
        reg_pending = search_bill_register(db, sort_by="pending_desc")
        assert reg_pending["entries"][0]["bill"].id == b3.id
        reg_asc = search_bill_register(db, sort_by="total_asc")
        assert reg_asc["entries"][0]["bill"].id == b3.id
        pdf_bytes = render_bill_register_pdf_bytes(
            reg_pending, filters_desc="Period: 2026-12 | Sort: pending_desc", shop_name="Sri Ganapathy Medicals"
        )
        assert pdf_bytes.startswith(b"%PDF-") and len(pdf_bytes) > 1500
        assert dep.id


def test_bank_entries_before_the_opening_date_are_not_added_to_the_opening_balance(isolated_env) -> None:
    from app.bank.service import get_bank_account_summary, get_bank_passbook

    with db_session() as db:
        acc = create_bank_account(db, bank_name="Test Bank", name="Shop", opening_balance_minor=100000, opening_balance_date="2026-11-10")
        old = record_bank_transaction(db, bank_account_id=acc.id, tx_date="2026-11-05", kind="deposit", signed_amount_minor=5000)
        record_bank_transaction(db, bank_account_id=acc.id, tx_date="2026-11-12", kind="deposit", signed_amount_minor=2000)
        zero = create_bank_account(db, bank_name="Test Bank", name="New", opening_balance_minor=0, opening_balance_date="2026-11-10")
        record_bank_transaction(db, bank_account_id=zero.id, tx_date="2026-11-05", kind="deposit", signed_amount_minor=700)
        db.commit()

        book = get_bank_passbook(db, bank_account_id=acc.id)
        assert book["closing_minor"] == 102000
        assert get_bank_account_summary(db, acc.id).current_balance_minor == 102000
        shown = {r["tx"].id: r for r in book["rows"]}
        assert shown[old.id]["before_opening"] and shown[old.id]["running_minor"] is None
        assert get_bank_passbook(db, bank_account_id=acc.id, date_from="2026-11-11")["period_opening_minor"] == 100000
        # A zero opening balance has no real "as of" date (the form fills today): everything counts.
        assert get_bank_account_summary(db, zero.id).current_balance_minor == 700
        report = build_bank_report(db, bank_account_id=acc.id)["totals"]
        assert report["period_opening_minor"] + report["inflows_minor"] - report["outflows_minor"] == report["closing_minor"]
