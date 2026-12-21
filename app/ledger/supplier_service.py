"""Supplier lookup, creation, and Slice 2 full master maintenance."""

from __future__ import annotations

from datetime import date
import json
import re
from difflib import SequenceMatcher

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.db import acquire_write_lock
from app.core.ids import new_id, utc_now_iso
from app.ledger.models import Supplier

_SPACE_RE = re.compile(r"\s+")


def get_supplier(db: Session, supplier_id: str | None) -> Supplier | None:
    """Return active or inactive supplier by ULID."""
    if not supplier_id:
        return None
    return db.get(Supplier, supplier_id)


def normalise_name(name: str) -> str:
    return _SPACE_RE.sub(" ", name.strip().upper())


def list_suppliers(db: Session) -> list[Supplier]:
    """Return active suppliers ordered by name."""
    stmt = select(Supplier).where(Supplier.active.is_(True)).order_by(Supplier.name.asc())
    return list(db.scalars(stmt).all())


def _gstin_is_valid(gstin: str) -> bool:
    """15 characters with a correct check letter (so an OCR misread does not block a match)."""
    from app.ocr.parser import validate_gstin_checksum

    return len(gstin) == 15 and validate_gstin_checksum(gstin)


def find_supplier_by_gstin(db: Session, gstin: str | None) -> Supplier | None:
    """Match an active supplier by exact 15-char GSTIN."""
    if not gstin:
        return None
    norm = gstin.strip().upper()
    stmt = select(Supplier).where(Supplier.active.is_(True), func.upper(Supplier.gstin) == norm)
    return db.scalar(stmt)


def parse_aliases_csv(raw: str | None) -> list[str]:
    """Parse comma-separated payee/owner aliases deduplicated preserving case."""
    if not raw:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for part in raw.split(","):
        cleaned = _SPACE_RE.sub(" ", part.strip())
        if cleaned and normalise_name(cleaned) not in seen:
            seen.add(normalise_name(cleaned))
            out.append(cleaned)
    return out


def format_aliases_csv(aliases_json: str | None) -> str:
    """Format stored aliases_json array cleanly as comma-separated text."""
    try:
        data = json.loads(aliases_json or "[]")
    except json.JSONDecodeError:
        return ""
    if not isinstance(data, list):
        return ""
    return ", ".join(str(x).strip() for x in data if str(x).strip())


def match_supplier(db: Session, *, gstin: str | None, name: str | None) -> tuple[Supplier | None, float]:
    """Match supplier by GSTIN first, then by exact alias/name or SequenceMatcher (>=0.78).

    When the bill shows a well-formed GSTIN that no supplier has, a supplier whose own GSTIN is
    different is never picked by name: "GRAND PHARMA" must not become "RAJA PHARMA" just because
    the names look alike. Staff then choose or add the supplier themselves.
    """
    by_gstin = find_supplier_by_gstin(db, gstin)
    if by_gstin is not None:
        return by_gstin, 1.0

    if not name:
        return None, 0.0
    read_gstin = (gstin or "").strip().upper()
    if not _gstin_is_valid(read_gstin):
        read_gstin = ""

    target = normalise_name(name)
    target_compact = target.replace(" ", "")
    best_supplier: Supplier | None = None
    best_score = 0.0
    for supplier in list_suppliers(db):
        own_gstin = (supplier.gstin or "").strip().upper()
        if read_gstin and own_gstin and own_gstin != read_gstin:
            continue  # a different registered business, however similar the name
        candidates = [supplier.name]
        try:
            aliases = json.loads(supplier.aliases_json or "[]")
            if isinstance(aliases, list):
                candidates.extend(str(a) for a in aliases)
        except json.JSONDecodeError:
            pass
        for cand in candidates:
            nc = normalise_name(cand)
            if not nc:
                continue
            if nc == target or nc.replace(" ", "") == target_compact:
                return supplier, 1.0
            score = SequenceMatcher(None, target, nc).ratio()
            if score > best_score:
                best_score = score
                best_supplier = supplier
    if best_score >= 0.78:
        return best_supplier, best_score
    return None, best_score


def _clean_opt_text(val: str | None, *, max_len: int | None = None) -> str | None:
    if not val or not val.strip():
        return None
    cleaned = _SPACE_RE.sub(" ", val.strip())
    return cleaned[:max_len] if max_len else cleaned


