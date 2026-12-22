"""The medicine list: names the shop can correct, every MRP seen, and the search (name or batch no.).

Confirming a bill adds its medicines and MRPs. A medicine is found by its `medicine_key` ("Dolo-650 Tab",
"DOLO650" and "DOLO 650 TABLET" are one) or by any other spelling that was corrected to it. The list has no
batch, expiry, supplier or buying price: those stay on the bills, so the list outlives them (Start fresh)
and can be given to others.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable
from difflib import SequenceMatcher, get_close_matches
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.bills.models import Bill, BillLine, Medicine, MedicineName, MedicinePrice
from app.core.audit import record_audit
from app.core.db import acquire_write_lock
from app.core.errors import InputError
from app.core.keys import batch_no_key, medicine_key
from app.core.money import fmt_rupees
from app.suppliers.models import Supplier

MAX_SHOWN = 200  # medicines on one page; typing finds the rest
_WORD_RE = re.compile(r"[A-Z0-9]+")


class SameMedicineError(ValueError):
    """The new name is already another medicine: the two can be joined. The message is that one's name."""


def known_medicines(db: Session) -> dict[str, Medicine]:
    """Every spelling (`medicine_key`) of every medicine on the list."""
    return {key: med for key, med in db.execute(
        select(MedicineName.key, Medicine).join(Medicine, MedicineName.medicine_id == Medicine.id)).all()}


def _is_misreading(read: str, right: str) -> bool:
    """The same medicine read badly, not another one: only longer words may differ.

    Another number ("DOLO 500"), short word ("BETNOVATE C" and "N") or extra word ("PLUS") is another medicine.
    """
    a, b = read.split(), right.split()
    return (
        len(a) == len(b)
        and all(x == y or (min(len(x), len(y)) > 2 and x.isalpha() and y.isalpha()) for x, y in zip(a, b, strict=True))
        and SequenceMatcher(None, read, right).ratio() >= 0.6
    )


def sync_bill_medicines(db: Session, bill: Bill) -> None:
    """Bring the list up to date with one bill (after confirm, edit, void or reopen).

    New medicines are added, and the bill's MRPs replace the ones it gave before (none, once it is not
    confirmed). A name staff corrected on the bill is remembered, so the next photo gets it right.
    """
    db.execute(delete(MedicinePrice).where(MedicinePrice.bill_id == bill.id))
    if bill.status != "confirmed":
        return
    known = known_medicines(db)
    seen_on = bill.bill_date or bill.received_date or bill.created_at[:10]
    prices: set[tuple[str, int]] = set()
    for ln in db.scalars(select(BillLine).where(BillLine.bill_id == bill.id).order_by(BillLine.line_no)):
        key = medicine_key(ln.description)
        if not key:
            continue
        read = medicine_key(ln.read_name)
        med = known.get(key)
        if med and ln.is_user_edited and key == read != medicine_key(med.name):
            # Staff put the photo's name back: it is a medicine of its own, not a misreading.
            db.execute(delete(MedicineName).where(MedicineName.key == key))
            med = None
        if med is None:
            med = known[key] = Medicine(name=ln.description)
            db.add(med)
            db.flush()
            db.add(MedicineName(key=key, medicine_id=med.id))
        if read and read not in known and _is_misreading(read, key):
            known[read] = med
            db.add(MedicineName(key=read, medicine_id=med.id))
        if ln.mrp_minor and (med.id, ln.mrp_minor) not in prices:
            prices.add((med.id, ln.mrp_minor))
            db.add(MedicinePrice(medicine_id=med.id, mrp_minor=ln.mrp_minor, seen_on=seen_on, bill_id=bill.id))
    db.flush()


def fill_medicine_list(db: Session) -> None:
    """First start with the medicine list: build it from the bills confirmed before."""
    if db.scalar(select(Medicine.id).limit(1)) is None:
        for bill in db.scalars(select(Bill).where(Bill.status == "confirmed").order_by(Bill.bill_date)).all():
            sync_bill_medicines(db, bill)


def _mrp_history(prices: Iterable[tuple[str, int]]) -> list[dict[str, Any]]:
    """MRP changes, newest first, from (date, mrp) pairs newest first: the same MRP again is one entry."""
    out: list[dict[str, Any]] = []
    for day, mrp in prices:
        if out and out[-1]["mrp_minor"] == mrp:
            out[-1]["since"] = day
        else:
            out.append({"mrp_minor": mrp, "since": day, "last": day})
    return out


