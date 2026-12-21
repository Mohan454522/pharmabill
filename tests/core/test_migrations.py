"""Migrations: the due-date backfill on top of the baseline."""

from __future__ import annotations

from app.bills.service import create_draft_bill
from app.core.db import db_session
from tests.helpers import confirmed_bill


def test_migration_backfills_due_dates_of_confirmed_bills_only_once(isolated_env) -> None:
    from alembic import command
    from alembic.config import Config

    from app.suppliers.service import create_supplier

    with db_session() as db:
        sup = create_supplier(db, name="Old Co", gstin=None, credit_days=21)
        old = confirmed_bill(db, sup.id, "O-1", 1000, bill_date="2026-10-01")
        typed = confirmed_bill(db, sup.id, "O-2", 1000, bill_date="2026-10-01", due_date="2026-10-05")
        draft = create_draft_bill(db)
        draft.supplier_id, draft.bill_date = sup.id, "2026-10-01"
        old.due_date = None  # as saved before due dates were stored
        db.commit()
        old_id, typed_id, draft_id = old.id, typed.id, draft.id

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{isolated_env.db_path.as_posix()}")
    command.downgrade(cfg, "20261219_0008")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "20261219_0008")
    command.upgrade(cfg, "head")  # running twice changes nothing more

    from app.bills.models import Bill

    with db_session() as db:
        assert db.get(Bill, old_id).due_date == "2026-10-22"
        assert db.get(Bill, typed_id).due_date == "2026-10-05"
        assert db.get(Bill, draft_id).due_date is None
