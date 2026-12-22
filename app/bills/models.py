"""Purchase bills, their medicine lines and the history of confirmed-bill edits."""

from __future__ import annotations

from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_id, utc_now_iso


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
    # The name as the photo gave it, before the medicine list or staff corrected it.
    read_name: Mapped[str | None] = mapped_column(String(240), nullable=True)
    # Staff changed the name and the medicine list has not learned from it yet (sync_bill_medicines does).
    name_changed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # True once staff corrected this line; a later OCR re-run never overwrites it.
    is_user_edited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class Medicine(Base):
    """One medicine the shop buys. No batch or expiry here: they belong to a purchase, on its bill line."""

    __tablename__ = "medicines"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)  # "not a medicine"
    mrp_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)  # the MRP now
    created_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now_iso)


class MedicineName(Base):
    """A spelling (medicine_key) that means a medicine: its own name and every misreading corrected to it."""

    __tablename__ = "medicine_names"

    key: Mapped[str] = mapped_column(String(240), primary_key=True)
    medicine_id: Mapped[str] = mapped_column(String(26), ForeignKey("medicines.id"), nullable=False, index=True)


class MedicinePrice(Base):
    """An MRP and buying rate seen on a confirmed bill. bill_id is no foreign key: the history outlives the bill (Start fresh)."""

    __tablename__ = "medicine_prices"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    medicine_id: Mapped[str] = mapped_column(String(26), ForeignKey("medicines.id"), nullable=False, index=True)
    mrp_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    rate_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seen_on: Mapped[str] = mapped_column(String(10), nullable=False)
    # Part of the MRP history? "ask" = it differs from the list and nobody has answered yet.
    in_list: Mapped[str] = mapped_column(String(3), nullable=False, default="yes")
    bill_id: Mapped[str] = mapped_column(String(26), nullable=False, index=True)
