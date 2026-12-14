"""Add Slice 1C Smart batch tables, Document page_role/copy_label/capture_ts_ms, and OcrJob batch_id.

Revision ID: 20261204_0003
Revises: 20261202_0002
Create Date: 2026-12-04 08:25:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261204_0003"
down_revision = "20261202_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "smart_batches",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default=sa.text("'reading'")),
        sa.Column("paper_file_no", sa.String(length=64), nullable=True),
        sa.Column("suggested_json", sa.Text(), nullable=True),
        sa.Column("final_json", sa.Text(), nullable=True),
        sa.Column("created_bill_ids_json", sa.Text(), nullable=True),
        sa.Column("edits_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("edit_types_json", sa.Text(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("created_by", sa.String(length=26), nullable=True),
        sa.Column("device_label", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.String(length=32), nullable=False),
        sa.CheckConstraint("status IN ('reading', 'review', 'created')", name="ck_smart_batches_status"),
        sa.ForeignKeyConstraint(["created_by"], ["staff.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_smart_batches_status", "smart_batches", ["status"])

    op.create_table(
        "smart_batch_items",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("batch_id", sa.String(length=26), nullable=False),
        sa.Column("document_id", sa.String(length=26), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False, server_default=sa.text("''")),
        sa.Column("selection_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_modified_ms", sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(["batch_id"], ["smart_batches.id"]),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_smart_batch_items_batch_id", "smart_batch_items", ["batch_id"])
    op.create_index("ix_smart_batch_items_document_id", "smart_batch_items", ["document_id"])

    op.create_table(
        "grouping_logs",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("batch_id", sa.String(length=26), nullable=False),
        sa.Column("suggested_json", sa.Text(), nullable=False),
        sa.Column("final_json", sa.Text(), nullable=False),
        sa.Column("edits_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("edit_types_json", sa.Text(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("created_at", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(["batch_id"], ["smart_batches.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_grouping_logs_batch_id", "grouping_logs", ["batch_id"])

    op.add_column("documents", sa.Column("page_role", sa.String(length=32), nullable=True))
    op.add_column("documents", sa.Column("copy_label", sa.String(length=24), nullable=True))
    op.add_column("documents", sa.Column("capture_ts_ms", sa.BigInteger(), nullable=True))

    with op.batch_alter_table("ocr_jobs") as batch_op:
        batch_op.alter_column("bill_id", existing_type=sa.String(length=26), nullable=True)
        batch_op.add_column(sa.Column("batch_id", sa.String(length=26), nullable=True))
        batch_op.create_index("ix_ocr_jobs_batch_id", ["batch_id"])
        batch_op.create_foreign_key("fk_ocr_jobs_batch_id", "smart_batches", ["batch_id"], ["id"])


def downgrade() -> None:
    with op.batch_alter_table("ocr_jobs") as batch_op:
        batch_op.drop_constraint("fk_ocr_jobs_batch_id", type_="foreignkey")
        batch_op.drop_index("ix_ocr_jobs_batch_id")
        batch_op.drop_column("batch_id")
        batch_op.alter_column("bill_id", existing_type=sa.String(length=26), nullable=False)

    op.drop_column("documents", "capture_ts_ms")
    op.drop_column("documents", "copy_label")
    op.drop_column("documents", "page_role")
    op.drop_table("grouping_logs")
    op.drop_table("smart_batch_items")
    op.drop_table("smart_batches")
