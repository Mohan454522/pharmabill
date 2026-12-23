"""Which menus each staff member sees; the bank is the owner's until ticked.

Revision ID: 20261223_0014
Revises: 20261222_0013
Create Date: 2026-12-23 12:00:00
"""

from __future__ import annotations

from alembic import op

revision = "20261223_0014"
down_revision = "20261222_0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE staff ADD COLUMN menus VARCHAR(100) NOT NULL DEFAULT 'bills,medicines,suppliers,payments'")


def downgrade() -> None:
    op.execute("ALTER TABLE staff DROP COLUMN menus")
