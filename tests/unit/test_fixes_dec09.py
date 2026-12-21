"""Tests for the 2026-12-09 fixes: money helper, payment void, home totals, register date,
medicine lines (save, OCR protection, batch search), line parsing, and the write lock."""

from __future__ import annotations

import threading

import pytest

from app.bank.models import BankTransaction
from app.bank.service import create_bank_account, get_bank_account_summary, void_bank_transaction
from app.bills.lines import LineInput, list_bill_lines, save_bill_lines
from app.bills.medicines import search_lines
from app.bills.models import BillRevision
from app.bills.register import search_bill_register
from app.bills.service import BillUpdateInput, confirm_bill, create_draft_bill, reopen_bill_as_draft
from app.core.db import acquire_write_lock, db_session, get_session_factory
from app.core.errors import InputError
from app.core.ids import fmt_date, fmt_datetime, local_day_utc_bounds, parse_expiry, today_iso
from app.core.keys import bill_no_key
from app.core.money import fmt_rupees, to_paise
from app.ocr.drafts import apply_ocr_result_to_draft
from app.ocr.engine import PageOcrResult, TextSpan
from app.ocr.lines import extract_lines
from app.ocr.parser import ParsedBill, _group_spans_into_rows
from app.payments.service import record_payment, void_payment
from app.payments.settlement import get_bill_settlement_map, get_supplier_balance_summary
from app.suppliers.service import create_supplier
from app.web.home import get_dashboard_summary


def test_money_helper_parses_commas_symbols_and_rejects_nan() -> None:
    assert to_paise("12,500.50") == 1250050
    assert to_paise("₹ 500") == 50000
    assert to_paise("5266-00") == 526600
    assert to_paise("10.125") == 1013  # half-up, as bills round
    assert to_paise("NaN") is None and to_paise("Infinity") is None and to_paise("abc") is None
    assert to_paise("-5", allow_negative=False) is None
    assert fmt_rupees(1250050) == "12500.50"
    assert fmt_rupees(-5) == "-0.05"
    # Indian grouping: last 3 digits, then pairs (lakh, crore)
    assert fmt_rupees(123456789, grouped=True, prefix="Rs ") == "Rs 12,34,567.89"
    assert fmt_rupees(18420000, grouped=True) == "1,84,200.00"
    assert fmt_rupees(99900, grouped=True) == "999.00" and fmt_rupees(100000, grouped=True) == "1,000.00"
    assert fmt_rupees(-50000, grouped=True, prefix="₹", minus="−") == "−₹500.00"
    assert fmt_rupees(None, empty="-") == "-"
    # Dates on screen: "19 Dec 2020"; stored UTC timestamps shown in shop time (IST)
    assert fmt_date("2020-12-19") == "19 Dec 2020" and fmt_date(None) == "–"
    assert fmt_date(today_iso(), short=True).count(" ") == 1
    assert fmt_datetime("2020-12-19T10:35:00Z") == "19 Dec 2020, 4:05 pm"
    assert bill_no_key("inv/12") == bill_no_key("INV-12") == bill_no_key("INV 12") == "INV12"


def _confirmed_bill(db, supplier_id: str, bill_no: str, total_minor: int, bill_date: str = "2026-11-15"):
    b = create_draft_bill(db)
    confirm_bill(
        db,
        bill_id=b.id,
        form_data=BillUpdateInput(supplier_id=supplier_id, bill_no=bill_no, bill_date=bill_date, total_minor=total_minor),
    )
    return b


