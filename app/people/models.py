"""People and shop settings: who uses the app (Staff) and key/value Settings."""

from __future__ import annotations

from sqlalchemy import Boolean, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_id, utc_now_iso


MENUS = ("bills", "medicines", "suppliers", "payments", "bank")  # Home is always there
STAFF_MENUS = "bills,medicines,suppliers,payments"  # what a new staff member sees: the bank is the owner's


class Staff(Base):
    """Staff member names used for accountability. role: "owner" (one person, guarded by the shop PIN) or "staff"."""

    __tablename__ = "staff"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="staff", server_default="staff")
    menus: Mapped[str] = mapped_column(String(100), nullable=False, default=STAFF_MENUS, server_default=STAFF_MENUS)
    created_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)

    @property
    def is_owner(self) -> bool:
        return self.role == "owner"

    @property
    def menu_set(self) -> frozenset[str]:
        """The menus this person sees; the owner sees all."""
        return frozenset(MENUS if self.is_owner else self.menus.split(","))


class Setting(Base):
    """Install-wide key/value JSON configuration."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)
