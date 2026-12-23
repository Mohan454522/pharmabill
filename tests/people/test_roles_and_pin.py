"""Owner vs staff, and the PIN for owner actions and (switch on) staff money entries."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.bank.service import create_bank_account
from app.bills.models import Bill
from app.core.db import db_session
from app.people.models import Staff
from app.people.service import get_setting
from app.suppliers.service import create_supplier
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
    phone = staff_device(owner, menus="bank")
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


def test_owner_picks_the_menus_of_each_staff_member(isolated_env) -> None:
    owner = owner_client()
    owner.post("/bank/accounts", data={"name": "Shop current", "bank_name": "Test Bank", "opening_balance_rupees": "7777", "opening_balance_date": "2026-12-01"})
    phone = staff_device(owner)
    with db_session() as db:
        ramesh = db.scalar(select(Staff.id).where(Staff.name == "Ramesh"))

    def menus(client):
        return re.findall(r'class="mainnav-link" href="/(\w*)"', client.get("/").text)

    everything = ["", "bills", "medicines", "suppliers", "payments", "bank"]
    assert "7,777.00" in owner.get("/").text and menus(owner) == everything
    # A new staff member: all but the bank, and no bank balance on Home, by address or as an export.
    assert menus(phone) == everything[:-1] and "7,777.00" not in phone.get("/").text
    for url in ("/bank", "/b%61nk", "/reports/export.pdf?report=bank", "/reports/export.csv?report=bank"):
        r = phone.get(url)
        assert r.status_code == 403 and "This menu is not open for you" in r.text, url

    def give(*names):
        r = owner.post(f"/settings/staff/{ramesh}/menus", data={"menus": names}, follow_redirects=False)
        assert r.status_code == 303

    give("bank")
    assert menus(phone) == ["", "bank"] and "7,777.00" in phone.get("/").text and phone.get("/bank").status_code == 200
    home = phone.get("/").text
    assert "/bills/new" not in home and "Total pending" not in home and "export.pdf" not in home
    blocked = ["/bills", "/drafts", "/gst", "/bills/new", "/medicines", "/medicines/export.csv", "/suppliers", "/payments", "/payments/new",
               "/reports/export.pdf", "/reports/export.pdf?report=dues", "/reports/export.csv?report=bills", "/api/suppliers/x/open-items"]
    for url in blocked:
        assert phone.get(url).status_code == 403, url
        assert owner.get(url).status_code != 403, url
    assert phone.post("/bills/manual").status_code == phone.post("/suppliers", data={"name": "X"}).status_code == 403
    give()
    assert menus(phone) == [""] and phone.get("/").status_code == 200
    # Only the owner decides, and nobody can take menus from the owner.
    assert phone.post(f"/settings/staff/{ramesh}/menus", data={"menus": ["bank"]}).status_code == 403
    with db_session() as db:
        boss = db.scalar(select(Staff.id).where(Staff.role == "owner"))
    assert owner.post(f"/settings/staff/{boss}/menus", data={"menus": []}).status_code == 400
    assert "Set an owner PIN first" in owner.get("/settings?section=staff").text


def test_owner_sees_the_whole_database_and_nothing_can_change_there(isolated_env) -> None:
    owner = owner_client()
    phone = staff_device(owner)
    set_pin(owner, staff_money=True)
    with db_session() as db:
        for name in ("Alpha Pharma", "Beta <b>Drugs</b>"):
            create_supplier(db, name=name, gstin=None, opening_balance_minor=18420000 if name[0] == "A" else 0)
        db.commit()
    assert phone.get("/settings/database").status_code == 403
    page = owner.get("/settings/database", params={"table": "suppliers"}).text
    assert "Alpha Pharma" in page and "Beta &lt;b&gt;Drugs" in page and "₹1,84,200.00" in page
    for q, hit in (("alpha", True), ("1,84,200", True), ("' OR 1=1 --", False)):
        page = owner.get("/settings/database", params={"table": "suppliers", "q": q}).text
        assert ("Alpha Pharma" in page) is hit and "Beta" not in page, q
    # The PIN is never shown, and a made-up table name shows the bills.
    page = owner.get("/settings/database", params={"table": "settings"}).text
    assert "shop_name" in page and "pin_hash" not in page and "pin_secret" not in page
    assert '<option value="bills" selected>' in owner.get("/settings/database", params={"table": 'x"; DROP TABLE staff', "page": "-5"}).text