def test_void_payment_restores_pending_and_reverses_bank(isolated_env) -> None:
    with db_session() as db:
        sup = create_supplier(db, name="Void Pharma", gstin=None)
        bank = create_bank_account(db, name="Shop A/c", opening_balance_minor=1_000_000, opening_balance_date="2026-11-01")
        bill = _confirmed_bill(db, sup.id, "V-1", 500000)
        pay = record_payment(
            db, supplier_id=sup.id, payment_date="2026-11-20", amount_minor=500000, mode="UPI", bank_account_id=bank.id
        )
        db.commit()
        assert get_bill_settlement_map(db, bill_ids=[bill.id])[bill.id].computed_status == "paid"
        assert get_bank_account_summary(db, bank.id).current_balance_minor == 500000

        # The payment's bank row cannot be voided on its own (books would disagree).
        tx = db.query(BankTransaction).filter(BankTransaction.payment_id == pay.id).one()
        with pytest.raises(ValueError):
            void_bank_transaction(db, tx_id=tx.id, reason="oops")

        with pytest.raises(InputError):
            void_payment(db, payment_id=pay.id, reason="  ")
        void_payment(db, payment_id=pay.id, reason="Typed 5,000 as 50,000")
        db.commit()

        assert pay.status == "void"
        assert get_bill_settlement_map(db, bill_ids=[bill.id])[bill.id].pending_minor == 500000
        summary = get_supplier_balance_summary(db, sup.id)
        assert summary.paid_minor == 0 and summary.pending_minor == 500000
        assert get_bank_account_summary(db, bank.id).current_balance_minor == 1_000_000
        # Voiding twice is harmless
        assert void_payment(db, payment_id=pay.id, reason="again").status == "void"


def test_home_totals_match_supplier_pages_even_with_inactive_supplier(isolated_env) -> None:
    with db_session() as db:
        a = create_supplier(db, name="Active Co", gstin=None, opening_balance_minor=10000)
        b = create_supplier(db, name="Old Co", gstin=None, opening_balance_minor=20000)
        _confirmed_bill(db, a.id, "A-1", 30000)
        _confirmed_bill(db, b.id, "B-1", 40000)
        b.active = False  # no screen deactivates suppliers yet; the totals must still agree
        db.commit()
        dash = get_dashboard_summary(db)
        from app.payments.settlement import list_supplier_balance_summaries

        assert dash.total_pending_minor == sum(s.pending_minor for s in list_supplier_balance_summaries(db))
        assert dash.total_pending_minor == 40000  # Active Co only: 100 opening + 300 bill


def test_register_confirmed_today_shows_bills_with_older_invoice_dates(isolated_env) -> None:
    with db_session() as db:
        sup = create_supplier(db, name="Date Co", gstin=None)
        bill = _confirmed_bill(db, sup.id, "D-1", 1000, bill_date="2026-01-02")
        db.commit()
        today = today_iso()
        by_bill_date = search_bill_register(db, date_from=today, date_to=today, date_field="bill")
        by_confirmed = search_bill_register(db, date_from=today, date_to=today, date_field="confirmed")
        by_default = search_bill_register(db, date_from=today, date_to=today)  # "Added on", the default
        by_month = search_bill_register(db, month=today[:7])
        assert bill.id not in [e["bill"].id for e in by_bill_date["entries"]]
        assert bill.id in [e["bill"].id for e in by_confirmed["entries"]]
        assert bill.id in [e["bill"].id for e in by_default["entries"]]
        assert bill.id in [e["bill"].id for e in by_month["entries"]]
        assert get_dashboard_summary(db).confirmed_today == 1
        start, end = local_day_utc_bounds(today)
        assert start < end


def test_reopen_as_draft_keeps_a_revision(isolated_env) -> None:
    with db_session() as db:
        sup = create_supplier(db, name="Reopen Co", gstin=None)
        bill = _confirmed_bill(db, sup.id, "R-1", 1000)
        db.commit()
        reopen_bill_as_draft(db, bill_id=bill.id)
        db.commit()
        assert db.query(BillRevision).filter(BillRevision.bill_id == bill.id).count() == 1


def test_bill_numbers_with_different_punctuation_are_duplicates(isolated_env) -> None:
    from app.bills.service import DuplicateBillError

    with db_session() as db:
        sup = create_supplier(db, name="Dup Co", gstin=None)
        _confirmed_bill(db, sup.id, "INV/12", 1000)
        db.commit()
        with pytest.raises(DuplicateBillError):
            _confirmed_bill(db, sup.id, "inv-12", 1000)


def _fake_parsed(lines) -> ParsedBill:
    return ParsedBill(lines=lines)


def test_lines_save_protect_from_ocr_and_batch_search(isolated_env) -> None:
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
        hits = search_lines(db, "DL-1235")
        assert len(hits) == 1 and hits[0]["exact_batch"] and hits[0]["supplier"].name == "Batch Pharma"
        assert hits[0]["bill"].bill_no == "B-77"
        assert len(search_lines(db, "pan 40")) == 1  # medicine name works too
        assert search_lines(db, "x") == []

        # Clearing the name removes the line.
        pan = list_bill_lines(db, bill.id)[1]
        save_bill_lines(db, bill_id=bill.id, rows=[LineInput(pan.id, "", "", "", "", "", "")])
        db.commit()
        assert len(list_bill_lines(db, bill.id)) == 1


