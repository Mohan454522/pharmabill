"""The medicine list: names the shop can correct, every MRP seen, and the search (name or batch no.).

Confirming a bill adds its medicines and MRPs. A medicine is found by its `medicine_key` ("Dolo-650 Tab",
"DOLO650" and "DOLO 650 TABLET" are one) or by any other spelling that was corrected to it. The list has no
batch, expiry or supplier: those stay on the bills, so the list outlives them (Start fresh).

The data set (medicine, date, MRP, rate) is a CSV file of its own in `data/dataset`, for research and Kaggle.
The app rewrites it whenever the list changes and never deletes it.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import threading
from collections.abc import Iterable
from difflib import get_close_matches
from pathlib import Path
from typing import Any

from sqlalchemy import delete, event, func, select, update
from sqlalchemy.orm import Session

from app.bills.models import Bill, BillLine, BillRevision, Medicine, MedicineName, MedicinePrice
from app.core.audit import record_audit
from app.core.config import get_settings
from app.core.db import acquire_write_lock, db_session
from app.core.errors import InputError
from app.core.ids import today_iso
from app.core.keys import batch_no_key, medicine_key, split_front_hsn
from app.core.money import fmt_rupees
from app.suppliers.models import Supplier

MAX_SHOWN = 200  # medicines on one page; typing finds the rest
_WORD_RE = re.compile(r"[A-Z0-9]+")
_CHANGED = "dataset_changed"  # set in Session.info: write the data set file after the commit
_file_lock = threading.Lock()
logger = logging.getLogger(__name__)


class SameMedicineError(ValueError):
    """The new name is already another medicine: the two can be joined."""

    def __init__(self, med: Medicine, other: Medicine) -> None:
        super().__init__(other.name)
        self.med, self.other = med, other


def known_medicines(db: Session) -> dict[str, Medicine]:
    """Every spelling (`medicine_key`) of every medicine on the list."""
    return {key: med for key, med in db.execute(
        select(MedicineName.key, Medicine).join(Medicine, MedicineName.medicine_id == Medicine.id)).all()}


def _joined(key: str) -> str:
    """Without the spaces between letters. Spaces beside digits stay: "2 5" (2.5 mg) is not "25"."""
    return re.sub(r"(?<=[A-Z]) (?=[A-Z])", "", key)


def find_medicine(known: dict[str, Medicine], key: str) -> Medicine | None:
    """The medicine with this spelling; a photo often loses the space between two words."""
    return known.get(key) or next((med for k, med in known.items() if _joined(k) == _joined(key)), None)


def _is_misreading(read: str, right: str) -> bool:
    """The same medicine read badly, not another one: one or two wrong letters inside longer words.

    Another number ("DOLO 500"), short word ("BETNOVATE C" and "N"), extra word ("PLUS") or longer word
    ("PREDNISONE" and "PREDNISOLONE") can be another medicine, so those are never learned.
    """
    a, b = read.split(), right.split()
    if [len(w) for w in a] != [len(w) for w in b]:
        return False
    wrong = [(x, y) for x, y in zip(a, b, strict=True) if x != y]
    return all(len(x) > 4 and x.isalpha() and y.isalpha() for x, y in wrong) and (
        sum(p != q for x, y in wrong for p, q in zip(x, y, strict=True)) <= 2)


def sync_bill_medicines(db: Session, bill: Bill) -> None:
    """Bring the list up to date with one bill (after confirm, edit, void or reopen).

    New medicines are added, and the bill's MRPs replace the ones it gave before (none, once it is not
    confirmed). A name staff corrected on the bill is remembered, so the next photo gets it right.
    An MRP that differs from the list waits for an answer (mrp_questions); it never changes the list by itself.
    """
    db.info[_CHANGED] = True
    old = db.scalars(select(MedicinePrice).where(MedicinePrice.bill_id == bill.id)).all()
    answers = {(p.medicine_id, p.mrp_minor): p.in_list for p in old}
    before = {med.id: med.mrp_minor for med in db.scalars(select(Medicine).where(Medicine.id.in_({p.medicine_id for p in old})))}
    db.execute(delete(MedicinePrice).where(MedicinePrice.bill_id == bill.id))
    for med_id in before:
        _refresh_mrp(db, db.get(Medicine, med_id))
    if bill.status != "confirmed":
        return
    _drop_corrected_names(db, bill)
    known = known_medicines(db)
    seen_on = bill.bill_date or bill.received_date or bill.created_at[:10]
    prices: set[tuple[str, int, int | None]] = set()
    for ln in db.scalars(select(BillLine).where(BillLine.bill_id == bill.id).order_by(BillLine.line_no)).all():
        key = medicine_key(ln.description)
        if not key:
            continue
        read = medicine_key(ln.read_name)
        med = find_medicine(known, key)
        if med and key not in known:
            known[key] = med
            db.add(MedicineName(key=key, medicine_id=med.id))
        if med and ln.name_changed and key == read and _joined(key) != _joined(medicine_key(med.name)):
            # Staff put the photo's name back: it is a medicine of its own, not a misreading.
            db.execute(delete(MedicineName).where(MedicineName.key == key))
            med = None
        if med is None:
            med = known[key] = Medicine(name=ln.description)
            db.add(med)
            db.flush()
            db.add(MedicineName(key=key, medicine_id=med.id))
        if ln.name_changed and read and read != key and _is_misreading(read, key):
            owner = known.get(read)
            if owner is None or medicine_key(owner.name) != read:  # not another medicine's own name
                db.execute(delete(MedicineName).where(MedicineName.key == read))
                known[read] = med
                db.add(MedicineName(key=read, medicine_id=med.id))
        ln.name_changed = False
        rate = ln.rate_minor or None
        if ln.mrp_minor and (med.id, ln.mrp_minor, rate) not in prices:
            prices.add((med.id, ln.mrp_minor, rate))
            answer = answers.get((med.id, ln.mrp_minor))
            in_list = answer if answer in ("yes", "no") else _in_list(db, med, ln.mrp_minor)
            db.add(MedicinePrice(
                medicine_id=med.id, mrp_minor=ln.mrp_minor, rate_minor=rate, seen_on=seen_on, bill_id=bill.id, in_list=in_list))
            db.flush()
            if in_list == "yes" and (med.mrp_minor is None or before.get(med.id) == ln.mrp_minor):
                _set_mrp(db, med, ln.mrp_minor)
    db.flush()


def _drop_corrected_names(db: Session, bill: Bill) -> None:
    """Names that only an older version of this bill had, corrected since, leave the list.

    A name stays if another bill has it, if it has any MRP, or if staff renamed or hid it in the list.
    """
    versions = db.scalars(select(BillRevision.snapshot_json).where(BillRevision.bill_id == bill.id)).all()
    old_keys = {medicine_key(ln.get("description")) for v in versions for ln in json.loads(v).get("lines", [])}
    if not old_keys:
        return
    known = known_medicines(db)
    used = {medicine_key(name) for name in db.scalars(
        select(BillLine.description).join(Bill, BillLine.bill_id == Bill.id).where(Bill.status.in_(("confirmed", "draft"))))}
    keep = {med.id for key in used if (med := find_medicine(known, key))} | set(db.scalars(select(MedicinePrice.medicine_id)))
    for med in {known[key] for key in old_keys if key in known}:
        if med.id in keep or med.hidden or medicine_key(med.name) not in old_keys:
            continue
        db.info[_CHANGED] = True
        db.execute(delete(MedicineName).where(MedicineName.medicine_id == med.id))
        record_audit(db, action="medicine.remove", entity="medicine", entity_id=med.id, device_label="bill",
                     before={"name": med.name}, after={"corrected_on_bill": bill.id})
        db.delete(med)
    db.flush()


def _in_list(db: Session, med: Medicine, mrp_minor: int) -> str:
    """yes: the first MRP, or the MRP now. no: known already, such as an old batch. ask: a new one."""
    if med.mrp_minor == mrp_minor:
        return "yes"
    seen = set(db.scalars(select(MedicinePrice.in_list).where(
        MedicinePrice.medicine_id == med.id, MedicinePrice.mrp_minor == mrp_minor)))
    if med.mrp_minor is None:
        return "ask" if "no" in seen else "yes"
    return "no" if seen & {"yes", "no"} else "ask"


def _set_mrp(db: Session, med: Medicine, mrp_minor: int | None) -> None:
    """Make this the MRP now. A question about the same MRP is answered by that."""
    med.mrp_minor = mrp_minor
    db.execute(update(MedicinePrice).where(
        MedicinePrice.medicine_id == med.id, MedicinePrice.mrp_minor == mrp_minor, MedicinePrice.in_list == "ask").values(in_list="yes"))
    db.flush()


def _refresh_mrp(db: Session, med: Medicine) -> None:
    """After MRPs were taken out: if the MRP now is gone from the history, the newest one left takes its place."""
    history = _mrp_history(db, [med.id]).get(med.id, [])
    if med.mrp_minor not in {h["mrp_minor"] for h in history}:
        _set_mrp(db, med, history[0]["mrp_minor"] if history else None)


def fill_medicine_list(db: Session) -> None:
    """First start with the medicine list, or with rates in it: build it from the bills confirmed before."""
    if db.scalar(select(MedicinePrice.id).where(MedicinePrice.rate_minor.is_not(None)).limit(1)) is None:
        for bill in db.scalars(select(Bill).where(Bill.status == "confirmed").order_by(Bill.bill_date)).all():
            sync_bill_medicines(db, bill)
    # Wrong names left from bills corrected before beta.28.
    for bill in db.scalars(select(Bill).where(Bill.status == "confirmed", Bill.id.in_(select(BillRevision.bill_id)))).all():
        _drop_corrected_names(db, bill)
    # Names read before the HSN fix ("17023020 W BOLT"). The bills keep their text; the old spelling still finds it.
    for med in db.scalars(select(Medicine)).all():
        hsn, name = split_front_hsn(med.name)
        if hsn and medicine_key(name):
            rename_medicine(db, medicine_id=med.id, name=name, join=True, device_label="startup")


def mrp_questions(db: Session) -> list[dict[str, Any]]:
    """Changed MRPs waiting for an answer, each once: medicine, MRP in the list, new MRP and the bill to look at."""
    rows = db.execute(
        select(MedicinePrice, Medicine, Bill.bill_no)
        .join(Medicine, MedicinePrice.medicine_id == Medicine.id)
        .outerjoin(Bill, Bill.id == MedicinePrice.bill_id)
        .where(MedicinePrice.in_list == "ask", Medicine.hidden.is_(False))
        .order_by(Medicine.name, MedicinePrice.seen_on, MedicinePrice.id)
    ).all()
    out: dict[tuple[str, int], dict[str, Any]] = {}
    for price, med, bill_no in rows:
        out.setdefault((med.id, price.mrp_minor), {
            "id": price.id, "name": med.name, "old_minor": med.mrp_minor, "new_minor": price.mrp_minor,
            # Most medicines may rise 10% a year at most, so more is likely a misreading or another pack.
            "big_jump": bool(med.mrp_minor and price.mrp_minor > med.mrp_minor * 1.1),
            "seen_on": price.seen_on, "bill_id": price.bill_id, "bill_no": bill_no,
        })
    return list(out.values())


def answer_mrp(db: Session, *, price_id: str, update_list: bool, staff_id: str | None = None, device_label: str = "unknown") -> None:
    """Yes: the new MRP enters the history. No (another batch, or misread): the list stays, and it is not asked again."""
    acquire_write_lock(db)
    db.info[_CHANGED] = True
    price = db.get(MedicinePrice, price_id)
    if price is None or price.in_list != "ask":
        raise InputError("This MRP was already answered, or its bill was changed.")
    answer = "yes" if update_list else "no"
    med = _get_medicine(db, price.medicine_id)
    before = {"mrp_minor": med.mrp_minor}
    db.execute(
        update(MedicinePrice)
        .where(MedicinePrice.medicine_id == price.medicine_id, MedicinePrice.mrp_minor == price.mrp_minor, MedicinePrice.in_list == "ask")
        .values(in_list=answer)
    )
    if update_list:
        _set_mrp(db, med, price.mrp_minor)
    record_audit(db, action="medicine.mrp", entity="medicine", entity_id=price.medicine_id, staff_id=staff_id,
                 device_label=device_label, before=before, after={"mrp_minor": price.mrp_minor, "in_list": answer})


def change_mrp(
    db: Session, *, medicine_id: str, mrp_minor: int, remove: bool = False, staff_id: str | None = None, device_label: str = "unknown"
) -> Medicine:
    """Correct the list by hand: this is the MRP now, or (remove) it was never right. Works without any bill."""
    acquire_write_lock(db)
    db.info[_CHANGED] = True
    med = _get_medicine(db, medicine_id)
    if mrp_minor <= 0:
        raise InputError("Type the MRP.")
    before = {"mrp_minor": med.mrp_minor}
    rows = update(MedicinePrice).where(MedicinePrice.medicine_id == med.id, MedicinePrice.mrp_minor == mrp_minor)
    if remove:
        db.execute(rows.values(in_list="no"))
        _refresh_mrp(db, med)
    else:
        if not db.execute(rows.values(in_list="yes")).rowcount:
            db.add(MedicinePrice(medicine_id=med.id, mrp_minor=mrp_minor, seen_on=today_iso(), bill_id=""))  # typed, no bill
        _set_mrp(db, med, mrp_minor)
    record_audit(db, action="medicine.mrp", entity="medicine", entity_id=med.id, staff_id=staff_id, device_label=device_label,
                 before=before, after={"mrp_minor": med.mrp_minor, **({"removed_minor": mrp_minor} if remove else {})})
    return med


def accept_line_mrps(db: Session, *, line_ids: list[str], staff_id: str | None = None, device_label: str = "unknown") -> None:
    """The lines of a confirmed bill where staff ticked "New MRP": the list takes the MRP of that line."""
    if not line_ids:
        return
    known = known_medicines(db)
    for ln in db.scalars(select(BillLine).where(BillLine.id.in_(line_ids))).all():
        med = known.get(medicine_key(ln.description))
        if med and ln.mrp_minor and ln.mrp_minor != med.mrp_minor:
            change_mrp(db, medicine_id=med.id, mrp_minor=ln.mrp_minor, staff_id=staff_id, device_label=device_label)


def _mrp_history(db: Session, medicine_ids: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
    """medicine_id -> its MRPs: the MRP now, then the newest first. Each MRP is one entry with the first and last day
    it was seen: old and new batches bought in the same weeks do not make it go back and forth."""
    first_seen = func.min(MedicinePrice.seen_on)
    out: dict[str, list[dict[str, Any]]] = {}
    for med_id, mrp, since, last in db.execute(
        select(MedicinePrice.medicine_id, MedicinePrice.mrp_minor, first_seen, func.max(MedicinePrice.seen_on))
        .where(MedicinePrice.medicine_id.in_(list(medicine_ids)), MedicinePrice.in_list == "yes")
        .join(Medicine, Medicine.id == MedicinePrice.medicine_id)
        .group_by(MedicinePrice.medicine_id, MedicinePrice.mrp_minor)
        .order_by(func.coalesce(Medicine.mrp_minor == MedicinePrice.mrp_minor, False).desc(), first_seen.desc(), func.min(MedicinePrice.id).desc())
    ):
        out.setdefault(med_id, []).append({"mrp_minor": mrp, "since": since, "last": last})
    return out


def line_notes(db: Session, lines: list) -> dict[str, dict[str, Any]]:
    """Hints beside a bill's lines while checking: {line_id: {"suggest": name, "list_mrp": paise, "read": name}}.

    A name close to a known one is only suggested, never changed: one letter can be another medicine.
    A name the list did replace shows what the photo said, so a wrong replacement is seen.
    """
    known = known_medicines(db)
    names = {k: m.name for k, m in known.items() if not m.hidden}
    notes: dict[str, dict[str, Any]] = {}
    for ln in lines:
        note = notes[ln.id] = {}
        key, read = medicine_key(ln.description), medicine_key(getattr(ln, "read_name", None))
        med = known.get(key)
        if med:
            mrp = getattr(ln, "mrp_minor", None)
            if med.mrp_minor and mrp and mrp != med.mrp_minor:
                note["list_mrp"] = med.mrp_minor
            if read and read != key and not ln.name_changed:
                note["read"] = ln.read_name
        elif key and (close := get_close_matches(key, names, n=1, cutoff=0.8)):
            note["suggest"] = names[close[0]]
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


def medicine_list(db: Session, query: str = "", by: str = "all") -> tuple[list[dict[str, Any]], int]:
    """(medicines, how many matched), found by name and/or batch no. (`by`: all, name, batch), an exact batch
    first, then by name.

    Each has its MRP history, its purchases, newest first (`batch_hit`: has the batch searched for), and `main`:
    the purchase the row itself shows and opens. A search also looks in bills still to check (last, marked).

    shortcut: reads every line's name and batch on each search (fine for one shop's few thousand lines a
    year); store key columns if searches get slow.
    """
    words, squashed = _WORD_RE.findall(query.upper()), batch_no_key(query)
    meds = {m.id: m for m in db.scalars(select(Medicine))}
    ids_by_key = {key: med_id for key, med_id in db.execute(select(MedicineName.key, MedicineName.medicine_id))}
    # A group is a medicine on the list, or (only in a bill still to check) a name that is not on it yet.
    line_ids: dict[str, list[str]] = {m.id: [] for m in meds.values() if not m.hidden}
    in_names, in_batches = by != "batch" or not squashed, by != "name"
    by_name = {i for i in line_ids if in_names and (not squashed or _name_matches(meds[i].name, words, squashed))}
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
        if in_names and (not squashed or _name_matches(name or "", words, squashed)):
            by_name.add(group)
        if squashed and in_batches and (batch.startswith(squashed) if len(squashed) == 1 else squashed in batch):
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
    histories = _mrp_history(db, [g for g in shown if g in meds])
    out = []
    for group in shown:
        lines = [by_id[i] for i in sorted(line_ids[group], key=order.__getitem__)]
        med = meds.get(group)
        checked = [r for r in lines if r[1].status == "confirmed"] or lines  # an unchecked price never counts as the latest
        history = histories.get(group, []) if med else [{"mrp_minor": lines[0][0].mrp_minor}]  # not on the list yet
        hits = batch_hits.get(group, set())
        purchases = [
            {"line": ln, "bill": bill, "supplier": sup, "batch_hit": ln.id in hits}
            for ln, bill, sup in lines
        ]
        main = min(purchases, key=lambda p: (not p["batch_hit"], batch_no_key(p["line"].batch_no) != squashed), default=None)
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
                "main": main,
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
    db.info[_CHANGED] = True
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
            raise SameMedicineError(med, other)
        before |= {
            "joined_into": other.id,
            "names": list(db.scalars(select(MedicineName.key).where(MedicineName.medicine_id == med.id))),
            "price_ids": list(db.scalars(select(MedicinePrice.id).where(MedicinePrice.medicine_id == med.id))),
        }
        for table in (MedicineName, MedicinePrice):
            db.execute(update(table).where(table.medicine_id == med.id).values(medicine_id=other.id))
        db.execute(delete(Medicine).where(Medicine.id == med.id))
        db.expire_all()
        lost_mrp, med = med.mrp_minor, other
        med.hidden = False
        _set_mrp(db, med, med.mrp_minor or lost_mrp)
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
    db.info[_CHANGED] = True
    med = _get_medicine(db, medicine_id)
    if med.hidden != hidden:
        med.hidden = hidden
        db.flush()
        record_audit(db, action="medicine.hide" if hidden else "medicine.show", entity="medicine", entity_id=med.id,
                     staff_id=staff_id, device_label=device_label, before={"hidden": not hidden}, after={"hidden": hidden})
    return med


def dataset_csv(db: Session) -> bytes:
    """The data set: a new row each time the MRP or the buying rate of a medicine changes, the old ones beside it.

    Rates are as printed on the bill (before GST). Items marked "not a medicine" are in it too (the owner's choice);
    MRPs still waiting for an answer, or answered No, are not.

    shortcut: an MRP that came back after another one counts as an old batch and gets no row; add one if real
    price cuts back to an old MRP ever matter.
    """
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["medicine", "date", "mrp", "rate", "old_mrp", "old_rate"])
    rows = db.execute(
        select(Medicine.id, Medicine.name, MedicinePrice.seen_on, MedicinePrice.mrp_minor, MedicinePrice.rate_minor)
        .outerjoin(MedicinePrice, (MedicinePrice.medicine_id == Medicine.id) & (MedicinePrice.in_list == "yes"))
        .order_by(Medicine.name, Medicine.id, MedicinePrice.seen_on, MedicinePrice.id)
    )
    last_id = mrp = rate = None
    seen: set[int | None] = set()
    for med_id, name, seen_on, new_mrp, new_rate in rows:
        first = med_id != last_id
        if first:
            last_id, mrp, rate = med_id, None, None
            seen = set()
        if new_mrp in seen and new_mrp != mrp:
            continue
        seen.add(new_mrp)
        new_rate = new_rate or rate  # not on the bill: no change known
        if first or (new_mrp, new_rate) != (mrp, rate):
            safe = f"'{name}" if name[:1] in "=+-@" else name  # Excel would run it as a formula
            writer.writerow([safe, seen_on or "", *(f"{v / 100:.2f}" if v else "" for v in (new_mrp, new_rate, mrp, rate))])
        mrp, rate = new_mrp, new_rate
    return out.getvalue().encode("utf-8-sig")


def dataset_path() -> Path:
    return get_settings().data_dir / "dataset" / "medicine_prices.csv"


def save_dataset() -> None:
    """Write the data set file. If it would lose rows (a new or older database), the old file stays beside it."""
    path = dataset_path()
    try:
        with _file_lock, db_session() as db:
            data = dataset_csv(db)
            old = path.read_bytes() if path.exists() else b""
            if data == old or data.count(b"\n") == 1:  # nothing new, or an empty list: never write that over the file
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            kept = path.with_name(f"medicine_prices-before-{today_iso()}.csv")
            if data.count(b"\n") < old.count(b"\n") and not kept.exists():
                kept.write_bytes(old)
            temp = path.with_suffix(".tmp")
            temp.write_bytes(data)
            os.replace(temp, path)
    except Exception:  # open in Excel, disk full: the bill is saved already; the next change or start writes it again
        logger.exception("The data set file could not be written")


@event.listens_for(Session, "after_commit")
def _save_dataset_after_commit(session: Session) -> None:
    if session.info.pop(_CHANGED, False):
        save_dataset()
