"""The price history also keeps the buying rate, for the data set file.

Revision ID: 20261222_0013
Revises: 20261222_0012
Create Date: 2026-12-22 21:00:00
"""

from __future__ import annotations

from alembic import op

revision = "20261222_0013"
down_revision = "20261222_0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE medicine_prices ADD COLUMN rate_minor INTEGER")  # fill_medicine_list fills it at the next start


def downgrade() -> None:
    op.execute("ALTER TABLE medicine_prices DROP COLUMN rate_minor")