def _span(text: str, x1: float, y: float, x2: float | None = None) -> TextSpan:
    return TextSpan(text, x1, y, x2 if x2 is not None else x1 + 0.04, y + 0.015, 0.95)


def test_line_parser_reads_columns_and_two_line_headers() -> None:
    spans = [
        _span("MFR", 0.02, 0.30), _span("Product Description", 0.10, 0.30, 0.30), _span("Qty", 0.56, 0.30),
        _span("Free", 0.60, 0.30), _span("Rate", 0.66, 0.30), _span("Amount", 0.88, 0.30),
        # second header line
        _span("Batch No.", 0.40, 0.32, 0.46), _span("Exp.", 0.47, 0.32), _span("M.R.P.", 0.51, 0.32),
        # item rows
        _span("IND", 0.02, 0.36), _span("GUTLYTE GS POWDER 1'S", 0.10, 0.36, 0.30), _span("GUT1002", 0.40, 0.36),
        _span("5/28", 0.47, 0.36), _span("33.00", 0.51, 0.36), _span("19", 0.56, 0.36), _span("1", 0.60, 0.36),
        _span("26.19", 0.66, 0.36), _span("501.59", 0.88, 0.36),
        _span("VIR", 0.02, 0.39), _span("HEALANT CREAM 100GM", 0.10, 0.39, 0.30), _span("GP455", 0.40, 0.39),
        _span("6/28", 0.47, 0.39), _span("260.00", 0.51, 0.39), _span("3", 0.56, 0.39),
        _span("198.10", 0.66, 0.39), _span("599.05", 0.88, 0.39),
        _span("Sub Total", 0.10, 0.45), _span("1100.64", 0.88, 0.45),
    ]
    page = PageOcrResult(page_no=1, text="", spans=spans, avg_confidence=0.95)
    lines = extract_lines([page], _group_spans_into_rows)
    assert [(ln.description, ln.batch_no, ln.expiry_date, ln.mrp_minor, ln.rate_minor, ln.qty) for ln in lines] == [
        ("GUTLYTE GS POWDER 1'S", "GUT1002", "2028-05-31", 3300, 2619, 19.0),
        ("HEALANT CREAM 100GM", "GP455", "2028-06-30", 26000, 19810, 3.0),
    ]
    assert parse_expiry("MAY-28")[0] == "2028-05-31"
    assert parse_expiry("13/28")[0] is None


def test_stored_bills_get_lines_reread_once_and_staff_edits_are_kept(isolated_env, monkeypatch) -> None:
    from app.ocr import worker

    spans = [
        _span("Product", 0.10, 0.30), _span("Batch", 0.40, 0.30), _span("Exp", 0.47, 0.30),
        _span("MRP", 0.51, 0.30), _span("Qty", 0.56, 0.30), _span("Rate", 0.66, 0.30),
        _span("DOLO 650", 0.10, 0.36), _span("DL123", 0.40, 0.36), _span("7/27", 0.47, 0.36),
        _span("33.60", 0.51, 0.36), _span("10", 0.56, 0.36), _span("25.00", 0.66, 0.36),
    ]
    page = PageOcrResult(page_no=1, text="", spans=spans, avg_confidence=0.9)
    monkeypatch.setattr(worker, "_collect_bill_pages", lambda db, bill_id: ([page], []))
    with db_session() as db:
        plain = create_draft_bill(db)
        edited = create_draft_bill(db)
        save_bill_lines(db, bill_id=edited.id, rows=[LineInput("new", "MY LINE", "X1", "", "", "", "")],
                        staff_id=None, device_label="test")
        assert worker.reparse_stored_lines(db) == 1
        assert [ln.batch_no for ln in list_bill_lines(db, plain.id)] == ["DL123"]
        assert [ln.description for ln in list_bill_lines(db, edited.id)] == ["MY LINE"]
        assert worker.reparse_stored_lines(db) == 0  # only once per parser version
        assert search_lines(db, "dl-123")[0]["bill"].id == plain.id


