"""Medicine list and Batch Search, built from the medicine lines of bills.

There is nothing to type in: every confirmed bill's lines are the medicine list. A medicine is
its name with spaces and punctuation tidied ("Dolo-650 Tab" and "DOLO 650 TAB" are one). For each
we show the latest MRP and rate, who supplied it, when, and whether the MRP changed since the bill
before, so a wrong MRP read by OCR stands out.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.core.keys import batch_no_key
from app.ledger.models import Bill, BillLine, Supplier

SEARCH_MODES = ("both", "medicine", "batch")
_WORD_RE = re.compile(r"[A-Z0-9]+")


def medicine_key(name: str | None) -> str:
    """'Dolo-650  tab.' -> 'DOLO 650 TAB'."""
    return " ".join(_WORD_RE.findall((name or "").upper()))


def _clean_mode(mode: str | None) -> str:
    return mode if mode in SEARCH_MODES else "both"


def _batch_expr():
    return func.upper(
        func.replace(func.replace(func.replace(func.replace(BillLine.batch_no, "-", ""), "/", ""), " ", ""), ".", "")
    )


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


def _batch_cond(key: str):
    """Batch numbers ignore dashes and spaces; one letter matches the start, more match anywhere."""
    return _batch_expr().like(f"{key}%" if len(key) == 1 else f"%{key}%")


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
    if mode in ("both", "batch") and key:
        conds.append(_batch_cond(key))
    if not conds:
        return []
    exact = case((_batch_expr() == key, 0), else_=1) if key and mode != "medicine" else None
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
                "exact_batch": bool(key) and mode != "medicine" and batch_no_key(ln.batch_no) == key,
            }
        )
    return out


def medicine_list(db: Session, query: str = "", *, limit: int = 50) -> list[dict[str, Any]]:
    """One row per medicine from confirmed bills: latest MRP/rate/supplier/date, earlier MRP if it changed."""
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
                "supplier": sup,
                "bill": bill,
                "batch_no": ln.batch_no,
                "expiry_date": ln.expiry_date,
                "expiry_raw": ln.expiry_raw,
                "bills": set(),
                "suppliers": set(),
                "previous_mrp_minor": None,
            }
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
    out.sort(key=lambda m: (-m["bill_count"], m["name"]))
    return out[:limit]


def suggest(db: Session, query: str, *, mode: str = "both", limit: int = 10) -> list[dict[str, str]]:
    """Type-ahead for Batch Search: medicine names and batch numbers, most used first."""
    clean = (query or "").strip()
    mode = _clean_mode(mode)
    if not clean:
        return []
    out: list[dict[str, str]] = []
    if mode in ("both", "batch"):
        key = batch_no_key(clean)
        if key:
            stmt = (
                select(BillLine.batch_no, func.count())
                .join(Bill, BillLine.bill_id == Bill.id)
                .where(Bill.status != "void", BillLine.batch_no.is_not(None), _batch_expr().like(f"{key}%"))
                .group_by(BillLine.batch_no)
                .order_by(func.count().desc(), BillLine.batch_no)
                .limit(limit)
            )
            out += [{"value": b, "kind": "batch"} for b, _ in db.execute(stmt).all()]
    if mode in ("both", "medicine"):
        name_conds = _name_conds(clean)
        if name_conds:
            stmt = (
                select(BillLine.description, func.count())
                .join(Bill, BillLine.bill_id == Bill.id)
                .where(Bill.status != "void", BillLine.description.is_not(None), *name_conds)
                .group_by(BillLine.description)
                .order_by(func.count().desc(), BillLine.description)
                .limit(limit * 3)
            )
            seen = set()
            for name, _ in db.execute(stmt).all():
                k = medicine_key(name)
                if k and k not in seen:
                    seen.add(k)
                    out.append({"value": name, "kind": "medicine"})
    return out[:limit]
