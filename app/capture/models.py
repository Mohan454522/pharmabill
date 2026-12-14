"""SQLAlchemy models for uploaded bill pages."""

from __future__ import annotations

from sqlalchemy import BigInteger, Boolean, CheckConstraint, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_id, utc_now_iso


class Document(Base):
    """An uploaded original bill page (photo or PDF) and its preview path."""

    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    bill_id: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("bills.id"), nullable=True, index=True
    )
    page_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    storage_path: Mapped[str] = mapped_column(String(512), nullable=False)
    preview_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    mime: Mapped[str] = mapped_column(String(64), nullable=False)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rotation_deg: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    page_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    copy_label: Mapped[str | None] = mapped_column(String(24), nullable=True)
    capture_ts_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    source_channel: Mapped[str] = mapped_column(String(32), nullable=False, default="file_upload")
    device_label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    is_original: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    derived_from_doc_id: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("documents.id"), nullable=True
    )
    deleted_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_by: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("staff.id"), nullable=True
    )
    created_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)


class SmartBatch(Base):
    """Multi-file Smart batch upload state prior to confirming draft bills."""

    __tablename__ = "smart_batches"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="reading", index=True)
    paper_file_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    suggested_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    final_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_bill_ids_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    edits_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    edit_types_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_by: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("staff.id"), nullable=True
    )
    device_label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)

    __table_args__ = (
        CheckConstraint("status IN ('reading', 'review', 'created')", name="ck_smart_batches_status"),
    )


class SmartBatchItem(Base):
    """Links uploaded Document items cleanly to a SmartBatch with capture/selection metadata."""

    __tablename__ = "smart_batch_items"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    batch_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("smart_batches.id"), nullable=False, index=True
    )
    document_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("documents.id"), nullable=False, index=True
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    selection_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_modified_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class GroupingLog(Base):
    """Audit log recording Smart batch initial suggestions vs confirmed manual edits (FR-CAP-20)."""

    __tablename__ = "grouping_logs"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    batch_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("smart_batches.id"), nullable=False, index=True
    )
    suggested_json: Mapped[str] = mapped_column(Text, nullable=False)
    final_json: Mapped[str] = mapped_column(Text, nullable=False)
    edits_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    edit_types_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)
