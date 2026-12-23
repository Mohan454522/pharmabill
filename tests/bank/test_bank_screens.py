"""Bank page: setup, entries from a slip photo, who sees what."""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from app.bank.routes import _slip_kind
from app.bank.service import create_bank_account, list_bank_accounts, record_bank_transaction
from app.core.db import db_session
from app.ocr.bank_ocr import parse_bank_proof_text
from tests.helpers import owner_client, staff_device


def _account() -> str:
    with db_session() as db:
        acc = create_bank_account(db, name="Test Current", bank_name="Test Bank", account_number="11112222333344",
                                  opening_balance_minor=100000, opening_balance_date="2026-12-01")
        db.commit()
        return acc.id


def test_bank_setup_form_is_empty_and_staff_see_ask_the_owner(isolated_env) -> None:
    owner = owner_client()
    page = owner.get("/bank").text
    assert 'action="/bank/accounts"' in page
    for field in ("name", "bank_name", "account_number", "ifsc"):
        assert re.search(rf'name="{field}" value=""', page), field
    assert "Baroda" not in page and "BARB" not in page

    phone = staff_device(owner, menus="bank")
    page = phone.get("/bank").text
    assert "Ask the owner" in page and 'action="/bank/accounts"' not in page


def test_bank_account_needs_a_bank_name_and_unticked_default_stays_off(isolated_env) -> None:
    owner = owner_client()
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
    owner = owner_client()
    acc_id = _account()
    owner.post(f"/bank/{acc_id}/tx", data={"kind": "withdrawal", "amount_rupees": "2000", "tx_date": "2026-12-02"})
    page = owner.get(f"/bank?account_id={acc_id}&period=all").text
    assert page.count('type="file"') == 1
    assert "−₹1,000.00" in page  # 1,000 opening - 2,000 out: negative balance shown with a minus
    assert 'data-bk-void="/bank/tx/' in page and 'id="bk-void"' in page
    staff_page = staff_device(owner, menus="bank").get(f"/bank?account_id={acc_id}&period=all").text
    assert "data-bk-void" not in staff_page and "bk-edit" not in staff_page


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("To RAJENDRAN\n1,250.50\nCompleted\n4 Dec 2026\nUPI transaction ID\n111122223333\n", "withdrawal"),
        ("CASH WITHDRAWAL SLIP\nPay self\n5000\n", "withdrawal"),
        ("COMMON DEPOSIT SLIP\nCash 23000\n", "deposit"),
        ("hard to read", "deposit"),
    ],
)
def test_slip_kind_follows_the_slip(text: str, kind: str) -> None:
    parsed = parse_bank_proof_text(text)
    assert _slip_kind(parsed.proof_kind, parsed.raw_text) == kind


def test_reading_a_withdrawal_slip_prefills_withdrawal(isolated_env, monkeypatch) -> None:
    owner = owner_client()
    acc_id = _account()

    def fake_read(db, upload):
        return SimpleNamespace(id="01SLIPDOC00000000000000000"), parse_bank_proof_text("ATM WITHDRAWAL\nRs 5000\n")

    monkeypatch.setattr("app.bank.routes.store_and_read_proof_file", fake_read)
    r = owner.post(f"/bank/{acc_id}/read-slip", files={"slip_file": ("slip.jpg", b"x", "image/jpeg")})
    assert r.status_code == 200
    assert re.search(r'value="withdrawal" checked', r.text)
    assert 'name="slip_document_id" value="01SLIPDOC00000000000000000"' in r.text
    assert "data-bk-autoopen" in r.text and 'type="file"' not in r.text  # the photo is already read and attached


def test_passbook_shows_entries_before_the_opening_date_without_crashing(isolated_env) -> None:
    owner = owner_client()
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


def test_a_bank_account_needs_a_bank_name_and_none_is_assumed(isolated_env) -> None:
    owner_client()
    with db_session() as db:
        with pytest.raises(ValueError, match="Bank name"):
            create_bank_account(db, name="Current A/c", bank_name="  ")
        assert list_bank_accounts(db) == []
