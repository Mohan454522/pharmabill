"""Immutable audit logging model and helper."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.db import Base
from app.core.ids import new_id, utc_now_iso


class AuditLog(Base):
    """Append-only audit trail recording every user-initiated state change."""

    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    time: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso, index=True)
    staff_id: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("staff.id"), nullable=True, index=True
    )
    device_label: Mapped[str] = mapped_column(String(128), nullable=False, default="unknown")
    entity: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    before_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    after_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)


def record_audit(
    db: Session,
    *,
    action: str,
    entity: str,
    entity_id: str,
    staff_id: str | None = None,
    device_label: str = "unknown",
    before: Any = None,
    after: Any = None,
    reason: str | None = None,
) -> AuditLog:
    """Append an AuditLog row inside the caller's database transaction."""
    entry = AuditLog(
        id=new_id(),
        time=utc_now_iso(),
        staff_id=staff_id,
        device_label=device_label[:128] if device_label else "unknown",
        entity=entity,
        entity_id=entity_id,
        action=action,
        before_json=json.dumps(before, ensure_ascii=False) if before is not None else None,
        after_json=json.dumps(after, ensure_ascii=False) if after is not None else None,
        reason=reason,
    )
    db.add(entry)
    return entry
