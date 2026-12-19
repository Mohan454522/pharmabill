"""Staff roles: "owner" or "staff". The first person set up (bootstrap) becomes the owner.

Revision ID: 20261219_0008
Revises: 20261214_0007
Create Date: 2026-12-19 22:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261219_0008"
down_revision = "20261214_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("staff") as batch_op:
        batch_op.add_column(sa.Column("role", sa.String(16), nullable=False, server_default="staff"))
    op.execute(
        "UPDATE staff SET role = 'owner' WHERE id = "
        "(SELECT id FROM staff ORDER BY created_at ASC, id ASC LIMIT 1)"
    )


def downgrade() -> None:
    with op.batch_alter_table("staff") as batch_op:
        batch_op.drop_column("role")
