# AGENTS.md: start here (the only file to read before working)

PharmaBill: purchase-bill OCR entry, supplier ledger and bank passbook for one Indian retail pharmacy.
Python 3.11+ FastAPI, Jinja2, SQLite (WAL), SQLAlchemy 2.x, Alembic, RapidOCR. Runs on one Windows PC, port 8090.
Folder: `C:\Users\mohan\Desktop\pharmabill\`. Current state and next work: [`STATUS.md`](STATUS.md).

Read more only when the task needs it:
- Product rules for what is being built: `docs/prd-phase1.md` (open the section you need, not the whole file).
- Future phases: `docs/prd-later.md`. Do not build them without the owner's approval.
- Screens: `docs/design.md` (design system: tokens, components, class names) and `docs/screens.md` (what each screen does). New UI follows them.
- Code layout and import rules: `docs/architecture.md`. Each feature's map: `app/<feature>/README.md`. Decisions: `docs/adr/`.

## Where code lives
One package per feature: `people`, `capture`, `bank`, `payments`, `suppliers`, `bills`, `ocr`, `reports`; `core` is the shared kernel and `web` the shell (Home, `deps.py`, `base.html`, `_ui.html`, static).
Inside a feature: `models.py` (tables) -> `service.py` and job modules (rules) -> `routes.py` (screens) -> `templates/*.html`.
Dependencies point one way (`tests/test_architecture.py` fails otherwise). Tests mirror it: `tests/<feature>/test_<behaviour>.py`, shared builders in `tests/helpers.py`.

## Rules
1. **Data is production.** `data/` holds the live database and real bill photos. Never edit them by hand. Schema changes only through Alembic (`migrations/versions/`). Before risky work, back up `data/`.
2. **Money and records.** Money is integer paise (use `app/core/money.py`). Dates ISO 8601, IDs ULID, expiry = last day of month (shown MM/YY). Confirmed bills and payments are never overwritten or deleted: edits make a `BillRevision`, voids keep the row, and every change writes an `AuditLog`. Every write that changes money calls `acquire_write_lock(db)` first.
3. **One screen for phone and PC.** No user-agent checks; use responsive CSS (e.g. `.cards-on-phone`). Every button must do something the menu doesn't already do.
4. **One place for each thing.** Parse money with `to_paise`/`fmt_rupees`; normalise bill and batch numbers with `app/core/keys.py`; UI text in `locales/en.json`; styles in `app/web/static/css/app.css`; supplier quirks in `app/ocr/rules/*.yaml` (never `if supplier == ...`); settings in `app/core/config.py`. Before writing a helper, search for an existing one.
5. **Layers.** `core` imports no feature. Routes stay thin (read the form, call the feature's service, render): business rules live in the feature's service modules, OCR logic in `ocr/`. A feature calls only the features below it (`docs/architecture.md`).
6. **No dead code.** Remove unused code, locale keys, CSS and JS in the same change.
7. **Scope.** Build only what `STATUS.md` lists as current or what the owner asked for. If something is unclear, ask.

## Done means
- New behaviour has a test, and `.\.venv\Scripts\python.exe -m pytest` passes.
- If OCR or parser code changed: `.\.venv\Scripts\python.exe -m app.ocr.eval --folder tests\golden` and `--folder sample` keep 100.0% on header fields.
- One short entry in `CHANGELOG.md` (shown in the app's version badge; bump `app_version` in `app/core/config.py` for a release), `STATUS.md` kept short (now / next only), and the module README if files moved.

## Commands (Windows)
Always call tools as `.\.venv\Scripts\python.exe -m ...` (plain `.exe` wrappers can be blocked by Windows, WinError 4551).
- Run: `Start-PharmaBill.bat` (Control Panel; option 1 stops an older running version, migrates, starts, opens the browser). Also `Start-PharmaBill start | stop | status | open | test`. `run.bat` only passes on to it.
- After changing code, bump `app_version`: Start replaces a running server whose version differs. Tell the owner to open the Control Panel and press 1.
- Trying the app on a copy: set BOTH `PHARMABILL_DATA_DIR` and `PHARMABILL_DB_PATH` to a temp folder (the database path defaults to `data/pharmabill.db` on its own), and use another port.
- OCR tools have no launcher: `.\.venv\Scripts\python.exe -m app.ocr.eval --folder sample`, `-m app.ocr.prefill --folder sample`, `-m app.ocr.learn --write-rules`.
- Git: commit each finished change on `main`. The owner pushes to the private GitHub repo (account Mohan454522) with `git push`.
