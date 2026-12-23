"""Small builders shared by tests (the database comes from the isolated_env fixture in conftest.py)."""

from __future__ import annotations

import io

from fastapi.testclient import TestClient
from PIL import Image

from app.bills.service import BillUpdateInput, confirm_bill, create_draft_bill
from app.core.db import db_session
from app.main import create_app
from app.payments.settlement import get_bill_settlement_map, get_supplier_balance_summary
from app.people.models import STAFF_MENUS
from app.people.service import create_staff
from app.suppliers.service import create_supplier

SHOP = {"shop_name": "Sri Ganapathy Medicals", "staff_name": "Mohan"}


def bootstrap(client: TestClient) -> None:
    """First-run setup: the shop and its owner (this device is then the owner's)."""
    assert client.post("/bootstrap", data=SHOP, follow_redirects=False).status_code == 303


def owner_client() -> TestClient:
    client = TestClient(create_app(run_startup_migrations=False))
    bootstrap(client)
    return client


def staff_device(owner: TestClient, name: str = "Ramesh", menus: str = STAFF_MENUS) -> TestClient:
    """A second device where a (non-owner) staff member is picked."""
    with db_session() as db:
        person = create_staff(db, name=name)
        person.menus, staff_id = menus, person.id
        db.commit()
    phone = TestClient(owner.app)
    phone.post("/staff/select", data={"staff_id": staff_id})
    return phone


def set_pin(owner: TestClient, *, staff_money: bool) -> None:
    data = {"shop_name": SHOP["shop_name"], "default_credit_days": "21", "new_pin": "4821", "new_pin_again": "4821"}
    assert owner.post("/settings", data=data, follow_redirects=False).status_code == 303
    # The staff-money switch is shown (and saved) once a PIN exists.
    data = {"shop_name": SHOP["shop_name"], "default_credit_days": "21"}
    if staff_money:
        data["pin_for_staff_money"] = "true"
    assert owner.post("/settings", data=data, follow_redirects=False).status_code == 303


def draft(supplier_name: str = "Subam Pharma") -> tuple[str, str, int]:
    """A supplier and an empty draft bill: (supplier_id, bill_id, bill_version)."""
    with db_session() as db:
        sup = create_supplier(db, name=supplier_name, gstin=None)
        bill = create_draft_bill(db)
        db.commit()
        return sup.id, bill.id, bill.version


def confirm_form(sup_id, version, request_id, *, line_ids=("new",), descs=("GUTLYTE GS POWDER",)) -> dict:
    """What the bill page sends on Confirm, with one line per desc."""
    return {
        "supplier_id": sup_id, "bill_no": "A003753", "bill_date": "2026-11-11", "total_rupees": "3,369.00",
        "expected_version": str(version), "request_id": request_id,
        "line_id": list(line_ids), "line_desc": list(descs), "line_batch": ["GUT1002"] * len(descs),
        "line_exp": ["5/28"] * len(descs), "line_mrp": ["33.00"] * len(descs), "line_rate": [""] * len(descs),
        "line_qty": ["1"] * len(descs),
    }


def confirmed_bill(db, supplier_id: str, bill_no: str, total_minor: int, bill_date: str = "2026-11-15", **extra):
    bill = create_draft_bill(db)
    confirm_bill(db, bill_id=bill.id, form_data=BillUpdateInput(
        supplier_id=supplier_id, bill_no=bill_no, bill_date=bill_date, total_minor=total_minor, **extra))
    return bill


def assert_supplier_invariant(db, supplier_id: str) -> None:
    """The balance two ways, to the paisa: from the totals, and from what is still open."""
    summary = get_supplier_balance_summary(db, supplier_id)
    bill_pending_sum = sum(st.pending_minor for st in get_bill_settlement_map(db, supplier_id=supplier_id).values())
    assert summary.pending_minor == (
        summary.opening_balance_minor + summary.billed_minor - summary.paid_minor - summary.credit_notes_minor
    )
    assert summary.pending_minor == summary.opening_pending_minor + bill_pending_sum - summary.on_account_minor


def png(color: tuple[int, int, int] = (200, 10, 10)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), color).save(buf, format="PNG")
    return buf.getvalue()
