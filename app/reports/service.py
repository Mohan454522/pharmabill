"""Reports over a period: summary, payments, dues by age, bills / GST, credit notes, bank passbook. Read only."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bank.models import BankTransaction
from app.bank.service import (
    get_bank_account,
    get_bank_passbook,
    is_before_opening,
    list_bank_account_summaries,
    list_bank_accounts,
)
from app.bills.models import Bill
from app.bills.register import search_bill_register
from app.core.ids import today_iso
from app.core.money import fmt_rupees
from app.payments.models import CreditNote, CreditNoteAllocation, Payment
from app.payments.service import list_payment_allocations
from app.payments.settlement import (
    get_bill_settlement_map,
    get_supplier_balance_summary,
    is_bank_payment,
    net_paid_minor,
)
from app.suppliers.models import Supplier
from app.suppliers.service import format_aliases_csv, list_suppliers


VALID_REPORT_TYPES = ("summary", "payments", "dues", "bills", "credit_notes", "bank")


def _sup_search_blob(sup: Supplier | None) -> str:
    if sup is None:
        return ""
    return f"{sup.name} {sup.gstin or ''} {format_aliases_csv(sup.aliases_json)}".lower()


def _in_date_range(val: str, date_from: str, date_to: str) -> bool:
    if date_from and val < date_from:
        return False
    if date_to and val > date_to:
        return False
    return True


def build_period_summary_report(
    db: Session,
    *,
    date_from: str = "",
    date_to: str = "",
    supplier_id: str | None = None,
    query: str = "",
) -> dict[str, Any]:
    """Build consolidated Period Business Overview across Bills, Payments, Credit Notes, Bank & Supplier Dues.

    Money words as in payments/settlement.py: paid_minor (net of adjustments), credit_notes_minor, settled_minor
    (= both); paid_cash_minor is the amount paid out, split cash/bank by is_bank_payment.
    """
    clean_q = (query or "").strip().lower()
    suppliers = [s for s in list_suppliers(db) if not supplier_id or s.id == supplier_id]
    if clean_q:
        suppliers = [s for s in suppliers if clean_q in _sup_search_blob(s)]
    sup_by_id = {s.id: s for s in suppliers}
    allowed_ids = set(sup_by_id.keys())

    # The Register's own search picks the bills, so both go by the same received-date rule.
    reg = search_bill_register(
        db, status_filter="confirmed", supplier_id=supplier_id, date_from=date_from or None, date_to=date_to or None
    )
    bills = [
        e["bill"] for e in reg["entries"] if (e["bill"].supplier_id in allowed_ids if (supplier_id or clean_q) else True)
    ]
    payments = [
        p
        for p in db.scalars(select(Payment).where(Payment.status == "confirmed")).all()
        if (p.supplier_id in allowed_ids if (supplier_id or clean_q) else True)
        and _in_date_range(p.payment_date, date_from, date_to)
    ]
    cns = [
        c
        for c in db.scalars(select(CreditNote).where(CreditNote.status == "confirmed")).all()
        if (c.supplier_id in allowed_ids if (supplier_id or clean_q) else True)
        and _in_date_range(c.note_date, date_from, date_to)
    ]

    bank_txs = [
        tx
        for tx in db.scalars(select(BankTransaction).where(BankTransaction.status == "confirmed")).all()
        if _in_date_range(tx.tx_date, date_from, date_to)
    ]
    bank_summaries = list_bank_account_summaries(db)

    mode_map: dict[str, dict[str, Any]] = {}
    cash_mode_minor = 0
    bank_mode_minor = 0
    for p in payments:
        m = p.mode
        row = mode_map.setdefault(m, {"mode": m, "count": 0, "paid_minor": 0, "adj_minor": 0, "settled_minor": 0})
        row["count"] += 1
        row["paid_minor"] += int(p.amount_minor)
        row["adj_minor"] += int(p.adjustment_minor or 0)
        row["settled_minor"] += net_paid_minor(p)
        if is_bank_payment(p):
            bank_mode_minor += int(p.amount_minor)
        else:
            cash_mode_minor += int(p.amount_minor)

    sup_rows: list[dict[str, Any]] = []
    for sup in suppliers:
        sbills = [b for b in bills if b.supplier_id == sup.id]
        spays = [p for p in payments if p.supplier_id == sup.id]
        scns = [c for c in cns if c.supplier_id == sup.id]
        bal = get_supplier_balance_summary(db, sup.id)
        if not sbills and not spays and not scns and bal.pending_minor == 0 and bal.on_account_minor == 0:
            continue
        p_cash = sum(int(p.amount_minor) for p in spays)
        p_adj = sum(int(p.adjustment_minor or 0) for p in spays)
        p_paid = sum(net_paid_minor(p) for p in spays)
        c_total = sum(int(c.amount_minor) for c in scns)
        sup_rows.append(
            {
                "supplier": sup,
                "bills_count": len(sbills),
                "billed_minor": sum(int(b.total_minor or 0) for b in sbills),
                "taxable_minor": sum(int(b.taxable_minor or 0) for b in sbills),
                "tax_minor": sum(int(b.tax_total_minor or 0) for b in sbills),
                "payments_count": len(spays),
                "paid_cash_minor": p_cash,
                "adjustments_minor": p_adj,
                "paid_minor": p_paid,
                "credit_notes_minor": c_total,
                "settled_minor": p_paid + c_total,
                "current_pending_minor": bal.pending_minor,
                "current_on_account_minor": bal.on_account_minor,
            }
        )
    sup_rows.sort(key=lambda r: (r["current_pending_minor"], r["billed_minor"]), reverse=True)

    totals = {
        "bills_count": len(bills),
        "billed_minor": sum(int(b.total_minor or 0) for b in bills),
        "taxable_minor": sum(int(b.taxable_minor or 0) for b in bills),
        "tax_minor": sum(int(b.tax_total_minor or 0) for b in bills),
        "payments_count": len(payments),
        "paid_cash_minor": sum(int(p.amount_minor) for p in payments),
        "cash_mode_minor": cash_mode_minor,
        "bank_mode_minor": bank_mode_minor,
        "adjustments_minor": sum(int(p.adjustment_minor or 0) for p in payments),
        "paid_minor": sum(net_paid_minor(p) for p in payments),
        "credit_notes_count": len(cns),
        "credit_notes_minor": sum(int(c.amount_minor) for c in cns),
        "settled_minor": sum(net_paid_minor(p) for p in payments) + sum(int(c.amount_minor) for c in cns),
        "bank_deposits_minor": sum(tx.signed_amount_minor for tx in bank_txs if tx.kind == "deposit"),
        "bank_withdrawals_minor": sum(-tx.signed_amount_minor for tx in bank_txs if tx.kind in {"withdrawal", "supplier_payment"}),
        "bank_adjustments_minor": sum(tx.signed_amount_minor for tx in bank_txs if tx.kind in {"adjustment", "supplier_refund"}),
        "bank_balance_minor": sum(bs.current_balance_minor for bs in bank_summaries),
        "current_pending_minor": sum(r["current_pending_minor"] for r in sup_rows),
        "current_on_account_minor": sum(r["current_on_account_minor"] for r in sup_rows),
    }

    return {
        "report_type": "summary",
        "rows": sup_rows,
        "mode_breakdown": sorted(mode_map.values(), key=lambda x: x["paid_minor"], reverse=True),
        "totals": totals,
    }


def build_payments_report(
    db: Session,
    *,
    date_from: str = "",
    date_to: str = "",
    supplier_id: str | None = None,
    mode: str = "",
    bank_account_id: str = "",
    min_amount_minor: int | None = None,
    max_amount_minor: int | None = None,
    query: str = "",
    group_by: str = "none",
    sort_by: str = "date_desc",
) -> dict[str, Any]:
    """Build Payments Made report across all/filtered suppliers, modes, banks, with groupings & totals.

    Keys kept for the current screen: paid_cash_minor / groups' paid_minor = amount paid out;
    settled_minor / effective_settled_minor = "Paid" in the ledger sense (net of adjustment).
    """
    sup_map = {s.id: s for s in list_suppliers(db)}
    bank_map = {b.id: b.name for b in list_bank_accounts(db)}
    bill_no_map = {b.id: (b.bill_no or b.id[:8]) for b in db.scalars(select(Bill)).all()}

    payments = list(
        db.scalars(
            select(Payment)
            .where(Payment.status == "confirmed")
            .order_by(Payment.payment_date.desc(), Payment.created_at.desc())
        ).all()
    )
    clean_mode = (mode or "").strip().lower()
    clean_bank = (bank_account_id or "").strip()
    clean_q = (query or "").strip().lower()

    rows: list[dict[str, Any]] = []
    for pay in payments:
        if supplier_id and pay.supplier_id != supplier_id:
            continue
        if not _in_date_range(pay.payment_date, date_from, date_to):
            continue
        if clean_mode and pay.mode.lower() != clean_mode:
            continue
        if clean_bank:
            if clean_bank == "cash_only" and is_bank_payment(pay):
                continue
            if clean_bank != "cash_only" and pay.bank_account_id != clean_bank:
                continue
        if min_amount_minor is not None and pay.amount_minor < min_amount_minor:
            continue
        if max_amount_minor is not None and pay.amount_minor > max_amount_minor:
            continue

        sup = sup_map.get(pay.supplier_id)
        allocs = list_payment_allocations(db, pay.id)
        alloc_labels: list[str] = []
        bill_nos: list[str] = []
        for a in allocs:
            if a.target == "opening":
                alloc_labels.append(f"Opening: ₹{fmt_rupees(a.amount_minor)}")
            elif a.target == "on_account":
                alloc_labels.append(f"On-Acct: ₹{fmt_rupees(a.amount_minor)}")
            else:
                bno = bill_no_map.get(a.bill_id or "", "Bill")
                bill_nos.append(bno)
                alloc_labels.append(f"{bno}: ₹{fmt_rupees(a.amount_minor)}")

        if clean_q:
            hay = " ".join(
                [
                    _sup_search_blob(sup),
                    pay.reference or "",
                    pay.notes or "",
                    pay.mode,
                    bank_map.get(pay.bank_account_id or "", ""),
                    " ".join(bill_nos),
                ]
            ).lower()
            if clean_q not in hay:
                continue

        adj = int(pay.adjustment_minor or 0)
        rows.append(
            {
                "payment": pay,
                "supplier": sup,
                "bank_name": bank_map.get(pay.bank_account_id or "", "-" if is_bank_payment(pay) else "Cash Drawer"),
                "adjustment_minor": adj,
                "effective_settled_minor": net_paid_minor(pay),
                "alloc_labels": alloc_labels,
                "bill_summary": ", ".join(bill_nos) if bill_nos else (", ".join(alloc_labels) or "On Account"),
            }
        )

    valid_sorts = {"date_desc", "date_asc", "amount_desc", "amount_asc", "supplier_asc", "mode_asc"}
    clean_sort = sort_by if sort_by in valid_sorts else "date_desc"
    if clean_sort == "date_asc":
        rows.sort(key=lambda r: (r["payment"].payment_date, r["payment"].created_at))
    elif clean_sort == "amount_desc":
        rows.sort(key=lambda r: r["payment"].amount_minor, reverse=True)
    elif clean_sort == "amount_asc":
        rows.sort(key=lambda r: r["payment"].amount_minor)
    elif clean_sort == "supplier_asc":
        rows.sort(key=lambda r: (r["supplier"].name if r["supplier"] else "~~~").upper())
    elif clean_sort == "mode_asc":
        rows.sort(key=lambda r: r["payment"].mode.upper())

    valid_groups = {"none", "supplier", "mode", "bank", "date", "month"}
    clean_group = group_by if group_by in valid_groups else "none"
    groups: list[dict[str, Any]] = []
    if clean_group != "none":
        buckets: dict[str, dict[str, Any]] = {}
        for r in rows:
            p = r["payment"]
            if clean_group == "supplier":
                k = p.supplier_id
                lbl = r["supplier"].name if r["supplier"] else "Unknown"
            elif clean_group == "mode":
                k = p.mode.lower()
                lbl = p.mode
            elif clean_group == "bank":
                k = p.bank_account_id or "_none"
                lbl = r["bank_name"]
            elif clean_group == "month":
                k = p.payment_date[:7]
                lbl = k
            else:
                k = p.payment_date
                lbl = k
            g = buckets.setdefault(
                k, {"key": k, "label": lbl, "count": 0, "paid_minor": 0, "adj_minor": 0, "settled_minor": 0}
            )
            g["count"] += 1
            g["paid_minor"] += int(p.amount_minor)
            g["adj_minor"] += r["adjustment_minor"]
            g["settled_minor"] += r["effective_settled_minor"]
        groups = list(buckets.values())
        groups.sort(key=lambda x: x["paid_minor"], reverse=True)

    totals = {
        "count": len(rows),
        "paid_cash_minor": sum(int(r["payment"].amount_minor) for r in rows),
        "cash_mode_minor": sum(int(r["payment"].amount_minor) for r in rows if not is_bank_payment(r["payment"])),
        "bank_mode_minor": sum(int(r["payment"].amount_minor) for r in rows if is_bank_payment(r["payment"])),
        "adjustments_minor": sum(r["adjustment_minor"] for r in rows),
        "settled_minor": sum(r["effective_settled_minor"] for r in rows),
    }

    return {
        "report_type": "payments",
        "rows": rows,
        "groups": groups,
        "group_by": clean_group,
        "sort_by": clean_sort,
        "totals": totals,
    }


def build_dues_aging_report(
    db: Session,
    *,
    supplier_id: str | None = None,
    status_filter: str = "open",
    min_amount_minor: int | None = None,
    query: str = "",
    sort_by: str = "pending_desc",
    as_of_date: str | None = None,
) -> dict[str, Any]:
    """Build Supplier Outstanding Dues & Aging Buckets (Not Due / 1-15d / 16-30d / 31-60d / 60+d)."""
    ref_str = as_of_date or today_iso()
    ref_d = date.fromisoformat(ref_str)
    clean_q = (query or "").strip().lower()
    clean_status = status_filter if status_filter in {"open", "overdue", "all"} else "open"

    suppliers = [s for s in list_suppliers(db) if not supplier_id or s.id == supplier_id]
    if clean_q:
        suppliers = [s for s in suppliers if clean_q in _sup_search_blob(s)]

    all_confirmed = list(db.scalars(select(Bill).where(Bill.status == "confirmed")).all())
    smap = get_bill_settlement_map(db, bill_ids=[b.id for b in all_confirmed], as_of_date=ref_str)

    sup_rows: list[dict[str, Any]] = []
    open_bill_rows: list[dict[str, Any]] = []

    for sup in suppliers:
        bal = get_supplier_balance_summary(db, sup.id)
        sbills = [b for b in all_confirmed if b.supplier_id == sup.id]
        current_b = 0
        b_1_15 = 0
        b_16_30 = 0
        b_31_60 = 0
        b_60_plus = 0
        sup_open_bills: list[dict[str, Any]] = []

        for b in sbills:
            st = smap.get(b.id)
            if st is None or st.pending_minor <= 0:
                continue
            ov_days = 0
            if st.effective_due_date and st.effective_due_date < ref_str:
                try:
                    ov_days = max(0, (ref_d - date.fromisoformat(st.effective_due_date)).days)
                except ValueError:
                    ov_days = 0

            if ov_days <= 0:
                current_b += st.pending_minor
            elif ov_days <= 15:
                b_1_15 += st.pending_minor
            elif ov_days <= 30:
                b_16_30 += st.pending_minor
            elif ov_days <= 60:
                b_31_60 += st.pending_minor
            else:
                b_60_plus += st.pending_minor

            if clean_status != "overdue" or ov_days > 0:
                sup_open_bills.append(
                    {"bill": b, "supplier": sup, "settlement": st, "overdue_days": ov_days}
                )

        overdue_total = b_1_15 + b_16_30 + b_31_60 + b_60_plus
        if clean_status == "open" and bal.pending_minor <= 0:
            continue
        if clean_status == "overdue" and overdue_total <= 0:
            continue
        if min_amount_minor is not None and bal.pending_minor < min_amount_minor:
            continue

        open_bill_rows.extend(sup_open_bills)
        sup_rows.append(
            {
                "supplier": sup,
                "open_bills_count": len(sup_open_bills),
                "open_bill_nos": ", ".join((br["bill"].bill_no or br["bill"].id[:8]) for br in sup_open_bills),
                "opening_pending_minor": bal.opening_pending_minor,
                "current_minor": current_b,
                "bucket_1_15_minor": b_1_15,
                "bucket_16_30_minor": b_16_30,
                "bucket_31_60_minor": b_31_60,
                "bucket_60_plus_minor": b_60_plus,
                "overdue_minor": overdue_total,
                "on_account_minor": bal.on_account_minor,
                "net_pending_minor": bal.pending_minor,
            }
        )

    valid_sorts = {"pending_desc", "overdue_desc", "due_asc", "supplier_asc"}
    clean_sort = sort_by if sort_by in valid_sorts else "pending_desc"
    if clean_sort == "overdue_desc":
        sup_rows.sort(key=lambda r: (r["overdue_minor"], r["net_pending_minor"]), reverse=True)
        open_bill_rows.sort(key=lambda r: (r["overdue_days"], r["settlement"].pending_minor), reverse=True)
    elif clean_sort == "due_asc":
        first_due: dict[str, str] = {}
        for r in open_bill_rows:
            due, sid = r["settlement"].effective_due_date or "9999-99-99", r["supplier"].id
            first_due[sid] = min(due, first_due.get(sid, due))
        sup_rows.sort(key=lambda r: (first_due.get(r["supplier"].id, "9999-99-99"), -r["net_pending_minor"]))
        open_bill_rows.sort(key=lambda r: r["settlement"].effective_due_date or "9999-99-99")
    elif clean_sort == "supplier_asc":
        sup_rows.sort(key=lambda r: r["supplier"].name.upper())
        open_bill_rows.sort(key=lambda r: (r["supplier"].name.upper(), r["settlement"].effective_due_date or "9999-99-99"))
    else:
        sup_rows.sort(key=lambda r: (r["net_pending_minor"], r["overdue_minor"]), reverse=True)
        open_bill_rows.sort(key=lambda r: (r["settlement"].pending_minor, r["overdue_days"]), reverse=True)

    totals = {
        "supplier_count": len(sup_rows),
        "open_bills_count": len(open_bill_rows),
        "opening_pending_minor": sum(r["opening_pending_minor"] for r in sup_rows),
        "current_minor": sum(r["current_minor"] for r in sup_rows),
        "bucket_1_15_minor": sum(r["bucket_1_15_minor"] for r in sup_rows),
        "bucket_16_30_minor": sum(r["bucket_16_30_minor"] for r in sup_rows),
        "bucket_31_60_minor": sum(r["bucket_31_60_minor"] for r in sup_rows),
        "bucket_60_plus_minor": sum(r["bucket_60_plus_minor"] for r in sup_rows),
        "overdue_minor": sum(r["overdue_minor"] for r in sup_rows),
        "on_account_minor": sum(r["on_account_minor"] for r in sup_rows),
        "net_pending_minor": sum(r["net_pending_minor"] for r in sup_rows),
    }

    return {
        "report_type": "dues",
        "as_of_date": ref_str,
        "rows": sup_rows,
        "open_bill_rows": open_bill_rows,
        "sort_by": clean_sort,
        "status_filter": clean_status,
        "totals": totals,
    }


def build_bills_report(
    db: Session,
    *,
    date_from: str = "",
    date_to: str = "",
    supplier_id: str | None = None,
    status_filter: str = "confirmed",  # GST register: drafts never count
    min_amount_minor: int | None = None,
    max_amount_minor: int | None = None,
    paper_file_no: str = "",
    query: str = "",
    group_by: str = "none",
    sort_by: str = "date_desc",
) -> dict[str, Any]:
    """Build Purchase Bills & CA GST Input Tax report reusing search_bill_register.

    Goes by invoice date (date_field="bill"), as GST returns need; the Register and Summary go by
    received date. All totals (billed, taxable, tax, paid...) count the same confirmed bills.
    """
    reg = search_bill_register(
        db,
        query=query,
        status_filter=status_filter,
        supplier_id=supplier_id,
        date_from=date_from or None,
        date_to=date_to or None,
        min_total_minor=min_amount_minor,
        max_total_minor=max_amount_minor,
        paper_file_no=paper_file_no or None,
        group_by=group_by,
        sort_by=sort_by,
        date_field="bill",  # GST / CA reports go by invoice date
    )
    reg["report_type"] = "bills"
    reg["rows"] = reg["entries"]
    return reg


def build_credit_notes_report(
    db: Session,
    *,
    date_from: str = "",
    date_to: str = "",
    supplier_id: str | None = None,
    kind: str = "all",
    status_filter: str = "confirmed",
    query: str = "",
    sort_by: str = "date_desc",
) -> dict[str, Any]:
    """Build Credit Notes & Expiry Returns report."""
    sup_map = {s.id: s for s in list_suppliers(db)}
    bill_no_map = {b.id: (b.bill_no or b.id[:8]) for b in db.scalars(select(Bill)).all()}
    clean_kind = kind if kind in {"all", "credit_note", "expiry_return"} else "all"
    clean_status = status_filter if status_filter in {"confirmed", "void", "all"} else "confirmed"
    clean_q = (query or "").strip().lower()

    notes = list(db.scalars(select(CreditNote).order_by(CreditNote.note_date.desc(), CreditNote.created_at.desc())).all())
    allocs_by_cn: dict[str, list[CreditNoteAllocation]] = {}
    for a in db.scalars(select(CreditNoteAllocation)).all():
        allocs_by_cn.setdefault(a.credit_note_id, []).append(a)

    rows: list[dict[str, Any]] = []
    for cn in notes:
        if supplier_id and cn.supplier_id != supplier_id:
            continue
        if not _in_date_range(cn.note_date, date_from, date_to):
            continue
        if clean_kind != "all" and cn.kind != clean_kind:
            continue
        if clean_status != "all" and cn.status != clean_status:
            continue
        sup = sup_map.get(cn.supplier_id)
        allocs = allocs_by_cn.get(cn.id, [])
        alloc_labels = [
            f"Opening: ₹{fmt_rupees(a.amount_minor)}"
            if a.target == "opening"
            else (
                f"On-Acct: ₹{fmt_rupees(a.amount_minor)}"
                if a.target == "on_account"
                else f"{bill_no_map.get(a.bill_id or '', 'Bill')}: ₹{fmt_rupees(a.amount_minor)}"
            )
            for a in allocs
        ]
        if clean_q:
            hay = " ".join([_sup_search_blob(sup), cn.number or "", cn.reason or "", cn.kind]).lower()
            if clean_q not in hay:
                continue
        rows.append({"credit_note": cn, "supplier": sup, "alloc_labels": alloc_labels})

    if sort_by == "date_asc":
        rows.sort(key=lambda r: (r["credit_note"].note_date, r["credit_note"].created_at))
    elif sort_by == "amount_desc":
        rows.sort(key=lambda r: r["credit_note"].amount_minor, reverse=True)
    elif sort_by == "supplier_asc":
        rows.sort(key=lambda r: (r["supplier"].name if r["supplier"] else "~~~").upper())

    active_rows = [r for r in rows if r["credit_note"].status == "confirmed"]
    totals = {
        "count": len(rows),
        "total_minor": sum(r["credit_note"].amount_minor for r in active_rows),
        "cn_minor": sum(r["credit_note"].amount_minor for r in active_rows if r["credit_note"].kind == "credit_note"),
        "expiry_return_minor": sum(
            r["credit_note"].amount_minor for r in active_rows if r["credit_note"].kind == "expiry_return"
        ),
    }
    return {"report_type": "credit_notes", "rows": rows, "totals": totals, "sort_by": sort_by}


def build_bank_report(
    db: Session,
    *,
    date_from: str = "",
    date_to: str = "",
    bank_account_id: str = "",
    kind: str = "all",
    query: str = "",
    sort_by: str = "date_desc",
) -> dict[str, Any]:
    """Build single-bank Passbook or multi-bank Cash Flow report."""
    accounts = list_bank_accounts(db)
    acc_map = {a.id: a for a in accounts}
    clean_bank = (bank_account_id or "").strip()
    if clean_bank and clean_bank not in acc_map:
        clean_bank = ""
    if not clean_bank and len(accounts) == 1:
        clean_bank = accounts[0].id

    clean_kind = kind if kind in {"all", "deposit", "withdrawal", "supplier_payment", "adjustment"} else "all"
    clean_q = (query or "").strip().lower()

    links = db.execute(
        select(BankTransaction.id, Supplier.name)
        .join(Payment, BankTransaction.payment_id == Payment.id)
        .join(Supplier, Payment.supplier_id == Supplier.id)
    ).all()
    sup_by_tx_id = {str(tid): str(sname) for tid, sname in links}

    rows: list[dict[str, Any]] = []
    period_open = 0
    closing_bal = 0

    if clean_bank:
        pb = get_bank_passbook(db, bank_account_id=clean_bank, date_from=date_from or None, date_to=date_to or None)
        period_open = pb["period_opening_minor"]
        closing_bal = pb["closing_minor"]
        acc_obj = get_bank_account(db, clean_bank)
        for item in pb["rows"]:
            tx = item["tx"]
            sup_name = sup_by_tx_id.get(tx.id, "")
            if clean_kind != "all" and tx.kind != clean_kind:
                continue
            if clean_q and clean_q not in " ".join([sup_name, tx.reference or "", tx.notes or "", tx.kind]).lower():
                continue
            rows.append(
                {
                    "tx": tx,
                    "bank_name": acc_obj.name if acc_obj else "",
                    "supplier_name": sup_name,
                    "running_minor": item["running_minor"],
                    "before_opening": item["before_opening"],
                }
            )
    else:
        # Same opening/closing rule as the single-bank passbook, summed over the accounts.
        books = [
            get_bank_passbook(db, bank_account_id=a.id, date_from=date_from or None, date_to=date_to or None)
            for a in accounts
        ]
        period_open = sum(pb["period_opening_minor"] for pb in books)
        closing_bal = sum(pb["closing_minor"] for pb in books)
        all_txs = list(
            db.scalars(
                select(BankTransaction)
                .where(BankTransaction.status == "confirmed")
                .order_by(BankTransaction.tx_date.desc(), BankTransaction.created_at.desc())
            ).all()
        )
        for tx in all_txs:
            if not _in_date_range(tx.tx_date, date_from, date_to):
                continue
            sup_name = sup_by_tx_id.get(tx.id, "")
            if clean_kind != "all" and tx.kind != clean_kind:
                continue
            b_obj = acc_map.get(tx.bank_account_id)
            b_name = b_obj.name if b_obj else ""
            if clean_q and clean_q not in " ".join([b_name, sup_name, tx.reference or "", tx.notes or ""]).lower():
                continue
            rows.append(
                {
                    "tx": tx,
                    "bank_name": b_name,
                    "supplier_name": sup_name,
                    "running_minor": None,
                    "before_opening": b_obj is not None and is_before_opening(b_obj, tx),
                }
            )

    if sort_by == "date_asc":
        rows.sort(key=lambda r: (r["tx"].tx_date, r["tx"].created_at))
    elif sort_by == "amount_desc":
        rows.sort(key=lambda r: abs(r["tx"].signed_amount_minor), reverse=True)

    # Entries inside an opening balance are listed but not counted, so opening + in - out = closing.
    confirmed = [r["tx"] for r in rows if r["tx"].status == "confirmed" and not r["before_opening"]]
    totals = {
        "count": len(rows),
        "period_opening_minor": period_open,
        "inflows_minor": sum(tx.signed_amount_minor for tx in confirmed if tx.signed_amount_minor > 0),
        "outflows_minor": sum(-tx.signed_amount_minor for tx in confirmed if tx.signed_amount_minor < 0),
        "closing_minor": closing_bal,
    }
    return {
        "report_type": "bank",
        "selected_bank_id": clean_bank,
        "rows": rows,
        "totals": totals,
        "sort_by": sort_by,
    }
