# PharmaBill

> **Project Location (Moved 2026-12-03):** **`C:\Users\mohan\Desktop\pharmabill\`** *(moved out of `C:\Users\mohan\Desktop\project\random\pharmabill\` onto Desktop)*.

Local-first purchase bill entry and supplier ledger for an Indian retail pharmacy. Runs on one Windows PC over the shop Wi-Fi, accessed by PC and staff phones via any web browser.

Start with [AGENTS.md](AGENTS.md) (rules and commands) and [STATUS.md](STATUS.md) (what is done and next). Product requirements: [docs/prd-phase1.md](docs/prd-phase1.md). Release changes: [CHANGELOG.md](CHANGELOG.md). Change log, one line per change: [docs/TIMELINE.md](docs/TIMELINE.md). Older history is in git.

## Quick Start (Windows)

**Double-click `Start-PharmaBill.bat`** (the PharmaBill Control Panel) and press **1** or Enter. That is the one way to run it. Start opens the browser, applies database updates, and if an older version is still running (after an update) it stops that one first, so the newest code always runs. The menu also has Stop, Status and Wi-Fi address, Open in browser, and Run tests.

From a Command Prompt in this folder: `Start-PharmaBill start | stop | status | open | test`. (`run.bat` is the old name and just passes on to it.)

## Project Layout
- `app/core/` — Config, SQLite WAL DB setup, ULIDs, i18n (`locales/en.json`), safe local file storage, audit log, background start/stop controller (`ctl.py`), central `CHANGELOG.md` hover parser (`release_notes.py`).
- `app/ledger/` — Staff, Settings, Suppliers (opening balance, Tally-style payee aliases, contact, DL, credit days), Bank Accounts & Passbook (`bank_service.py`), Bills (optimistic-lock edits, duplicate override, void, computed statuses, register sort & filtered A4 PDF export), Payments (oldest-first & manual split, `+/-` adjustments, bank sync, proof docs, `D22`/`D23` credit application), Credit Notes & Expiry Returns, Business Reports & Excel/PDF Exports (`reports_service.py`), and unified PDF engine (`pdf_export.py`).
- `app/capture/` — Document storage abstraction (`save_original`, `save_preview`, `save_derived`), file validation (magic bytes), preview rendering, derived server rotation, and page reordering.
- `app/ocr/` — Pluggable `OcrEngine` (RapidOCR + pypdfium2 + optional Tesseract), orientation-aware preprocessing, page classifier (`pages.py`), medicine line reader (`lines.py`), bill parser + bank/GPay/cheque proof OCR (`bank_ocr.py`), dynamic YAML rule loader, CSV prefill, confirmed-correction learner (`learn.py`), and offline evaluation CLI (`eval.py`).
- `app/web/` — FastAPI routes (`routes_home.py`, `routes_suppliers.py`, `routes_bank.py`, `routes_reports.py`, `routes_bills.py`, `routes_settings.py`), Jinja2 templates, and single-font responsive CSS/JS.
- `migrations/` — Alembic database migrations.
- `tests/` — Unit tests, integration tests, synthetic golden bills (`tests/golden/`).
- `docs/` — Architecture notes, Windows setup guide, PRD and ADRs.
