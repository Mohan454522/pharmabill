# bills: purchase bills

- `models.py` `Bill`, `BillLine`, `BillRevision` (state before each edit of a confirmed bill).
- `service.py` life of a bill: `create_draft_bill`, `save_draft_bill`, `confirm_bill` (duplicate and version checks, stores the due date), `edit_confirmed_bill` (revision + rebalance), `void_bill`, `reopen_bill_as_draft`, `discard_draft`; `BillUpdateInput`.
- `lines.py` medicine lines: `save_bill_lines` (staff edits, audited, never overwritten by OCR), `replace_ocr_lines`.
- `drafts.py` the to-check queue: `count_drafts`, `next_draft`, `list_drafts`, `find_already_entered` (re-photos).
- `register.py` `search_bill_register` (filters, totals of confirmed bills, groups, sorts) and the register PDF.
- `medicines.py` `search_lines` (batch search) and `medicine_list`.
- `routes/` by screen group, included in this order: `add.py` (`/bills/new`, `/bills/manual`), `drafts.py` (`/drafts`), `register.py` (`/bills`, `/bills/pdf`, `/medicines`, `/batch-search`), `review.py` (`/bills/{id}`, pages, OCR status, inline supplier), `actions.py` (save, confirm, edit, void, reopen).
- Templates: `bill_new.html`, `drafts.html`, `bill_review.html`, `bill_register.html`, `medicines.html`, `batch_search.html`, partials `_lines_table.html`, `_batch_results.html`, `_bc_upload_queue.html`, `_bills_tabs.html`.
