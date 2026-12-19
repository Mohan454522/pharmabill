"""Install-wide settings management."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.ids import utc_now_iso
from app.ledger.models import Setting

DEFAULT_SETTINGS: dict[str, Any] = {
    "shop_name": "",
    "currency": "INR",
    "total_tolerance_minor": 200,
    "default_credit_days": 21,
    "payment_modes": ["Cash", "UPI", "Bank transfer", "Cheque", "Card"],
    # Owner's switch: staff need the PIN for payments, bank entries and credit notes.
    "pin_for_staff_money": True,
}


_SECRET_KEYS = {"pin_hash", "pin_secret"}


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
        before="(hidden)" if key in _SECRET_KEYS else before,
        after="(hidden)" if key in _SECRET_KEYS else value,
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
