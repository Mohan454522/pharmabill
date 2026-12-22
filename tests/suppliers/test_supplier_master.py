"""Adding, editing and matching suppliers."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.bank.service import create_bank_account, record_bank_transaction
from app.core.audit import AuditLog
from app.core.db import db_session
from app.main import create_app
from app.people.service import create_staff
from app.suppliers.models import Supplier
from app.suppliers.service import create_supplier, match_supplier, update_supplier
from tests.helpers import draft, owner_client, staff_device


def test_staff_cannot_edit_a_supplier_from_the_bill_check(isolated_env) -> None:
    owner = owner_client()
    sup_id, bill_id, _ = draft()
    phone = staff_device(owner)
    r = phone.post(f"/bills/{bill_id}/suppliers/inline-edit",
                   data={"supplier_id": sup_id, "name": "Renamed", "credit_days": "5"}, follow_redirects=False)
    assert r.status_code == 403
    with db_session() as db:
        assert db.get(Supplier, sup_id).name == "Subam Pharma"


def test_staff_add_suppliers_but_only_the_owner_sets_an_opening_balance(isolated_env) -> None:
    owner = owner_client()
    phone = staff_device(owner)
    r = phone.post("/suppliers", data={"name": "Staff Added", "opening_balance_rupees": "0"}, follow_redirects=False)
    assert r.status_code == 303
    r = phone.post("/suppliers", data={"name": "Sneaky", "opening_balance_rupees": "5,000"}, follow_redirects=False)
    assert r.status_code == 403
    r = owner.post("/suppliers", data={"name": "Owner Added", "opening_balance_rupees": "-500"}, follow_redirects=False)
    assert r.status_code == 303
    with db_session() as db:
        names = {s.name: s.opening_balance_minor for s in db.query(Supplier).all()}
    assert names == {"Staff Added": 0, "Owner Added": -50000}


def test_supplier_with_a_different_gstin_is_not_picked_by_a_similar_name(isolated_env) -> None:
    from app.suppliers.service import match_supplier

    with db_session() as db:
        create_supplier(db, name="RAJA PHARMA", gstin="33AACFR5008B1ZW")
        db.commit()
        # Seen in live data: GRAND PHARMA's bill (its own valid GSTIN) went to RAJA PHARMA.
        sup, _ = match_supplier(db, gstin="33COYPS1246C2ZQ", name="RAND PHARMA")
        assert sup is None
        # A misread GSTIN (bad check letter) does not block a name match.
        sup, _ = match_supplier(db, gstin="33COYPS1246C2ZX", name="RAJA PHARMA")
        assert sup is not None and sup.name == "RAJA PHARMA"
        # No GSTIN read: name match as before.
        sup, _ = match_supplier(db, gstin=None, name="RAJA PHARMAA")
        assert sup is not None


def test_new_suppliers_get_default_credit_days_and_old_ones_can_be_given_them(isolated_env) -> None:
    from app.suppliers.models import Supplier

    client = owner_client()
    with db_session() as db:
        old = Supplier(id="01OLDSUPPLIER0000000000000", name="Old Pharma", credit_days=0, aliases_json="[]")
        db.add(old)
        db.commit()
    r = client.post("/suppliers", data={"name": "New Pharma", "credit_days": ""}, follow_redirects=False)
    assert r.status_code == 303
    _, bill_id, _ = draft("Other Pharma")
    r = client.post(f"/bills/{bill_id}/suppliers/inline", data={"name": "Inline Pharma"}, follow_redirects=False)
    assert r.status_code in (200, 303)
    with db_session() as db:
        days = {s.name: s.credit_days for s in db.query(Supplier).all()}
    assert days["New Pharma"] == 21 and days["Inline Pharma"] == 21 and days["Old Pharma"] == 0
    assert 'name="credit_days" min="0" value="21"' in client.get("/suppliers").text

    page = client.get("/settings")
    assert "have 0 credit days" in page.text
    r = client.post("/settings/apply-credit-days", follow_redirects=False)
    assert r.status_code == 303
    with db_session() as db:
        assert db.get(Supplier, "01OLDSUPPLIER0000000000000").credit_days == 21


def test_supplier_form_with_blank_credit_days_is_saved(isolated_env) -> None:
    client = owner_client()
    r = client.post("/suppliers", data={"name": "Amman Agencies", "credit_days": ""}, follow_redirects=False)
    assert r.status_code == 303


def test_update_supplier_edits_fields_increments_version_and_audits(isolated_env) -> None:
    import json

    with db_session() as db:
        staff = create_staff(db, name="Mohan")
        staff_id = staff.id
        sup = create_supplier(
            db,
            name="  tanik  health care  ",
            gstin="33aadct4154a1zw",
            phone="99999",
            credit_days=15,
            staff_id=staff_id,
        )
        sup_id = sup.id
        db.commit()

    with db_session() as db:
        updated = update_supplier(
            db,
            supplier_id=sup_id,
            name="  Tanik Health Care Pvt. Ltd.  ",
            gstin="33AADCT4154A1ZW",
            phone="88888",
            credit_days=30,
            staff_id=staff_id,
            device_label="PC",
        )
        assert updated.name == "Tanik Health Care Pvt. Ltd."
        assert updated.gstin == "33AADCT4154A1ZW"
        assert updated.phone == "88888"
        assert updated.credit_days == 30
        assert updated.version == 2
        db.commit()

    with db_session() as db:
        log = (
            db.query(AuditLog)
            .filter(AuditLog.entity == "supplier", AuditLog.entity_id == sup_id, AuditLog.action == "supplier.update")
            .one()
        )
        before = json.loads(log.before_json or "{}")
        after = json.loads(log.after_json or "{}")
        assert before["name"] == "tanik health care"
        assert after["name"] == "Tanik Health Care Pvt. Ltd."
        assert after["version"] == 2

        with pytest.raises(ValueError):
            update_supplier(db, supplier_id=sup_id, name="   ")
        with pytest.raises(ValueError):
            update_supplier(db, supplier_id=sup_id, name="Valid", gstin="1234567890123456")
        with pytest.raises(ValueError):
            update_supplier(db, supplier_id="01ZZZZZZZZZZZZZZZZZZZZZZZZ", name="Missing")


def test_supplier_edit_with_blank_boxes_keeps_credit_days_and_opening(isolated_env) -> None:
    from fastapi.testclient import TestClient

    from app.suppliers.models import Supplier
    from app.suppliers.service import create_supplier
    from app.main import create_app

    client = TestClient(create_app(run_startup_migrations=False))
    assert client.post("/bootstrap", data={"shop_name": "Shop", "staff_name": "Owner"}, follow_redirects=False).status_code == 303
    with db_session() as db:
        sup = create_supplier(db, name="Keep Co", gstin=None, credit_days=30, opening_balance_minor=50000)
        db.commit()
        sup_id = sup.id
    r = client.post(
        f"/suppliers/{sup_id}/edit",
        data={"name": "Keep Co", "credit_days": "", "opening_balance_rupees": "", "opening_balance_date": ""},
        follow_redirects=False,
    )
    assert r.status_code == 303 and "error" not in r.headers["location"]
    with db_session() as db:
        sup = db.get(Supplier, sup_id)
        assert (sup.name, sup.credit_days, sup.opening_balance_minor) == ("Keep Co", 30, 50000)


def test_supplier_edit_and_bank_void_take_the_write_lock_and_rebalance_opening(isolated_env, monkeypatch) -> None:
    from app.bank import service as bank_service
    from app.suppliers import service as supplier_service
    from app.payments.settlement import get_supplier_balance_summary
    from app.payments.service import record_payment
    from app.suppliers.service import create_supplier, update_supplier

    locked: list[str] = []
    monkeypatch.setattr(supplier_service, "acquire_write_lock", lambda db: locked.append("supplier"))
    monkeypatch.setattr(bank_service, "acquire_write_lock", lambda db: locked.append("bank"))
    with db_session() as db:
        sup = create_supplier(db, name="Lock Co", gstin=None, opening_balance_minor=50000)
        record_payment(db, supplier_id=sup.id, payment_date="2026-11-02", amount_minor=50000, mode="Cash")
        updated = update_supplier(db, supplier_id=sup.id, name="Lock Co", opening_balance_minor=20000)
        assert getattr(updated, "_rebalanced_on_account_minor") == 30000
        assert get_supplier_balance_summary(db, sup.id).on_account_minor == 30000

        acc = create_bank_account(db, bank_name="Test Bank", name="Shop", opening_balance_minor=0)
        tx = record_bank_transaction(db, bank_account_id=acc.id, tx_date="2026-11-05", kind="deposit", signed_amount_minor=100)
        bank_service.void_bank_transaction(db, tx_id=tx.id, reason="typed twice")
        assert locked == ["supplier", "bank"]
