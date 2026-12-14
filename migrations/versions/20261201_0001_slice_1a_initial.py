"""Initial Slice 1A schema.

Revision ID: 20261201_0001
Revises:
Create Date: 2026-12-01 18:14:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261201_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "staff",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )

    op.create_table(
        "settings",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("value_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("time", sa.String(length=32), nullable=False),
        sa.Column("staff_id", sa.String(length=26), nullable=True),
        sa.Column("device_label", sa.String(length=128), nullable=False),
        sa.Column("entity", sa.String(length=64), nullable=False),
        sa.Column("entity_id", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("before_json", sa.Text(), nullable=True),
        sa.Column("after_json", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["staff_id"], ["staff.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_logs_time", "audit_logs", ["time"])
    op.create_index("ix_audit_logs_staff_id", "audit_logs", ["staff_id"])
    op.create_index("ix_audit_logs_entity", "audit_logs", ["entity"])
    op.create_index("ix_audit_logs_entity_id", "audit_logs", ["entity_id"])

    op.create_table(
        "suppliers",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("gstin", sa.String(length=15), nullable=True),
        sa.Column("phone", sa.String(length=40), nullable=True),
        sa.Column("email", sa.String(length=120), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("licence_no", sa.String(length=120), nullable=True),
        sa.Column("credit_days", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("opening_balance_minor", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("opening_balance_date", sa.String(length=10), nullable=True),
        sa.Column("aliases_json", sa.Text(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_suppliers_name", "suppliers", ["name"])
    op.create_index("ix_suppliers_gstin", "suppliers", ["gstin"])

    op.create_table(
        "bills",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("supplier_id", sa.String(length=26), nullable=True),
        sa.Column("bill_no", sa.String(length=80), nullable=True),
        sa.Column("bill_no_normalised", sa.String(length=80), nullable=True),
        sa.Column("bill_date", sa.String(length=10), nullable=True),
        sa.Column("received_date", sa.String(length=10), nullable=True),
        sa.Column("due_date", sa.String(length=10), nullable=True),
        sa.Column("paper_file_no", sa.String(length=64), nullable=True),
        sa.Column("subtotal_minor", sa.Integer(), nullable=True),
        sa.Column("discount_minor", sa.Integer(), nullable=True),
        sa.Column("taxable_minor", sa.Integer(), nullable=True),
        sa.Column("tax_breakdown_json", sa.Text(), nullable=True),
        sa.Column("tax_total_minor", sa.Integer(), nullable=True),
        sa.Column("round_off_minor", sa.Integer(), nullable=True),
        sa.Column("total_minor", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default=sa.text("'draft'")),
        sa.Column("ocr_confidence", sa.Float(), nullable=True),
        sa.Column("ocr_raw_text", sa.Text(), nullable=True),
        sa.Column("user_touched_fields_json", sa.Text(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("is_duplicate_override", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("duplicate_override_reason", sa.Text(), nullable=True),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("entered_by", sa.String(length=26), nullable=True),
        sa.Column("confirmed_by", sa.String(length=26), nullable=True),
        sa.Column("confirmed_at", sa.String(length=32), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.String(length=32), nullable=False),
        sa.CheckConstraint("status IN ('draft', 'confirmed', 'void')", name="ck_bills_status"),
        sa.CheckConstraint(
            "status <> 'confirmed' OR ("
            "supplier_id IS NOT NULL AND "
            "bill_no IS NOT NULL AND "
            "bill_date IS NOT NULL AND "
            "total_minor IS NOT NULL AND "
            "total_minor >= 0"
            ")",
            name="ck_bills_confirmed_required",
        ),
        sa.ForeignKeyConstraint(["confirmed_by"], ["staff.id"]),
        sa.ForeignKeyConstraint(["entered_by"], ["staff.id"]),
        sa.ForeignKeyConstraint(["supplier_id"], ["suppliers.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_bills_supplier_id", "bills", ["supplier_id"])
    op.create_index("ix_bills_bill_no_normalised", "bills", ["bill_no_normalised"])
    op.create_index("ix_bills_bill_date", "bills", ["bill_date"])
    op.create_index("ix_bills_paper_file_no", "bills", ["paper_file_no"])
    op.create_index("ix_bills_status", "bills", ["status"])
    op.create_index(
        "ix_bills_business_key",
        "bills",
        ["supplier_id", "bill_no_normalised", "bill_date"],
        unique=True,
        sqlite_where=sa.text("status = 'confirmed' AND is_duplicate_override = 0"),
    )
    op.create_index(
        "ix_bills_request_id",
        "bills",
        ["request_id"],
        unique=True,
        sqlite_where=sa.text("request_id IS NOT NULL"),
    )

    op.create_table(
        "bill_revisions",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("bill_id", sa.String(length=26), nullable=False),
        sa.Column("revision_no", sa.Integer(), nullable=False),
        sa.Column("snapshot_json", sa.Text(), nullable=False),
        sa.Column("changed_by", sa.String(length=26), nullable=True),
        sa.Column("changed_at", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["bill_id"], ["bills.id"]),
        sa.ForeignKeyConstraint(["changed_by"], ["staff.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_bill_revisions_bill_id", "bill_revisions", ["bill_id"])

    op.create_table(
        "bill_lines",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("bill_id", sa.String(length=26), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("description", sa.String(length=240), nullable=True),
        sa.Column("pack_text", sa.String(length=64), nullable=True),
        sa.Column("hsn", sa.String(length=16), nullable=True),
        sa.Column("batch_no", sa.String(length=64), nullable=True),
        sa.Column("expiry_date", sa.String(length=10), nullable=True),
        sa.Column("expiry_raw", sa.String(length=32), nullable=True),
        sa.Column("qty", sa.Float(), nullable=True),
        sa.Column("free_qty", sa.Float(), nullable=True),
        sa.Column("unit", sa.String(length=32), nullable=True),
        sa.Column("mrp_minor", sa.Integer(), nullable=True),
        sa.Column("rate_minor", sa.Integer(), nullable=True),
        sa.Column("discount_pct_bps", sa.Integer(), nullable=True),
        sa.Column("tax_pct_bps", sa.Integer(), nullable=True),
        sa.Column("amount_minor", sa.Integer(), nullable=True),
        sa.Column("parse_confidence", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(["bill_id"], ["bills.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_bill_lines_bill_id", "bill_lines", ["bill_id"])

    op.create_table(
        "documents",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("bill_id", sa.String(length=26), nullable=True),
        sa.Column("page_no", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("storage_path", sa.String(length=512), nullable=False),
        sa.Column("preview_path", sa.String(length=512), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("mime", sa.String(length=64), nullable=False),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("rotation_deg", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("source_channel", sa.String(length=32), nullable=False),
        sa.Column("device_label", sa.String(length=128), nullable=True),
        sa.Column("is_original", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("derived_from_doc_id", sa.String(length=26), nullable=True),
        sa.Column("deleted_at", sa.String(length=32), nullable=True),
        sa.Column("created_by", sa.String(length=26), nullable=True),
        sa.Column("created_at", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(["bill_id"], ["bills.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["staff.id"]),
        sa.ForeignKeyConstraint(["derived_from_doc_id"], ["documents.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_documents_bill_id", "documents", ["bill_id"])
    op.create_index("ix_documents_sha256", "documents", ["sha256"])

    op.create_table(
        "ocr_jobs",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("bill_id", sa.String(length=26), nullable=False),
        sa.Column("document_id", sa.String(length=26), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default=sa.text("'queued'")),
        sa.Column("engine", sa.String(length=64), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("raw_text", sa.Text(), nullable=True),
        sa.Column("result_json", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.String(length=32), nullable=True),
        sa.Column("finished_at", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.String(length=32), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'done', 'failed')", name="ck_ocr_jobs_status"
        ),
        sa.ForeignKeyConstraint(["bill_id"], ["bills.id"]),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ocr_jobs_bill_id", "ocr_jobs", ["bill_id"])
    op.create_index("ix_ocr_jobs_document_id", "ocr_jobs", ["document_id"])
    op.create_index("ix_ocr_jobs_status", "ocr_jobs", ["status"])


def downgrade() -> None:
    op.drop_table("ocr_jobs")
    op.drop_table("documents")
    op.drop_table("bill_lines")
    op.drop_table("bill_revisions")
    op.drop_table("bills")
    op.drop_table("suppliers")
    op.drop_table("audit_logs")
    op.drop_table("settings")
    op.drop_table("staff")
