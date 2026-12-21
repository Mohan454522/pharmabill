# suppliers: supplier master and ledger pages

- `models.py` `Supplier` (credit days, signed opening balance + date, aliases, `version`).
- `service.py` `match_supplier` (GSTIN, then name/alias), `create_supplier` (default credit days), `update_supplier` (write lock; a lower opening balance rebalances), `add_supplier_alias`, `list_suppliers`.
- `statement.py` `build_supplier_statement` (running balance) and its PDF.
- `routes.py` `/suppliers` (all suppliers, or one supplier ledger with ?supplier_id), add/edit, use advance (`/apply-credit`), `/suppliers/{id}/statement(.pdf)`.
- Templates: `suppliers_list.html`, `supplier_detail.html`, `supplier_statement.html`, `_supplier_form.html` (also used on the bill page), `_suppliers_tabs.html`.
