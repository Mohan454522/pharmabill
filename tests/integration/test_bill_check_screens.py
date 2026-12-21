"""Bill check screens (UI revamp P1): To check list, Check a bill, confirmed bill view."""

from __future__ import annotations

from tests.integration.test_audit_week_fixes import _client, _confirm_data, _draft
from tests.integration.test_roles import _staff_device

from app.bills.models import Bill
from app.bills.routes.drafts import _ocr_label
from app.core.db import db_session


def test_reading_chip_and_drafts_poll_use_shop_formats(isolated_env) -> None:
    st = {"state": "running", "done_pages": 1, "total_pages": 3, "failed_pages": 0, "running": True}
    assert _ocr_label(st) == "Reading 1 of 3"
    assert _ocr_label({**st, "state": "failed", "running": False}) == "Could not read"

    client = _client()
    _sup_id, bill_id, _version = _draft()
    with db_session() as db:
        db.get(Bill, bill_id).total_minor = 18420000
        db.commit()
    item = client.get("/drafts/poll").json()["items"][0]
    assert item["total"] == "₹1,84,200.00" and item["label"] == "Typed"
    page = client.get("/drafts").text
    assert "₹1,84,200.00" in page and f'action="/bills/{bill_id}/discard"' in page  # Discard opens a dialog


def test_owner_actions_and_supplier_edit_are_hidden_for_staff(isolated_env) -> None:
    owner = _client()
    sup_id, bill_id, version = _draft()
    phone = _staff_device(owner)
    assert 'id="toggle-edit-supplier"' not in phone.get(f"/bills/{bill_id}").text
    assert owner.post(f"/bills/{bill_id}/confirm", data=_confirm_data(sup_id, version, "req-1")).status_code == 200

    owner_view = owner.get(f"/bills/{bill_id}").text
    assert 'id="edit-confirmed-btn"' in owner_view
    assert f'action="/bills/{bill_id}/void"' in owner_view and f'action="/bills/{bill_id}/reopen"' in owner_view
    assert "₹3,369.00" in owner_view and "Pay this bill" in owner_view

    staff_view = phone.get(f"/bills/{bill_id}").text
    assert "₹3,369.00" in staff_view and "Pay this bill" in staff_view
    assert 'id="edit-confirmed-btn"' not in staff_view
    assert "/void" not in staff_view and "/reopen" not in staff_view


def test_stale_edit_offers_reload(isolated_env) -> None:
    owner = _client()
    sup_id, bill_id, version = _draft()
    owner.post(f"/bills/{bill_id}/confirm", data=_confirm_data(sup_id, version, "req-1"))
    stale = owner.post(f"/bills/{bill_id}/edit", data={**_confirm_data(sup_id, 0, "req-2"), "reason": "typo"})
    assert stale.status_code == 409
    assert "Someone changed this on another phone." in stale.text
    assert f'href="/bills/{bill_id}?edit=1"' in stale.text  # Reload keeps the owner in edit mode
