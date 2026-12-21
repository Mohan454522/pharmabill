"""The bill register: search with filters, totals and groups (also the GST register and the register PDF)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.bills.models import Bill
from app.bills.service import normalise_bill_no
from app.core.config import get_settings
from app.core.ids import local_date_of, local_day_utc_bounds, validate_iso_date
from app.core.pdf import fmt_rs_pdf, render_table_pdf
from app.payments.settlement import BillSettlement, get_bill_settlement_map
from app.suppliers.models import Supplier


def search_bill_register(
    db: Session,
    *,
    query: str | None = None,
    status_filter: str = "all",
    supplier_id: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    month: str | None = None,
    min_total_minor: int | None = None,
    max_total_minor: int | None = None,
    paper_file_no: str | None = None,
    group_by: str = "none",
    sort_by: str = "date_desc",
    date_field: str = "entered",
) -> dict[str, Any]:
    """FR-VIEW-02 / FR-VIEW-03 / FR-VIEW-09 full register search, totals bar, and groupings.

    Which day a bill belongs to (date_field):
    - "entered" (default): the day it was received in the shop (received_date, else the day it was
      added). The Register and the period Summary both use this, so their counts agree.
    - "bill": the supplier's invoice date. Only the GST register uses it, as GST returns need.
    - "confirmed": the day it was confirmed.
    Totals and groups count confirmed bills only (drafts are listed, counted apart), in the ledger
    words (see payments/settlement.py): paid_minor, credit_notes_minor, settled_minor (= paid + credit
    notes), pending_minor, plus taxable_minor and tax_minor for the GST register.
    """
    stmt = select(Bill, Supplier).outerjoin(Supplier, Bill.supplier_id == Supplier.id)

    computed_filters = {"unpaid", "part_paid", "paid", "overdue"}
    if status_filter in {"draft", "confirmed", "void"}:
        stmt = stmt.where(Bill.status == status_filter)
    elif status_filter in computed_filters:
        stmt = stmt.where(Bill.status == "confirmed")
    else:
        stmt = stmt.where(Bill.status != "void")

    if supplier_id and supplier_id.strip():
        stmt = stmt.where(Bill.supplier_id == supplier_id.strip())

    # created_at is UTC; its shop-time day (like local_date_of) so bills added after midnight IST count today.
    added_day = func.substr(func.datetime(Bill.created_at, f"{get_settings().shop_utc_offset_minutes:+d} minutes"), 1, 10)
    eff_date = func.coalesce(Bill.bill_date, added_day)
    received = func.coalesce(Bill.received_date, added_day)
    if date_field == "entered":
        # Staff think "today's bills" = bills received/added today (shop date, set when the photo
        # is added and editable on review), not the supplier's invoice date, usually days earlier.
        if date_from and date_from.strip():
            stmt = stmt.where(received >= validate_iso_date(date_from, "From date"))
        if date_to and date_to.strip():
            stmt = stmt.where(received <= validate_iso_date(date_to, "To date"))
        if month and month.strip():
            stmt = stmt.where(received.startswith(month.strip()[:7]))
    elif date_field == "confirmed":
        stamp = Bill.confirmed_at
        if month and month.strip():
            first = validate_iso_date(month.strip()[:7] + "-01", "Month")
            nxt = (date.fromisoformat(first).replace(day=28) + timedelta(days=4)).replace(day=1)
            date_from, date_to = first, (nxt - timedelta(days=1)).isoformat()
        if date_from and date_from.strip():
            start, _ = local_day_utc_bounds(validate_iso_date(date_from, "From date"))
            stmt = stmt.where(stamp >= start)
        if date_to and date_to.strip():
            _, end = local_day_utc_bounds(validate_iso_date(date_to, "To date"))
            stmt = stmt.where(stamp < end)
    else:
        if date_from and date_from.strip():
            stmt = stmt.where(eff_date >= validate_iso_date(date_from, "From date"))
        if date_to and date_to.strip():
            stmt = stmt.where(eff_date <= validate_iso_date(date_to, "To date"))
        if month and month.strip():
            stmt = stmt.where(eff_date.startswith(month.strip()[:7]))

    if min_total_minor is not None:
        stmt = stmt.where(Bill.total_minor.is_not(None), Bill.total_minor >= min_total_minor)
    if max_total_minor is not None:
        stmt = stmt.where(Bill.total_minor.is_not(None), Bill.total_minor <= max_total_minor)
    if paper_file_no and paper_file_no.strip():
        stmt = stmt.where(Bill.paper_file_no.ilike(f"%{paper_file_no.strip()}%"))

    clean_q = (query or "").strip()
    if clean_q:
        like_pat = f"%{clean_q}%"
        norm_pat = f"%{normalise_bill_no(clean_q) or clean_q.upper()}%"
        stmt = stmt.where(
            or_(
                Bill.bill_no.ilike(like_pat),
                Bill.bill_no_normalised.ilike(norm_pat),
                Bill.paper_file_no.ilike(like_pat),
                Supplier.name.ilike(like_pat),
                Supplier.gstin.ilike(like_pat),
            )
        )

    if date_field == "bill":
        stmt = stmt.order_by(eff_date.desc(), Bill.created_at.desc())
    else:
        stmt = stmt.order_by(received.desc(), Bill.created_at.desc())  # newest received on top
    raw_rows = list(db.execute(stmt).all())
    settlement_map = get_bill_settlement_map(db, bill_ids=[b.id for b, _ in raw_rows])

    entries: list[dict[str, Any]] = []
    for bill, sup in raw_rows:
        st = settlement_map.get(bill.id) or BillSettlement(bill.id, 0, 0, 0, 0, bill.due_date, False, False, bill.status)
        if status_filter in computed_filters and st.computed_status != status_filter:
            continue
        entries.append({"bill": bill, "supplier": sup, "settlement": st})

    valid_sorts = {"date_desc", "date_asc", "total_desc", "total_asc", "pending_desc", "supplier_asc"}
    clean_sort = sort_by if sort_by in valid_sorts else "date_desc"
    if clean_sort == "date_asc" and date_field == "bill":
        entries.sort(key=lambda e: (e["bill"].bill_date or e["bill"].created_at[:10], e["bill"].created_at))
    elif clean_sort == "date_asc":
        entries.reverse()
    elif clean_sort == "total_desc":
        entries.sort(key=lambda e: int(e["bill"].total_minor or -1), reverse=True)
    elif clean_sort == "total_asc":
        entries.sort(key=lambda e: int(e["bill"].total_minor or 0))
    elif clean_sort == "pending_desc":
        entries.sort(key=lambda e: int(e["settlement"].pending_minor), reverse=True)
    elif clean_sort == "supplier_asc":
        entries.sort(key=lambda e: (e["supplier"].name if e["supplier"] else "~~~").upper())

    # Money totals count confirmed bills only: a draft is not a bill yet (it may be a re-photo),
    # and a cancelled or discarded one is not owed. Drafts are still listed, and counted apart.
    counted = [e for e in entries if e["bill"].status == "confirmed"]
    totals = {
        "count": len(counted),
        "drafts": sum(1 for e in entries if e["bill"].status == "draft"),
        "billed_minor": sum(int(e["bill"].total_minor or 0) for e in counted),
        "taxable_minor": sum(int(e["bill"].taxable_minor or 0) for e in counted),
        "tax_minor": sum(int(e["bill"].tax_total_minor or 0) for e in counted),
        "paid_minor": sum(e["settlement"].paid_minor for e in counted),
        "credit_notes_minor": sum(e["settlement"].credited_minor for e in counted),
        "settled_minor": sum(e["settlement"].settled_minor for e in counted),
        "pending_minor": sum(e["settlement"].pending_minor for e in counted),
    }

    groups: list[dict[str, Any]] = []
    clean_group = group_by if group_by in {"date", "supplier", "month"} else "none"
    if clean_group != "none":
        buckets: dict[str, dict[str, Any]] = {}
        for item in entries:
            b = item["bill"]
            s = item["supplier"]
            st = item["settlement"]
            if date_field == "bill":
                bdate = b.bill_date or b.created_at[:10]
            else:
                bdate = (
                    local_date_of(b.confirmed_at) if date_field == "confirmed"
                    else b.received_date or local_date_of(b.created_at)
                ) or "-"
            if clean_group == "date":
                key = bdate
                label = bdate
            elif clean_group == "month":
                key = bdate[:7]
                label = bdate[:7]
            else:
                key = s.id if s else "_none"
                label = s.name if s else "Supplier not set"
            grp = buckets.setdefault(
                key,
                {
                    "key": key, "label": label, "count": 0, "billed_minor": 0, "paid_minor": 0,
                    "credit_notes_minor": 0, "settled_minor": 0, "pending_minor": 0,
                },
            )
            if b.status != "confirmed":
                continue
            grp["count"] += 1
            grp["billed_minor"] += int(b.total_minor or 0)
            grp["paid_minor"] += st.paid_minor
            grp["credit_notes_minor"] += st.credited_minor
            grp["settled_minor"] += st.settled_minor
            grp["pending_minor"] += st.pending_minor

        groups = list(buckets.values())
        if clean_group in {"date", "month"}:
            groups.sort(key=lambda g: g["key"], reverse=True)
        else:
            groups.sort(key=lambda g: g["label"].upper())

    return {"entries": entries, "totals": totals, "groups": groups, "group_by": clean_group, "sort_by": clean_sort}


def render_bill_register_pdf_bytes(
    reg_data: dict[str, Any],
    *,
    filters_desc: str,
    shop_name: str = "PharmaBill",
) -> bytes:
    """Render a filtered & sorted A4 multi-page Bill Register PDF (all or filtered suppliers/dates)."""
    headers = [
        ("Date", 60, "left"),
        ("Supplier", 185, "left"),
        ("Bill No", 500, "left"),
        ("Status", 675, "left"),
        ("Total", 865, "right"),
        ("Settled", 1020, "right"),
        ("Pending", 1180, "right"),
    ]
    rows: list[list[str]] = []
    for item in reg_data["entries"]:
        b = item["bill"]
        s = item["supplier"]
        st = item["settlement"]
        rows.append(
            [
                b.bill_date or b.created_at[:10],
                (s.name if s else "Not set")[:28],
                (b.bill_no or "Untitled")[:16],
                st.computed_status.replace("_", " ").title(),
                fmt_rs_pdf(b.total_minor),
                fmt_rs_pdf(st.settled_minor) if b.status == "confirmed" else "-",
                fmt_rs_pdf(st.pending_minor) if b.status == "confirmed" else "-",
            ]
        )

    totals = reg_data["totals"]
    footer = [
        f"Bills: {totals['count']}   |   Total Billed: {fmt_rs_pdf(totals['billed_minor'])}   |   Total Settled: {fmt_rs_pdf(totals['settled_minor'])}   |   Total Pending: {fmt_rs_pdf(totals['pending_minor'])}"
    ]
    return render_table_pdf(
        title=f"{shop_name or 'PharmaBill'} - Bill Register Report",
        subtitle=filters_desc or "All Active Bills",
        headers=headers,
        rows=rows,
        footer_lines=footer,
    )
