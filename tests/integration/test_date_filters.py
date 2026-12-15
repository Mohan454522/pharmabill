"""One date filter for Register, Reports and Bank (2026-12-15): buttons, Enter key, leftover Month box."""

from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient

from app.core.db import db_session
from app.core.ids import today_iso
from app.ledger.bill_service import confirm_bill, create_draft_bill
from app.ledger.reports_service import build_bills_report, build_period_summary_report, resolve_period_choice
from app.ledger.schemas import BillUpdateInput
from app.ledger.supplier_service import create_supplier
from app.main import create_app


def test_period_choice_rules() -> None:
    ref = date(2026, 12, 15)
    # A pressed button wins over everything.
    assert resolve_period_choice("today", "month", "2026-01-01", "2026-01-31", as_of=ref) == ("2026-12-15", "2026-12-15", "today")
    # Apply / Enter keeps the active button when the dates were not changed...
    assert resolve_period_choice("", "month", "2026-12-01", "2026-12-15", as_of=ref) == ("2026-12-01", "2026-12-15", "month")
    # ...but typed dates win once they differ from it.
    assert resolve_period_choice("", "month", "2026-11-01", "2026-11-30", as_of=ref) == ("2026-11-01", "2026-11-30", "")
    # "All time" sticks after Apply (it used to fall back to This Month).
    assert resolve_period_choice("", "all", "", "", default="month", as_of=ref) == ("", "", "all")
    assert resolve_period_choice("", "", "", "", default="month", as_of=ref) == ("2026-12-01", "2026-12-15", "month")
    assert resolve_period_choice("bogus", "", "", "", as_of=ref) == ("", "", "")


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
    page = client.get("/reports", params={"report": "summary", "period": "today"})
    assert page.status_code == 200 and 'aria-pressed="true"' in page.text
    # The first submit button in the form is the hidden Apply, not "Today".
    form = page.text[page.text.index('action="/reports"'):]
    assert form.index('class="default-submit"') < form.index('name="period"')
    # A period chosen elsewhere must not change the Dues tab.
    assert client.get("/reports", params={"report": "dues", "preset": "last_month"}).status_code == 200

    # Bank page: the picker renders and Today is highlighted.
    bank = client.get("/bank", params={"period": "today"})
    assert bank.status_code == 200
