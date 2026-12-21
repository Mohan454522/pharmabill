"""Supplier master record."""

from __future__ import annotations

from sqlalchemy import Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_id, utc_now_iso


class Supplier(Base):
    """Wholesale supplier master record."""

    __tablename__ = "suppliers"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    gstin: Mapped[str | None] = mapped_column(String(15), nullable=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    email: Mapped[str | None] = mapped_column(String(120), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    licence_no: Mapped[str | None] = mapped_column(String(120), nullable=True)
    credit_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    opening_balance_minor: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    opening_balance_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    aliases_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)