def _prices(db: Session, medicine_ids: Iterable[str], *, not_bill: str = "") -> dict[str, list[tuple[str, int]]]:
    """medicine_id -> [(date, mrp)], newest first."""
    out: dict[str, list[tuple[str, int]]] = {}
    for med_id, day, mrp in db.execute(
        select(MedicinePrice.medicine_id, MedicinePrice.seen_on, MedicinePrice.mrp_minor)
        .where(MedicinePrice.medicine_id.in_(list(medicine_ids)), MedicinePrice.bill_id != not_bill)
        .order_by(MedicinePrice.seen_on.desc(), MedicinePrice.id.desc())
    ):
        out.setdefault(med_id, []).append((day, mrp))
    return out


def line_notes(db: Session, bill_id: str, lines: list) -> dict[str, dict[str, Any]]:
    """Hints beside a bill's lines while checking: {line_id: {"suggest": name, "mrp_was": paise}}.

    A name close to a known one is only suggested, never changed: one letter can be another medicine.
    """
    known = known_medicines(db)
    names = {k: m.name for k, m in known.items() if not m.hidden}
    found = {ln.id: known[k] for ln in lines if (k := medicine_key(ln.description)) in known}
    prices = _prices(db, {m.id for m in found.values()}, not_bill=bill_id)
    notes: dict[str, dict[str, Any]] = {}
    for ln in lines:
        key = medicine_key(ln.description)
        if ln.id in found:
            last = prices.get(found[ln.id].id)
            mrp = getattr(ln, "mrp_minor", None)
            if last and mrp and mrp != last[0][1]:
                notes[ln.id] = {"mrp_was": last[0][1]}
        elif key and (close := get_close_matches(key, names, n=1, cutoff=0.8)):
            notes[ln.id] = {"suggest": names[close[0]]}
    return notes


def medicine_names(db: Session) -> list[str]:
    """Names to pick from while typing."""
    return list(db.scalars(select(Medicine.name).where(Medicine.hidden.is_(False)).order_by(Medicine.name)))


