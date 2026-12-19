"""Integration tests for Phase 0 bootstrap, staff picker, QR code, and Start page."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


def test_phase0_bootstrap_staff_pick_and_start(isolated_env) -> None:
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

    # Start page loads cleanly with staff badge, version, hover release notes, server start time, and LAN QR code
    home = client.get("/")
    assert home.status_code == 200
    assert "Sri Ganapathy Medicals" in home.text
    assert "Mohan" in home.text
    assert f"v{isolated_env.app_version}" in home.text
    assert "version-pill" in home.text
    assert "version-card-list" in home.text
    assert f"What changed in v{isolated_env.app_version}" in home.text
    # The phone QR code and technical details live in Settings (owner only).
    settings_page = client.get("/settings").text
    assert "/qr.png" in settings_page and "App Version" in settings_page and "Server Started" in settings_page

    # Unauthenticated staff picker page also shows top-corner version hover card
    pick = client.get("/staff/pick")
    assert pick.status_code == 200
    assert f"What changed in v{isolated_env.app_version}" in pick.text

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
    assert r_add.headers["location"] == "/settings?staff_added=1"
    pick = fresh_client.get("/staff/pick").text
    ramesh_id = pick.split('value="')[-1].split('"')[0]
    fresh_client.post("/staff/select", data={"staff_id": ramesh_id})
    home2 = fresh_client.get("/")
    assert home2.status_code == 200
    assert "Ramesh" in home2.text
