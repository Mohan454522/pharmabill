"""Bills lists (All bills, Medicines, Batch search, GST register) on the design-system markup."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.db import db_session
from app.ledger.bill_service import create_draft_bill
from app.ledger.supplier_service import create_supplier
from app.main import create_app
from app.web import routes_reports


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


def test_bill_lists_markup(isolated_env, monkeypatch) -> None:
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

    # GST register (gst.html with the context routes_reports gives /gst): no payment columns or filter.
    # shortcut: swaps the template until routes_reports renders gst.html itself (P3), then it is a no-op.
    real = routes_reports.templates.TemplateResponse

    def as_gst(*, request, name, context, **kw):
        return real(request=request, name="gst.html" if request.url.path == "/gst" else name, context=context, **kw)

    monkeypatch.setattr(routes_reports.templates, "TemplateResponse", as_gst)
    gst = client.get("/gst", params={"period": "all"})
    assert gst.status_code == 200
    page = gst.text
    assert '<a class="tab" href="/gst" aria-current="page">' in page
    assert "33AAACK1234A1Z5" in page and "INV-77" in page and "₹1,84,200.00" in page
    assert "/reports/export.pdf?report=bills" in page and "/reports/export.csv?report=bills" in page
    assert 'name="status_filter"' not in page and "Pending" not in page
    grouped = client.get("/gst", params={"period": "all", "group_by": "month"}).text
    assert "2026-11" in grouped and "No confirmed bills" not in grouped
