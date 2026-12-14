# PharmaBill

> **Project Location (Moved 2026-12-03):** **`C:\Users\mohan\Desktop\pharmabill\`** *(moved out of `C:\Users\mohan\Desktop\project\random\pharmabill\` onto Desktop)*.

Local-first purchase bill entry and supplier ledger for an Indian retail pharmacy. Runs on one Windows PC over the shop Wi-Fi, accessed by PC and staff phones via any web browser.

Start with [AGENTS.md](AGENTS.md) (rules and commands) and [STATUS.md](STATUS.md) (what is done and next). Product requirements: [docs/prd-phase1.md](docs/prd-phase1.md). Release changes: [CHANGELOG.md](CHANGELOG.md). Old work log: [docs/history/TIMELINE.md](docs/history/TIMELINE.md).

## Quick Start (Windows)

**Easiest (one-place menu):** Double-click **`Start-PharmaBill.bat`** in this folder to get a numbered menu for **Start**, **Stop**, **Restart**, **Status**, **Open Browser**, **Migrate**, **Test**, and **Eval**.

Or run short commands from PowerShell / Command Prompt:

```cmd
:: Easy one-word background commands (auto-applies DB migrations before start)
run.bat start            :: Start in background (default port 8090)
run.bat stop             :: Stop background server cleanly
run.bat restart          :: Stop + migrate + start fresh after any update
run.bat status           :: Show RUNNING/STOPPED, PID, version & Wi-Fi URL
run.bat open             :: Open http://localhost:8090 in your browser

:: Foreground / dev & evaluation commands
run.bat run              :: Start in foreground terminal (Ctrl+C to stop)
run.bat migrate          :: Run database migrations
run.bat test             :: Run all automated tests
run.bat eval-ocr sample  :: Run OCR evaluation on sample/ (or tests\golden)
run.bat prefill sample   :: Pre-fill sample/expected.csv from current OCR
run.bat learn            :: Show OCR correction report & suggest YAML rules
```

*(PowerShell alternative: `powershell -ExecutionPolicy Bypass -File .\run.ps1 start` — supports `start`, `stop`, `restart`, `status`, `open`, `menu`, `run`, `migrate`, `test`, `eval-ocr`, `prefill`, `learn`, `help`.)*

## Project Layout
- `app/core/` — Config, SQLite WAL DB setup, ULIDs, i18n (`locales/en.json`), safe local file storage, audit log, background start/stop controller (`ctl.py`), central `CHANGELOG.md` hover parser (`release_notes.py`).
- `app/ledger/` — Staff, Settings, Suppliers (opening balance, Tally-style payee aliases, contact, DL, credit days), Bank Accounts & Passbook (`bank_service.py`), Bills (optimistic-lock edits, duplicate override, void, computed statuses, register sort & filtered A4 PDF export), Payments (oldest-first & manual split, `+/-` adjustments, bank sync, proof docs, `D22`/`D23` credit application), Credit Notes & Expiry Returns, Business Reports & Excel/PDF Exports (`reports_service.py`), and unified PDF engine (`pdf_export.py`).
- `app/capture/` — Document storage abstraction (`save_original`, `save_preview`, `save_derived`), Smart batch service & lossless PDF splitting (`batch_service.py`), file validation (magic bytes), preview rendering, derived server rotation, and page reordering.
- `app/ocr/` — Pluggable `OcrEngine` (RapidOCR + pypdfium2 + optional Tesseract), orientation-aware preprocessing, page classifier & `S1`–`S15` grouping (`pages.py`), bill parser + bank/GPay/cheque proof OCR (`bank_ocr.py`), dynamic YAML rule loader, CSV prefill, confirmed-correction learner (`learn.py`), and offline evaluation CLI (`eval.py`).
- `app/web/` — FastAPI routes (`routes_home.py`, `routes_suppliers.py`, `routes_bank.py`, `routes_reports.py`, `routes_batches.py`, `routes_bills.py`), Jinja2 templates, and single-font responsive CSS/JS.
- `migrations/` — Alembic database migrations.
- `tests/` — Unit tests, integration tests, synthetic golden bills (`tests/golden/`), and multi-bill scenario fixtures (`tests/golden/scenarios/`).
- `docs/` — Architecture notes, Windows setup guide, multi-bill scenario spec (`docs/scenarios.md`), and ADRs.
