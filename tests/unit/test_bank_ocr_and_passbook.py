"""Unit tests for Slice 2B Bank Passbook, Proof OCR, Payee Aliases, Payment Adjustments, D23 Apply & PDF Export."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.db import db_session
from app.core.ids import today_iso
from app.ledger.bank_service import (
    create_bank_account,
    get_bank_account_summary,
    get_bank_passbook,
    record_bank_transaction,
    void_bank_transaction,
)
from app.ledger.bill_service import confirm_bill, create_draft_bill, search_bill_register, void_bill
from app.ledger.ledger_service import (
    apply_on_account_credit,
    get_bill_settlement_map,
    get_supplier_balance_summary,
    record_payment,
)
from app.ledger.pdf_export import render_bill_register_pdf_bytes
from app.ledger.schemas import BillUpdateInput
from app.ledger.supplier_service import add_supplier_alias, create_supplier, match_supplier
from app.ocr.bank_ocr import extract_bank_proof, parse_bank_proof_text

SAMPLE_DIR = Path(__file__).resolve().parents[2] / "sample"
GPAY_IMG = SAMPLE_DIR / "Screenshot_2026-12-04-12-33-22-971_com.google.android.apps.nbu.paisa.user.jpg"
CHEQUE_IMG = SAMPLE_DIR / "IMG_20261204_123159.jpg"
SLIP_IMG = SAMPLE_DIR / "IMG_20261204_123127.jpg"


def _assert_supplier_invariant(db, supplier_id: str) -> None:
    summary = get_supplier_balance_summary(db, supplier_id)
    smap = get_bill_settlement_map(db, supplier_id=supplier_id)
    bill_pending_sum = sum(st.pending_minor for st in smap.values())
    assert summary.pending_minor == (
        summary.opening_balance_minor + summary.billed_minor - summary.paid_minor - summary.credit_notes_minor
    )
    assert summary.pending_minor == (
        summary.opening_pending_minor + bill_pending_sum - summary.on_account_minor
    )


def test_parse_bank_proof_text_variants() -> None:
    gpay_res = parse_bank_proof_text(
        "To MOHANKUMAR\n1,250.50\nCompleted\n4 Dec 2026, 2:10 pm\nUPI transaction ID\n670335980999\nBank of Baroda 3344\n"
    )
    assert gpay_res.proof_kind == "gpay_upi"
    assert gpay_res.suggested_mode == "UPI"
    assert gpay_res.amount_minor == 125050
    assert gpay_res.tx_date == "2026-12-04"
    assert gpay_res.reference == "670335980999"
    assert gpay_res.bank_name_hint == "Bank of Baroda"
    assert gpay_res.account_number_hint == "3344"
    assert gpay_res.payee_name == "MOHANKUMAR"

    cheque_res = parse_bank_proof_text(
        "BANK OF BARODA\nIFSC CODE : BARB0TEST01\nA/c. No. 11112222333344\nPay Rajendran\nRupees Five Thousand\n\"000864\" 641012002\n"
    )
    assert cheque_res.proof_kind == "cheque"
    assert cheque_res.suggested_mode == "Cheque"
    assert cheque_res.reference == "000864"
    assert cheque_res.bank_name_hint == "Bank of Baroda"
    assert cheque_res.account_number_hint == "11112222333344"


@pytest.mark.skipif(
    not (GPAY_IMG.exists() and CHEQUE_IMG.exists() and SLIP_IMG.exists()),
    reason="Real owner proof images in sample/ not present",
)
def test_real_sample_bank_and_gpay_proof_ocr() -> None:
    gpay = extract_bank_proof(GPAY_IMG)
    assert gpay.proof_kind == "gpay_upi"
    assert gpay.suggested_mode == "UPI"
    assert gpay.amount_minor == 100000
    assert gpay.tx_date == "2026-12-03"
    assert gpay.reference == "670335980158"
    assert gpay.account_number_hint == "8241"
    assert gpay.payee_name and "MOHANKUMAR" in gpay.payee_name.upper()

    cheque = extract_bank_proof(CHEQUE_IMG)
    assert cheque.proof_kind == "cheque"
    assert cheque.suggested_mode == "Cheque"
    assert cheque.reference == "000864"
    assert cheque.bank_name_hint == "Bank of Baroda"
    assert cheque.account_number_hint and len(cheque.account_number_hint) == 14

    slip = extract_bank_proof(SLIP_IMG)
    assert slip.proof_kind == "deposit_slip"
    assert slip.amount_minor == 2300000
    assert slip.account_number_hint and cheque.account_number_hint[:7] in slip.account_number_hint  # same account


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
            aliases=["Rajendran", "Mohankumar"],
        )
        add_supplier_alias(db, supplier_id=sup.id, alias="Saravana Owner")
        matched, score = match_supplier(db, gstin=None, name="MOHANKUMAR")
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
        _assert_supplier_invariant(db, sup.id)

        # Apply D23 negative opening credit onto SA-101 without any cash payment!
        applied = apply_on_account_credit(db, supplier_id=sup.id)
        assert applied == 50000
        assert get_bill_settlement_map(db, supplier_id=sup.id)[b_man.id].computed_status == "paid"
        assert get_supplier_balance_summary(db, sup.id).on_account_minor == 0
        _assert_supplier_invariant(db, sup.id)

        # Voiding SA-101 returns advance credit back to On-Account
        void_bill(db, bill_id=b_man.id, reason="Cancelled invoice")
        assert get_supplier_balance_summary(db, sup.id).on_account_minor == 50000
        _assert_supplier_invariant(db, sup.id)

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
            reference="670335980158",
            allocations=[{"target": "bill", "bill_id": b2.id, "amount_minor": 526600}],
        )
        # Cash payment does NOT deduct from Bank of Baroda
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
        _assert_supplier_invariant(db, sup.id)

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
