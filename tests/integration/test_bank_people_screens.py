"""Bank, Settings and people screens (UI rebuild P4): access gaps, slip reading, empty states, PIN switch."""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from app.core.db import db_session
from app.ledger.bank_service import create_bank_account, list_bank_accounts, record_bank_transaction
from app.ledger.models import Supplier
from app.ledger.settings_service import get_setting
from app.ocr.bank_ocr import parse_bank_proof_text
from app.web.routes_bank import _slip_kind
from tests.integration.test_audit_week_fixes import _client, _draft
from tests.integration.test_roles import _set_pin, _staff_device


def _account() -> str:
    with db_session() as db:
        acc = create_bank_account(db, name="Test Current", bank_name="Test Bank", account_number="11112222333344",
                                  opening_balance_minor=100000, opening_balance_date="2026-12-01")
        db.commit()
        return acc.id


def test_bank_setup_form_is_empty_and_staff_see_ask_the_owner(isolated_env) -> None:
    owner = _client()
    page = owner.get("/bank").text
    assert 'action="/bank/accounts"' in page
    for field in ("name", "bank_name", "account_number", "ifsc"):
        assert re.search(rf'name="{field}" value=""', page), field
    assert "Baroda" not in page and "BARB" not in page

    phone = _staff_device(owner)
    page = phone.get("/bank").text
    assert "Ask the owner" in page and 'action="/bank/accounts"' not in page


def test_bank_account_needs_a_bank_name_and_unticked_default_stays_off(isolated_env) -> None:
    owner = _client()
    _account()
    r = owner.post("/bank/accounts", data={"name": "Second", "opening_balance_rupees": "0"}, follow_redirects=False)
    assert r.status_code == 422  # no bank name filled in for them
    r = owner.post("/bank/accounts", data={"name": "Second", "bank_name": "Other Bank", "opening_balance_rupees": "0"},
                   follow_redirects=False)
    assert r.status_code == 303
    with db_session() as db:
        accounts = {a.name: a for a in list_bank_accounts(db)}
        assert accounts["Test Current"].is_default and not accounts["Second"].is_default


def test_bank_entry_has_one_photo_input_and_no_void_for_staff(isolated_env) -> None:
    owner = _client()
    acc_id = _account()
    owner.post(f"/bank/{acc_id}/tx", data={"kind": "withdrawal", "amount_rupees": "2000", "tx_date": "2026-12-02"})
    page = owner.get(f"/bank?account_id={acc_id}&period=all").text
    assert page.count('type="file"') == 1
    assert "−₹1,000.00" in page  # 1,000 opening - 2,000 out: negative balance shown with a minus
    assert 'data-bk-void="/bank/tx/' in page and 'id="bk-void"' in page
    staff_page = _staff_device(owner).get(f"/bank?account_id={acc_id}&period=all").text
    assert "data-bk-void" not in staff_page and "bk-edit" not in staff_page


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("To RAJENDRAN\n1,250.50\nCompleted\n4 Dec 2026\nUPI transaction ID\n670335980999\n", "withdrawal"),
        ("CASH WITHDRAWAL SLIP\nPay self\n5000\n", "withdrawal"),
        ("COMMON DEPOSIT SLIP\nCash 23000\n", "deposit"),
        ("hard to read", "deposit"),
    ],
)
def test_slip_kind_follows_the_slip(text: str, kind: str) -> None:
    parsed = parse_bank_proof_text(text)
    assert _slip_kind(parsed.proof_kind, parsed.raw_text) == kind


def test_reading_a_withdrawal_slip_prefills_withdrawal(isolated_env, monkeypatch) -> None:
    owner = _client()
    acc_id = _account()

    async def fake_read(db, upload):
        return SimpleNamespace(id="01SLIPDOC00000000000000000"), parse_bank_proof_text("ATM WITHDRAWAL\nRs 5000\n")

    monkeypatch.setattr("app.web.routes_bank.store_and_read_proof_file", fake_read)
    r = owner.post(f"/bank/{acc_id}/read-slip", files={"slip_file": ("slip.jpg", b"x", "image/jpeg")})
    assert r.status_code == 200
    assert re.search(r'value="withdrawal" checked', r.text)
    assert 'name="slip_document_id" value="01SLIPDOC00000000000000000"' in r.text
    assert "data-bk-autoopen" in r.text and 'type="file"' not in r.text  # the photo is already read and attached


def test_staff_cannot_edit_a_supplier_from_the_bill_check(isolated_env) -> None:
    owner = _client()
    sup_id, bill_id, _ = _draft()
    phone = _staff_device(owner)
    r = phone.post(f"/bills/{bill_id}/suppliers/inline-edit",
                   data={"supplier_id": sup_id, "name": "Renamed", "credit_days": "5"}, follow_redirects=False)
    assert r.status_code == 403
    with db_session() as db:
        assert db.get(Supplier, sup_id).name == "Subam Pharma"


def test_staff_add_suppliers_but_only_the_owner_sets_an_opening_balance(isolated_env) -> None:
    owner = _client()
    phone = _staff_device(owner)
    r = phone.post("/suppliers", data={"name": "Staff Added", "opening_balance_rupees": "0"}, follow_redirects=False)
    assert r.status_code == 303
    r = phone.post("/suppliers", data={"name": "Sneaky", "opening_balance_rupees": "5,000"}, follow_redirects=False)
    assert r.status_code == 403
    r = owner.post("/suppliers", data={"name": "Owner Added", "opening_balance_rupees": "-500"}, follow_redirects=False)
    assert r.status_code == 303
    with db_session() as db:
        names = {s.name: s.opening_balance_minor for s in db.query(Supplier).all()}
    assert names == {"Staff Added": 0, "Owner Added": -50000}


def test_pin_switch_needs_a_pin_and_pin_screen_says_press_again(isolated_env) -> None:
    owner = _client()
    page = owner.get("/settings").text
    assert "Set a PIN first" in page and 'name="pin_for_staff_money"' not in page
    # Saving without a PIN leaves the switch as it was (it was not on the page).
    owner.post("/settings", data={"shop_name": "Test Shop", "default_credit_days": "21"})
    with db_session() as db:
        assert get_setting(db, "pin_for_staff_money", True) is True

    _set_pin(owner, staff_money=True)
    page = owner.get("/settings").text
    assert 'name="pin_for_staff_money"' in page and "Set a PIN first" not in page

    acc_id = _account()
    phone = _staff_device(owner)
    r = phone.post(f"/bank/{acc_id}/tx", data={"kind": "deposit", "amount_rupees": "10"},
                   headers={"referer": f"http://testserver/bank?account_id={acc_id}"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("&again=1")
    assert "press the button again" in phone.get(r.headers["location"]).text


def test_passbook_shows_entries_before_the_opening_date_without_crashing(isolated_env) -> None:
    owner = _client()
    with db_session() as db:
        acc = create_bank_account(
            db, name="Shop current", bank_name="Test Bank", opening_balance_minor=100000, opening_balance_date="2026-12-10"
        )
        record_bank_transaction(db, bank_account_id=acc.id, tx_date="2026-12-01", kind="deposit", signed_amount_minor=5000)
        db.commit()
        acc_id = acc.id
    page = owner.get("/bank", params={"bank_account_id": acc_id, "period": "all"})
    assert page.status_code == 200
    assert "In opening balance" in page.text
