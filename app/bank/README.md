# bank: accounts and passbook

- `models.py` `BankAccount`, `BankTransaction` (deposit, withdrawal, adjustment, supplier payment; void keeps the row).
- `service.py` accounts (`create_bank_account`, `update_bank_account`, `match_bank_account_hint`), entries (`record_bank_transaction`, `void_bank_transaction`, both take the write lock), `get_bank_passbook` (running balance; entries before the opening date stay out), summaries.
- `routes.py` `/bank` (passbook with period filter), account add/edit, entry from a slip photo (`/bank/{id}/read-slip`), void.
- Templates: `bank.html`.