def test_write_lock_serialises_two_payments_on_one_bill(isolated_env) -> None:
    """Two phones paying the same bill at once must not both take the full pending amount."""
    with db_session() as db:
        sup = create_supplier(db, name="Race Co", gstin=None)
        bill = _confirmed_bill(db, sup.id, "RC-1", 100000)
        db.commit()
        sup_id, bill_id = sup.id, bill.id

    factory = get_session_factory()
    first = factory()
    acquire_write_lock(first)  # phone 1 holds the lock, as if half-way through saving
    errors: list[Exception] = []

    def phone_two() -> None:
        s = factory()
        try:
            record_payment(
                s, supplier_id=sup_id, payment_date="2026-11-20", amount_minor=100000, mode="Cash",
                allocations=[{"target": "bill", "bill_id": bill_id, "amount_minor": 100000}],
            )
            s.commit()
        except Exception as exc:  # noqa: BLE001 - surfaced through the list
            errors.append(exc)
            s.rollback()
        finally:
            s.close()

    t = threading.Thread(target=phone_two)
    t.start()
    record_payment(
        first, supplier_id=sup_id, payment_date="2026-11-20", amount_minor=100000, mode="Cash",
        allocations=[{"target": "bill", "bill_id": bill_id, "amount_minor": 100000}],
    )
    first.commit()
    first.close()
    t.join(timeout=10)

    # Phone 2 waited, then saw the bill already paid and was refused (or put nothing on the bill).
    assert len(errors) == 1 and "exceeds pending" in str(errors[0])
    with db_session() as db:
        assert get_bill_settlement_map(db, bill_ids=[bill_id])[bill_id].paid_minor == 100000


def test_line_parser_keeps_neighbour_columns_out_of_mrp_and_rate() -> None:
    """HUL-style bill: UPC (pack count) sits just left of MRP and PKM (packed month) near Rate."""
    spans = [
        _span("Product Name", 0.10, 0.30, 0.22), _span("UPC", 0.28, 0.30), _span("MRP", 0.32, 0.30),
        _span("CS", 0.35, 0.30), _span("Pcs", 0.38, 0.30), _span("PKM", 0.46, 0.30), _span("Rate", 0.51, 0.30),
        _span("Amt", 0.66, 0.30),
        _span("DIABETES PLUS VANILLA 200G", 0.10, 0.36, 0.26), _span("24", 0.285, 0.36, 0.305),
        _span("430.00", 0.32, 0.36), _span("0", 0.355, 0.36, 0.365), _span("1", 0.385, 0.36, 0.395),
        _span("0926", 0.46, 0.36), _span("368.94", 0.51, 0.36), _span("92.45", 0.66, 0.36),
        # no Exp column: "8.32" is money, not Aug 2032; MRP "7.0" below the rate is a misread -> blank
        _span("GAL MV 9 GM", 0.10, 0.39, 0.20), _span("48", 0.285, 0.39, 0.305), _span("7.0", 0.32, 0.39),
        _span("2", 0.385, 0.39, 0.395), _span("1126", 0.46, 0.39), _span("97.00", 0.51, 0.39),
        _span("8.32", 0.66, 0.39),
        _span("Total", 0.08, 0.45), _span("980.00", 0.66, 0.45),
    ]
    page = PageOcrResult(page_no=1, text="", spans=spans, avg_confidence=0.95)
    lines = extract_lines([page], _group_spans_into_rows)
    assert [(ln.description, ln.mrp_minor, ln.rate_minor, ln.qty, ln.expiry_date) for ln in lines] == [
        ("DIABETES PLUS VANILLA 200G", 43000, 36894, 1.0, None),
        ("GAL MV 9 GM", None, 9700, 2.0, None),
    ]


def test_line_money_ignores_dates_and_fixes_colon_for_dot() -> None:
    from app.ocr.lines import _money_number

    assert _money_number(["02/28", "20.50"]) == "20.50"
    assert _money_number(["169:88"]) == "169.88"
    assert _money_number(["240 00"]) == "240.00"
    assert _money_number(["24", "430.00"]) == "430.00"
    assert _money_number(["430"]) == "430"
    assert _money_number(["ABC"]) is None
