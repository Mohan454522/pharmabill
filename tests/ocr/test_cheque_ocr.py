"""Cheque proof reading: the ₹-box amount, the DDMMYYYY boxes (never the printer's date), and sideways text."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np

import app.ocr.bank_ocr as bank_ocr
from app.ocr.bank_ocr import _cheque_box_date, parse_bank_proof_text
from app.ocr.engine import PageOcrResult, TextSpan


TODAY = date(2026, 12, 21)


# Full-page OCR of a real Bank of Baroda cheque photographed sideways; account digits, names and branch made up.
# "80" on the Rupees row is a sideways leaf number; 21-09-2026 is the printer's date; the date boxes were not read.
CHEQUE_TEXT = """i  ,  600001
Bank of Baroda  RTGS / NEFT IFSC CODE : BARB0TEST01  TEST BRANCH,TESTNAGAR 600001  2
CBS  D  M  M  Y  YYOY
GTI CURRENT ACCOUNT  KMQTK
Pay  Or Bearer
Rupees  80
PRINT PVT LTD·HYD/CTS-2010  3FGT  2410  00
80400000111122
21-09-2026  A/c. No.  11112222333344
M
ACCOUNT HOLDER
CA/2026/SNSP  Payable at par at all branches in India  TEST01  Please sign above
"000864" 6000020091: 333344" 29
"""


def test_cheque_amount_is_the_box_figure_and_print_date_is_ignored() -> None:
    res = parse_bank_proof_text(CHEQUE_TEXT)
    assert res.proof_kind == "cheque"
    assert res.amount_minor == 241000  # not 80 near "Rupees", not the 14-digit printed number
    assert res.tx_date is None  # never the printer's 21-09-2026; the form defaults to today
    assert res.reference == "000864"
    assert res.account_number_hint == "11112222333344"


def test_cheque_amount_marked_with_slash_dash_or_rupee_beats_bigger_stray_figures() -> None:
    text = 'IFSC CODE : BARB0TEST01\nPay  Or Bearer\nRupees  9000\n₹ 2,410/-\n"000864" 600002009\n'
    assert parse_bank_proof_text(text).amount_minor == 241000


def test_cheque_amount_in_words_picks_the_matching_figure() -> None:
    text = (
        "IFSC CODE : BARB0TEST01\nPay  Or Bearer\nRupees Two Thousand Four Hundred Ten Only\n"
        '2410  9000\n"000864" 600002009\n'
    )
    assert parse_bank_proof_text(text).amount_minor == 241000
    words_only = "IFSC CODE : BARB0TEST01\nRupees One Lakh Twenty Five Thousand Only\n"
    assert parse_bank_proof_text(words_only).amount_minor == 12_500_000


def test_cheque_date_boxes() -> None:
    # Box digits split by OCR gaps or borders; printed labels stuck to them in the box crop.
    assert _cheque_box_date("D D M M Y Y Y Y\n2 9  1 1  2 0 2 6", slide=False, today=TODAY) == "2026-11-29"
    assert _cheque_box_date("2|9|1|1|2|0|2|6", slide=False, today=TODAY) == "2026-11-29"
    assert _cheque_box_date("CBS2911202BAR", slide=True, today=TODAY) == "2026-11-29"  # 6 written over as 8
    # Printed dates with separators, account numbers and impossible dates are not cheque dates.
    assert _cheque_box_date("21-09-2026  A/c. No.  11112222333344", slide=False, today=TODAY) is None
    assert _cheque_box_date("29112006", slide=False, today=TODAY) is None
    assert _cheque_box_date("31022026", slide=False, today=TODAY) is None


def test_sideways_text_on_the_amount_row_is_ignored(monkeypatch) -> None:
    # Photo needing a 270° turn: the sideways leaf number "468000" lands on the amount row as "8000".
    def span(text: str, x1: float, y1: float, x2: float, y2: float) -> TextSpan:
        return TextSpan(text=text, x1=x1, y1=y1, x2=x2, y2=y2, confidence=0.99)

    spans = [
        span("IFSC CODE : BARB0TEST01", 0.28, 0.13, 0.48, 0.17),
        span("Rupees", 0.03, 0.31, 0.12, 0.37),
        span("2410", 0.76, 0.38, 0.87, 0.46),
        span("8000", 0.95, 0.37, 0.96, 0.47),
        span('"000864" 6000020091: 333344" 29', 0.24, 0.89, 0.71, 0.95),
    ]
    page = PageOcrResult(page_no=1, text="", spans=spans, orientation_deg=0)
    page.text = "\n".join(s.text for s in spans[:2]) + "\n2410  8000\n" + spans[-1].text
    monkeypatch.setattr(bank_ocr, "extract_file", lambda _path: [page])
    monkeypatch.setattr(bank_ocr, "load_image_exif_bgr", lambda _path: np.full((1700, 3800, 3), 255, np.uint8))

    assert parse_bank_proof_text(page.text).amount_minor == 800000  # text alone cannot tell
    res = bank_ocr.extract_bank_proof(Path("cheque.jpg"))
    assert res.amount_minor == 241000
    assert res.tx_date is None  # blank image: no box grid, so no guessed date
