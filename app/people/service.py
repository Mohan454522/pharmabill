"""People and shop settings: staff, key/value settings, the owner PIN, and who saved a record first."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditLog, record_audit
from app.core.errors import InputError, VersionConflictError
from app.core.ids import new_id, utc_now_iso
from app.people.models import MENUS, Setting, Staff

DEFAULT_SETTINGS: dict[str, Any] = {
    "shop_name": "",
    "currency": "INR",
    "total_tolerance_minor": 200,
    "default_credit_days": 21,
    "payment_modes": ["Cash", "UPI", "Bank transfer", "Cheque", "Card"],
    # Owner's switch: staff need the PIN for payments, bank entries and credit notes.
    "pin_for_staff_money": True,
}


SECRET_SETTING_KEYS = {"pin_hash", "pin_secret"}


def ensure_default_settings(db: Session) -> None:
    """Seed missing default setting keys without overwriting existing values."""
    now = utc_now_iso()
    for key, val in DEFAULT_SETTINGS.items():
        if db.get(Setting, key) is None:
            db.add(Setting(key=key, value_json=json.dumps(val), updated_at=now))
    db.flush()


def get_setting(db: Session, key: str, default: Any = None) -> Any:
    """Read a JSON-decoded setting value."""
    row = db.get(Setting, key)
    if row is None:
        return DEFAULT_SETTINGS.get(key, default)
    return json.loads(row.value_json)


def set_setting(
    db: Session,
    key: str,
    value: Any,
    *,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> None:
    """Persist a setting value and record an audit entry."""
    row = db.get(Setting, key)
    before = json.loads(row.value_json) if row is not None else None
    now = utc_now_iso()
    encoded = json.dumps(value, ensure_ascii=False)
    if row is None:
        row = Setting(key=key, value_json=encoded, updated_at=now)
        db.add(row)
    else:
        row.value_json = encoded
        row.updated_at = now
    db.flush()

    record_audit(
        db,
        action="setting.update",
        entity="setting",
        entity_id=key,
        staff_id=staff_id,
        device_label=device_label,
        before="(hidden)" if key in SECRET_SETTING_KEYS else before,
        after="(hidden)" if key in SECRET_SETTING_KEYS else value,
    )


def get_shop_name(db: Session) -> str:
    """Return configured shop name or empty string if not yet bootstrapped."""
    val = get_setting(db, "shop_name", "")
    return str(val or "").strip()


# ---- Shop PIN -----------------------------------------------------------------------------
# The PIN is the owner's secret. It guards the owner's name and owner-only actions (settings,
# voids, edits of confirmed bills, opening balances, staff), and, when the owner's switch
# "pin_for_staff_money" is on, payments, bank entries and credit notes. No PIN set = no question asked.

PIN_UNLOCK_MINUTES = 30
_PIN_ITERATIONS = 120_000


def _pin_digest(pin: str, salt: str) -> str:
    import hashlib

    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), _PIN_ITERATIONS).hex()


def pin_is_set(db: Session) -> bool:
    return bool(get_setting(db, "pin_hash", ""))


def valid_pin_format(pin: str) -> bool:
    return len(pin) == 4 and pin.isdigit()


def set_pin(db: Session, pin: str | None, *, staff_id: str | None = None, device_label: str = "unknown") -> None:
    """Set a new 4-digit PIN, or remove it with None. Any device unlocked before must ask again."""
    import secrets

    if pin is None:
        set_setting(db, "pin_hash", "", staff_id=staff_id, device_label=device_label)
        return
    if not valid_pin_format(pin):
        raise ValueError("PIN must be exactly 4 digits.")
    salt = secrets.token_hex(16)
    # The audit log keeps "before/after" values: only the salted hash is ever stored.
    set_setting(db, "pin_hash", f"{salt}${_pin_digest(pin, salt)}", staff_id=staff_id, device_label=device_label)
    set_setting(db, "pin_secret", secrets.token_hex(32), staff_id=staff_id, device_label=device_label)


def check_pin(db: Session, pin: str) -> bool:
    import hmac

    stored = str(get_setting(db, "pin_hash", "") or "")
    if "$" not in stored or not valid_pin_format(pin or ""):
        return False
    salt, digest = stored.split("$", 1)
    return hmac.compare_digest(_pin_digest(pin, salt), digest)


def make_unlock_token(db: Session, now_ts: int) -> str:
    """Cookie value proving this device typed the PIN in the last PIN_UNLOCK_MINUTES."""
    import hashlib
    import hmac

    expires = now_ts + PIN_UNLOCK_MINUTES * 60
    secret = str(get_setting(db, "pin_secret", "") or "")
    sig = hmac.new(secret.encode(), str(expires).encode(), hashlib.sha256).hexdigest()
    return f"{expires}.{sig}"


def unlock_token_ok(db: Session, token: str | None, now_ts: int) -> bool:
    import hashlib
    import hmac

    if not token or "." not in token:
        return False
    expires_txt, sig = token.split(".", 1)
    if not expires_txt.isdigit() or int(expires_txt) < now_ts:
        return False
    secret = str(get_setting(db, "pin_secret", "") or "")
    if not secret:
        return False
    good = hmac.new(secret.encode(), expires_txt.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(good, sig)


def set_staff_menus(
    db: Session, *, staff_id: str, menus: list[str], actor_staff_id: str | None = None, device_label: str = "unknown"
) -> None:
    """The menus a staff member sees. The owner always sees all."""
    person = get_staff_by_id(db, staff_id)
    if person is None or person.is_owner:
        raise InputError("Pick a staff member.")
    before, person.menus = person.menus, ",".join(m for m in MENUS if m in menus)
    db.flush()
    record_audit(db, action="staff.menus", entity="staff", entity_id=person.id, staff_id=actor_staff_id,
                 device_label=device_label, before={"menus": before}, after={"menus": person.menus})


def check_record_version(
    db: Session,
    *,
    entity: str,
    entity_id: str,
    current_version: int,
    updated_at: str,
    expected_version: int | None,
) -> None:
    """Enforce optimistic-lock version check naming who modified first."""
    if expected_version is None or expected_version == current_version:
        return
    latest_log = db.scalar(
        select(AuditLog)
        .where(AuditLog.entity == entity, AuditLog.entity_id == entity_id)
        .order_by(AuditLog.time.desc(), AuditLog.id.desc())
        .limit(1)
    )
    who = "another staff member"
    when = updated_at
    if latest_log is not None:
        when = latest_log.time
        if latest_log.staff_id:
            st = db.get(Staff, latest_log.staff_id)
            if st is not None:
                who = st.name
    raise VersionConflictError(entity_id, who, when)


def list_active_staff(db: Session) -> list[Staff]:
    """Return active staff members sorted alphabetically."""
    stmt = select(Staff).where(Staff.active.is_(True)).order_by(Staff.name.asc())
    return list(db.scalars(stmt).all())


def has_any_staff(db: Session) -> bool:
    """Return True if at least one staff member exists."""
    count = db.scalar(select(func.count(Staff.id))) or 0
    return count > 0


def get_staff_by_id(db: Session, staff_id: str | None) -> Staff | None:
    """Look up an active staff record by ULID."""
    if not staff_id:
        return None
    staff = db.get(Staff, staff_id)
    if staff is not None and staff.active:
        return staff
    return None


def create_staff(
    db: Session,
    *,
    name: str,
    role: str = "staff",
    actor_staff_id: str | None = None,
    device_label: str = "unknown",
) -> Staff:
    """Create a new staff member (case-insensitive uniqueness check)."""
    clean_name = " ".join(name.strip().split())
    if not clean_name:
        raise ValueError("Staff name cannot be empty.")

    existing = db.scalar(select(Staff).where(func.lower(Staff.name) == clean_name.lower()))
    if existing is not None:
        raise ValueError(f"Staff member '{clean_name}' already exists.")

    staff = Staff(
        id=new_id(),
        name=clean_name,
        active=True,
        role=role,
        created_at=utc_now_iso(),
    )
    db.add(staff)
    db.flush()

    record_audit(
        db,
        action="staff.create",
        entity="staff",
        entity_id=staff.id,
        staff_id=actor_staff_id or staff.id,
        device_label=device_label,
        after={"id": staff.id, "name": staff.name, "role": staff.role},
    )
    return staff
