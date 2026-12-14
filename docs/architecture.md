# PharmaBill Architecture (Phase 1 — Slices 1A & 1B)

## High-Level Design
PharmaBill runs as a single Python process (`uvicorn app.main:app`) on the shop Windows PC:
- **Single Source of Truth:** SQLite in WAL mode at `data/pharmabill.db`.
- **Unchanged Originals:** Uploaded bill images/PDFs are saved via `app/core/storage.py` with SHA-256 verification and never mutated. Derived previews and rotated working copies live separately.
- **Modular Boundaries:**
  - `app/core`: configuration, database sessions, ULIDs, i18n (`locales/en.json`), storage interface (`save_original`, `save_preview`, `save_derived`), audit logging.
  - `app/ledger`: `Staff`, `Setting`, `Supplier`, `Bill`, `BillRevision`, `BillLine` models and service functions (optimistic version lock, duplicate override guard, immutable revisions, two-step void, monthly totals).
  - `app/capture`: `Document` model, file magic-byte validation, preview generation, derived server-side rotation, page reordering.
  - `app/ocr`: `OcrJob` model, `OcrEngine` interface, OpenCV preprocessor, YAML-rule-driven Indian GST invoice parser, evaluation runner (`eval.py`), CSV prefill (`prefill.py`).
  - `app/web`: FastAPI dependencies, routes, Jinja2 templates, static assets (IndexedDB upload retry queue, pinch-zoom viewer, PC shortcuts).
