"""Owner and Staff roles (2026-12-19): the PIN is the owner's secret; staff money entries follow the owner's switch."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.db import db_session
from app.ledger.models import Bill, Staff
from app.ledger.staff_service import create_staff
from tests.integration.test_audit_week_fixes import _client, _confirm_data, _draft


def _staff_device(owner: TestClient, name: str = "Ramesh") -> TestClient:
    with db_session() as db:
        staff_id = create_staff(db, name=name).id
        db.commit()
    phone = TestClient(owner.app)
    phone.post("/staff/select", data={"staff_id": staff_id})
    return phone


def _set_pin(owner: TestClient, *, staff_money: bool) -> None:
    data = {"shop_name": "Sri Ganapathy Medicals", "default_credit_days": "21", "new_pin": "4821", "new_pin_again": "4821"}
    assert owner.post("/settings", data=data, follow_redirects=False).status_code == 303
    # The staff-money switch is shown (and saved) once a PIN exists.
    data = {"shop_name": "Sri Ganapathy Medicals", "default_credit_days": "21"}
    if staff_money:
        data["pin_for_staff_money"] = "true"
    assert owner.post("/settings", data=data, follow_redirects=False).status_code == 303


def test_first_person_is_owner_and_staff_cannot_use_owner_actions(isolated_env) -> None:
    owner = _client()
    with db_session() as db:
        assert db.query(Staff).one().role == "owner"
    sup_id, bill_id, version = _draft()
    owner.post(f"/bills/{bill_id}/confirm", data=_confirm_data(sup_id, version, "req-1"))
    phone = _staff_device(owner)

    # Even with no PIN set, staff cannot cancel a bill, open Settings or add staff.
    r = phone.post(f"/bills/{bill_id}/void", data={"reason": "x", "confirm_void": "1"}, follow_redirects=False)
    assert r.status_code == 403 and "Only the owner" in r.text
    assert phone.get("/settings", follow_redirects=False).status_code == 403
    assert phone.post("/staff/add", data={"staff_name": "Stranger"}, follow_redirects=False).status_code == 403
    with db_session() as db:
        assert db.get(Bill, bill_id).status == "confirmed"
        assert db.query(Staff).count() == 2
    assert "Settings" not in phone.get("/").text.split("staff-badge")[1].split("</div>")[0]
    # Everyday work stays open.
    assert phone.get("/payments/new", follow_redirects=False).status_code == 200


def test_owner_name_needs_the_pin_and_switch_decides_staff_payments(isolated_env) -> None:
    owner = _client()
    _set_pin(owner, staff_money=False)
    phone = _staff_device(owner)
    with db_session() as db:
        owner_id = db.query(Staff).filter(Staff.role == "owner").one().id

    # Switch off: staff record payments without the PIN.
    assert phone.get("/payments/new", follow_redirects=False).status_code == 200

    # Picking the owner's name: wrong PIN refused, right PIN unlocks owner actions.
    r = phone.post("/staff/select", data={"staff_id": owner_id, "pin": "1111"}, follow_redirects=False)
    assert r.status_code == 403
    assert phone.cookies.get("pharmabill_staff_id") != owner_id
    r = phone.post("/staff/select", data={"staff_id": owner_id, "pin": "4821"}, follow_redirects=False)
    assert r.status_code == 303
    assert phone.get("/settings", follow_redirects=False).status_code == 200

    # Owner turns the switch on: a staff device now needs the PIN for payments.
    _set_pin(owner, staff_money=True)
    other = _staff_device(owner, "Suresh")
    r = other.get("/payments/new", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/unlock")
