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
}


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
        before=before,
        after=value,
    )


def get_shop_name(db: Session) -> str:
    """Return configured shop name or empty string if not yet bootstrapped."""
    val = get_setting(db, "shop_name", "")
    return str(val or "").strip()
