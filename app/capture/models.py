"""SQLAlchemy models for uploaded bill pages."""

from __future__ import annotations

from sqlalchemy import BigInteger, Boolean, ForeignKey, Integer, String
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