def hidden_medicines(db: Session) -> list[Medicine]:
    return list(db.scalars(select(Medicine).where(Medicine.hidden.is_(True)).order_by(Medicine.name)))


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

    Each has its MRP history, and its purchases, newest first. Found by its batch only: just the purchases
    of that batch. A search also looks in bills still to check (last, marked).

    shortcut: reads every line's name and batch on each search (fine for one shop's few thousand lines a
    year); store key columns if searches get slow.
    """
    words, squashed = _WORD_RE.findall(query.upper()), batch_no_key(query)
    meds = {m.id: m for m in db.scalars(select(Medicine))}
    ids_by_key = {key: med_id for key, med_id in db.execute(select(MedicineName.key, MedicineName.medicine_id))}
    # A group is a medicine on the list, or (only in a bill still to check) a name that is not on it yet.
    line_ids: dict[str, list[str]] = {m.id: [] for m in meds.values() if not m.hidden}
    by_name = {i for i in line_ids if not squashed or _name_matches(meds[i].name, words, squashed)}
    batch_hits: dict[str, set[str]] = {}
    exact: set[str] = set()
    for line_id, name, batch_no in db.execute(
        select(BillLine.id, BillLine.description, BillLine.batch_no)
        .join(Bill, BillLine.bill_id == Bill.id)
        .where(Bill.status.in_(("confirmed", "draft") if squashed else ("confirmed",)))
    ):
        batch = batch_no_key(batch_no)
        key = medicine_key(name) or (f"batch {batch}" if batch and squashed else "")  # name not read, batch known
        group = ids_by_key.get(key, key)
        if not group or (group in meds and meds[group].hidden):
            continue
        line_ids.setdefault(group, []).append(line_id)
        if not squashed or _name_matches(name or "", words, squashed):
            by_name.add(group)
        if squashed and (batch.startswith(squashed) if len(squashed) == 1 else squashed in batch):
            batch_hits.setdefault(group, set()).add(line_id)
            if batch == squashed:
                exact.add(group)
    found = sorted(by_name | set(batch_hits), key=lambda g: (g not in exact, (meds[g].name if g in meds else g).upper()))
    shown = found[:MAX_SHOWN]
    rows = db.execute(
        select(BillLine, Bill, Supplier)
        .join(Bill, BillLine.bill_id == Bill.id)
        .outerjoin(Supplier, Bill.supplier_id == Supplier.id)
        .where(BillLine.id.in_([i for g in shown for i in line_ids[g]]))
    ).all()
    rows.sort(key=lambda r: (r[1].status == "confirmed", r[1].bill_date or r[1].received_date or "", r[1].created_at), reverse=True)
    by_id = {r[0].id: r for r in rows}
    order = {line_id: n for n, line_id in enumerate(by_id)}
    prices = _prices(db, [g for g in shown if g in meds])
    out = []
    for group in shown:
        lines = [by_id[i] for i in sorted(line_ids[group], key=order.__getitem__)]
        med = meds.get(group)
        checked = [r for r in lines if r[1].status == "confirmed"] or lines  # an unchecked price never counts as the latest
        history = _mrp_history(prices.get(group, []) if med else [("", ln.mrp_minor) for ln, _, _ in lines if ln.mrp_minor])
        hits = batch_hits.get(group, set())
        purchases = [
            {"line": ln, "bill": bill, "supplier": sup, "batch_hit": ln.id in hits}
            for ln, bill, sup in lines
            if group in by_name or ln.id in hits
        ]
        out.append(
            {
                "id": med.id if med else "",
                "name": med.name if med else lines[0][0].description,
                "mrp_minor": history[0]["mrp_minor"] if history else None,
                "previous_mrp_minor": history[1]["mrp_minor"] if len(history) > 1 else None,
                "mrp_history": history,
                "rate_minor": next((ln.rate_minor for ln, _, _ in checked if ln.rate_minor is not None), None),
                "bill_count": len({p["bill"].id for p in purchases}),
                "supplier_names": sorted({p["supplier"].name for p in purchases if p["supplier"]}),
                "purchases": purchases,
                "batch_hit": bool(hits),
            }
        )
    return out, len(found)


def _get_medicine(db: Session, medicine_id: str) -> Medicine:
    med = db.get(Medicine, medicine_id)
    if med is None:
        raise InputError("This medicine is no longer on the list. Search for it again.")
    return med


def rename_medicine(
    db: Session, *, medicine_id: str, name: str, join: bool = False, staff_id: str | None = None, device_label: str = "unknown"
) -> Medicine:
    """Correct a name; the old spelling still finds it. If the new name is another medicine, join=True makes them one."""
    acquire_write_lock(db)
    med = _get_medicine(db, medicine_id)
    clean = " ".join((name or "").split())[:240]
    key = medicine_key(clean)
    if not key:
        raise InputError("Type the medicine name.")
    before = {"name": med.name}
    owner = db.get(MedicineName, key)
    if owner is None:
        db.add(MedicineName(key=key, medicine_id=med.id))
    elif owner.medicine_id != med.id:
        other = _get_medicine(db, owner.medicine_id)
        if not join:
            raise SameMedicineError(other.name)
        before |= {
            "joined_into": other.id,
            "names": list(db.scalars(select(MedicineName.key).where(MedicineName.medicine_id == med.id))),
            "price_ids": list(db.scalars(select(MedicinePrice.id).where(MedicinePrice.medicine_id == med.id))),
        }
        for table in (MedicineName, MedicinePrice):
            db.execute(update(table).where(table.medicine_id == med.id).values(medicine_id=other.id))
        db.execute(delete(Medicine).where(Medicine.id == med.id))
        db.expire_all()
        med = other
        med.hidden = False
    med.name = clean
    db.flush()
    record_audit(db, action="medicine.rename", entity="medicine", entity_id=medicine_id, staff_id=staff_id,
                 device_label=device_label, before=before, after={"name": clean})
    return med


def set_medicine_hidden(
    db: Session, *, medicine_id: str, hidden: bool, staff_id: str | None = None, device_label: str = "unknown"
) -> Medicine:
    """Take a line that is not a medicine ("Adjustments") off the list, or put it back. Bills keep it."""
    acquire_write_lock(db)
    med = _get_medicine(db, medicine_id)
    if med.hidden != hidden:
        med.hidden = hidden
        db.flush()
        record_audit(db, action="medicine.hide" if hidden else "medicine.show", entity="medicine", entity_id=med.id,
                     staff_id=staff_id, device_label=device_label, before={"hidden": not hidden}, after={"hidden": hidden})
    return med


def medicines_csv(db: Session) -> bytes:
    """The list for Excel, Kaggle or another program: one row per MRP. No supplier, buying price, batch or bill."""
    meds = list(db.scalars(select(Medicine).where(Medicine.hidden.is_(False)).order_by(Medicine.name)))
    prices = _prices(db, [m.id for m in meds])
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["medicine", "mrp_rupees", "first_seen", "last_seen", "is_latest_mrp"])
    for med in meds:
        name = f"'{med.name}" if med.name[:1] in "=+-@" else med.name  # Excel would run it as a formula
        history = _mrp_history(prices.get(med.id, []))
        for n, h in enumerate(history):
            writer.writerow([name, fmt_rupees(h["mrp_minor"]).replace(",", ""), h["since"], h["last"], "yes" if n == 0 else "no"])
        if not history:
            writer.writerow([name, "", "", "", ""])
    return out.getvalue().encode("utf-8-sig")
