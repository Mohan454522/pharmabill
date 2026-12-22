# Architecture

One package per business feature. Each owns its tables (`models.py`), its rules (`service.py`, split
by job when big), its screens (`routes.py`) and their templates (`templates/*.html`).

```
app/
  core/       shared kernel: config, db + write lock, ids/dates, money, keys, audit, errors, periods, pdf, i18n, storage, backup, ctl
  people/     staff, roles, shop settings, PIN; first-run setup, Settings, who-is-using-this-device, PIN screen
  capture/    stored pages (photos, PDFs): save, same-photo check, previews, rotate, reorder
  bank/       bank accounts and passbook entries
  payments/   what settles bills: payments, credit notes, allocations, balances (settlement.py), rebalancing
  suppliers/  supplier master, matching, statement; supplier screens
  bills/      bills, lines, drafts queue, register, medicine list (medicines.py); bill screens (routes/ by screen group)
  ocr/        reading bills and bank proofs, the OCR worker, putting readings on drafts, eval/learn tools
  reports/    reports and PDF/CSV export; Payments and GST list pages; Start fresh (fresh_start.py)
  web/        the shell: Home, PIN middleware (access.py), deps (templates, current staff, shared helpers), base.html, _ui.html, static
  main.py     app factory: migrations at start-up, routers, PIN middleware
```

## Dependencies point one way

```mermaid
graph TD
  people --> core
  capture --> core
  bank --> people
  payments --> bank
  suppliers --> payments
  bills --> suppliers
  ocr --> bills
  ocr --> capture
  reports --> bills
  web --> reports
  web --> ocr
  payments -. reads tables .-> bills
  payments -. reads tables .-> suppliers
  suppliers -. reads tables .-> bills
  bills -. reads tables .-> ocr
  bills -. reads tables .-> capture
```

Solid arrow: may call that feature's functions (and everything it may call). Dotted: may only read its
tables (`models.py`), because the database is one. Routes (the screens) sit on top and may use any
feature; only `main.py` imports routes.

Rules, checked by `tests/test_architecture.py`:
- `core` imports no feature; `models.py` imports only `core` (foreign keys by table name).
- A feature calls only the features below it in the graph; no import cycles, even inside functions.
- No `_private` names across features. Template names are unique across folders (one Jinja loader).

Where a new thing goes: a rule about money owed or paid goes in `payments`; anything a bill page
does to a bill goes in `bills`; reading text from an image goes in `ocr`; a number shown across
features (Home, reports) is computed in `reports` or `web/home.py`, never copied.

Migrations: `migrations/versions/20261219_0008_baseline.py` is the whole schema up to 2026-12-19
(0001-0008 squashed, same id as the old 0008). New changes are new files on top.
