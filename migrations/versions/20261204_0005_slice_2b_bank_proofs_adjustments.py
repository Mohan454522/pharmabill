"""Add bank_accounts, bank_transactions, advance_allocations, and Payment adjustment/bank/proof fields.

Revision ID: 20261204_0005
Revises: 20261204_0004
Create Date: 2026-12-04 12:55:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261204_0005"
down_revision = "20261204_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "bank_accounts",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("bank_name", sa.String(length=120), nullable=False, server_default=sa.text("'Bank of Baroda'")),
        sa.Column("account_number", sa.String(length=40), nullable=True),
        sa.Column("ifsc", sa.String(length=20), nullable=True),
        sa.Column("opening_balance_minor", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("opening_balance_date", sa.String(length=10), nullable=True),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    with op.batch_alter_table("payments") as batch_op:
        batch_op.add_column(sa.Column("adjustment_minor", sa.Integer(), nullable=False, server_default=sa.text("0")))
        batch_op.add_column(sa.Column("bank_account_id", sa.String(length=26), nullable=True))
        batch_op.add_column(sa.Column("document_id", sa.String(length=26), nullable=True))
        batch_op.create_index("ix_payments_bank_account_id", ["bank_account_id"])
        batch_op.create_index("ix_payments_document_id", ["document_id"])
        batch_op.create_foreign_key("fk_payments_bank_account_id", "bank_accounts", ["bank_account_id"], ["id"])
        batch_op.create_foreign_key("fk_payments_document_id", "documents", ["document_id"], ["id"])

    op.create_table(
        "bank_transactions",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("bank_account_id", sa.String(length=26), nullable=False),
        sa.Column("tx_date", sa.String(length=10), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("signed_amount_minor", sa.Integer(), nullable=False),
        sa.Column("payment_id", sa.String(length=26), nullable=True),
        sa.Column("document_id", sa.String(length=26), nullable=True),
        sa.Column("reference", sa.String(length=120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default=sa.text("'confirmed'")),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("entered_by", sa.String(length=26), nullable=True),
        sa.Column("created_at", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.String(length=32), nullable=False),
        sa.CheckConstraint(
            "kind IN ('deposit', 'withdrawal', 'adjustment', 'supplier_payment', 'supplier_refund')",
            name="ck_bank_tx_kind",
        ),
        sa.CheckConstraint("signed_amount_minor <> 0", name="ck_bank_tx_nonzero"),
        sa.CheckConstraint("status IN ('confirmed', 'void')", name="ck_bank_tx_status"),
        sa.ForeignKeyConstraint(["bank_account_id"], ["bank_accounts.id"]),
        sa.ForeignKeyConstraint(["payment_id"], ["payments.id"]),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
        sa.ForeignKeyConstraint(["entered_by"], ["staff.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_bank_transactions_bank_account_id", "bank_transactions", ["bank_account_id"])
    op.create_index("ix_bank_transactions_tx_date", "bank_transactions", ["tx_date"])
    op.create_index("ix_bank_transactions_payment_id", "bank_transactions", ["payment_id"])
    op.create_index("ix_bank_transactions_document_id", "bank_transactions", ["document_id"])
    op.create_index("ix_bank_transactions_status", "bank_transactions", ["status"])
    op.create_index(
        "ix_bank_transactions_request_id",
        "bank_transactions",
        ["request_id"],
        unique=True,
        sqlite_where=sa.text("request_id IS NOT NULL"),
    )

    op.create_table(
        "advance_allocations",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("supplier_id", sa.String(length=26), nullable=False),
        sa.Column("bill_id", sa.String(length=26), nullable=False),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(length=26), nullable=True),
        sa.Column("created_at", sa.String(length=32), nullable=False),
        sa.CheckConstraint("amount_minor > 0", name="ck_adv_alloc_positive"),
        sa.ForeignKeyConstraint(["supplier_id"], ["suppliers.id"]),
        sa.ForeignKeyConstraint(["bill_id"], ["bills.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["staff.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_advance_allocations_supplier_id", "advance_allocations", ["supplier_id"])
    op.create_index("ix_advance_allocations_bill_id", "advance_allocations", ["bill_id"])


def downgrade() -> None:
    op.drop_table("advance_allocations")
    op.drop_table("bank_transactions")
    with op.batch_alter_table("payments") as batch_op:
        batch_op.drop_constraint("fk_payments_document_id", type_="foreignkey")
        batch_op.drop_constraint("fk_payments_bank_account_id", type_="foreignkey")
        batch_op.drop_index("ix_payments_document_id")
        batch_op.drop_index("ix_payments_bank_account_id")
        batch_op.drop_column("document_id")
        batch_op.drop_column("bank_account_id")
        batch_op.drop_column("adjustment_minor")
    op.drop_table("bank_accounts")
