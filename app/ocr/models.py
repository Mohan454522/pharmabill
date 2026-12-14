"""SQLAlchemy models for persistent OCR jobs."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_id, utc_now_iso


class OcrJob(Base):
    """Per-document OCR job persisted in SQLite so jobs survive restarts."""

    __tablename__ = "ocr_jobs"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    bill_id: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("bills.id"), nullable=True, index=True
    )
    batch_id: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("smart_batches.id"), nullable=True, index=True
    )
    document_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("documents.id"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued", index=True)
    engine: Mapped[str | None] = mapped_column(String(64), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    finished_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)

    __table_args__ = (
        CheckConstraint("status IN ('queued', 'running', 'done', 'failed')", name="ck_ocr_jobs_status"),
    )
