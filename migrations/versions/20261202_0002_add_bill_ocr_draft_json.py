"""Add ocr_draft_json to bills for real-use draft vs confirmed accuracy tracking.

Revision ID: 20261202_0002
Revises: 20261201_0001
Create Date: 2026-12-02 07:45:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261202_0002"
down_revision = "20261201_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bills", sa.Column("ocr_draft_json", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("bills", "ocr_draft_json")
