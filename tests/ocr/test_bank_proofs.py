"""Reading GPay, cheque and deposit-slip photos."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from app.ocr.bank_ocr import extract_bank_proof, parse_bank_proof_text


SAMPLE_DIR = Path(__file__).resolve().parents[2] / "sample"


GPAY_IMG = SAMPLE_DIR / "gpay.jpg"


CHEQUE_IMG = SAMPLE_DIR / "cheque.jpg"


SLIP_IMG = SAMPLE_DIR / "IMG_20261204_123127.jpg"


def test_parse_bank_proof_text_variants() -> None:
    gpay_res = parse_bank_proof_text(
        "To SELVAKUMAR\n1,250.50\nCompleted\n4 Dec 2026, 2:10 pm\nUPI transaction ID\n111122223333\nBank of Baroda 3344\n"
    )
    assert gpay_res.proof_kind == "gpay_upi"
    assert gpay_res.suggested_mode == "UPI"
    assert gpay_res.amount_minor == 125050
    assert gpay_res.tx_date == "2026-12-04"
    assert gpay_res.reference == "111122223333"
    assert gpay_res.bank_name_hint == "Bank of Baroda"
    assert gpay_res.account_number_hint == "3344"
    assert gpay_res.payee_name == "SELVAKUMAR"

    cheque_res = parse_bank_proof_text(
        "BANK OF BARODA\nIFSC CODE : BARB0TEST01\nA/c. No. 11112222333344\nPay Rajendran\nRupees Five Thousand\n\"000864\" 600002002\n"
    )
    assert cheque_res.proof_kind == "cheque"
    assert cheque_res.suggested_mode == "Cheque"
    assert cheque_res.reference == "000864"
    assert cheque_res.bank_name_hint == "Bank of Baroda"
    assert cheque_res.account_number_hint == "11112222333344"

    slip = parse_bank_proof_text(
        "CASH DEPOSIT SLIP  Date:15/12/2026\nAccount No. :11112222333344\nTotal Rs. 7,500.00\nRupees Seven Thousand Five Hundred Only"
    )
    assert (slip.amount_minor, slip.tx_date) == (750000, "2026-12-15")  # not the year 2026
    assert parse_bank_proof_text("DEPOSIT SLIP\n4 Dec 2026\nTOTAL 500").amount_minor == 50000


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
    # The owner's own UPI id, account digits and payee are not written here: check their shape only.
    assert gpay.reference and len(gpay.reference) == 12 and gpay.reference.isdigit()
    assert gpay.account_number_hint and len(gpay.account_number_hint) == 4 and gpay.account_number_hint.isdigit()
    assert gpay.payee_name

    cheque = extract_bank_proof(CHEQUE_IMG)
    assert cheque.proof_kind == "cheque"
    assert cheque.suggested_mode == "Cheque"
    assert cheque.reference == "000864"
    assert cheque.amount_minor == 241000  # handwritten "2410/-" in the rupee box
    if date.today() < date(2027, 5, 1):  # the box's last digit reads as 8; the year is fixed relative to today
        assert cheque.tx_date == "2026-11-29"
    assert cheque.bank_name_hint == "Bank of Baroda"
    assert cheque.account_number_hint and len(cheque.account_number_hint) == 14

    slip = extract_bank_proof(SLIP_IMG)
    assert slip.proof_kind == "deposit_slip"
    assert slip.amount_minor == 2300000
    assert slip.account_number_hint and cheque.account_number_hint[:7] in slip.account_number_hint  # same account
