"""The medicine list and its search (name or batch no.), built from the medicine lines of bills.

There is nothing to type in: every confirmed bill's lines are the medicine list. A medicine is
its `medicine_key` ("Dolo-650 Tab", "DOLO650" and "DOLO 650 TABLET" are one). For each we show
the latest MRP and rate, who supplied it, every purchase (bill, batch, expiry, price), and whether
the MRP changed since the bill before, so a wrong MRP read by OCR stands out.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bills.models import Bill, BillLine
from app.core.keys import batch_no_key, medicine_key
from app.suppliers.models import Supplier

MAX_SHOWN = 200  # medicines on one page; typing finds the rest
_WORD_RE = re.compile(r"[A-Z0-9]+")


def _name_matches(name: str, words: list[str], squashed: str) -> bool:
    """Every word typed is in the name, in any order: "para 500" finds "PARACETAMOL 500MG", "dolo650" finds "DOLO 650".

    A single letter matches the start of a word ("a" finds "AZEE 500", not every name with an a).
    """
    up = name.upper()
    if len(squashed) > 1 and squashed in batch_no_key(up):
        return True
    return bool(words) and all(f" {w}" in f" {up}" if len(w) == 1 else w in up for w in words)


def medicine_list(db: Session, query: str = "") -> tuple[list[dict[str, Any]], int]:
    """(medicines, how many matched), found by name or batch no., an exact batch first, then by name.

    Each has the latest MRP/rate, the earlier MRP if it changed, and its purchases, newest first. Found by its
    batch only: just the purchases of that batch. A search also looks in bills still to check (last, marked).

    shortcut: reads every line's name and batch on each search (fine for one shop's few thousand lines a
    year); store key columns if searches get slow.
    """
    words, squashed = _WORD_RE.findall(query.upper()), batch_no_key(query)
    line_ids: dict[str, list[str]] = {}
    by_name: set[str] = set()
    batch_hits: dict[str, set[str]] = {}
    exact: set[str] = set()
    for line_id, name, batch_no in db.execute(
        select(BillLine.id, BillLine.description, BillLine.batch_no)
        .join(Bill, BillLine.bill_id == Bill.id)
        .where(Bill.status.in_(("confirmed", "draft") if squashed else ("confirmed",)))
    ):
        batch = batch_no_key(batch_no)
        key = medicine_key(name) or (f"batch {batch}" if batch and squashed else "")  # name not read, batch known
        if not key:
            continue
        line_ids.setdefault(key, []).append(line_id)
        if not squashed or _name_matches(name or "", words, squashed):
            by_name.add(key)
        if squashed and (batch.startswith(squashed) if len(squashed) == 1 else squashed in batch):
            batch_hits.setdefault(key, set()).add(line_id)
            if batch == squashed:
                exact.add(key)
    found = sorted(by_name | set(batch_hits), key=lambda k: (k not in exact, k))
    shown = found[:MAX_SHOWN]
    rows = db.execute(
        select(BillLine, Bill, Supplier)
        .join(Bill, BillLine.bill_id == Bill.id)
        .outerjoin(Supplier, Bill.supplier_id == Supplier.id)
        .where(BillLine.id.in_([i for k in shown for i in line_ids[k]]))
    ).all()
    rows.sort(key=lambda r: (r[1].status == "confirmed", r[1].bill_date or r[1].received_date or "", r[1].created_at), reverse=True)
    by_id = {r[0].id: r for r in rows}
    order = {line_id: n for n, line_id in enumerate(by_id)}
    out = []
    for key in shown:
        lines = [by_id[i] for i in sorted(line_ids[key], key=order.__getitem__)]
        checked = [r for r in lines if r[1].status == "confirmed"] or lines  # an unchecked price never counts as the latest
        mrps = [ln.mrp_minor for ln, _, _ in checked if ln.mrp_minor is not None]
        hits = batch_hits.get(key, set())
        purchases = [
            {"line": ln, "bill": bill, "supplier": sup, "batch_hit": ln.id in hits}
            for ln, bill, sup in lines
            if key in by_name or ln.id in hits
        ]
        out.append(
            {
                "name": lines[0][0].description,
                "mrp_minor": mrps[0] if mrps else None,
                "previous_mrp_minor": next((m for m in mrps if m != mrps[0]), None),
                "rate_minor": next((ln.rate_minor for ln, _, _ in checked if ln.rate_minor is not None), None),
                "bill_count": len({p["bill"].id for p in purchases}),
                "supplier_names": sorted({p["supplier"].name for p in purchases if p["supplier"]}),
                "purchases": purchases,
                "batch_hit": bool(hits),
            }
        )
    return out, len(found)
