# payments: what settles bills

Words for money (Paid, Credit notes, Settled, Paid out) are defined at the top of `settlement.py`.
- `models.py` `Payment`, `PaymentAllocation`, `CreditNote`, `CreditNoteAllocation`, `AdvanceAllocation` (advance used on a bill).
- `settlement.py` per bill (`get_bill_settlement_map`: paid, credited, pending, status, overdue) and per supplier (`get_supplier_balance_summary`), open items, oldest-first split, `default_due_date`.
- `service.py` `record_payment` (split + bank entry), `update_payment_allocations`, `void_payment` (bills reopen, bank reversed), `apply_on_account_credit`.
- `credit_notes.py` create / list / void credit notes and expiry returns.
- `rebalance.py` keeps splits valid after a bill or opening balance changes (excess -> advance), audited.
- `routes.py` `/payments/new` (also from a proof photo), `/payments/{id}/edit|allocations|void`, credit notes, `/api/suppliers/{id}/open-items`.
- Templates: `payment_form.html`, `_alloc_table.html`, `credit_note_form.html`.
