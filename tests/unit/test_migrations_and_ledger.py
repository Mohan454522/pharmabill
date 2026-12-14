"""Unit tests for Slice 1A schema constraints and ledger services."""

from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.audit import AuditLog
from app.core.db import db_session
from app.core.ids import new_id, utc_now_iso
from app.ledger.bill_service import get_dashboard_summary, normalise_bill_no
from app.ledger.models import Bill
from app.ledger.settings_service import ensure_default_settings, get_setting
from app.ledger.staff_service import create_staff, has_any_staff, list_active_staff
from app.ledger.supplier_service import create_supplier, match_supplier, update_supplier


def test_staff_and_settings_lifecycle(isolated_env) -> None:
    with db_session() as db:
        ensure_default_settings(db)
        assert get_setting(db, "currency") == "INR"
        assert not has_any_staff(db)

        mohan = create_staff(db, name="  Mohan  ", device_label="Windows@127.0.0.1")
        assert mohan.name == "Mohan"
        assert has_any_staff(db)
        assert [s.name for s in list_active_staff(db)] == ["Mohan"]

        with pytest.raises(ValueError):
            create_staff(db, name="mohan")


def test_confirmed_bill_constraints_and_duplicate_partial_index(isolated_env) -> None:
    with db_session() as db:
        sup = create_supplier(db, name="Amman Agencies", gstin="33AASFA3290J1Z8")
        db.commit()

    # Draft bill may have null header fields
    with db_session() as db:
        draft = Bill(
            id=new_id(),
            status="draft",
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
        )
        db.add(draft)
        db.commit()

    # Confirmed bill without required fields fails CHECK constraint
    with pytest.raises(IntegrityError):
        with db_session() as db:
            bad = Bill(
                id=new_id(),
                supplier_id=sup.id,
                bill_no=None,
                bill_date="2026-11-19",
                total_minor=98000,
                status="confirmed",
                created_at=utc_now_iso(),
                updated_at=utc_now_iso(),
            )
            db.add(bad)

    # Duplicate confirmed bill with same (supplier_id, bill_no_normalised, bill_date) blocked
    with db_session() as db:
        b1 = Bill(
            id=new_id(),
            supplier_id=sup.id,
            bill_no="SAA 28599",
            bill_no_normalised=normalise_bill_no("SAA 28599"),
            bill_date="2026-11-19",
            total_minor=98000,
            status="confirmed",
            confirmed_at=utc_now_iso(),
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
        )
        db.add(b1)
        db.commit()

    with pytest.raises(IntegrityError):
        with db_session() as db:
            b2 = Bill(
                id=new_id(),
                supplier_id=sup.id,
                bill_no="saa   28599",
                bill_no_normalised=normalise_bill_no("saa   28599"),
                bill_date="2026-11-19",
                total_minor=98000,
                status="confirmed",
                confirmed_at=utc_now_iso(),
                created_at=utc_now_iso(),
                updated_at=utc_now_iso(),
            )
            db.add(b2)

    with db_session() as db:
        matched, score = match_supplier(db, gstin="33aasfa3290j1z8", name=None)
        assert matched is not None and score == 1.0
        summary = get_dashboard_summary(db)
        assert summary.drafts_waiting == 1
        assert summary.total_bills == 2
        assert summary.suppliers_count == 1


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
