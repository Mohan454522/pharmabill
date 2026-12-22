"""The medicine list says which MRP is current; bill lines remember that staff changed the name.

Revision ID: 20261222_0012
Revises: 20261222_0011
Create Date: 2026-12-22 19:00:00
"""

from __future__ import annotations

from alembic import op

revision = "20261222_0012"
down_revision = "20261222_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE medicines ADD COLUMN mrp_minor INTEGER")
    op.execute(
        """UPDATE medicines SET mrp_minor = (
            SELECT p.mrp_minor FROM medicine_prices p WHERE p.medicine_id = medicines.id AND p.in_list = 'yes'
            GROUP BY p.mrp_minor ORDER BY min(p.seen_on) DESC, min(p.id) DESC LIMIT 1)"""
    )
    op.execute("ALTER TABLE bill_lines ADD COLUMN name_changed BOOLEAN DEFAULT 0 NOT NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE bill_lines DROP COLUMN name_changed")
    op.execute("ALTER TABLE medicines DROP COLUMN mrp_minor")