def _clean_supplier_fields(
    *,
    name: str,
    gstin: str | None,
    phone: str | None,
    email: str | None = None,
    address: str | None = None,
    licence_no: str | None = None,
    credit_days: int = 0,
    opening_balance_minor: int = 0,
    opening_balance_date: str | None = None,
    notes: str | None = None,
) -> dict[str, object]:
    """Validate and normalise shared supplier master fields (FR-LED-01)."""
    clean_name = _SPACE_RE.sub(" ", name.strip())
    if not clean_name:
        raise ValueError("Supplier name cannot be empty.")

    clean_gstin = gstin.strip().upper() if gstin and gstin.strip() else None
    if clean_gstin and len(clean_gstin) > 15:
        raise ValueError("GSTIN must be 15 characters or fewer.")

    clean_open_date: str | None = None
    if opening_balance_date and opening_balance_date.strip():
        try:
            clean_open_date = date.fromisoformat(opening_balance_date.strip()).isoformat()
        except ValueError as exc:
            raise ValueError("Opening balance date must be YYYY-MM-DD.") from exc

    return {
        "name": clean_name,
        "gstin": clean_gstin,
        "phone": _clean_opt_text(phone, max_len=40),
        "email": _clean_opt_text(email, max_len=120),
        "address": address.strip() if address and address.strip() else None,
        "licence_no": _clean_opt_text(licence_no, max_len=120),
        "credit_days": max(0, int(credit_days)),
        "opening_balance_minor": int(opening_balance_minor),
        "opening_balance_date": clean_open_date,
        "notes": notes.strip() if notes and notes.strip() else None,
    }


