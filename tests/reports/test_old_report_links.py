"""Old /reports?report=... bookmarks land on the page that shows that report now."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("/reports?report=bank&bank_account_id=A1&period=month&q=x", "/bank?account_id=A1&period=month"),
        ("/reports?report=bank&date_from=2026-12-01&date_to=2026-12-05", "/bank?date_from=2026-12-01&date_to=2026-12-05"),
        ("/reports?report=payments&period=week&supplier_id=S1", "/payments?report=payments&period=week&supplier_id=S1"),
        ("/reports?report=credit_notes", "/payments?report=credit_notes"),
        ("/reports?report=bills&preset=fy", "/gst?report=bills&preset=fy"),
        ("/reports?report=dues", "/dues?report=dues"),
        ("/reports?report=summary&period=month", "/"),
        ("/reports", "/"),
    ],
)
def test_old_report_links_redirect(old: str, new: str) -> None:
    client = TestClient(create_app(run_startup_migrations=False))
    resp = client.get(old, follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == new
