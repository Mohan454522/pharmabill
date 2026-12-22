# PharmaBill

Purchase-bill OCR, supplier ledger and bank passbook for one Indian pharmacy. FastAPI, Jinja2, SQLite, RapidOCR on one Windows PC.
What it does and why: `docs/product.md`. Code layout: `docs/architecture.md`. Look and screens: `docs/design.md`, `docs/screens.md`. Next work: `STATUS.md`.

## Protects real data
- `data/` is the shop's live database and bill photos. Never edit it by hand; change the schema only with an Alembic migration.
- To try the app, use a copy: set both `PHARMABILL_DATA_DIR` and `PHARMABILL_DB_PATH` to a temp folder (the database path does not follow the data folder) and another port.
- Money is integer paise. Confirmed bills and payments are never overwritten or deleted: edits keep a revision, voids keep the row, changes write an `AuditLog`. Code that changes money calls `acquire_write_lock(db)` first.
- No real shop, bank or customer details in git.

## Commands
- Call tools as `.\.venv\Scripts\python.exe -m ...`; Windows can block the `.exe` wrappers.
- Tests: `-m pytest`. After OCR changes also `-m app.ocr.eval --folder tests\golden` and `--folder sample` (both are at 100%).
- The owner runs the app with `Start-PharmaBill.bat`. It replaces a running server only when `app_version` in `app/core/config.py` changed, so bump that and add a `CHANGELOG.md` entry (shown in the app) for each release.
