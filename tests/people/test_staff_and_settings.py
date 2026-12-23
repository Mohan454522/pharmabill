"""Staff, shop settings and first-run setup."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.bills.models import Bill, BillRevision
from app.core.db import db_session
from app.main import create_app
from app.people.service import (
    create_staff,
    ensure_default_settings,
    get_setting,
    has_any_staff,
    list_active_staff,
)
from app.suppliers.service import create_supplier
from tests.helpers import confirmed_bill, owner_client


def test_first_run_staff_pick_and_home(isolated_env) -> None:
    app = create_app(run_startup_migrations=False)
    client = TestClient(app)

    # Health check
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    # Empty DB redirects / -> /bootstrap
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/bootstrap"

    # Bootstrap sets shop name, creates first staff, sets cookie, redirects to /
    r = client.post(
        "/bootstrap",
        data={"shop_name": "Sri Ganapathy Medicals", "staff_name": "Mohan"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["location"] == "/"

    # Start page loads cleanly with the shop name and the person menu
    home = client.get("/")
    assert home.status_code == 200
    assert "Sri Ganapathy Medicals" in home.text
    assert "Mohan" in home.text
    # The phone QR code, technical details and release notes live in Settings (owner only).
    settings_page = client.get("/settings").text
    assert "/qr.png" in settings_page and "App Version" in settings_page and "Server Started" in settings_page
    assert f"What changed in v{isolated_env.app_version}" in settings_page and "release-list" in settings_page

    pick = client.get("/staff/pick")
    assert pick.status_code == 200

    qr = client.get("/qr.png")
    assert qr.status_code == 200
    assert qr.headers["content-type"] == "image/png"
    assert qr.content.startswith(b"\x89PNG")

    # Fresh device (no cookie) redirects / -> /staff/pick
    fresh_client = TestClient(app)
    r_fresh = fresh_client.get("/", follow_redirects=False)
    assert r_fresh.status_code == 303
    assert r_fresh.headers["location"] == "/staff/pick"

    # A device with no name picked cannot add staff; the owner adds them in Settings.
    r_add = fresh_client.post("/staff/add", data={"staff_name": "Ramesh"}, follow_redirects=False)
    assert r_add.headers["location"] == "/staff/pick"
    r_add = client.post("/staff/add", data={"staff_name": "Ramesh"}, follow_redirects=False)
    assert r_add.headers["location"] == "/settings?staff_added=1&section=staff"
    pick = fresh_client.get("/staff/pick").text
    ramesh_id = pick.split('value="')[-1].split('"')[0]
    fresh_client.post("/staff/select", data={"staff_id": ramesh_id})
    home2 = fresh_client.get("/")
    assert home2.status_code == 200
    assert "Ramesh" in home2.text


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


def test_owner_can_change_the_defaults(isolated_env) -> None:
    client = owner_client()
    base = {"shop_name": "Shop", "default_credit_days": "30"}
    ok = client.post("/settings", data={**base, "payment_modes": " UPI, Cash ,PhonePe, UPI", "total_tolerance_rupees": "5"}, follow_redirects=False)
    assert ok.status_code == 303
    with db_session() as db:
        assert get_setting(db, "payment_modes") == ["UPI", "Cash", "PhonePe"]
    client.post("/settings", data={**base, "payment_modes": "UPI, Cash, PhonePe", "default_mode": "Cash"})  # the drop-down
    with db_session() as db:
        assert get_setting(db, "payment_modes") == ["Cash", "UPI", "PhonePe"]
    client.post("/settings", data={**base, "payment_modes": "UPI, Cash, PhonePe", "default_mode": "Cash"})  # typed in another order
    with db_session() as db:
        assert get_setting(db, "payment_modes") == ["UPI", "Cash", "PhonePe"]
        assert (get_setting(db, "total_tolerance_minor"), get_setting(db, "default_credit_days")) == (500, 30)
    assert '<option value="PhonePe"' in client.get("/payments/new").text
    for bad in ({"payment_modes": " , "}, {"total_tolerance_rupees": "-1"}, {"total_tolerance_rupees": "abc"}):
        assert client.post("/settings", data={**base, **bad}).status_code == 400
    client.post("/settings", data=base)  # not sent = not changed
    with db_session() as db:
        assert get_setting(db, "payment_modes") == ["UPI", "Cash", "PhonePe"]


def test_giving_suppliers_credit_days_moves_the_due_dates_nobody_typed(isolated_env) -> None:
    client = owner_client()
    with db_session() as db:
        sup = create_supplier(db, name="Zero Pharma", credit_days=0)
        auto = confirmed_bill(db, sup.id, "Z1", 1000, "2026-11-01")
        typed = confirmed_bill(db, sup.id, "Z2", 1000, "2026-11-01", due_date="2026-11-05")
        db.commit()
        ids = auto.id, typed.id
        assert auto.due_date == "2026-11-01"
    client.post("/settings", data={"shop_name": "Shop", "default_credit_days": "30"})
    assert "1 bill(s) have a new due date" in client.post("/settings/apply-credit-days").text
    with db_session() as db:
        assert [db.get(Bill, i).due_date for i in ids] == ["2026-12-01", "2026-11-05"]
        assert db.scalar(select(func.count()).select_from(BillRevision).where(BillRevision.bill_id == ids[0])) == 1