def create_supplier(
    db: Session,
    *,
    name: str,
    gstin: str | None = None,
    phone: str | None = None,
    email: str | None = None,
    address: str | None = None,
    licence_no: str | None = None,
    credit_days: int | None = None,
    opening_balance_minor: int = 0,
    opening_balance_date: str | None = None,
    aliases: list[str] | None = None,
    notes: str | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> Supplier:
    """Create a supplier record (Slice 1A inline Add & Slice 2 full supplier fields).

    Credit days left blank (None) take the shop's default from Settings (21 unless changed),
    so new suppliers' bills can become overdue.
    """
    if credit_days is None:
        from app.ledger.settings_service import get_setting

        credit_days = int(get_setting(db, "default_credit_days", 21) or 0)
    cleaned = _clean_supplier_fields(
        name=name,
        gstin=gstin,
        phone=phone,
        email=email,
        address=address,
        licence_no=licence_no,
        credit_days=credit_days,
        opening_balance_minor=opening_balance_minor,
        opening_balance_date=opening_balance_date,
        notes=notes,
    )
    aliases_clean = parse_aliases_csv(", ".join(aliases)) if aliases else []
    now = utc_now_iso()
    supplier = Supplier(
        id=new_id(),
        name=str(cleaned["name"]),
        gstin=cleaned["gstin"],  # type: ignore[arg-type]
        phone=cleaned["phone"],  # type: ignore[arg-type]
        email=cleaned["email"],  # type: ignore[arg-type]
        address=cleaned["address"],  # type: ignore[arg-type]
        licence_no=cleaned["licence_no"],  # type: ignore[arg-type]
        credit_days=int(cleaned["credit_days"]),  # type: ignore[arg-type]
        opening_balance_minor=int(cleaned["opening_balance_minor"]),  # type: ignore[arg-type]
        opening_balance_date=cleaned["opening_balance_date"],  # type: ignore[arg-type]
        aliases_json=json.dumps(aliases_clean, ensure_ascii=False),
        notes=cleaned["notes"],  # type: ignore[arg-type]
        created_at=now,
        updated_at=now,
    )
    db.add(supplier)
    db.flush()

    record_audit(
        db,
        action="supplier.create",
        entity="supplier",
        entity_id=supplier.id,
        staff_id=staff_id,
        device_label=device_label,
        after={
            "id": supplier.id,
            "name": supplier.name,
            "gstin": supplier.gstin,
            "phone": supplier.phone,
            "credit_days": supplier.credit_days,
            "opening_balance_minor": supplier.opening_balance_minor,
        },
    )
    return supplier


def update_supplier(
    db: Session,
    *,
    supplier_id: str,
    name: str,
    gstin: str | None = None,
    phone: str | None = None,
    email: str | None = None,
    address: str | None = None,
    licence_no: str | None = None,
    credit_days: int | None = None,
    opening_balance_minor: int | None = None,
    opening_balance_date: str | None = None,
    aliases: list[str] | None = None,
    notes: str | None = None,
    expected_version: int | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> Supplier:
    """Update a supplier record. None (a blank box) keeps the old value of credit days, opening
    balance and the other optional fields.

    A lower opening balance moves the excess of payments/credit notes put on it to on-account
    credit in the same transaction; the amount moved is left on `_rebalanced_on_account_minor`.
    """
    from app.ledger.ledger_service import rebalance_supplier_opening_allocations  # ledger_service imports this module

    acquire_write_lock(db)
    supplier = db.get(Supplier, supplier_id)
    if supplier is None or not supplier.active:
        raise ValueError("Supplier not found.")
    if expected_version is not None and supplier.version != expected_version:
        raise ValueError("Supplier was modified by another user. Reload before saving.")

    eff_opening = supplier.opening_balance_minor if opening_balance_minor is None else opening_balance_minor
    cleaned = _clean_supplier_fields(
        name=name,
        gstin=gstin,
        phone=phone,
        email=email if email is not None else supplier.email,
        address=address if address is not None else supplier.address,
        licence_no=licence_no if licence_no is not None else supplier.licence_no,
        credit_days=supplier.credit_days if credit_days is None else credit_days,
        opening_balance_minor=eff_opening,
        opening_balance_date=opening_balance_date if opening_balance_date is not None else supplier.opening_balance_date,
        notes=notes if notes is not None else supplier.notes,
    )
    before = {
        "id": supplier.id,
        "name": supplier.name,
        "gstin": supplier.gstin,
        "phone": supplier.phone,
        "email": supplier.email,
        "address": supplier.address,
        "licence_no": supplier.licence_no,
        "credit_days": supplier.credit_days,
        "opening_balance_minor": supplier.opening_balance_minor,
        "opening_balance_date": supplier.opening_balance_date,
        "aliases_json": supplier.aliases_json,
        "notes": supplier.notes,
        "version": supplier.version,
    }

    supplier.name = str(cleaned["name"])
    supplier.gstin = cleaned["gstin"]  # type: ignore[assignment]
    supplier.phone = cleaned["phone"]  # type: ignore[assignment]
    supplier.email = cleaned["email"]  # type: ignore[assignment]
    supplier.address = cleaned["address"]  # type: ignore[assignment]
    supplier.licence_no = cleaned["licence_no"]  # type: ignore[assignment]
    supplier.credit_days = int(cleaned["credit_days"])  # type: ignore[arg-type]
    supplier.opening_balance_minor = int(cleaned["opening_balance_minor"])  # type: ignore[arg-type]
    supplier.opening_balance_date = cleaned["opening_balance_date"]  # type: ignore[assignment]
    if aliases is not None:
        supplier.aliases_json = json.dumps(parse_aliases_csv(", ".join(aliases)), ensure_ascii=False)
    supplier.notes = cleaned["notes"]  # type: ignore[assignment]
    supplier.version += 1
    supplier.updated_at = utc_now_iso()
    db.flush()

    record_audit(
        db,
        action="supplier.update",
        entity="supplier",
        entity_id=supplier.id,
        staff_id=staff_id,
        device_label=device_label,
        before=before,
        after={
            "id": supplier.id,
            "name": supplier.name,
            "gstin": supplier.gstin,
            "phone": supplier.phone,
            "credit_days": supplier.credit_days,
            "opening_balance_minor": supplier.opening_balance_minor,
            "opening_balance_date": supplier.opening_balance_date,
            "aliases_json": supplier.aliases_json,
            "version": supplier.version,
        },
    )
    moved = rebalance_supplier_opening_allocations(
        db, supplier_id=supplier.id, staff_id=staff_id, device_label=device_label
    )
    setattr(supplier, "_rebalanced_on_account_minor", moved)
    return supplier


def add_supplier_alias(
    db: Session,
    *,
    supplier_id: str,
    alias: str,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> Supplier:
    """Save an owner/GPay payee alias onto supplier_id so future payments match automatically."""
    sup = db.get(Supplier, supplier_id)
    if sup is None or not sup.active:
        raise ValueError("Supplier not found.")
    clean = _SPACE_RE.sub(" ", (alias or "").strip())
    if not clean:
        return sup
    existing = parse_aliases_csv(format_aliases_csv(sup.aliases_json))
    if normalise_name(clean) in {normalise_name(x) for x in existing} or normalise_name(clean) == normalise_name(sup.name):
        return sup
    updated_list = existing + [clean]
    sup.aliases_json = json.dumps(updated_list, ensure_ascii=False)
    sup.version += 1
    sup.updated_at = utc_now_iso()
    db.flush()
    record_audit(
        db,
        action="supplier.add_alias",
        entity="supplier",
        entity_id=sup.id,
        staff_id=staff_id,
        device_label=device_label,
        after={"alias_added": clean, "aliases": updated_list},
    )
    return sup
