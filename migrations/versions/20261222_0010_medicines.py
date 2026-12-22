"""The medicine list: names, the spellings that mean them, and every MRP seen. Bill lines keep what the photo said.

Only adds tables and one empty column; the app fills them from the confirmed bills at its next start.
The MRP rows name their bill without a foreign key on purpose: they stay when "Start fresh" removes the bills.

Revision ID: 20261222_0010
Revises: 20261219_0009
Create Date: 2026-12-22 15:00:00
"""

from __future__ import annotations

from alembic import op

revision = "20261222_0010"
down_revision = "20261219_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """CREATE TABLE medicines (
            id VARCHAR(26) NOT NULL,
            name VARCHAR(240) NOT NULL,
            hidden BOOLEAN DEFAULT 0 NOT NULL,
            created_at VARCHAR(32) NOT NULL,
            PRIMARY KEY (id)
        )"""
    )
    op.execute(
        """CREATE TABLE medicine_names (
            "key" VARCHAR(240) NOT NULL,
            medicine_id VARCHAR(26) NOT NULL,
            PRIMARY KEY ("key"),
            FOREIGN KEY(medicine_id) REFERENCES medicines (id)
        )"""
    )
    op.execute("CREATE INDEX ix_medicine_names_medicine_id ON medicine_names (medicine_id)")
    op.execute(
        """CREATE TABLE medicine_prices (
            id VARCHAR(26) NOT NULL,
            medicine_id VARCHAR(26) NOT NULL,
            mrp_minor INTEGER NOT NULL,
            seen_on VARCHAR(10) NOT NULL,
            bill_id VARCHAR(26) NOT NULL,
            PRIMARY KEY (id),
            FOREIGN KEY(medicine_id) REFERENCES medicines (id)
        )"""
    )
    op.execute("CREATE INDEX ix_medicine_prices_medicine_id ON medicine_prices (medicine_id)")
    op.execute("CREATE INDEX ix_medicine_prices_bill_id ON medicine_prices (bill_id)")
    op.execute("ALTER TABLE bill_lines ADD COLUMN read_name VARCHAR(240)")


def downgrade() -> None:
    op.execute("ALTER TABLE bill_lines DROP COLUMN read_name")
    op.execute("DROP TABLE medicine_prices")
    op.execute("DROP TABLE medicine_names")
    op.execute("DROP TABLE medicines")
