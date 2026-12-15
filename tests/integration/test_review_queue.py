"""Confirm goes straight to the next draft; Next bill / + Add bill on the review screen (2026-12-15)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.db import db_session
from app.ledger.bill_service import count_drafts, create_draft_bill
from app.ledger.supplier_service import create_supplier
from app.main import create_app


def test_confirm_opens_next_draft_then_all_done(isolated_env) -> None:
    client = TestClient(create_app(run_startup_migrations=False))
    client.post("/bootstrap", data={"shop_name": "Shop", "staff_name": "Mohan"}, follow_redirects=False)
    with db_session() as db:
        sup = create_supplier(db, name="Queue Pharma", gstin=None)
        first, second = create_draft_bill(db), create_draft_bill(db)
        db.commit()
        sup_id, ids = sup.id, [(first.id, first.version), (second.id, second.version)]
        assert count_drafts(db) == 2

    page = client.get(f"/bills/{ids[0][0]}").text
    assert f'href="/bills/{ids[1][0]}"' in page and 'href="/bills/new"' in page  # Next bill and + Add bill

    def confirm(bill_id: str, version: int, no: str):
        return client.post(
            f"/bills/{bill_id}/confirm",
            data={"supplier_id": sup_id, "bill_no": no, "bill_date": "2026-12-01", "total_rupees": "100",
                  "expected_version": str(version), "request_id": f"req-{no}"},
            follow_redirects=False,
        )

    r = confirm(*ids[0], "Q-1")
    assert r.status_code == 303 and r.headers["location"] == f"/bills/{ids[1][0]}?banner=next&prev={ids[0][0]}"
    nxt = client.get(r.headers["location"]).text
    assert "next bill to check" in nxt and f'href="/bills/{ids[0][0]}"' in nxt
    r = confirm(*ids[1], "Q-2")
    assert r.headers["location"] == f"/bills/{ids[1][0]}?banner=all_done"
    assert "No more bills waiting" in client.get(r.headers["location"]).text
