"""Pydantic schemas for ledger service inputs and outputs."""

from __future__ import annotations

from pydantic import BaseModel, Field


class DashboardSummary(BaseModel):
    drafts_waiting: int
    confirmed_today: int
    confirmed_month_count: int = 0
    confirmed_month_total_minor: int = 0
    total_paid_minor: int = 0
    total_pending_minor: int = 0
    total_bills: int
    suppliers_count: int


class BillUpdateInput(BaseModel):
    supplier_id: str | None = None
    bill_no: str | None = None
    bill_date: str | None = None
    received_date: str | None = None
    due_date: str | None = None
    paper_file_no: str | None = None
    subtotal_minor: int | None = None
    discount_minor: int | None = None
    taxable_minor: int | None = None
    tax_total_minor: int | None = None
    round_off_minor: int | None = None
    total_minor: int | None = None
    touched_fields: list[str] = Field(default_factory=list)
