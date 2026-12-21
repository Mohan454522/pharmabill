"""Medicine list and Batch Search, built from the medicine lines of bills.

There is nothing to type in: every confirmed bill's lines are the medicine list. A medicine is
its `medicine_key` ("Dolo-650 Tab", "DOLO650" and "DOLO 650 TABLET" are one). For each we show
the latest MRP and rate, who supplied it, every purchase (bill, batch, expiry, price), and whether
the MRP changed since the bill before, so a wrong MRP read by OCR stands out.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.core.keys import batch_no_key, medicine_key
from app.bills.models import Bill, BillLine
from app.suppliers.models import Supplier

SEARCH_MODES = ("both", "medicine", "batch")
_WORD_RE = re.compile(r"[A-Z0-9]+")


def _clean_mode(mode: str | None) -> str:
    return mode if mode in SEARCH_MODES else "both"


def _name_conds(query: str) -> list[Any]:
    """Every word typed must appear in the name, in any order: "para 500" finds "PARACETAMOL 500MG".

    A single letter matches the start of a word ("a" finds "AZEE 500", not every name with an a).
    """
    conds = []
    for w in _WORD_RE.findall(query.upper()):
        if len(w) == 1:
            conds.append(or_(BillLine.description.ilike(f"{w}%"), BillLine.description.ilike(f"% {w}%")))
        else:
            conds.append(BillLine.description.ilike(f"%{w}%"))
    return conds


def _batch_line_ids(db: Session, key: str) -> tuple[set[str], set[str]]:
    """(matching, exact) line ids by `batch_no_key`, the one batch rule; one letter matches the start.

    shortcut: reads every batch number on each search (fine for one shop's few thousand lines a
    year); store a batch key column if searches get slow.
    """
    found: set[str] = set()
    exact: set[str] = set()
    for line_id, batch_no in db.execute(select(BillLine.id, BillLine.batch_no).where(BillLine.batch_no.is_not(None))):
        k = batch_no_key(batch_no)
        if (k.startswith(key) if len(key) == 1 else key in k):
            found.add(line_id)
            if k == key:
                exact.add(line_id)
    return found, exact


def search_lines(db: Session, query: str, *, mode: str = "both", limit: int = 200) -> list[dict[str, Any]]:
    """Medicine lines across all bills (not void), exact batch matches first, then newest."""
    clean = (query or "").strip()
    mode = _clean_mode(mode)
    if not clean:
        return []
    key = batch_no_key(clean)
    conds = []
    name_conds = _name_conds(clean)
    if mode in ("both", "medicine") and name_conds:
        conds.append(and_(*name_conds))
    exact_ids: set[str] = set()
    if mode in ("both", "batch") and key:
        batch_ids, exact_ids = _batch_line_ids(db, key)
        conds.append(BillLine.id.in_(batch_ids))
    if not conds:
        return []
    exact = case((BillLine.id.in_(exact_ids), 0), else_=1) if exact_ids else None
    order = [func.coalesce(Bill.bill_date, Bill.received_date, func.substr(Bill.created_at, 1, 10)).desc(), BillLine.line_no]
    stmt = (
        select(BillLine, Bill, Supplier)
        .join(Bill, BillLine.bill_id == Bill.id)
        .outerjoin(Supplier, Bill.supplier_id == Supplier.id)
        .where(Bill.status != "void", or_(*conds))
        .order_by(*([exact] if exact is not None else []), *order)
        .limit(limit)
    )
    out = []
    for ln, bill, sup in db.execute(stmt).all():
        out.append(
            {
                "line": ln,
                "bill": bill,
                "supplier": sup,
                "exact_batch": ln.id in exact_ids,
            }
        )
    return out


def medicine_list(db: Session, query: str = "") -> list[dict[str, Any]]:
    """One row per medicine from confirmed bills: latest MRP/rate, earlier MRP if it changed, every purchase."""
    stmt = (
        select(BillLine, Bill, Supplier)
        .join(Bill, BillLine.bill_id == Bill.id)
        .outerjoin(Supplier, Bill.supplier_id == Supplier.id)
        .where(Bill.status == "confirmed", BillLine.description.is_not(None))
    )
    name_conds = _name_conds(query or "")
    if name_conds:
        stmt = stmt.where(*name_conds)
    rows = db.execute(stmt).all()
    rows.sort(key=lambda r: (r[1].bill_date or r[1].received_date or "", r[1].created_at), reverse=True)
    meds: dict[str, dict[str, Any]] = {}
    for ln, bill, sup in rows:  # newest first
        k = medicine_key(ln.description)
        if not k:
            continue
        m = meds.get(k)
        if m is None:
            m = meds[k] = {
                "name": ln.description,
                "mrp_minor": ln.mrp_minor,
                "rate_minor": ln.rate_minor,
                "purchases": [],
                "bills": set(),
                "suppliers": set(),
                "previous_mrp_minor": None,
            }
        m["purchases"].append({"line": ln, "bill": bill, "supplier": sup})
        m["bills"].add(bill.id)
        if sup is not None:
            m["suppliers"].add(sup.name)
        if m["mrp_minor"] is None and ln.mrp_minor is not None:
            m["mrp_minor"] = ln.mrp_minor
        elif (
            m["previous_mrp_minor"] is None
            and ln.mrp_minor is not None
            and m["mrp_minor"] is not None
            and ln.mrp_minor != m["mrp_minor"]
        ):
            m["previous_mrp_minor"] = ln.mrp_minor
        if m["rate_minor"] is None and ln.rate_minor is not None:
            m["rate_minor"] = ln.rate_minor
    out = []
    for m in meds.values():
        m["bill_count"] = len(m.pop("bills"))
        m["supplier_names"] = sorted(m.pop("suppliers"))
        out.append(m)
    out.sort(key=lambda m: m["name"].upper())
    return out
