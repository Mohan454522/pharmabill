"""Shop bank accounts and their passbook entries."""

from __future__ import annotations

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_id, utc_now_iso


class BankAccount(Base):
    """Shop bank account (e.g., Bank of Baroda Current A/c) tracked from Slice 2B."""

    __tablename__ = "bank_accounts"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    bank_name: Mapped[str] = mapped_column(String(120), nullable=False, default="Bank of Baroda")
    account_number: Mapped[str | None] = mapped_column(String(40), nullable=True)
    ifsc: Mapped[str | None] = mapped_column(String(20), nullable=True)
    opening_balance_minor: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    opening_balance_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)


class BankTransaction(Base):
    """Bank passbook entry (deposits, withdrawals, +/- adjustments, linked supplier outflows)."""

    __tablename__ = "bank_transactions"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    bank_account_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("bank_accounts.id"), nullable=False, index=True
    )
    tx_date: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    signed_amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    payment_id: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("payments.id"), nullable=True, index=True
    )
    document_id: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("documents.id"), nullable=True, index=True
    )
    reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="confirmed", index=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entered_by: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("staff.id"), nullable=True
    )
    created_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)

    __table_args__ = (
        CheckConstraint(
            "kind IN ('deposit', 'withdrawal', 'adjustment', 'supplier_payment', 'supplier_refund')",
            name="ck_bank_tx_kind",
        ),
        CheckConstraint("signed_amount_minor <> 0", name="ck_bank_tx_nonzero"),
        CheckConstraint("status IN ('confirmed', 'void')", name="ck_bank_tx_status"),
        Index(
            "ix_bank_transactions_request_id",
            "request_id",
            unique=True,
            sqlite_where=text("request_id IS NOT NULL"),
        ),
    )
