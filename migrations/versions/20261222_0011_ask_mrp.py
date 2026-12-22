"""A changed MRP waits for a yes before it enters the medicine list's history: yes, ask or no.

Revision ID: 20261222_0011
Revises: 20261222_0010
Create Date: 2026-12-22 17:00:00
"""

from __future__ import annotations

from alembic import op

revision = "20261222_0011"
down_revision = "20261222_0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE medicine_prices ADD COLUMN in_list VARCHAR(3) DEFAULT 'yes' NOT NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE medicine_prices DROP COLUMN in_list")
