"""Owner vs staff, and the PIN for owner actions and (switch on) staff money entries."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.bank.service import create_bank_account
from app.bills.models import Bill
from app.core.db import db_session
from app.people.models import Staff
from app.people.service import get_setting
from tests.helpers import confirm_form, draft, owner_client, set_pin, staff_device


def test_first_person_is_owner_and_staff_cannot_use_owner_actions(isolated_env) -> None:
    owner = owner_client()
    with db_session() as db:
        assert db.query(Staff).one().role == "owner"
    sup_id, bill_id, version = draft()
    owner.post(f"/bills/{bill_id}/confirm", data=confirm_form(sup_id, version, "req-1"))
    phone = staff_device(owner)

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
    owner = owner_client()
    set_pin(owner, staff_money=False)
    phone = staff_device(owner)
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
    set_pin(owner, staff_money=True)
    other = staff_device(owner, "Suresh")
    r = other.get("/payments/new", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/unlock")


def _account() -> str:
    with db_session() as db:
        acc = create_bank_account(db, name="Test Current", bank_name="Test Bank", account_number="11112222333344",
                                  opening_balance_minor=100000, opening_balance_date="2026-12-01")
        db.commit()
        return acc.id


def test_pin_switch_needs_a_pin_and_pin_screen_says_press_again(isolated_env) -> None:
    owner = owner_client()
    page = owner.get("/settings").text
    assert "Set a PIN first" in page and 'name="pin_for_staff_money"' not in page
    # Saving without a PIN leaves the switch as it was (it was not on the page).
    owner.post("/settings", data={"shop_name": "Test Shop", "default_credit_days": "21"})
    with db_session() as db:
        assert get_setting(db, "pin_for_staff_money", True) is True

    set_pin(owner, staff_money=True)
    page = owner.get("/settings").text
    assert 'name="pin_for_staff_money"' in page and "Set a PIN first" not in page

    acc_id = _account()
    phone = staff_device(owner)
    r = phone.post(f"/bank/{acc_id}/tx", data={"kind": "deposit", "amount_rupees": "10"},
                   headers={"referer": f"http://testserver/bank?account_id={acc_id}"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("&again=1")
    assert "press the button again" in phone.get(r.headers["location"]).text


def test_settings_page_changes_shop_name_and_pin_guards_money_actions(isolated_env) -> None:
    from app.core.audit import AuditLog
    from app.people.service import get_shop_name

    client = owner_client()
    sup_id, bill_id, _ = draft()
    assert client.get("/payments/new").status_code == 200  # no PIN yet: open

    r = client.post("/settings", data={"shop_name": "Sri Ganapathy Medicals Karadivavi", "default_credit_days": "21",
                                      "new_pin": "4821", "new_pin_again": "4821", "pin_for_staff_money": "true"},
                    follow_redirects=False)
    assert r.status_code == 303
    with db_session() as db:
        assert get_shop_name(db) == "Sri Ganapathy Medicals Karadivavi"
        assert all("4821" not in (a.after_json or "") for a in db.query(AuditLog).all())  # PIN never stored plainly

    # The device that set the PIN stays open; another phone is asked.
    assert client.get("/payments/new").status_code == 200
    phone = TestClient(client.app)
    phone.cookies.set("pharmabill_staff_id", client.cookies.get("pharmabill_staff_id"))
    r = phone.get("/payments/new", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/unlock?next=%2Fpayments%2Fnew")
    r = phone.post(f"/bills/{bill_id}/void", data={"reason": "x"}, headers={"referer": f"http://testserver/bills/{bill_id}"},
                   follow_redirects=False)
    assert r.status_code == 303 and "/unlock?next=%2Fbills%2F" in r.headers["location"]
    with db_session() as db:
        assert db.get(Bill, bill_id).status == "draft"  # nothing was cancelled
    assert phone.get("/settings", follow_redirects=False).status_code == 303
    assert phone.get("/bills", follow_redirects=False).status_code == 200  # everyday pages stay open

    r = phone.post("/unlock", data={"pin": "1111", "next": "/payments/new"}, follow_redirects=False)
    assert r.status_code == 403 and "Wrong PIN" in r.text
    r = phone.post("/unlock", data={"pin": "4821", "next": "/payments/new"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/payments/new"
    assert phone.get("/payments/new", follow_redirects=False).status_code == 200
    # Never sent to another site after the PIN.
    r = phone.post("/unlock", data={"pin": "4821", "next": "//evil.example/x"}, follow_redirects=False)
    assert r.headers["location"] == "/"
