# PharmaBill Engineering & AI Handoff Rules (`rules.md`)

> **Canonical Project Root:** `C:\Users\mohan\Desktop\pharmabill\`
> All code, OCR modules (`app/ocr/`), YAML supplier rules (`app/ocr/rules/`), tests, docs, and runtime scripts live inside this single repository folder. Never edit retired prototype directories outside this repo.

Read order for every human developer or AI agent before making any change:
1. [`rules.md`](rules.md) *(this file — engineering standards & AI clarity rules)*
2. [`AGENTS.md`](AGENTS.md) *(active slice status, stop gates, commands)*
3. [`TIMELINE.md`](TIMELINE.md) *(latest milestone summary & live state)*
4. [`PRD.md`](PRD.md) *(product specification & constraints)*
5. Relevant module [`README.md`](README.md) inside `app/<module>/`

---

## 1. Mandatory Timeline, Changelog & Documentation Sync

1. **Always update `TIMELINE.md`:** Every milestone, slice, bug fix, refactor, schema migration, test run, or OCR evaluation **MUST** add a timestamped entry (`YYYY-MM-DD HH:MM IST`), the exact commands run, verbatim test/eval numbers, and a short finalized summary when the work wraps up.
2. **Always update `CHANGELOG.md` for meaningful changes:** Record every user-visible feature, bug fix, structural change, or hygiene milestone under its version heading (`## [x.y.z] - YYYY-MM-DD`).
   - `CHANGELOG.md` is the **single source of truth** parsed by `app/core/release_notes.py` and displayed in the **top-corner version hover card** on every HTML page (`base.html`).
   - Do **not** duplicate changelog bullets in HTML templates or JS files — update `CHANGELOG.md` and the UI updates automatically.
3. **Sync module `README.md` files:** Whenever files or responsibilities change inside `app/core/`, `app/capture/`, `app/ocr/`, `app/ledger/`, or `app/web/`, update that folder's `README.md` in the same change.
4. **Keep operator docs accurate:** Never leave broken paths or retired command examples in `README.md`, `AGENTS.md`, `Start-PharmaBill.bat`, `run.bat`, or `run.ps1`.

---

## 2. Zero Dead Code, Zero Dead Files, Zero Unused Assets

1. **No dead Python files or symbols:** Do not keep unused `.py` files, unreferenced Pydantic schemas, unused helpers, unused imports (including unreferenced `# noqa: F401` re-exports), unreachable branches after `return`/`raise`, or commented-out blocks.
2. **No orphan i18n keys, CSS classes, or JS helpers:**
   - Every key in `locales/en.json` must have a live caller (`t()`, `"key"|t` template filter, or documented payload).
   - Every selector/class in `app/web/static/css/app.css` and function in `app/web/static/js/*.js` must be actively used.
3. **Delete cleanly when retiring:** Remove obsolete files and update callers/docs immediately — never rename old code to `*_old.py`, `*_bak.py`, or leave temporary scratch files inside the workspace.
4. **Verify after cleanups:** Re-run an AST / symbol / i18n / CSS / JS cross-reference check after structural refactors or feature removals so dead items stay at `0`.

---

## 3. Strict Modularity & Layer Boundaries

Each top-level folder under `app/` owns a clear responsibility and must stay easy to swap or modify independently:

- **`app/core/` (Shared Infrastructure Only):**
  - Config (`config.py`), SQLite WAL session setup (`db.py`), ULID/ISO-time helpers (`ids.py`), i18n (`i18n.py`), file storage (`storage.py`), audit logging (`audit.py`), background server controller (`ctl.py`), and changelog parser (`release_notes.py`).
  - **Boundary:** `app/core/` never imports from `capture`, `ocr`, `ledger`, or `web`.
- **`app/capture/` (Document Ingestion & Page Imaging):**
  - Magic-byte file validation (`JPG`/`PNG`/`WEBP`/`PDF`, safe `HEIC` rejection), SHA-256 deduplication helpers, preview rendering (`pypdfium2` + Pillow), derived rotation, and page ordering (`Document`).
- **`app/ocr/` (OCR Engine, Preprocessing, Parser & Rules):**
  - Lives in the **same repository** at `app/ocr/` (`engine.py`, `preprocess.py`, `parser.py`, `rules_loader.py`, `worker.py`, `eval.py`, `prefill.py`, and `app/ocr/rules/*.yaml`).
  - Supplier extraction variations belong in YAML rule files under `app/ocr/rules/`, **never** `if supplier == ...` Python branches.
- **`app/ledger/` (Domain & Financial Truth):**
  - Shop settings, staff, suppliers, bills, revisions, and line items.
  - Other modules call documented service functions — never query or mutate another module's SQLAlchemy models directly across module boundaries.
- **`app/web/` (HTTP Presentation Layer):**
  - Thin FastAPI route handlers (`routes_home.py`, `routes_bills.py`), base template context (`deps.py`), Jinja2 templates (`templates/`), CSS (`static/css/`), and progressive vanilla JS (`static/js/`).
  - Keep business calculations, DB writes, and parsing out of routes and templates.

