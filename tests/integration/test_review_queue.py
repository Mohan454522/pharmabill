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
    assert f'href="/bills/{ids[1][0]}"' in page and 'href="/bills/new"' not in page  # Next bill; Add bill is in the menu only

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
    assert "Bill confirmed. Next bill" in nxt and f'href="/bills/{ids[0][0]}"' in nxt  # toast + Previous bill
    r = confirm(*ids[1], "Q-2")
    assert r.headers["location"] == f"/bills/{ids[1][0]}?banner=all_done"
    assert "No more bills waiting" in client.get(r.headers["location"]).text


def _png(color: tuple[int, int, int]) -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (40, 30), color).save(buf, format="PNG")
    return buf.getvalue()


def test_upload_bad_file_fails_alone_and_same_photo_twice_is_one_draft(isolated_env, monkeypatch) -> None:
    from app.ocr import worker

    monkeypatch.setattr(worker.get_ocr_worker(), "notify", lambda: None)
    client = TestClient(create_app(run_startup_migrations=False))
    client.post("/bootstrap", data={"shop_name": "Shop", "staff_name": "Mohan"}, follow_redirects=False)
    a, b = _png((10, 200, 10)), _png((10, 10, 200))
    r = client.post(
        "/bills/new",
        files=[("files", ("a.png", a, "image/png")), ("files", ("a-again.png", a, "image/png")),
               ("files", ("b.png", b, "image/png")), ("files", ("notes.txt", b"hello there, not a photo", "text/plain"))],
        headers={"x-pharmabill-ajax": "1"},
    )
    data = r.json()
    assert r.status_code == 200 and len(data["created"]) == 2  # a and b; the repeat of a is ignored
    assert len(data["errors"]) == 1 and data["errors"][0].startswith("notes.txt")
    with db_session() as db:
        assert count_drafts(db) == 2
    assert "could not be read" in client.get(data["redirect_url"]).text

    # Discard from the review screen goes on to the other draft.
    first, second = data["created"]
    r = client.post(f"/bills/{first}/discard?then=next", follow_redirects=False)
    assert r.headers["location"] == f"/bills/{second}?banner=discarded_next"


def test_typed_lines_survive_a_save_error(isolated_env) -> None:
    client = TestClient(create_app(run_startup_migrations=False))
    client.post("/bootstrap", data={"shop_name": "Shop", "staff_name": "Mohan"}, follow_redirects=False)
    with db_session() as db:
        bill = create_draft_bill(db)
        db.commit()
        bill_id, version = bill.id, bill.version
    r = client.post(
        f"/bills/{bill_id}/save",
        data={"bill_date": "not-a-date", "expected_version": str(version), "request_id": "req-x",
              "line_id": ["new", "new"], "line_desc": ["DOLO 650 TAB", ""], "line_batch": ["DL99", ""],
              "line_exp": ["5/28", ""], "line_mrp": ["33.50", ""], "line_rate": ["", ""], "line_qty": ["10", ""]},
        follow_redirects=False,
    )
    assert r.status_code == 400
    assert 'value="DOLO 650 TAB"' in r.text and 'value="DL99"' in r.text and 'value="33.50"' in r.text
