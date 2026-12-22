"""Bank accounts and passbook entries; the passbook with its running balance."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.bank.models import BankAccount, BankTransaction
from app.core.audit import record_audit
from app.core.db import acquire_write_lock
from app.core.ids import new_id, today_iso, utc_now_iso


@dataclass(frozen=True)
class BankAccountSummary:
    account: BankAccount
    opening_balance_minor: int
    deposits_minor: int
    withdrawals_minor: int
    supplier_outflows_minor: int
    adjustments_net_minor: int
    current_balance_minor: int
    tx_count: int


def is_before_opening(acc: BankAccount, tx: BankTransaction) -> bool:
    """An entry dated before the opening-balance date is already inside the opening balance.

    It is listed (marked) but never added on top. A zero opening balance has no real "as of"
    date (the form fills today's date), so then every entry counts.
    """
    return bool(acc.opening_balance_minor and acc.opening_balance_date and tx.tx_date < acc.opening_balance_date)


def list_bank_accounts(db: Session) -> list[BankAccount]:
    return list(
        db.scalars(
            select(BankAccount)
            .where(BankAccount.active.is_(True))
            .order_by(BankAccount.is_default.desc(), BankAccount.created_at.asc())
        ).all()
    )


def get_bank_account(db: Session, account_id: str | None) -> BankAccount | None:
    if not account_id:
        return None
    return db.get(BankAccount, account_id)


def get_default_bank_account(db: Session) -> BankAccount | None:
    acc = db.scalar(
        select(BankAccount).where(BankAccount.active.is_(True), BankAccount.is_default.is_(True)).limit(1)
    )
    if acc is not None:
        return acc
    return db.scalar(select(BankAccount).where(BankAccount.active.is_(True)).order_by(BankAccount.created_at.asc()).limit(1))


def match_bank_account_hint(
    db: Session,
    *,
    bank_name_hint: str | None = None,
    account_number_hint: str | None = None,
) -> BankAccount | None:
    accounts = list_bank_accounts(db)
    if not accounts:
        return None
    if account_number_hint:
        hint = account_number_hint.strip()
        for acc in accounts:
            if acc.account_number and (hint in acc.account_number or acc.account_number.endswith(hint)):
                return acc
    if bank_name_hint:
        up = bank_name_hint.strip().upper()
        for acc in accounts:
            if up in acc.bank_name.upper() or up in acc.name.upper():
                return acc
    return get_default_bank_account(db)


def create_bank_account(
    db: Session,
    *,
    name: str,
    bank_name: str,
    account_number: str | None = None,
    ifsc: str | None = None,
    opening_balance_minor: int = 0,
    opening_balance_date: str | None = None,
    is_default: bool = True,
    notes: str | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> BankAccount:
    clean_name = " ".join((name or "").strip().split())
    if not clean_name:
        raise ValueError("Account display name is required.")
    clean_bank = " ".join((bank_name or "").strip().split())
    if not clean_bank:
        raise ValueError("Bank name is required.")

    clean_date = (opening_balance_date or "").strip() or today_iso()
    try:
        clean_date = date.fromisoformat(clean_date).isoformat()
    except ValueError as exc:
        raise ValueError("Opening balance date must be YYYY-MM-DD.") from exc

    existing_accs = list_bank_accounts(db)
    eff_default = bool(is_default) or len(existing_accs) == 0
    if eff_default:
        for row in existing_accs:
            row.is_default = False

    now = utc_now_iso()
    acc = BankAccount(
        id=new_id(),
        name=clean_name[:120],
        bank_name=clean_bank[:120],
        account_number=account_number.strip()[:40] if account_number and account_number.strip() else None,
        ifsc=ifsc.strip().upper()[:20] if ifsc and ifsc.strip() else None,
        opening_balance_minor=int(opening_balance_minor),
        opening_balance_date=clean_date,
        is_default=eff_default,
        notes=notes.strip() if notes and notes.strip() else None,
        created_at=now,
        updated_at=now,
    )
    db.add(acc)
    db.flush()

    record_audit(
        db,
        action="bank_account.create",
        entity="bank_account",
        entity_id=acc.id,
        staff_id=staff_id,
        device_label=device_label,
        after={
            "name": acc.name,
            "bank_name": acc.bank_name,
            "account_number": acc.account_number,
            "opening_balance_minor": acc.opening_balance_minor,
        },
    )
    return acc


def update_bank_account(
    db: Session,
    *,
    account_id: str,
    name: str,
    bank_name: str,
    account_number: str | None = None,
    ifsc: str | None = None,
    opening_balance_minor: int = 0,
    opening_balance_date: str | None = None,
    is_default: bool = False,
    notes: str | None = None,
    expected_version: int | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> BankAccount:
    acc = db.get(BankAccount, account_id)
    if acc is None or not acc.active:
        raise ValueError("Bank account not found.")
    if expected_version is not None and acc.version != expected_version:
        raise ValueError("Bank account changed by another user. Reload before saving.")

    clean_name = " ".join((name or "").strip().split())
    if not clean_name:
        raise ValueError("Account display name is required.")

    clean_date = (opening_balance_date or "").strip() or acc.opening_balance_date or today_iso()
    try:
        clean_date = date.fromisoformat(clean_date).isoformat()
    except ValueError as exc:
        raise ValueError("Opening balance date must be YYYY-MM-DD.") from exc

    if is_default:
        for row in list_bank_accounts(db):
            if row.id != acc.id:
                row.is_default = False

    before = {"name": acc.name, "opening_balance_minor": acc.opening_balance_minor, "version": acc.version}
    acc.name = clean_name[:120]
    acc.bank_name = " ".join((bank_name or "").strip().split())[:120] or acc.bank_name
    acc.account_number = account_number.strip()[:40] if account_number and account_number.strip() else None
    acc.ifsc = ifsc.strip().upper()[:20] if ifsc and ifsc.strip() else None
    acc.opening_balance_minor = int(opening_balance_minor)
    acc.opening_balance_date = clean_date
    acc.is_default = bool(is_default or acc.is_default)
    acc.notes = notes.strip() if notes and notes.strip() else None
    acc.version += 1
    acc.updated_at = utc_now_iso()
    db.flush()

    record_audit(
        db,
        action="bank_account.update",
        entity="bank_account",
        entity_id=acc.id,
        staff_id=staff_id,
        device_label=device_label,
        before=before,
        after={"name": acc.name, "opening_balance_minor": acc.opening_balance_minor, "version": acc.version},
    )
    return acc


def record_bank_transaction(
    db: Session,
    *,
    bank_account_id: str,
    tx_date: str,
    kind: str,
    signed_amount_minor: int,
    payment_id: str | None = None,
    document_id: str | None = None,
    reference: str | None = None,
    notes: str | None = None,
    request_id: str | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> BankTransaction:
    """Append a confirmed BankTransaction (deposit +, withdrawal -, adjustment +/-, supplier_payment -)."""
    if request_id:
        existing = db.scalar(select(BankTransaction).where(BankTransaction.request_id == request_id))
        if existing is not None:
            return existing

    acc = db.get(BankAccount, bank_account_id)
    if acc is None or not acc.active:
        raise ValueError("Bank account not found.")
    if kind not in {"deposit", "withdrawal", "adjustment", "supplier_payment", "supplier_refund"}:
        raise ValueError("Invalid bank transaction type.")
    if signed_amount_minor == 0:
        raise ValueError("Transaction amount must be non-zero.")
    try:
        clean_date = date.fromisoformat((tx_date or "").strip()).isoformat()
    except ValueError as exc:
        raise ValueError("Transaction date must be YYYY-MM-DD.") from exc

    now = utc_now_iso()
    tx = BankTransaction(
        id=new_id(),
        bank_account_id=acc.id,
        tx_date=clean_date,
        kind=kind,
        signed_amount_minor=int(signed_amount_minor),
        payment_id=payment_id,
        document_id=document_id,
        reference=reference.strip()[:120] if reference and reference.strip() else None,
        notes=notes.strip() if notes and notes.strip() else None,
        status="confirmed",
        request_id=request_id or None,
        entered_by=staff_id,
        created_at=now,
        updated_at=now,
    )
    db.add(tx)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if request_id:
            existing = db.scalar(select(BankTransaction).where(BankTransaction.request_id == request_id))
            if existing is not None:
                return existing
        raise ValueError("Duplicate bank transaction.") from exc

    record_audit(
        db,
        action="bank_tx.create",
        entity="bank_transaction",
        entity_id=tx.id,
        staff_id=staff_id,
        device_label=device_label,
        after={
            "bank_account_id": acc.id,
            "tx_date": clean_date,
            "kind": kind,
            "signed_amount_minor": tx.signed_amount_minor,
            "payment_id": payment_id,
            "document_id": document_id,
        },
    )
    return tx


def void_bank_transaction(
    db: Session,
    *,
    tx_id: str,
    reason: str,
    staff_id: str | None = None,
    device_label: str = "unknown",
) -> BankTransaction:
    acquire_write_lock(db)
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise ValueError("Reason is required to void a bank entry.")
    tx = db.get(BankTransaction, tx_id)
    if tx is None:
        raise ValueError("Bank transaction not found.")
    if tx.status == "void":
        return tx
    if tx.kind == "supplier_payment":
        raise ValueError("This bank entry belongs to a supplier payment. Void the payment instead.")
    tx.status = "void"
    tx.request_id = None
    tx.updated_at = utc_now_iso()
    db.flush()
    record_audit(
        db,
        action="bank_tx.void",
        entity="bank_transaction",
        entity_id=tx.id,
        staff_id=staff_id,
        device_label=device_label,
        after={"status": "void"},
        reason=clean_reason,
    )
    return tx


def get_bank_account_summary(db: Session, account_id: str) -> BankAccountSummary:
    acc = db.get(BankAccount, account_id)
    if acc is None:
        raise ValueError("Bank account not found.")

    rows = [
        r
        for r in db.scalars(
            select(BankTransaction).where(
                BankTransaction.bank_account_id == account_id,
                BankTransaction.status == "confirmed",
            )
        ).all()
        if not is_before_opening(acc, r)
    ]
    deposits = sum(r.signed_amount_minor for r in rows if r.kind == "deposit")
    withdrawals = sum(-r.signed_amount_minor for r in rows if r.kind == "withdrawal")
    sup_outflows = sum(-r.signed_amount_minor for r in rows if r.kind == "supplier_payment")
    adjustments_net = sum(r.signed_amount_minor for r in rows if r.kind in {"adjustment", "supplier_refund"})
    net_delta = sum(r.signed_amount_minor for r in rows)

    return BankAccountSummary(
        account=acc,
        opening_balance_minor=int(acc.opening_balance_minor or 0),
        deposits_minor=deposits,
        withdrawals_minor=withdrawals,
        supplier_outflows_minor=sup_outflows,
        adjustments_net_minor=adjustments_net,
        current_balance_minor=int(acc.opening_balance_minor or 0) + net_delta,
        tx_count=len(rows),
    )


def list_bank_account_summaries(db: Session) -> list[BankAccountSummary]:
    return [get_bank_account_summary(db, acc.id) for acc in list_bank_accounts(db)]


def get_bank_passbook(
    db: Session,
    *,
    bank_account_id: str,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    acc = db.get(BankAccount, bank_account_id)
    if acc is None:
        raise ValueError("Bank account not found.")

    clean_from = date.fromisoformat(date_from.strip()).isoformat() if date_from and date_from.strip() else None
    clean_to = date.fromisoformat(date_to.strip()).isoformat() if date_to and date_to.strip() else None

    rows = list(
        db.scalars(
            select(BankTransaction)
            .where(BankTransaction.bank_account_id == bank_account_id)
            .order_by(BankTransaction.tx_date.asc(), BankTransaction.created_at.asc(), BankTransaction.id.asc())
        ).all()
    )

    period_open = int(acc.opening_balance_minor or 0)
    visible: list[dict[str, Any]] = []
    for r in rows:
        before = is_before_opening(acc, r)
        if clean_from and r.tx_date < clean_from:
            if r.status == "confirmed" and not before:
                period_open += r.signed_amount_minor
            continue
        if clean_to and r.tx_date > clean_to:
            continue
        visible.append({"tx": r, "before_opening": before})

    running = period_open
    for item in visible:
        tx: BankTransaction = item["tx"]
        if item["before_opening"]:
            item["running_minor"] = None  # shown, but already inside the opening balance
            continue
        if tx.status == "confirmed":
            running += tx.signed_amount_minor
        item["running_minor"] = running

    # Display newest at top in passbook UI while keeping running balance calculated chronologically
    return {
        "account": acc,
        "summary": get_bank_account_summary(db, acc.id),
        "period_opening_minor": period_open,
        "rows": list(reversed(visible)),
        "closing_minor": running,
        "date_from": clean_from or "",
        "date_to": clean_to or "",
    }
