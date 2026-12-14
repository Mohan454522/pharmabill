"""Payment void, user-edited bill lines, batch number index, punctuation-free bill numbers.

Revision ID: 20261209_0006
Revises: 20261204_0005
Create Date: 2026-12-09 23:00:00
"""

from __future__ import annotations

import re

import sqlalchemy as sa
from alembic import op

revision = "20261209_0006"
down_revision = "20261204_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("payments") as batch:
        batch.add_column(sa.Column("status", sa.String(16), nullable=False, server_default="confirmed"))
        batch.add_column(sa.Column("void_reason", sa.Text(), nullable=True))
        batch.add_column(sa.Column("voided_at", sa.String(32), nullable=True))
        batch.add_column(sa.Column("voided_by", sa.String(26), nullable=True))
    with op.batch_alter_table("bill_lines") as batch:
        batch.add_column(sa.Column("is_user_edited", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index("ix_bill_lines_batch_no", "bill_lines", ["batch_no"])

    # Bill numbers now ignore spaces and punctuation ("INV/12" == "INV-12" == "INV 12"),
    # the same rule the OCR grouping already used.
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, bill_no FROM bills WHERE bill_no IS NOT NULL")).fetchall()
    for bill_id, bill_no in rows:
        norm = re.sub(r"[^A-Z0-9]", "", bill_no.upper()) or None
        conn.execute(sa.text("UPDATE bills SET bill_no_normalised = :n WHERE id = :i"), {"n": norm, "i": bill_id})


def downgrade() -> None:
    op.drop_index("ix_bill_lines_batch_no", table_name="bill_lines")
    with op.batch_alter_table("bill_lines") as batch:
        batch.drop_column("is_user_edited")
    with op.batch_alter_table("payments") as batch:
        batch.drop_column("voided_by")
        batch.drop_column("voided_at")
        batch.drop_column("void_reason")
        batch.drop_column("status")
