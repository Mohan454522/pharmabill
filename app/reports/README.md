# reports: read-only reports and exports

- `service.py` `build_period_summary_report`, `build_payments_report`, `build_dues_aging_report` (1-15 / 16-30 / 31-60 / 60+ days), `build_bills_report` (GST register), `build_credit_notes_report`, `build_bank_report`. Same numbers as the ledger: they call `payments.settlement`, never recompute.
- `export.py` every report as CSV (Excel, UTF-8 BOM) and A4 PDF.
- `all_data.py` The owner's read-only look at every table (`/settings/database`), and Export all data: a ZIP with a CSV per table (money as rupees) and a database copy without the PIN secrets. Route `/settings/export.zip` (owner) lives in `people/routes.py`.
- `routes.py` list pages `/payments`, `/gst`, `/dues`; `/reports/export.pdf|csv`; `/reports?report=...` redirects old bookmarks.
- Templates: `payments_list.html`, `gst.html`, `dues.html`.
