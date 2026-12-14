"""Add Slice 2 Supplier Ledger tables: payments, payment_allocations, credit_notes, credit_note_allocations.

Revision ID: 20261204_0004
Revises: 20261204_0003
Create Date: 2026-12-04 09:35:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261204_0004"
down_revision = "20261204_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "payments",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("supplier_id", sa.String(length=26), nullable=False),
        sa.Column("payment_date", sa.String(length=10), nullable=False),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("mode", sa.String(length=40), nullable=False),
        sa.Column("reference", sa.String(length=120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("entered_by", sa.String(length=26), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.String(length=32), nullable=False),
        sa.CheckConstraint("amount_minor > 0", name="ck_payments_positive"),
        sa.ForeignKeyConstraint(["supplier_id"], ["suppliers.id"]),
        sa.ForeignKeyConstraint(["entered_by"], ["staff.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_payments_supplier_id", "payments", ["supplier_id"])
    op.create_index("ix_payments_payment_date", "payments", ["payment_date"])
    op.create_index(
        "ix_payments_request_id",
        "payments",
        ["request_id"],
        unique=True,
        sqlite_where=sa.text("request_id IS NOT NULL"),
    )

    op.create_table(
        "payment_allocations",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("payment_id", sa.String(length=26), nullable=False),
        sa.Column("bill_id", sa.String(length=26), nullable=True),
        sa.Column("target", sa.String(length=16), nullable=False),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.CheckConstraint("target IN ('bill', 'opening', 'on_account')", name="ck_pay_alloc_target"),
        sa.CheckConstraint("amount_minor > 0", name="ck_pay_alloc_positive"),
        sa.CheckConstraint("target <> 'bill' OR bill_id IS NOT NULL", name="ck_pay_alloc_bill_req"),
        sa.ForeignKeyConstraint(["payment_id"], ["payments.id"]),
        sa.ForeignKeyConstraint(["bill_id"], ["bills.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_payment_allocations_payment_id", "payment_allocations", ["payment_id"])
    op.create_index("ix_payment_allocations_bill_id", "payment_allocations", ["bill_id"])

    op.create_table(
        "credit_notes",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("supplier_id", sa.String(length=26), nullable=False),
        sa.Column("date", sa.String(length=10), nullable=False),
        sa.Column("number", sa.String(length=80), nullable=True),
        sa.Column("kind", sa.String(length=24), nullable=False, server_default=sa.text("'credit_note'")),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default=sa.text("'confirmed'")),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("entered_by", sa.String(length=26), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.String(length=32), nullable=False),
        sa.CheckConstraint("kind IN ('credit_note', 'expiry_return')", name="ck_credit_notes_kind"),
        sa.CheckConstraint("status IN ('draft', 'confirmed', 'void')", name="ck_credit_notes_status"),
        sa.CheckConstraint("amount_minor > 0", name="ck_credit_notes_positive"),
        sa.ForeignKeyConstraint(["supplier_id"], ["suppliers.id"]),
        sa.ForeignKeyConstraint(["entered_by"], ["staff.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_credit_notes_supplier_id", "credit_notes", ["supplier_id"])
    op.create_index("ix_credit_notes_date", "credit_notes", ["date"])
    op.create_index("ix_credit_notes_status", "credit_notes", ["status"])
    op.create_index(
        "ix_credit_notes_request_id",
        "credit_notes",
        ["request_id"],
        unique=True,
        sqlite_where=sa.text("request_id IS NOT NULL"),
    )

    op.create_table(
        "credit_note_allocations",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("credit_note_id", sa.String(length=26), nullable=False),
        sa.Column("bill_id", sa.String(length=26), nullable=True),
        sa.Column("target", sa.String(length=16), nullable=False),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.CheckConstraint("target IN ('bill', 'opening', 'on_account')", name="ck_cn_alloc_target"),
        sa.CheckConstraint("amount_minor > 0", name="ck_cn_alloc_positive"),
        sa.CheckConstraint("target <> 'bill' OR bill_id IS NOT NULL", name="ck_cn_alloc_bill_req"),
        sa.ForeignKeyConstraint(["credit_note_id"], ["credit_notes.id"]),
        sa.ForeignKeyConstraint(["bill_id"], ["bills.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_credit_note_allocations_credit_note_id", "credit_note_allocations", ["credit_note_id"])
    op.create_index("ix_credit_note_allocations_bill_id", "credit_note_allocations", ["bill_id"])


def downgrade() -> None:
    op.drop_table("credit_note_allocations")
    op.drop_table("credit_notes")
    op.drop_table("payment_allocations")
    op.drop_table("payments")
