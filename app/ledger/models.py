"""SQLAlchemy models for ledger entities (Bills, Suppliers, Payments, Credit Notes)."""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_id, utc_now_iso


class Staff(Base):
    """Staff member names used for accountability. role: "owner" (one person, guarded by the shop PIN) or "staff"."""

    __tablename__ = "staff"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="staff", server_default="staff")
    created_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)

    @property
    def is_owner(self) -> bool:
        return self.role == "owner"


class Setting(Base):
    """Install-wide key/value JSON configuration."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)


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


class Bill(Base):
    """Purchase bill header (draft, confirmed, or void)."""

    __tablename__ = "bills"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    supplier_id: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("suppliers.id"), nullable=True, index=True
    )
    bill_no: Mapped[str | None] = mapped_column(String(80), nullable=True)
    bill_no_normalised: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    bill_date: Mapped[str | None] = mapped_column(String(10), nullable=True, index=True)
    received_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    due_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    paper_file_no: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)

    subtotal_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    discount_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    taxable_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tax_breakdown_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    tax_total_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    round_off_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)

    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft", index=True)
    ocr_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    ocr_raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    ocr_draft_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_touched_fields_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")

    is_duplicate_override: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    duplicate_override_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    entered_by: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("staff.id"), nullable=True
    )
    confirmed_by: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("staff.id"), nullable=True
    )
    confirmed_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)

    __table_args__ = (
        CheckConstraint("status IN ('draft', 'confirmed', 'void')", name="ck_bills_status"),
        CheckConstraint(
            "status <> 'confirmed' OR ("
            "supplier_id IS NOT NULL AND "
            "bill_no IS NOT NULL AND "
            "bill_date IS NOT NULL AND "
            "total_minor IS NOT NULL AND "
            "total_minor >= 0"
            ")",
            name="ck_bills_confirmed_required",
        ),
        Index(
            "ix_bills_business_key",
            "supplier_id",
            "bill_no_normalised",
            "bill_date",
            unique=True,
            sqlite_where=text("status = 'confirmed' AND is_duplicate_override = 0"),
        ),
        Index(
            "ix_bills_request_id",
            "request_id",
            unique=True,
            sqlite_where=text("request_id IS NOT NULL"),
        ),
    )


class BillRevision(Base):
    """Immutable revision snapshot captured when a confirmed bill is edited/voided."""

    __tablename__ = "bill_revisions"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    bill_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("bills.id"), nullable=False, index=True
    )
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    changed_by: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("staff.id"), nullable=True
    )
    changed_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class BillLine(Base):
    """Best-effort parsed line items on a bill."""

    __tablename__ = "bill_lines"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    bill_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("bills.id"), nullable=False, index=True
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    description: Mapped[str | None] = mapped_column(String(240), nullable=True)
    pack_text: Mapped[str | None] = mapped_column(String(64), nullable=True)
    hsn: Mapped[str | None] = mapped_column(String(16), nullable=True)
    batch_no: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    expiry_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    expiry_raw: Mapped[str | None] = mapped_column(String(32), nullable=True)
    qty: Mapped[float | None] = mapped_column(Float, nullable=True)
    free_qty: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    mrp_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rate_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    discount_pct_bps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tax_pct_bps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    amount_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    parse_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    # True once staff corrected this line; a later OCR re-run never overwrites it.
    is_user_edited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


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
