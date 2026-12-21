"""Store a due date on every confirmed bill that has none: bill date + the supplier's credit days.

Until now the due date of such bills was worked out from the supplier's current credit days, so
changing them moved old bills' due dates. Confirm and Edit now store it; this fills the bills
confirmed before. Data only: fills empty due dates, never changes a typed one, deletes nothing,
and running it again changes nothing.

Revision ID: 20261219_0009
Revises: 20261219_0008
Create Date: 2026-12-19 23:00:00
"""

from __future__ import annotations

from alembic import op

revision = "20261219_0009"
down_revision = "20261219_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE bills SET due_date = date(bill_date, '+' || "
        "(SELECT MAX(credit_days, 0) FROM suppliers WHERE suppliers.id = bills.supplier_id) || ' days') "
        "WHERE status = 'confirmed' AND due_date IS NULL AND bill_date IS NOT NULL"
    )


def downgrade() -> None:
    # Kept on purpose: the filled dates are the ones the screens showed, and a typed date
    # cannot be told apart from a filled one.
    pass
