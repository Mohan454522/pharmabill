"""All bills (register), GST register totals and the today/week/month filters."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from app.bills.register import search_bill_register
from app.bills.service import BillUpdateInput, confirm_bill, create_draft_bill
from app.core.db import db_session
from app.core.ids import local_day_utc_bounds, today_iso
from app.main import create_app
from app.reports.service import build_bills_report, build_period_summary_report
from app.suppliers.service import create_supplier
from app.web.home import get_dashboard_summary
from tests.helpers import confirm_form, confirmed_bill, draft, owner_client


def _confirm(client, sup_id: str, bill_no: str) -> str:
    with db_session() as db:
        bill = create_draft_bill(db)
        db.commit()
        bill_id, version = bill.id, bill.version
    data = {
        "supplier_id": sup_id, "bill_no": bill_no, "bill_date": "2026-11-05", "total_rupees": "184200.00",
        "expected_version": str(version), "request_id": f"req-{bill_no}",
        "line_id": ["new"], "line_desc": ["DOLO 650 TAB"], "line_batch": ["D650X"], "line_exp": ["5/28"],
        "line_mrp": ["30.00"], "line_rate": [""], "line_qty": ["1"],
    }
    assert client.post(f"/bills/{bill_id}/confirm", data=data, follow_redirects=False).status_code == 303
    return bill_id


def test_bill_lists_markup(isolated_env) -> None:
    client = TestClient(create_app(run_startup_migrations=False))
    client.post("/bootstrap", data={"shop_name": "Shop", "staff_name": "Mohan"}, follow_redirects=False)
    with db_session() as db:
        sup = create_supplier(db, name="Kaveri Distributors", gstin="33AAACK1234A1Z5")
        create_draft_bill(db)  # one bill waiting to be checked
        db.commit()
        sup_id = sup.id
    bill_id = _confirm(client, sup_id, "INV-77")

    # All bills: tabs, whole-row link (no View button), Indian rupees, totals as tiles, one Export menu.
    page = client.get("/bills", params={"period": "all"}).text
    assert '<a class="tab" href="/bills" aria-current="page">' in page
    assert '<span class="nav-count">1</span>' in page  # To check count on its tab
    assert f'<a class="bl-row-link" href="/bills/{bill_id}">Kaveri Distributors</a>' in page
    assert "₹1,84,200.00" in page and "1 to check, not counted" in page
    assert "/bills/pdf" in page and "inline-thumb" not in page
    assert "No bills match" in client.get("/bills", params={"q": "nothing-like-this"}).text

    # Medicines: a row per medicine, its purchases link to the bill, "See batches" opens Batch search.
    page = client.get("/medicines").text
    assert f'href="/bills/{bill_id}"' in page and "/batch-search?mode=medicine&amp;q=DOLO%20650%20TAB" in page

    # Batch search: segmented mode, rows link to the bill; a miss in one mode offers Both.
    page = client.get("/batch-search", params={"q": "d650x", "mode": "batch"}).text
    assert 'class="seg-btn"><input type="radio" name="mode" value="batch" checked>' in page
    assert f'<a class="bl-row-link" href="/bills/{bill_id}">D650X</a>' in page
    miss = client.get("/batch-search", params={"q": "d650x", "mode": "medicine", "partial": 1}).text
    assert "/batch-search?mode=both&amp;q=d650x" in miss

    # GST register (gst.html with the context reports/routes.py gives /gst): no payment columns or filter.
    gst = client.get("/gst", params={"period": "all"})
    assert gst.status_code == 200
    page = gst.text
    assert '<a class="tab" href="/gst" aria-current="page">' in page
    assert "33AAACK1234A1Z5" in page and "INV-77" in page and "₹1,84,200.00" in page
    assert "/reports/export.pdf?report=bills" in page and "/reports/export.csv?report=bills" in page
    assert 'name="status_filter"' not in page and "Pending" not in page
    grouped = client.get("/gst", params={"period": "all", "group_by": "month"}).text
    assert "2026-11" in grouped and "No confirmed bills" not in grouped


def _bill(db, sup_id: str, no: str, *, confirm: bool, bill_date: str = "2026-01-05") -> str:
    b = create_draft_bill(db)
    if confirm:
        confirm_bill(db, bill_id=b.id, form_data=BillUpdateInput(supplier_id=sup_id, bill_no=no, bill_date=bill_date, total_minor=10000))
    else:
        b.bill_no, b.bill_date, b.supplier_id = no, bill_date, sup_id
    return b.id


def test_today_buttons_work_on_register_reports_and_bank(isolated_env) -> None:
    client = TestClient(create_app(run_startup_migrations=False))
    client.post("/bootstrap", data={"shop_name": "Shop", "staff_name": "Mohan"}, follow_redirects=False)
    with db_session() as db:
        sup = create_supplier(db, name="Date Pharma", gstin=None)
        _bill(db, sup.id, "OLD-INV-1", confirm=True)  # received today, invoice dated January
        _bill(db, sup.id, "DRAFT-1", confirm=False)
        db.commit()
    today = today_iso()

    # Register: Today shows today's bills even with a leftover Month box from an earlier search.
    reg = client.get("/bills", params={"period": "today", "month": "2025-01", "preset": "", "date_from": "", "date_to": ""})
    assert "OLD-INV-1" in reg.text and 'aria-pressed="true"' in reg.text
    # Enter in the search box (no button) keeps the active Today filter.
    reg = client.get("/bills", params={"preset": "today", "date_from": today, "date_to": today, "q": "OLD"})
    assert "OLD-INV-1" in reg.text and "DRAFT-1" not in reg.text

    # Reports summary: Today counts the bill received today (invoice date is January).
    with db_session() as db:
        summ = build_period_summary_report(db, date_from=today, date_to=today)
        assert summ["totals"]["bills_count"] == 1
        # GST / bills register: confirmed bills only, never drafts.
        gst = build_bills_report(db)
        assert [e["bill"].bill_no for e in gst["entries"]] == ["OLD-INV-1"]
    page = client.get("/payments", params={"period": "today"})
    assert page.status_code == 200 and 'aria-pressed="true"' in page.text
    # The first submit button in the form is the hidden Apply, not "Today".
    form = page.text[page.text.index('action="/payments"'):]
    assert form.index('class="default-submit"') < form.index('name="period"')
    # A period chosen elsewhere must not change Dues.
    assert client.get("/dues", params={"preset": "last_month"}).status_code == 200

    # Bank page: the picker renders and Today is highlighted.
    bank = client.get("/bank", params={"period": "today"})
    assert bank.status_code == 200


def test_register_all_totals_count_confirmed_bills_only_and_discarded_has_its_own_label(isolated_env) -> None:
    client = owner_client()
    sup_id, bill_id, version = draft()
    r = client.post(f"/bills/{bill_id}/confirm", data=confirm_form(sup_id, version, "req-1"), follow_redirects=False)
    assert r.status_code == 303
    with db_session() as db:
        d1 = create_draft_bill(db)
        d1.total_minor = 2_000_000  # a draft (maybe a re-photo) with a big total
        d2 = create_draft_bill(db)
        db.commit()
        d2_id = d2.id
    r = client.post(f"/bills/{d2_id}/discard", follow_redirects=False)
    assert r.status_code == 303
    page = client.get("/bills", params={"status_filter": "all", "period": "all"}).text
    assert re.search(r'Bills</span>\s*<span class="stat-value">1</span>', page)
    assert re.search(r'Billed</span>\s*<span class="stat-value"><span class="money">₹3,369.00<', page)  # was ₹23,369.00 with the draft counted
    assert "1 to check, not counted" in page
    void_page = client.get("/bills", params={"status_filter": "void", "period": "all"}).text
    assert "Discarded" in void_page
    assert "Discarded draft" in client.get(f"/bills/{d2_id}").text


def test_register_confirmed_today_shows_bills_with_older_invoice_dates(isolated_env) -> None:
    with db_session() as db:
        sup = create_supplier(db, name="Date Co", gstin=None)
        bill = confirmed_bill(db, sup.id, "D-1", 1000, bill_date="2026-01-02")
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
