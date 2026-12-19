"""Staff bootstrap, listing, and lookup services (D2a)."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.ids import new_id, utc_now_iso
from app.ledger.models import Staff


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
