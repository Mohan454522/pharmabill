"""Medicine line reader: columns, headers, money vs dates."""

from __future__ import annotations

from app.core.ids import parse_expiry
from app.ocr.engine import PageOcrResult, TextSpan
from app.ocr.lines import extract_lines
from app.ocr.parser import _group_spans_into_rows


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


def test_two_photos_never_use_the_shared_reader_at_once(monkeypatch) -> None:
    """The reader keeps its on/off steps on itself: a payment photo during a bill photo must wait its turn."""
    import threading
    import time

    from app.ocr import engine

    inside, overlaps = [], []

    def fake(_img, **_steps):
        overlaps.extend(inside)
        inside.append(1)
        time.sleep(0.02)
        inside.pop()

    monkeypatch.setattr(engine, "_get_rapidocr_instance", lambda: fake)
    threads = [threading.Thread(target=engine.read_single_line, args=(None,)) for _ in range(5)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert not overlaps


def test_hsn_code_glued_in_front_of_the_name_goes_to_its_own_field() -> None:
    from app.core.keys import split_front_hsn

    spans = [
        _span("Sr", 0.03, 0.30, 0.05), _span("HSN", 0.10, 0.30), _span("Description", 0.18, 0.30, 0.26), _span("MRP", 0.45, 0.30), _span("Rate", 0.60, 0.30), _span("Qty", 0.75, 0.30),
        _span("6", 0.03, 0.36, 0.04), _span("17023020 W BOLT ORG(250)", 0.10, 0.36, 0.30), _span("250.00", 0.45, 0.36), _span("204.16", 0.60, 0.36), _span("2", 0.75, 0.36, 0.76),
    ]
    [line] = extract_lines([PageOcrResult(page_no=1, text="", spans=spans, avg_confidence=0.95)], _group_spans_into_rows)
    assert (line.description, line.hsn, line.mrp_minor) == ("W BOLT ORG(250)", "17023020", 25000)
    assert split_front_hsn("3 3004 90 99 DOLO 650") == ("30049099", "DOLO 650")
    for name in ("DOLO 650", "5 FLUOROURACIL 500", "1000 VITAMIN C", "12345678", "", None):  # no HSN in front: untouched
        assert split_front_hsn(name) == (None, name or "")