---

## 4. Central Control Architecture (Edit Once, Reflect Everywhere)

Design changes must cascade cleanly from single canonical sources:

| Concern | Single Central Source | How It Propagates |
|---|---|---|
| **Visual design, colors, spacing, typography** | `:root` tokens & shared components in `app/web/static/css/app.css` + `app/web/templates/base.html` | Every screen inherits `base.html` and CSS variables; change theme colors or header layout once. |
| **User-facing UI copy** | `locales/en.json` via `app/core/i18n.py` (`t()`, `\|t`) | Never hardcode UI labels inside FastAPI routes or Jinja2 templates. |
| **Version & What Changed (UI Hover)** | `Settings.app_version` (`app/core/config.py`) + `CHANGELOG.md` via `app/core/release_notes.py` -> `base.html` | Updating `CHANGELOG.md` automatically updates the highlighted top-corner hover release summary across every page (pure CSS `:hover` / `:focus-within`, no modal popup). |
| **Runtime config & limits** | `Settings` in `app/core/config.py` (`.env` with `PHARMABILL_*`) | Ports, DB path, upload limits, timeouts, and paths live in one place. |
| **Supplier OCR heuristics** | YAML files in `app/ocr/rules/` (`_default.yaml`, supplier packs) | Data-driven hot-loadable parsing patterns without touching Python code. |
| **Start / Stop / Eval commands** | `app/core/ctl.py` + `run.bat` / `run.ps1` / `Start-PharmaBill.bat` | One controller and menu for Windows PC operators. |

---

## 5. Modernized Code & Data Standards

1. **Modern Python (3.11+):**
   - Start modules with `from __future__ import annotations`.
   - Use built-in generics and PEP 604 unions (`list[str]`, `dict[str, object]`, `str | None`), `pathlib.Path` instead of string paths, Pydantic v2 (`BaseModel` / `BaseSettings`), and standard `logging` instead of `print` in application modules.
2. **Modern SQLAlchemy 2.x & Alembic:**
   - Use typed `Mapped[...]` / `mapped_column(...)` and 2.x `select(...)` statements.
   - All schema updates go strictly through `migrations/` (Alembic). Never run ad-hoc manual DDL.
3. **Financial & Record Integrity (`PRD` Rules 3–5):**
   - Store money in **integer paise**, dates in **ISO 8601**, IDs as **ULIDs**, and expiry as last day of month (display `MM/YY`).
   - Confirmed bills are **never** silently overwritten or hard-deleted; confirmed edits create immutable `BillRevision` rows and `AuditLog` entries inside the same transaction.
4. **Progressive Web UI without Build Bloat:**
   - Server-rendered Jinja2 HTML + single stylesheet (`app.css`) + focused vanilla JS (`capture.js`, `viewer.js`, `app.js`).
   - Prefer pure HTML/CSS interactions (`:hover`, `:focus-within`, responsive grid/flex) before adding JS. Always serve cache-busted static URLs (`?v={{ static_version }}`).
5. **Windows Execution Reliability:**
   - Always invoke Python tools through `.venv\Scripts\python.exe -m ...` (for example `-m pytest`, `-m uvicorn`, `-m app.ocr.eval`) rather than standalone `.exe` wrapper scripts like `.venv\Scripts\pytest.exe`, which Windows Application Control (`WinError 4551`) may block.

---

## 6. AI / Robot Readability Standards

Make the repository trivial for any future AI agent or automated tool to inspect accurately in seconds:

1. **Clear Module Map:** Maintain an accurate one-paragraph `README.md` in each `app/*/` package explaining owned models, public services, and boundaries.
2. **Typed Contracts:** Prefer explicit Pydantic schemas, `@dataclass` containers, and clear return type hints across module boundaries over untyped nested dictionaries.
3. **Docstrings & Why-Comments:** Give every module, class, and service function a concise docstring stating its contract. Use inline comments to explain *why* (non-obvious invariants, edge cases, Windows caveats), not *what*.
4. **Predictable File Naming:** Route handlers (`routes_*.py`), services (`*_service.py`), templates (`<feature>.html`), and rules (`app/ocr/rules/*.yaml`) should make file discovery obvious without full-repo searches.
5. **No Hidden Side-Effects or Magic Strings:** Keep feature gates, env vars, and status constants centralized and explicit.

---

## 7. Mandatory Done Gate (Before Reporting Any Task Complete)

No feature, refactor, or fix is done until **all** checks below pass on `C:\Users\mohan\Desktop\pharmabill\`:
1. **Zero dead code / orphan keys** introduced by the change.
2. **Full test suite green:** `.\.venv\Scripts\python.exe -m pytest -v` (new behavior covered by unit/integration tests).
3. **OCR regression gates green (when OCR/parser/capture changes or before release):**
   - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder tests\golden` -> `100.0%` baseline preserved.
   - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder sample` -> `100.0%` baseline preserved.
4. **`CHANGELOG.md`, `TIMELINE.md`, and affected `README.md`s updated** with exact observed commands, counts, and timestamps.
