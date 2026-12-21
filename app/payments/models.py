"""Money that settles bills: payments, credit notes and where each rupee went (allocations)."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_id, utc_now_iso


class Payment(Base):
    """Supplier payment recorded in Slice 2 with retry-safe idempotency, adjustment, bank link & proof."""

    __tablename__ = "payments"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    supplier_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("suppliers.id"), nullable=False, index=True
    )
    payment_date: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    adjustment_minor: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    mode: Mapped[str] = mapped_column(String(40), nullable=False)
    bank_account_id: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("bank_accounts.id"), nullable=True, index=True
    )
    document_id: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("documents.id"), nullable=True, index=True
    )
    reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entered_by: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("staff.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="confirmed")  # confirmed | void
    void_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    voided_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    voided_by: Mapped[str | None] = mapped_column(String(26), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)

    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="ck_payments_positive"),
        CheckConstraint("amount_minor - adjustment_minor > 0", name="ck_payments_effective_positive"),
        Index(
            "ix_payments_request_id",
            "request_id",
            unique=True,
            sqlite_where=text("request_id IS NOT NULL"),
        ),
    )


class AdvanceAllocation(Base):
    """Applies a supplier's negative opening balance advance credit (D23) onto specific bills."""

    __tablename__ = "advance_allocations"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    supplier_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("suppliers.id"), nullable=False, index=True
    )
    bill_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("bills.id"), nullable=False, index=True
    )
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("staff.id"), nullable=True
    )
    created_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)

    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="ck_adv_alloc_positive"),
    )


class PaymentAllocation(Base):
    """Allocates a Payment across bills, supplier opening balance, or on_account."""

    __tablename__ = "payment_allocations"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    payment_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("payments.id"), nullable=False, index=True
    )
    bill_id: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("bills.id"), nullable=True, index=True
    )
    target: Mapped[str] = mapped_column(String(16), nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        CheckConstraint("target IN ('bill', 'opening', 'on_account')", name="ck_pay_alloc_target"),
        CheckConstraint("amount_minor > 0", name="ck_pay_alloc_positive"),
        CheckConstraint("target <> 'bill' OR bill_id IS NOT NULL", name="ck_pay_alloc_bill_req"),
    )


class CreditNote(Base):
    """Supplier credit note or expiry return reducing balance (header-level in Phase 1)."""

    __tablename__ = "credit_notes"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    supplier_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("suppliers.id"), nullable=False, index=True
    )
    note_date: Mapped[str] = mapped_column("date", String(10), nullable=False, index=True)
    number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    kind: Mapped[str] = mapped_column(String(24), nullable=False, default="credit_note")
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="confirmed", index=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entered_by: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("staff.id"), nullable=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)

    __table_args__ = (
        CheckConstraint("kind IN ('credit_note', 'expiry_return')", name="ck_credit_notes_kind"),
        CheckConstraint("status IN ('draft', 'confirmed', 'void')", name="ck_credit_notes_status"),
        CheckConstraint("amount_minor > 0", name="ck_credit_notes_positive"),
        Index(
            "ix_credit_notes_request_id",
            "request_id",
            unique=True,
            sqlite_where=text("request_id IS NOT NULL"),
        ),
    )


class CreditNoteAllocation(Base):
    """Allocates a CreditNote across bills, supplier opening balance, or on_account."""

    __tablename__ = "credit_note_allocations"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    credit_note_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("credit_notes.id"), nullable=False, index=True
    )
    bill_id: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("bills.id"), nullable=True, index=True
    )
    target: Mapped[str] = mapped_column(String(16), nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        CheckConstraint("target IN ('bill', 'opening', 'on_account')", name="ck_cn_alloc_target"),
        CheckConstraint("amount_minor > 0", name="ck_cn_alloc_positive"),
        CheckConstraint("target <> 'bill' OR bill_id IS NOT NULL", name="ck_cn_alloc_bill_req"),
    )
