# PharmaBill Development Timeline (history)

> Moved from the project root to `docs/history/` on 2026-12-09. This is a history log only: agents do not read it at start-up. Current state is in `STATUS.md`; changes are in `CHANGELOG.md`.

### 2026-12-09 IST: Register fix, payment void, medicine lines and Batch Search (`v0.1.0-beta.5`)
- Backup before changes: `data/backups/pre_claude_fix_20261209_223644.tar.gz`.
- Root cause of "register not updating": Home "Confirmed today" counted by confirm time but linked to a register filtered by invoice date.
- Added migration `20261209_0006` (payment void columns, `bill_lines.is_user_edited`, batch index, punctuation-free bill-number key); tested on a copy of the live DB.
- New line parser `app/ocr/lines.py`: on the 24 sample photos, 201 lines found; batch 184, expiry 175, MRP 194, rate 197. Header fields unchanged on all 26 sample images versus the previous parser.
- Tests: 64 passed (one Windows-only OCR test skipped on Linux).
- Docs: `PRD.md` split into `docs/prd-phase1.md` and `docs/prd-later.md`; `rules.md` merged into `AGENTS.md`; `STATUS.md` added; this file moved here.


> **Purpose:** Persistent chronological record of all work, finalized summaries, architectural decisions, test results, and next steps so any AI assistant, chat, or developer taking over can resume immediately with zero lost context.

---

## Current Snapshot (Live State)

- **Last Updated:** 2026-12-04 09:55 IST
- **Project Location (MOVED 2026-12-03):** **`C:\Users\mohan\Desktop\pharmabill\`** *(moved out of `C:\Users\mohan\Desktop\project\random\pharmabill\` directly onto Desktop)*.
- **Active Scope:** Phase 1 — **Slice 2 (`v0.1.0-beta.3`, "Ledger and front page") COMPLETE** (`PRD v1.4` Slice order: `1B -> 1C -> 2 -> 2L -> 3 -> 4`).
- **Gate Status:** **Phase 0, Slice 1A, Slice 1B, Slice 1C ("Smart batch"), and Slice 2 ("Ledger and front page") are COMPLETE and verified.** Awaiting owner review before starting **Slice 2L ("Simple lines" — measure line accuracy first, then show medicine name, MRP, supplier rate)**. **Slice 2L, 3, 4 and Phase 2+ are intentionally NOT built yet.**
- **Parser Tuning Policy (`D28`):** `app/ocr/parser.py`, `app/ocr/pages.py`, `app/ocr/rules/*.yaml` (`_default.yaml`, `d_d_associates.yaml`, `palepu_pharma.yaml`, `eswari_pharma.yaml`), and `app/ocr/preprocess.py` pass **100.0%** on `tests/golden/` (`6` bills), **100.0%** across all **22 bills (`24` real photos)** in git-ignored `sample/`, and **100.0% (`14/14` scenarios, `0` confident wrong `Sure`/`Likely` groups)** on `tests/golden/scenarios/`.
- **Environment:** Windows, Python 3.14.4 (`C:\Users\mohan\AppData\Local\Python\bin\python.exe`), project `.venv\` active and editable-installed (`pip install --no-deps -e .`). RapidOCR ONNX models cached locally in `.venv\Lib\site-packages\rapidocr\models\`. `tesseract.exe` is NOT installed (`D18` RapidOCR-only fallback). PDF previews, digital text extraction, lossless single-page PDF splits (`FR-CAP-19`), and scanned-PDF rasterization run on **`pypdfium2==5.15.2`** (`docs/adr/0003-replace-pymupdf-with-pypdfium2.md`).
- **Critical Windows Compatibility Pins:** `opencv-python-headless==4.11.0.86` (`docs/adr/0001-tech-stack-and-dependencies.md`) and `pypdfium2==5.15.2` (`docs/adr/0003-replace-pymupdf-with-pypdfium2.md`).
- **Database State:** `data/pharmabill.db` at Alembic head **`20261204_0004`** (`payments`, `payment_allocations`, `credit_notes`, `credit_note_allocations` added cleanly on top of Slice 1C), SQLite WAL + foreign keys enabled. `sample/` is git-ignored.
- **Latest Verification (`2026-12-04 09:54 IST`):**
  - `.\.venv\Scripts\python.exe -m pytest -v`: **46 passed, 1 warning in 170.16s** (covers Slice 2 unit `test_slice_2_ledger.py` & integration `test_slice_2_flows.py`, plus all Phase 0, 1A, 1B, and 1C suites).
  - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder tests\golden`: **100.0% (`6/6` on all 7 header fields)**, `6/6 math_ok=True`, **5,731 ms** avg (`golden_05` = `32 ms` via `pypdfium2`).
  - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder sample` (all `22` bills / `24` `.jpg` photos): **100.0% (`22/22` supplier, gstin, bill_no, bill_date; `20/20` taxable, tax, total)**, **14,970 ms** avg.
- **Exact Next Step:**
  1. First inspect & build **`sample/expected_lines.csv`** and baseline line-item accuracy (`FR-OCR-12`) when owner confirms starting **Slice 2L ("Simple lines" — medicine name, MRP, supplier rate)**.

---

## Bill Inventory

> Tracks every bill dataset on disk/DB, exact count today (`2026-12-03 23:15 IST`), purpose, and whether `app/ocr/parser.py` / rules were tuned on it (`PRD v1.4` Appendix C / `D28`).

| Set | Location | Actual Contents Today | Purpose | Tuned on? |
|---|---|---|---|---|
| Real samples | `sample/` (git-ignored) | **24 `.jpg` photos** (**22** bills in `sample/expected.csv`: `20` single-page + `2` two-page Palepu Pharma bills) | Real-bill evaluation & parser/rule tuning | **Yes** (`100.0%` across all `22` bills: baseline `79.1%` -> `100.0%`) |
| Synthetic | `tests/golden/` | **6 generated bills** (`4` PNGs + `2` PDFs) + `6` rows in `tests/golden/expected.csv` | Regression tests (`100.0%` baseline) | **Yes** (written alongside the parser) |
| Scenario examples | `tests/golden/scenarios/fixtures.py` | **14 synthetic scenarios (`S1`–`S15` minus `S13`, plus `S13` multi-bill PDF generator)** (`20` expected bill groups) | Multi-page & multi-bill grouping verification (`Slice 1C`) | **No** (tested `14/14 = 100%`) |
| Trial bills | `data/pharmabill.db` (`bills` table) | **10 bills** (`3` confirmed, `7` drafts; `6` have `ocr_draft_json`) | Live draft-vs-confirmed accuracy measurement (`FR-OCR-10`) during trial | **No** |
| Line truth | `sample/expected_lines.csv` | **Does not exist yet** (`0` rows) | Measure line-item accuracy (`FR-OCR-12`: `file, bill_group, line_no, name, mrp, rate`) for Slice 2L | **No** |

---

## Finalized Milestone Summaries

### Milestone 1: Phase 0 Foundation & Slice 1A Schema (Finalized 2026-12-01 18:25 IST)
- **What was built:**
  - Project skeleton & docs: `pyproject.toml`, `Makefile`, `run.ps1`, `run.bat`, `.gitignore`, `.env.example`, `AGENTS.md`, `README.md`, `CHANGELOG.md`, `locales/en.json`, `docs/architecture.md`, `docs/setup-windows.md`, `docs/adr/0001-tech-stack-and-dependencies.md`.
  - `app/core/`: settings & LAN IP discovery (`config.py`), ULID & ISO-8601 helpers (`ids.py`), locale i18n (`i18n.py`), SQLite WAL + foreign keys engine (`db.py`), swappable `FileStorage` & atomic SHA-256 `LocalFileStorage` (`storage.py`), immutable `AuditLog` (`audit.py`).
  - `app/ledger/`: SQLAlchemy 2.x models (`Staff`, `Setting`, `Supplier`, `Bill`, `BillRevision`, `BillLine`) with DB CHECK constraints and partial unique indexes; core services.
  - `app/capture/`: `Document` model, magic-byte validation (JPG/PNG/WEBP/PDF; friendly HEIC rejection per `D17`), PNG preview rendering, SHA-256 duplicate detection.
  - `migrations/`: Alembic configuration and initial migration `20261201_0001`.
  - `app/web/` & `app/main.py`: auto-migration startup lifespan, `/health`, `/bootstrap`, `/staff/pick`, `/qr.png`, Start page.
- **Verification:** Alembic `20261201_0001` verified; live `uvicorn` smoke test on `:8099` passed.

### Milestone 2: Offline OCR Pipeline, Synthetic Golden Suite & Sample Evaluation (Finalized 2026-12-01 18:38 IST)
- **What was built:**
  - `app/ocr/engine.py`: swappable `OcrEngine` protocol, `RapidOcrEngine` (ONNX Runtime), optional `TesseractOcrEngine` (`D18`), and PyMuPDF embedded text extraction + 200 DPI scanned-PDF fallback, producing normalized `[0..1]` `TextSpan`s and multi-page aggregation.
  - `app/ocr/preprocess.py`: EXIF rotation transpose, fast box-aspect `0/180` vs `90/270` detection (`use_det=True, use_rec=False`) + orientation scoring to auto-upright 90°/180°/270° rotated photos, small-angle deskew, and low-contrast CLAHE enhancement.
  - `app/ocr/rules_loader.py` & `app/ocr/rules/_default.yaml`: YAML supplier rule loader (zero supplier-specific Python code branches per Rule 6).
  - `app/ocr/parser.py`: generic spatial Indian GST pharmacy invoice parser extracting supplier name, GSTIN (with Mod-36 check-digit verification + OCR confusion repair), bill number, day-first bill date + sanity checks, taxable/tax/round-off/total with mathematical reconciliation, best-effort `BillLine` items, per-field confidences, and `parser_trace`.
  - `app/ocr/eval.py`: offline CLI evaluating accuracy per field and timing against `expected.csv`.
  - `tests/golden/`: 6 synthetic golden bills generated by `generate_golden.py` (`0°`, `90° CW`, `270° CW`, `180° faded noisy`, 2-page digital PDF, scanned PDF) + `expected.csv`.
- **Verification (Final Run at 18:36–18:38 IST):**
  - `sample/` (5 real bill photos / 4 distinct bills, 3 rotated sideways, 2 dot-matrix, zero supplier-specific rules): **100.0% (35/35)** across all 7 header fields, **5/5 math checks OK**, **10.5s avg/bill**.
  - `tests/golden/` (6 synthetic bills): **100.0% (42/42)** across all 7 header fields, **6/6 math checks OK**, **4.1s avg/bill** (`29ms` for digital PDF).
  - Full `pytest -v`: **16 passed in 26.74s**.

### Milestone 3: Slice 1A Part 2 — Capture, OCR Worker, Review & Confirm, Reopen as Draft, Register (Finalized 2026-12-02 07:57 IST)
- **What was built:**
  - **PRD & ADR Updates:** Updated `PRD.md` with Section 0 rule 7 (`Section 3 wins`), `FR-REV-12 [1A]` (*Reopen as draft*), `FR-OCR-10 [1B]` (`ocr_draft_json` stored from 1A), and `[2]`/`[3]` tags on `FR-LED-*`/`FR-EXP-*`. Updated `docs/adr/0001-tech-stack-and-dependencies.md` with Python `3.14.4` deviation and Windows Application Control DLL blocking pins.
  - **Migration `20261202_0002`:** Added nullable `bills.ocr_draft_json` (`Text`) column (`app/ledger/models.py`) to record pure OCR draft output per bill for draft-vs-confirmed accuracy tracking (`FR-OCR-10`).
  - **Persistent OCR Worker (`app/ocr/worker.py`):** Single-thread FIFO background worker (`OcrWorkerManager`) started/stopped in `app/main.py` `lifespan`; re-queues interrupted `running` jobs on startup; runs `extract_file` per active document, aggregates pages in `page_no` order, runs `parse_bill` + `match_supplier`, stores `ocr_draft_json` + best-effort `BillLine`s, and populates only untouched bill fields (`user_touched_fields_json`).
  - **Capture & Ledger Services (`app/capture/service.py`, `app/ledger/bill_service.py`):** Multi-page PDF PNG previews (`_p2.png`, ...), sequential page numbering, soft-delete with re-numbering, external SHA-256 duplicate warnings, retry-safe `confirm_bill` (4 required fields + duplicate check), `compute_total_mismatch`, `reopen_bill_as_draft` (`FR-REV-12`), and Bill Register search (`list_bills`).
  - **Mobile-First Slice 1A Web UI (`app/web/`):**
    - `bill_new.html`: Phone camera (`capture="environment"`), multi-file upload, manual entry.
    - `bill_capture.html`: Multi-page staging thumbnails, duplicate hash warning, add/delete page, **Save & Read Bill**.
    - `drafts.html`: Draft list with live 3s OCR status polling.
    - `bill_review.html` + `app.js` + `app.css`: Desktop side-by-side / mobile stacked (`360px` safe, `>=44px` touch targets) zoom/rotate viewer, page switcher, 4 required fields first, inline Add Supplier (AJAX + HTML fallback), collapsible More header details, collapsible Expand line items cards (`MM/YY` expiry), low-confidence highlights, non-blocking total-mismatch badge, non-destructive 3s polling (`FR-REV-09`), Re-run OCR, Apply Extracted Fields, Confirm, and **Reopen as Draft** (`FR-REV-12`) on confirmed bills.
    - `bill_register.html`: Basic search (`bill_no`, `supplier`, `gstin`, `paper_file_no`), status filter, desktop table & mobile cards with preview links.
- **Verification:**
  - `alembic upgrade head` on `data/pharmabill.db` -> `20261202_0002` (`staff: 0, bills: 0`).
  - `.\.venv\Scripts\python.exe -m pytest -v` -> **22 passed in 33.83s**.
  - Live `uvicorn` test on `:8095` passed end-to-end (health, bootstrap, Start+QR, rotated image upload, async background OCR worker + HTTP polling, inline supplier, confirm, reopen as draft, re-confirm, register search).

---

## Chronological Activity Log

### 2026-12-01 18:01 IST — Session Kickoff & PRD Review
- Read `PRD.md` v1.1 (539 lines); inspected workspace (`PRD.md` only) and toolchain (`Python 3.14.4`, `git 2.54.0`, no `tesseract.exe`).

### 2026-12-01 18:08 IST — Owner Confirmation & Real Sample Inspection
- Owner confirmed flat `c:\Users\mohan\Desktop\project\random\pharmabill\` layout, all `DEFAULT` decisions, and separate synthetic golden folder alongside `sample/` (5 real JPGs: 1 upright, 4 rotated 90° CW/CCW; 2 shots of dot-matrix bill `IN1007`).

### 2026-12-01 18:10–18:16 IST — Environment Setup & Windows Wheel Compatibility
- Created `.venv\` and installed dependencies.
- Discovered Windows Application Control blocked `opencv-python-headless 5.1.0.95` and `pymupdf 2.2` `_mupdf.pyd`; switched to `opencv-python-headless==4.11.0.86` and `pymupdf==1.27.2.3`, verified `cv2`, `fitz`, `onnxruntime`, and `RapidOCR` instantiate cleanly offline. Documented in `docs/adr/0001-tech-stack-and-dependencies.md`.

### 2026-12-01 18:17–18:25 IST — Phase 0 Foundation, Schema Migration & Live Smoke Test
- Implemented `app/core/`, `app/ledger/`, `app/capture/`, `app/web/`, `app/main.py`, `migrations/versions/20261201_0001_slice_1a_initial.py`.
- Note: PowerShell script execution is disabled by Windows policy (`run.ps1` requires `-ExecutionPolicy Bypass`), so added `run.bat` for zero-friction Windows CLI usage.
- Migrated `data/pharmabill.db` to `20261201_0001`; verified 9 tables created and `uvicorn` served `/health`, `/`, and `/bootstrap`.

### 2026-12-01 18:26–18:38 IST — OCR Pipeline Iteration & Benchmark Runs
- **Run 1 (Baseline):** `tests/golden`: **90.5%** (`7582 ms` avg; `total` missed `Bil1 Amount` OCR `1`/`l` confusion); `sample/`: **82.9%** (`21982 ms` avg; 4-orientation full-rec probe was slow, plus row-merge/tilted-cone/dot-matrix `5266-00` hyphen/multi-row summary table issues).
- **Optimization & Generic Fixes:**
  - Added fast box-aspect `det`-only orientation pre-check in `preprocess.py` (`use_det=True, use_cls=False, use_rec=False`) and explicit `use_det=True, use_cls=True, use_rec=True` in `RapidOcrEngine.read_image`, cutting runtime in half (`4.1s` golden / `10.5s` real).
  - Updated `parser.py` generically: OCR-tolerant label patterns (`B[il1]{2,3}`), dot-matrix hyphenated decimals (`5266-00`), overlap-aware row grouping (preventing vertically stacked lines from merging), horizontal label-stop guards, and full header-band column merging for multi-line table headers (`Net Payable Amt`, `Credit Adj/Payout Amt`).
- **Run 2 (Intermediate):** `tests/golden` reached **100.0% (42/42)** in `4105 ms` avg; `sample/` reached **97.1% (34/35)** with `AMMAN AGENCIES` `total` picking `TCS 0.00`.
- **Run 3 (Final Gate Benchmark):** Fixed `x_clusters` across the full table header band so `TCS` claims `0.00` and `Credit Adj` captures `-7.01`.
  - `sample/`: **100.0% (35/35)**, `5/5 math_ok=True`, **10,462 ms** avg/bill.
  - `tests/golden/`: **100.0% (42/42)**, `6/6 math_ok=True`, **4,110 ms** avg/bill.
  - `pytest -v`: **16/16 passed in 26.74s**.
- Stopped at owner gate to report accuracy numbers before building Capture / Review / Register screens.

### 2026-12-02 07:42–07:45 IST — Owner Approval & PRD / ADR / Migration Updates
- Owner approved Slice 1A Part 2 with instructions: keep `sample/` out of Git, do not tune parser on current 5 bills, add `FR-REV-12 [1A]`, add `FR-OCR-10 [1B]` (`ocr_draft_json`), add `Section 3 wins` rule and `[2]`/`[3]` tags in `PRD.md`, document Python 3.14 deviation + Windows Application Control in ADR, and test live on shop PC.
- Updated `PRD.md`, `docs/adr/0001-tech-stack-and-dependencies.md`, `app/ledger/models.py`, and applied Alembic migration `20261202_0002` on `data/pharmabill.db`.

### 2026-12-02 07:46–07:53 IST — Slice 1A Part 2 Implementation & Transient DLL Observation
- Built `app/core/storage.py` multi-page preview support, `app/capture/service.py`, `app/ledger/bill_service.py`, `app/ocr/worker.py`, `app/web/routes_bills.py`, templates, `app.css`, `app.js`, and `tests/unit/test_ocr_worker.py`, `tests/unit/test_bill_lifecycle.py`, `tests/integration/test_slice_1a_flows.py`.
- Note: On initial `pytest` run at `07:51`, Windows Application Control briefly blocked `pymupdf` `_extra.pyd` on cold load; subsequent `import fitz`, `RapidOCR`, and `pytest` runs all loaded cleanly.

### 2026-12-02 07:54–07:57 IST — Full Test Suite & Live Shop PC Verification
- Updated module `README.md`s and `CHANGELOG.md` (`0.1.0-alpha.2`).
- Fixed 2 test assertions (`?banner=reopened` redirect check and unassigned `bill2` supplier check); `pytest -v` passed **22/22 in 33.83s**.
- Ran live `uvicorn` end-to-end test on `:8095` against an isolated temp DB (verified async background OCR worker, polling, confirm, reopen as draft, and register search).
- Confirmed `data/pharmabill.db` is clean at Alembic head `20261202_0002` with `staff=0, bills=0` ready for shop launch.

### 2026-12-02 07:59 IST — Timeline Preservation Check
- Owner noticed the `07:56` rewrite condensed the `2026-12-01` log entries; restored the full granular Milestone 2 and `2026-12-01` chronological entries and switched to append/targeted `edit_file` updates only so historical timeline entries are never shortened or removed.

### 2026-12-02 08:01–08:06 IST — Shop PC Setup Checklist & LAN Binding Verification
- Owner requested one-page setup checklist for the shop PC and confirmation that `run.bat run` listens on the LAN address and displays the right address on the Start page, with a hard stop before Slice 1B until trial results are reported.
- Verified Windows network interfaces (`Wi-Fi`: `192.168.1.7`, `WSL`: `172.24.0.1`) and confirmed `get_lan_ip()` returns `192.168.1.7` (ignoring the WSL virtual adapter).
- Live check of `run.bat run` uncovered two real environment details:
  1. `migrations/env.py` `fileConfig()` lacked `disable_existing_loggers=False`, which silenced Uvicorn startup/error logs after Alembic ran. Fixed in `migrations/env.py`.
  2. On this development machine, Docker Desktop (`com.docker.backend.exe` / `wslrelay.exe`) already listens on port `8090`; updated `run.bat` to accept optional `run.bat run [port]` (default `8090`, sets `PHARMABILL_PORT=%PORT%`).
- Tested `run.bat run 8096`: confirmed socket bound to `0.0.0.0:8096`, `http://192.168.1.7:8096/health` returned `200 OK`, and the Start page rendered `http://192.168.1.7:8096`.
- Wrote the one-page shop PC setup checklist in `docs/setup-windows.md` covering Python & pinned packages, `run.bat migrate`/`run.bat run`, Windows Firewall (Private Wi-Fi), fixed router DHCP IP, disabling sleep, and weekly `data/` backup copies.

### 2026-12-02 08:35–08:42 IST — Review Banner Bug Fix, Live Attachment & OCR Speed Diagnosis
- Owner reported screenshot on Review & Confirm Bill showing both `Reading bill pages (0/1)...` and `OCR finished while you were editing... [Apply Extracted Fields]` simultaneously, plus extracted details below only appearing after clicking the button, and asked why OCR takes multiple seconds per bill.
- Root-cause findings:
  1. `app/web/static/css/app.css` defined `.ocr-apply-box { display: flex; }` without `[hidden] { display: none !important; }`, overriding HTML `hidden` on `#ocr-apply-box` so the `Apply Extracted Fields` prompt always rendered from `t=0`.
  2. When background polling (`app.js`) completed, it filled header `<input>`/`<select>` fields only and never attached `Expand line items (N)` cards, `Raw OCR Text`, `More header details` (`open` state + `OCR GSTIN` note), low-confidence badges, or total-mismatch warnings — so those sections only appeared after clicking `[Apply Extracted Fields]` triggered a full server reload. Also tightened Review polling (`600ms` initial, `1200ms` tick) and added `?v={{ static_version }}` cache-busting on `app.css`/`app.js`.
  3. Measured live SQLite `ocr_jobs` & offline `sample/` timings (`parse` untouched): `7–8s` on `~1380–1508px` rotated photos, `11.8s` on `1675x1103`, and `15–19s` on a `3039x4295` photo (broken down on sample runs into `~1.2s` cold ONNX model load, `~3.5–6.1s` CPU `det` + 1–2 `820px` orientation probe passes in `preprocess.py`, and `~4.5–5.6s` full `1650px` RapidOCR CPU inference).
- Fixes implemented without altering `app/ocr/parser.py` or `app/ocr/rules/*.yaml`:
  - Added `[hidden] { display: none !important; }` in `app/web/static/css/app.css` and `get_static_version()` in `app/web/deps.py` + `base.html`.
  - Expanded `/bills/{id}/ocr-data` (`app/web/routes_bills.py` sharing `_compute_review_warnings`) and updated `app/web/templates/bill_review.html`, `locales/en.json`, and `app/web/static/js/app.js` to populate all OCR fields, line items, warnings, confidence badges, and raw text in-place while preserving scroll, zoom, and user-typed fields (`FR-REV-09`).
  - Added startup `warmup_ocr_engine()` in `app/ocr/engine.py` + `app/ocr/worker.py` to preload RapidOCR ONNX models at server boot instead of on the first bill.
- Verification: `node --check app\web\static\js\app.js`, `locales/en.json` JSON validation, and `.\.venv\Scripts\python.exe -m pytest -v` passed **22/22 in 34.44s** (including new assertions verifying `[hidden]` CSS, hidden `#ocr-apply-box` while running, and `lines`/`ocr_raw_text`/`warnings` in `/ocr-data`).

### 2026-12-02 10:22–10:31 IST — One-Step Capture, Multi-Bill Batch Upload & OCR Latency Profiling
- Owner reported friction from the 2-screen Capture flow (`Add Bill` -> `Bill Pages Ready` -> `Save & Read Bill`), requested an option when uploading multiple files to treat each file as a separate bill, and asked why OCR takes multiple seconds instead of being instant.
- Benchmarked RapidOCR stage breakdown on `sample/` and `tests/golden/` without modifying `parser.py` or `preprocess.py` heuristics:
  - Full `1650px` CPU ONNX pass takes `4.0–6.4s` (`use_cls=True`) / `3.6–4.9s` (`use_cls=False`) plus `3.5–6.1s` for orientation detection probes (`det` + `820px` probe passes). Disabling `cls` only on the already-upright final pass kept **100.0%** accuracy on both `tests/golden` (`4702 ms` avg) and `sample` (`10811 ms` avg, unchanged within CPU variance), so OCR/preprocess code was left untouched to preserve orientation reliability.
- Workflow improvements implemented:
  - `POST /bills/new` (`app/web/routes_bills.py`) now starts OCR immediately on upload/camera capture and skips `/bills/{id}/capture` unless `action_mode=stage` is explicitly posted.
  - Added `upload_mode` on `bill_new.html` (`separate` default vs `single_bill`): uploading multiple files in `separate` mode creates N separate draft bills, queues OCR for each, and redirects to `/drafts?queued=N`.
  - Updated `drafts.html` + `app.js` to show the queued-batch banner and update supplier name, bill number, status badge color, and amount live via `1.2s` `/drafts/poll`.
  - `+ Add Page` on Review (`next_view=review`) now automatically queues OCR for the added pages.
- Verification: `node --check app\web\static\js\app.js`, `locales/en.json` JSON check, and `.\.venv\Scripts\python.exe -m pytest -v` passed **23/23 in 33.02s**.

### 2026-12-02 10:49–11:09 IST — Desktop Camera UX Fix, Live Duplicate Warning & Stale Server Diagnosis
- Investigated owner report of `Add Bill` still showing the old second staging page, `"Take Photo (Camera)"` opening folders on PC, and missing yellow duplicate warnings:
  1. Verified live process table: active `uvicorn` (`PID 21600`/`16288`) has been running since `08:51:44 IST` without reload, so the browser was still hitting pre-10:31 code (`Bill Pages Ready` staging redirect; confirmed in `data/pharmabill.db` where `10:45–10:46` uploads created `0` OCR jobs until manual read).
  2. `Take Photo (Camera)` uses HTML `<input capture="environment">`, which only opens a camera on Android/iOS browsers; Windows PC browsers always open File Explorer. Added `is_mobile_request()` (`app/web/deps.py`) so desktop PCs hide the phone camera card and auto-submit immediately via `Choose Photo / PDF & Start OCR` (`data-auto-submit="1"`).
  3. Confirmed why `10:45:22` upload `01M8TJVHGX69WXVQ9WFKJE3907` (`IMG_20261123_155335.jpg`, `sha=de1482e6b48d`) showed no yellow duplicate text: it had a different file SHA-256 from Bill #1 (`c4a8c61880e3`) while extracting the same confirmed `(supplier, A003753, 2026-11-11)`, and live polling in `app.js` did not yet render `biz_dup` (`Duplicate warning`) after OCR completed. Added `biz_dup_url`/`biz_dup_message` to `/bills/{id}/ocr-data` and `#biz-dup-banner` updates in `app.js`.
- Verification: `.\.venv\Scripts\python.exe -m pytest -v` passed **24/24 in 36.24s**.

### 2026-12-02 11:12–11:15 IST — PRD Sync, Start Page Version/Uptime & OCR Speed Proposal (Hard Stop Before 1B)
- Completed owner's three scoped tasks while holding before Slice 1B:
  1. Updated `PRD.md` (`D19` changed to `OWNER` one-step capture & multi-page flow; updated Sections `5.1`, `6.1`, `6.2`, `FR-CAP-01`, and `FR-CAP-02` to document immediate OCR start, `upload_mode=separate` default vs `single_bill`, and `+ Add Page` auto-OCR).
  2. Added `format_local_started_at()` (`app/main.py`) storing `app.state.started_at`, bumped `app_version` to `"0.1.0-alpha.4"` (`app/core/config.py`), rendered **App Version** and **Server Started** on `start.html` (`routes_home.py`, `locales/en.json`), and documented **"Restart the server after every update"** in `docs/setup-windows.md`.
  3. Checked EXIF `Orientation` (`tag 274`) & dimensions across `sample/`: all 5 sample photos have `exif_274=1` despite 4 of 5 being rotated `90°`/`270°` sideways (`508–689 KB`, `1016–1675 px`), providing exact evidence for the unimplemented OCR speed tradeoff proposal.
- Verification: `locales/en.json` JSON check and `.\.venv\Scripts\python.exe -m pytest -v` passed **24/24 in 35.35s** (including Start page version/start-time assertions in `tests/integration/test_phase0_web.py`).

### 2026-12-02 11:17–11:22 IST — Fast Box-Aspect Rotation Experiment & Auto-Revert
- Owner requested testing only the fast box-aspect check in place of the slow `820px` orientation probes in `app/ocr/preprocess.py` (`detect_upright_rotation`), accepting only if both `tests/golden/` and `sample/` stayed at `100%` (including sideways and `180°` bills), otherwise reverting.
- Measured **Before (baseline)**:
  - `tests/golden/` (6 bills): **100.0%** (`42/42`), `6/6 math_ok=True`, **5005 ms** avg.
  - `sample/` (5 bills): **100.0%** (`35/35`), `5/5 math_ok=True`, **11413 ms** avg.
- Measured **After (fast box-aspect check only, `0°`/`90°`)**:
  - `tests/golden/`: dropped to **76.2%** (`32/42`), **2780 ms** avg (`-44.5%`); failed on `golden_02_rot90cw.png` (needs `270°`, got `90°`) and `golden_04_rot180_faded.png` (needs `180°`, got `0°`).
  - `sample/`: dropped to **65.7%** (`23/35`), **5943 ms** avg (`-47.9%`); failed on `IMG_20261123_155143.jpg` and `IMG_20261123_155335.jpg` (both need `270°`, got `90°`).
- **Reverted** `app/ocr/preprocess.py` back to the full orientation-probing implementation (`parser.py`, browser uploads, and stored originals left untouched).
- **Post-revert verification:** `.\.venv\Scripts\python.exe -m pytest -v` passed **24/24 in 35.11s**, and `.\.venv\Scripts\python.exe -m app.ocr.eval --folder sample` restored **100.0% (35/35)**, `5/5 math_ok=True`, **11312 ms** avg. Confirmed `PRD.md D19` and Start-page version/start-time display remain complete; stopped before Slice 1B.

### 2026-12-02 11:25 IST — Documented ADR 0002 (Documentation Only)
- Added [docs/adr/0002-rejected-fast-box-aspect-rotation.md](docs/adr/0002-rejected-fast-box-aspect-rotation.md) recording the rejected fast box-aspect-only rotation experiment, exact before/after metrics, failing files, root cause (`90°` vs `270°` / `0°` vs `180°`), and future gate condition; no code changes made, holding before Slice 1B pending owner trial results.

### 2026-12-03 16:30–16:32 IST — PRD Patch Audit & Bill Inventory Recorded (`Write No Code`)
- Inspected PRD patches and disk state in response to owner request to apply `PharmaBill_PRD_v1.4_PATCH_medicine_and_price_timeline.md` after `v1.2` and `v1.3`:
  - Located `v1.3` (`PharmaBill_PRD_v1.3_PATCH_multipage_scenarios.md`) and `v1.4` (`PharmaBill_PRD_v1.4_PATCH_medicine_and_price_timeline.md`), **but `PharmaBill_PRD_v1.2_PATCH.md` (`v1.2`) is missing** (not in workspace, prompt, or `Downloads/`). `PRD.md` remains at `v1.1` (`D1–D23`, `FR-CAP-01–09`, `FR-OCR-01–10`) so `v1.2` items (`D24–D29`, `FR-CAP-10–16`, `FR-OCR-11–12`, `Slice 1C`/`2L` layout) are not invented (`PRD.md` Section 0 Rule 3).
  - Added the **Bill Inventory** table to `TIMELINE.md` reflecting disk/DB reality today:
    - `sample/` currently holds **24 `.jpg` files**: **5** original tuned `IMG_20261123_*` files (`4` distinct bills, in `sample/expected.csv`) plus **19** untouched `IMG_20261203_*` photos dropped on `2026-12-03` (not in `expected.csv`, parser **not** tuned on them).
    - `tests/golden/` holds **6** synthetic bills (written alongside parser).
    - `holdout/`, `holdout/scenarios/`, `tests/golden/scenarios/`, and `holdout/expected_lines.csv` do **not** exist yet (`0` files).
    - `data/pharmabill.db` holds **10** trial bills (`3` confirmed, `7` drafts; `6` with `ocr_draft_json`), parser **not** tuned on them.
- Zero code written or modified. Listed exact `holdout/expected_lines.csv` and header/grouping data needed for the line-accuracy test; waiting on `v1.2` patch and ground-truth files before editing `PRD.md` or starting any next slice.

### 2026-12-03 16:39–16:49 IST — PRD Consolidated to v1.4, Holdout Moved & Prefilled, Confirmed Bills Checked
- Applied Parts 1 (`v1.2`), 2 (`v1.3`), and 3 (`v1.4`) to `PRD.md` in order (keeping existing `D19` one-step capture flow, `FR-REV-12`, `FR-OCR-10`, `[2]`/`[3]` tags, and `Section 3 wins`), writing no slice code.
- Moved all **19** `IMG_20261203_*.jpg` files from `sample/` into `holdout/` (leaving only the original **5** tuned `IMG_20261123_*` files + `expected.csv` in `sample/`) and added `holdout/` to `.gitignore`.
- Created minimal prefill CLI `app/ocr/prefill.py` (`python -m app.ocr.prefill --folder holdout`) with zero parser/preprocess changes; moved `import fitz` lazily inside PDF branch of `app/ocr/engine.py` because Windows Application Control is currently blocking `pymupdf\_mupdf.pyd` (`ImportError: DLL load failed ... An Application Control policy has blocked this file`).
- Ran `.\.venv\Scripts\python.exe -m app.ocr.prefill --folder holdout`: wrote `holdout/expected.csv` (**19 rows**, columns `file, bill_group, pages, supplier, supplier_gstin, bill_no, bill_date, taxable, tax_total, total`), awaiting owner correction before running baseline `eval`.
- Checked all **3 confirmed bills** in `data/pharmabill.db` (`01M8TAXEMSXMCP8R8VY484DPN0`, `01M8TB2QQZMD6EVF35ZWCWEC1F`, `01M8TCDC40PMEKQ9GFZSS28823`) against `ocr_draft_json`: every extracted field (`bill_no`, `bill_date`, `subtotal_minor`, `discount_minor`, `taxable_minor`, `tax_total_minor`, `round_off_minor`, `total_minor`, `tax_breakdown_json`) matched **100% identically**; only `supplier_id` differed (`None` in draft because each supplier was created inline on first entry, matching OCR `supplier_name`/`supplier_gstin`).
- Verification: `.\.venv\Scripts\python.exe -m pytest --noconftest tests\unit\test_ocr_parser.py tests\unit\test_preprocess.py tests\unit\test_rules_loader.py -v` -> **6 passed in 0.53s** (`conftest`-backed suites currently blocked by Windows Application Control on `pymupdf\_mupdf.pyd`). Stopped before Slice 1B and before editing `eval`.

### 2026-12-03 17:16–17:24 IST — Replaced Blocked PyMuPDF with `pypdfium2==5.15.2` (ADR 0003)
- Owner resolved the 3 open gate questions:
  1. Wait for owner to correct `holdout/expected.csv` and record the untouched holdout `eval` baseline before building Slice 1B.
  2. Keep Medicine Name, MRP, and Rate extraction in Slice 2L per PRD v1.4 (no `parser.py` changes now).
  3. Replace the blocked `pymupdf` dependency with an Application-Control-safe PDF library so PDF features and full `pytest` work cleanly on Windows.
- Replaced `pymupdf==1.27.2.3` with **`pypdfium2==5.15.2`** across:
  - `pyproject.toml` (refreshed `.venv` editable metadata via `pip install --no-deps -e .`).
  - `app/capture/image_ops.py`: `render_pdf_previews_png()` renders PDF pages via `pypdfium2` + Pillow PNG export with explicit resource cleanup.
  - `app/ocr/engine.py`: added `_extract_pdf_word_spans()` (`textpage.get_charbox()` normalized `[0..1]` top-down spans with font-height-proportional gap thresholds so narrow digit pairs like `'11'` never split) and updated `extract_file()` `.pdf` branch (`engine="pypdfium2"`, `source_kind="pdf_text"`, `200 DPI` BGR scan fallback).
  - `tests/unit/test_capture.py` (Pillow 1-page PDF fixture) and `tests/golden/generate_golden.py` (Pillow scanned PDF + pure-Python PDF 1.4 Type1 Helvetica writer for multi-page digital PDF).
- Documented the decision in `docs/adr/0003-replace-pymupdf-with-pypdfium2.md` and updated `docs/setup-windows.md`, `README.md`, `app/capture/README.md`, `app/ocr/README.md`, `tests/golden/README.md`, and `CHANGELOG.md`.
- Verification (zero `parser.py` / `preprocess.py` / rules changes, zero Slice 1B code):
  - `.\.venv\Scripts\python.exe -m pytest -v`: **24 passed, 1 warning in 35.98s** (all 24 tests including `test_capture.py`, `test_golden_ocr.py`, `test_ocr_worker.py`, `test_slice_1a_flows.py`).
  - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder tests\golden`: **100.0% (`6/6` across all 7 header fields, `6/6 math_ok=True`, `5697 ms` avg; `golden_05` = `27 ms`)**.
  - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder sample`: **100.0% (`5/5` across all 7 header fields, `5/5 math_ok=True`, `13819 ms` avg concurrent)**.
  - Verified zero remaining `pymupdf`/`fitz` imports across `app/`, `tests/`, and `pyproject.toml`, and verified `generate_golden.py` PDF helpers produce 100%-parseable outputs. Stopping cleanly at Slice 1A until owner finishes correcting `holdout/expected.csv`.

### Milestone 4: Inline Edit Supplier, Holdout Merged to Sample & Slice 1A Finalized (2026-12-03 17:41–17:49 IST)
- **Owner Decisions (`A1`–`A4`, `2026-12-03 17:41 IST`):**
  1. Add inline **Edit Supplier** on Review to finish **Slice 1A** now; remove `holdout/`, move all 19 `IMG_20261203_*` photos back into `sample/`, and use `sample/` to develop and tune OCR going forward.
  2. Keep **Confirm** requirements as **Company + Bill No + Bill Date + Total** (`D5`), with **GSTIN** stored on Company.
  3. Keep PRD v1.4 slice order: **`1B` (Safety/Edit/Rotate) -> `1C` (`S1–S15` Smart batch) -> `2` (Payments/Ledger) -> `2L` (Medicine Name, MRP, Rate)**.
  4. Visible Review line items in Slice `2L` show **Medicine Name, MRP, and Rate only** (hide Qty, Free Qty, Expiry, HSN, Tax in UI; keep raw parsed columns in DB `bill_lines`).
- **What was built to finish Slice 1A:**
  - `app/ledger/supplier_service.py`: refactored field validation into `_clean_supplier_fields()` and added `update_supplier()` (normalises `name`/`gstin`, validates GSTIN length <= 15, increments `Supplier.version`, updates `updated_at`, and writes `supplier.update` `AuditLog` with before/after JSON).
  - `app/web/routes_bills.py`: added `POST /bills/{bill_id}/suppliers/inline-edit` and extended inline add/edit JSON payloads (`id`, `name`, `gstin`, `phone`, `credit_days`).
  - `app/web/templates/bill_review.html`, `app/web/static/js/app.js`, `app/web/static/css/app.css`, `locales/en.json`: added `Edit selected supplier` toggle & AJAX panel beside `+ Add new supplier`, auto-shown and prefilled whenever a supplier is selected (including via live OCR polling), updating the dropdown option in place across bills cleanly.
  - Moved all 19 `IMG_20261203_*.jpg` photos from `holdout/` into `sample/` (`24` `.jpg` photos total alongside the 5 verified `sample/expected.csv` rows) and deleted `holdout/`.
  - Updated `PRD.md` (`D28`, `5.5`, `FR-REV-08`, `Appendix C`), `app/ledger/README.md`, `app/web/README.md`, `app/ocr/README.md`, `app/ocr/prefill.py`, `CHANGELOG.md`, and `TIMELINE.md`.
- **Verification:**
  - Added unit test `test_update_supplier_edits_fields_increments_version_and_audits` (`tests/unit/test_migrations_and_ledger.py`) and integration test `test_inline_edit_supplier_updates_dropdown_and_confirmed_bill` (`tests/integration/test_slice_1a_flows.py`).
  - `.\.venv\Scripts\python.exe -m pytest -v`: **26 passed, 1 warning in 35.65s**.
  - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder sample`: **100.0% (`5/5` on all 7 header fields, `5/5 math_ok=True`, `11427 ms` avg)**.
  - Verified `locales/en.json` JSON validity (`59` review keys) and `Test-Path holdout` = `False`.
- **Finalized Summary (Slice 1A Complete):** Phase 0 + Slice 1A are **100% done and verified**. **Ready to begin Slice 1B.**

### Milestone 5: Slice 1B ("Make it safe") Complete (`v0.1.0-beta.1`, 2026-12-03 18:01–21:43 IST)
- **What was built:**
  - **Optimistic locking & Revisions (`FR-REV-06`, `FR-REV-10`, `PRD 4.2 #3`, `D10`, `D20`):**
    - `app/ledger/bill_service.py`: added `VersionConflictError`, `_check_bill_version`, `_validate_confirm_fields`, `_bill_snapshot`, `_record_bill_revision`, `edit_confirmed_bill`, and `list_bill_revisions`. `save_draft_bill`, `confirm_bill`, `edit_confirmed_bill`, `void_bill`, and `reopen_bill_as_draft` enforce `expected_version` cleanly and name the staff member who updated first.
    - Confirmed bills open read-only (`bill_review.html`) with **Edit Bill** (`GET /bills/{id}?edit=1` -> `POST /bills/{id}/edit`) and collapsible **Revision History**.
  - **Duplicate Guard Override & Retry-Safe Confirm (`FR-CAP-04`, `PRD 4.2 #1/#2`):**
    - `confirm_bill` handles concurrent `request_id` IntegrityError recovery cleanly, blocks duplicate `(supplier_id, bill_no_normalised, bill_date)` (`409` preserving submitted inputs), and allows explicit **Confirm as Different Bill** override (`is_duplicate_override=True` + mandatory audited `duplicate_override_reason`).
  - **Two-Step Void (`FR-REV-05`, `D20`):**
    - Added `void_bill` and `POST /bills/{id}/void` requiring confirmation checkbox + reason, recording a pre-void `BillRevision` snapshot + `bill.void` audit entry, setting `status="void"` (never hard-deleting), freeing the business key for replacement bills, and adding `Void` status filter in Bill Register (`list_bills`, `bill_register.html`).
  - **Server-Side Page Rotate & Reorder (`FR-CAP-02`, `FR-CAP-03`):**
    - `app/core/storage.py`: added `save_derived` (`derived/{doc_id}_{suffix}`).
    - `app/capture/image_ops.py` & `app/capture/service.py`: added `rotate_bill_document`, `reorder_bill_documents`, `move_bill_document`, `render_rotated_image_copy_png`, keeping original files + SHA-256 untouched while regenerating rotated previews + full-res `derived/` working copies.
    - `app/ocr/engine.py` & `app/ocr/worker.py`: added `rotation_deg` support across image and PDF (`_rotate_spans_cw` + `rotate_90_steps`) OCR paths, wired to `/bills/{id}/pages/{doc_id}/rotate` and `/move`.
  - **Supplier YAML Rule Loader (`FR-OCR-07`):**
    - `app/ocr/rules_loader.py` & `app/ocr/parser.py`: added `compile_rule_label_pattern` (literal escaping + flexible spaces), `+25.0` supplier rule score boost, `exclude_total_labels`, `min_total_y`, and `supplier_name_override`; `worker.py` reloads `load_rules(get_settings().rules_dir)` per job.
  - **Browser Upload Retry Queue, Pinch-Zoom & PC Shortcuts (`FR-CAP-09`, `FR-REV-02`, `FR-REV-07`):**
    - `app/web/static/js/app.js` & `routes_bills.py`: `IndexedDB` upload retry queue (`pharmabill_upload_queue`, no ledger data stored) + `x-pharmabill-ajax` JSON upload responses on `/bills/new` & `/bills/{id}/pages`; two-finger pinch-zoom + double-tap zoom on `#viewer-canvas`; `Ctrl+Enter` confirm/save and `Alt+R` rotate shortcuts.
  - **Start-Page Monthly Summary (`FR-VIEW-07`, `D29`):**
    - `DashboardSummary` (`schemas.py`, `get_dashboard_summary`), `start.html`, and `locales/en.json` display `Confirmed this month` and `Billed this month` (`₹`).
  - Bumped `app_version` to **`0.1.0-beta.1`** (`app/core/config.py`, `pyproject.toml`, `CHANGELOG.md`, refreshed editable `.venv` metadata) and updated all module `README.md` files (`Rule 8`).
- **Verification (run cleanly after final code edit):**
  - Fixed `DocumentOcrResult` constructor args in `tests/unit/test_rules_loader.py` (`2 passed in 0.20s`), and expanded unit + integration coverage in `tests/unit/test_bill_lifecycle.py`, `tests/unit/test_capture.py`, `tests/unit/test_rules_loader.py`, `tests/integration/test_phase0_web.py`, and new `tests/integration/test_slice_1b_flows.py`.
  - `.\.venv\Scripts\python.exe -m pytest -v`: **31 passed, 1 warning in 49.90s**.
  - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder tests\golden`: **100.0% (`6/6` on all 7 header fields, `6/6 math_ok=True`, `4594 ms` avg; `golden_05` = `24 ms`)**.
  - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder sample`: **100.0% (`5/5` on all 7 header fields, `5/5 math_ok=True`, `11398 ms` avg)**.
  - Verified `compileall` (0 errors), `alembic current` (`20261202_0002 (head)`), and i18n key audit (`189` checked, `0` missing static keys).
- **Finalized Summary (Slice 1B Complete):** **Slice 1B ("Make it safe")** is **100% done and verified** (`v0.1.0-beta.1`). Ready for owner confirmation to start **Slice 1C ("Smart batch")** (or optional Slice 3 `Back up now` pull-forward if requested).

### 2026-12-03 21:45–21:49 IST — One-Place Control Menu (`Start-PharmaBill.bat`) & Simple Start / Stop / Status Commands
- **What was built:**
  - `app/core/ctl.py`: Windows-friendly background server lifecycle controller (`start`, `stop`, `restart`, `status`) managing `data/pharmabill.pid` + `data/pharmabill.log`, auto-running `alembic upgrade head` before start, polling `/health`, checking live PIDs safely via Win32 `OpenProcess`, and printing Local & Shop Wi-Fi URLs.
  - `Start-PharmaBill.bat`: Double-clickable one-place control menu (`[1]` Start + open browser, `[2]` Stop, `[3]` Restart, `[4]` Status, `[5]` Open browser, `[6]` Migrate, `[7]` Test, `[8]` OCR Eval `sample`, `[9]` OCR Eval `tests\golden`, `[A]` Pre-fill `sample\expected.csv`, `[0]` Exit) plus CLI passthrough.
  - `run.bat` & `run.ps1`: Unified short commands (`start`, `stop`, `restart`, `status`, `open`, `menu`, `run`, `migrate`, `test`, `eval-ocr`, `prefill`, `help`).
  - `app/web/templates/start.html` + `locales/en.json`: Added desktop-only collapsible **PC Start / Stop Menu & Commands** reference card on Start page (zero remote shutdown exposed to phones).
  - Updated `README.md`, `docs/setup-windows.md`, `app/core/README.md`, `CHANGELOG.md`, and added `test_ctl_pid_and_background_start_stop_status` in `tests/unit/test_core.py`.
- **Verification:**
  - `.\run.bat help`, `.\run.bat status`, `.\Start-PharmaBill.bat status`, `run.ps1 status`: verified cleanly.
  - `.\.venv\Scripts\python.exe -m pytest -v`: **32 passed, 1 warning in 59.19s**.
  - Verified i18n keys (`199` checked, `0` missing static keys).

### 2026-12-03 21:58 IST — Project Moved Out of `random/` to Desktop (`C:\Users\mohan\Desktop\pharmabill\`)
- **What changed:**
  - Relocated the entire project folder from `C:\Users\mohan\Desktop\project\random\pharmabill\` directly to **`C:\Users\mohan\Desktop\pharmabill\`**.
  - Refreshed `.venv` editable package metadata (`__editable___pharmabill_0_1_0_finder.py`, `direct_url.json`) and updated `.venv` path references (`pyvenv.cfg`, `activate`, `activate.bat`, `activate.fish`) for the new Desktop path. *(Note: use `.venv\Scripts\python.exe -m ...` or `run.bat` / `Start-PharmaBill.bat`; standalone `.venv\Scripts\*.exe` shims are blocked by Windows Application Control on this PC.)*
  - Added prominent relocation notices in `TIMELINE.md`, `README.md`, `CHANGELOG.md`, and `AGENTS.md`.
  - **Post-move verification (2026-12-03 22:03 IST in `C:\Users\mohan\Desktop\pharmabill`):** `python.exe -m pytest -v` passed (**32 passed, 1 warning in 57.96s**), `alembic current` confirmed `20261202_0002 (head)`, editable `import app` resolved to `C:\Users\mohan\Desktop\pharmabill\app\__init__.py`, `data/pharmabill.db` verified (`10` bills intact), and `run.bat status` succeeded.

### 2026-12-03 22:21 IST — Pre-1C Dead-Code Audit, `rules.md`, & Central Top-Corner Version Hover UI
- **Dead-Code, Dead-File, & OCR Location Audit (`C:\Users\mohan\Desktop\pharmabill\`):**
  - Confirmed OCR is inside the same repository at `app/ocr/` (`engine.py`, `eval.py`, `models.py`, `parser.py`, `prefill.py`, `preprocess.py`, `rules_loader.py`, `worker.py`, `rules/_default.yaml`), with zero code dependency on external prototype folders under `C:\Users\mohan\Desktop\project\random\`.
  - Removed unused file `app/capture/schemas.py` (`UploadedPageMeta`), unused Pydantic models `StaffOut` & `SupplierCreate` (`app/ledger/schemas.py`), unused import `UnsupportedFileError` (`app/capture/service.py`), and 8 unused keys from `locales/en.json` (`app.tagline`, `nav.start`, `nav.settings`, `staff_picker.select_button`, `start.quick_actions`, `capture.upload_label`, `capture.add_more_label`, `errors.staff_exists`).
  - Verified `0` unused Python imports, `0` unused CSS selectors (`app.css`), `0` unused JS functions (`app/web/static/js/*.js`), `0` unused `locales/en.json` keys, `0` missing static `t()` keys (`208` keys checked, `204` static calls + `drafts.status_*` dynamic prefix), and `0` stale `project\random\pharmabill` paths in code/scripts/config.
- **`rules.md` & Handoff Documentation Sync:**
  - Created `rules.md` defining mandatory `TIMELINE.md` + `CHANGELOG.md` + `README.md` sync, zero-dead-code discipline, strict module boundaries (`core`, `capture`, `ocr`, `ledger`, `web`), centralized control sources (`app.css` tokens, `locales/en.json`, `Settings`, `CHANGELOG.md` -> UI hover, YAML rules, `ctl.py`), modern Python 3.11+ / SQLAlchemy 2.x / Alembic standards, Windows `.venv\Scripts\python.exe -m ...` execution rule, AI-readability standards, and the pre-completion verification gate.
  - Updated `AGENTS.md` (fixed stale Slice 1A rule to Slice 1B complete / hold before Slice 1C, updated commands, cross-linked `rules.md`), `README.md`, `app/core/README.md`, `app/web/README.md`, and `CHANGELOG.md`.
- **Top-Corner Version Hover Release Card:**
  - Added `app/core/release_notes.py` (`ReleaseSummary`, `parse_changelog_entry`, `get_release_notes`) to parse highlights centrally from `CHANGELOG.md` with `(path, mtime_ns, size)` cache invalidation so `CHANGELOG.md` edits reflect automatically in the UI.
  - Wired `release_notes` into `build_base_context` (`app/web/deps.py`), rendered a highlighted pure-CSS hover/focus release badge & dropdown card (`.version-hover`, `.version-pill`, `.version-card` — no modal popup or JS required) in the top-right corner of every page (`app/web/templates/base.html`, `app/web/static/css/app.css`, `locales/en.json`).
- **Verification (post-final-edit):**
  - Added `test_release_notes_parser_and_live_changelog` (`tests/unit/test_core.py`) and top-corner release-notes HTML assertions (`tests/integration/test_phase0_web.py`).
  - `.\.venv\Scripts\python.exe -m pytest -v`: **33 passed, 1 warning in 52.34s**.
  - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder tests\golden`: **100.0% (`6/6` across all 7 header fields, `4364 ms` avg)**.
  - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder sample`: **100.0% (`5/5` across all 7 header fields, `10867 ms` avg)**.
  - `.\.venv\Scripts\python.exe -m alembic current`: **`20261202_0002 (head)`**.
- **Next:** Awaiting owner confirmation to begin **Slice 1C ("Smart batch")** (`app/ocr/pages.py`, multi-photo bill grouping, confidence indicators).

### 2026-12-03 23:15 IST — Full 24-Image `sample/` Benchmark, General Parser Upgrades & `ocr/learn.py` Correction Learner
- **All 24 `sample/` Photos Integrated (`eval.py`, `sample/expected.csv`):**
  - Expanded `sample/expected.csv` from `5` rows to **22 bills covering all 24 `.jpg` photos** (`20` single-page + `2` two-page Palepu Pharma bills `134340;134347` and `134401;134409`; `133812` Page 1/2, `135404` edge-cropped total, and `143721` Page 1/2 leave unphotographed fields blank cleanly).
  - Updated `app/ocr/eval.py` to support both `eval.py` (`filename`, `gstin`, `tax`) and `prefill.py` (`file`, `supplier_gstin`, `tax_total`, `bill_group`, `pages`) column conventions plus optional `--buyer-name`.
  - **22-bill baseline before parser changes (`2026-12-03 22:48 IST`):** `79.1%` overall (`supplier 18/22`, `gstin 20/22`, `bill_no 16/22`, `bill_date 22/22`, `taxable 12/20`, `tax 10/20`, `total 19/20`).
- **Universal Parser Fixes & YAML Supplier Rules (`app/ocr/parser.py`, `app/ocr/worker.py`, `app/ocr/rules/`):**
  - Fixed `_GSTIN_LOOSE_RE` 16-char length typo (`2+10+1+1+1=15`) and added Mod-36 14-char check-digit completion (`_complete_truncated_gstin`) for edge-clipped GSTINs (`33HHAPM9345A1Z` -> `33HHAPM9345A1ZJ`, `33AASFA3290J128` -> `33AASFA3290J1Z8`).
  - Added `buyer_name` shop-name exclusion (`parse_bill(..., buyer_name=get_shop_name(db))` in `worker.py`) + generalized `_BUYER_MARKER_RE` right-side buyer-box penalty + whitespace-normalized `For <Supplier>` signatory matching.
  - Added `"Bill Number"` label support and 2-token `<Series> <Digits>` merging (`SA 004040` -> `SA004040`, `SR 000955` -> `SR000955`, `SG 2485` -> `SG2485`, `SA 8014` -> `SA8014`).
  - Fixed `CGST/IGST` and `GST/IGST` double-counting bug in `_extract_amounts`, disambiguated adjacent `CGST`/`SGST`/`Amount` columns, tightened table header scan band (`header_y - 0.015`, plus split 2-row `Taxable Amt.` fallback), summed multi-slab GST summary tables, added `"Sales"`/`"GoodsValue"`/`"Sale Value"`/`"GST Amount"`/`"R/OF Net Amt"`/`"Total"` summary labels, and rejected non-physical `tax >= taxable` or `0 taxable + 100% tax` combos.
  - Added 3 YAML supplier rules (`app/ocr/rules/d_d_associates.yaml`, `palepu_pharma.yaml`, `eswari_pharma.yaml`).
- **Confirmed-Correction Rule Learner (`app/ocr/learn.py`, `app/ledger/bill_service.py`):**
  - Added `list_confirmed_bills_with_ocr_drafts` in `app/ledger/bill_service.py` (clean module boundary).
  - Created `app/ocr/learn.py` comparing confirmed bills against `Bill.ocr_draft_json` (`FR-OCR-10`), computing real-world per-field accuracy, surfacing exact corrections, and drafting YAML supplier rules via `--write-rules` without overwriting custom YAMLs (`--force` to override).
  - Wired `run.bat learn`, `run.ps1 learn`, `Start-PharmaBill.bat [B]`, and Start page PC command list (`start.html`, `locales/en.json`), and synced `README.md`, `AGENTS.md`, `app/ocr/README.md`, `app/ledger/README.md`, `CHANGELOG.md`.
- **Verification (post-final-edit):**
  - Added `tests/unit/test_ocr_learn.py` (`2` tests) and expanded `tests/unit/test_ocr_parser.py` (`+2` tests).
  - `.\.venv\Scripts\python.exe -m pytest -v`: **37 passed, 1 warning in 47.38s**.
  - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder tests\golden`: **100.0% (`6/6` on all 7 header fields, `6/6 math_ok=True`, `4050 ms` avg)**.
  - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder sample`: **100.0% (`22/22` supplier/gstin/bill_no/bill_date; `20/20` taxable/tax/total; `12831 ms` avg; +20.9 pp over baseline)**.
  - `.\.venv\Scripts\python.exe -m app.ocr.learn`: **`3` confirmed bills checked, `3` matched 100% across all 7 fields**.
  - `.\.venv\Scripts\python.exe -m alembic current`: **`20261202_0002 (head)`**.
- **Finalized Summary (Ready for Slice 1C):** All `24` real sample bills, weekly/on-demand YAML correction learning, `rules.md`, dead-code cleanup, and top-corner hover release UI are complete and verified. Awaiting owner confirmation to begin **Slice 1C ("Smart batch")**.

### 2026-12-04 08:57 IST — Slice 1C ("Smart batch" — Multi-Bill Auto-Grouping & Group Review) (`v0.1.0-beta.2`)
- **What was built:**
  - **Schema & Migration `20261204_0003` (`app/capture/models.py`, `app/ocr/models.py`, `migrations/versions/20261204_0003_slice_1c_smart_batch.py`):** Added `Document.page_role`, `Document.copy_label`, `Document.capture_ts_ms` (`BigInteger`), nullable `OcrJob.bill_id` + `OcrJob.batch_id`, and tables `smart_batches`, `smart_batch_items`, and `grouping_logs`.
  - **Page Role Classifier & Grouping Engine (`app/ocr/pages.py`, `FR-OCR-13`, `FR-CAP-12`–`21`, `D26`–`D27`):** Extracts `PageFeatures` (`page_marker`, `serial_range`, `page_subtotal`, `carried_forward_minor`, `brought_forward_minor`, `doc_type`, `copy_label`, `is_annexure`, `has_header`, `has_grand_total`, `is_final_page`), flags duplicates (`S8`/`S9`) and non-bills/credit notes (`S11`/`S12`), clusters matching bills, reconciles `C/F`->`B/F` and subtotals, reorders reversed pages (`S6`), attaches annexures (`S14`), and strictly isolates ambiguous/unreadable pages (`S10`/`S15`) as unchecked `Not sure` (`0` confident wrong suggestions).
  - **Subtotal-vs-Total & Multi-Page Parsing (`app/ocr/parser.py`, `app/ocr/worker.py`, `FR-OCR-11`, `FR-OCR-14`, `FR-OCR-15`):** `_extract_amounts` excludes `Page Total`, `Carried Forward`, `C/F`, `B/F`, and `Sub Total` (including split OCR spans across adjacent tokens) and selects `_pick_header_page` + final non-annexure `_pick_summary_page` across multi-page bills (`worker.py` skips `page_role='extra'` during draft parsing, stores `PageFeatures` in `OcrJob.result_json`, and notifies `finalize_batch_ocr_if_ready`).
  - **Smart Batch Orchestration, PDF Splitting & Capture Order (`app/capture/batch_service.py`, `app/capture/service.py`, `app/capture/image_ops.py`):** Chronological `File.lastModified` sorting with selection-order fallback (`D27`), non-destructive preview + derived server-side rotation (`rotate_document`), lossless single-page PDF splits via `pypdfium2` (`split_pdf_single_page` + `create_split_pdf_page_document` preserving originals untouched per `FR-CAP-19`), interactive Group Review edits (`<= 3` taps), draft materialization only on explicit **Create bills** (`FR-CAP-11`), `GroupingLog` persistence (`FR-CAP-20`), and `/batches/report` summary.
  - **Web Upload, Group Review UI & Hover Release Badge (`app/web/routes_bills.py`, `app/web/routes_batches.py`, `app/web/deps.py`, `app/main.py`, `bill_new.html`, `drafts.html`, `batch_review.html`, `batch_report.html`, `app.js`, `app.css`, `locales/en.json`):** Added 3rd upload option `Smart batch (suggest bills — default for 2+ files)` capturing `last_modified_json` in both direct submit and IndexedDB offline queue, live 1.2s reading progress polling, click-to-zoom thumbnail lightbox modal, `<= 3`-tap Merge/Split/Move/Reorder/Rotate/Separate/Delete/Duplicate/Non-bill controls, and bumped `app_version` to `0.1.0-beta.2` (`CHANGELOG.md`, `pyproject.toml`, `README.md`, `AGENTS.md`, `docs/scenarios.md`, and module `README.md`s).
- **Verification (`2026-12-04 08:56 IST`, after final code edit):**
  - `.\.venv\Scripts\python.exe -m pytest -v`: **42 passed, 1 warning in 147.77s** (including `tests/unit/test_pages_and_grouping.py` and `tests/integration/test_slice_1c_flows.py` testing 20-file batch, PDF multi-bill split, and real 4-photo 2-page `sample/` batch `CB-26-189543` & `CB-26-186413`).
  - `.\.venv\Scripts\python.exe -m tests.golden.scenarios.fixtures`: **14/14 scenarios passed**, **20/20 (100.0%) bills grouped without edits**, **`0` confident-wrong (`Sure`/`Likely`) on unsure/ambiguous cases**.
  - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder tests\golden`: **100.0% (`6/6` across all 7 fields, `6/6 math_ok=True`, `4260 ms` avg)**.
  - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder sample`: **100.0% (`22/22` supplier/gstin/bill_no/bill_date; `20/20` taxable/tax/total; `12735 ms` avg)**.
  - Static hygiene check: **`0` unused Python imports** across `app/` and `tests/`, **`0` orphan `locales/en.json` keys**.
- **Finalized Summary (Slice 1C Complete):** **Slice 1C ("Smart batch")** is **100% complete and verified** (`v0.1.0-beta.2`). Ready for owner review before starting Slice 2.

### 2026-12-04 09:55 IST — Slice 2 ("Ledger and front page" — Suppliers, Payments, Credit Notes, Statements & Register Filters) (`v0.1.0-beta.3`)
- **What was built:**
  - **Schema & Migration `20261204_0004` (`app/ledger/models.py`, `migrations/versions/20261204_0004_slice_2_ledger_payments_credit_notes.py`):** Created `payments`, `payment_allocations`, `credit_notes`, and `credit_note_allocations` with CHECK constraints (`amount_minor > 0`, `target IN ('bill', 'opening', 'on_account')`, `target <> 'bill' OR bill_id IS NOT NULL`, `kind IN ('credit_note', 'expiry_return')`) and retry-safe partial unique `request_id` indexes.
  - **Supplier Master & Opening Balance Extensions (`app/ledger/supplier_service.py`, `FR-LED-01`, `D23`):** Added full supplier CRUD support for `email`, `address`, `licence_no`, `opening_balance_minor` (negative opening balances allowed and treated as available On-Account credit per `D23`), `opening_balance_date`, `notes`, and optimistic `expected_version`.
  - **Ledger Engine, Computed Status, Payments, Credit Notes & `D22` Rebalance (`app/ledger/ledger_service.py`, `app/ledger/bill_service.py`, `FR-LED-02`–`06`, `D22`):**
    - Exact supplier balance & per-bill settlement parity (`opening + billed - paid - credit_notes == pending == opening_pending + sum(bill_pending) - on_account`).
    - Computed bill statuses (`draft`, `unpaid`, `part_paid`, `paid`, `overdue`, `void`) evaluating both explicit `due_date` and `bill_date + credit_days`.
    - Lump-sum oldest-first payment splits (`propose_oldest_first_allocations`, opening balance oldest, excess saved `on_account`), manual allocation overrides, post-save allocation editing (`update_payment_allocations`), header-level Credit Notes & Expiry Returns (`create_credit_note`, `void_credit_note`), automatic `D22` in-transaction rebalancing to `on_account` on `void_bill`, `edit_confirmed_bill`, `reopen_bill_as_draft`, and shrinking opening balance (`rebalance_supplier_opening_allocations`), plus chronological `build_supplier_statement` and offline multi-page A4 `render_statement_pdf_bytes`.
  - **Web UI (`app/web/routes_suppliers.py`, `app/web/routes_bills.py`, `base.html`, `start.html`, `bill_review.html`, `bill_register.html`, `suppliers.html`, `payment_form.html`, `credit_note_form.html`, `supplier_statement.html`, `app.js`, `app.css`, `locales/en.json`):**
    - Added **Suppliers** top nav link & responsive split company workspace (bill counts, billed, paid, credit notes, On-Account credit, net pending, company editor, Record Payment with live oldest-first JS waterfall, Change Split, Credit Note / Expiry Return form, printable HTML & `.pdf` statements).
    - Upgraded Start Page with **Total paid** and **Total pending** (`FR-VIEW-08`), Confirmed Bill View with settlement status + `Record Payment` + `D22` On-Account warning banners, and Bill Register with date/month/supplier/amount/computed-status filters, live **Totals Bar** (`FR-VIEW-03`), and **Group By Date / Supplier / Month** summaries (`FR-VIEW-09`).
    - Bumped `app_version` to **`0.1.0-beta.3`** across `app/core/config.py`, `CHANGELOG.md`, `pyproject.toml`, `AGENTS.md`, `README.md`, `app/ledger/README.md`, and `app/web/README.md`.
- **Verification (`2026-12-04 09:54 IST`, after final code edit):**
  - `.\.venv\Scripts\python.exe -m pytest -v`: **46 passed, 1 warning in 170.16s** (covers `tests/unit/test_slice_2_ledger.py` and `tests/integration/test_slice_2_flows.py` plus all Phase 0–1C tests).
  - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder tests\golden`: **100.0% (`6/6` across all 7 fields, `6/6 math_ok=True`, `5731 ms` avg)**.
  - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder sample`: **100.0% (`22/22` supplier/gstin/bill_no/bill_date; `20/20` taxable/tax/total; `14970 ms` avg)**.
  - Static hygiene check: **`0` unused Python imports**, **`0` orphan `locales/en.json` keys**, Alembic head **`20261204_0004`**.
- **Finalized Summary (Slice 2 Complete):** **Slice 2 ("Ledger and front page")** is **100% complete and verified** (`v0.1.0-beta.3`). Next slice in `PRD v1.4` order is **Slice 2L ("Simple lines")** pending owner confirmation.

### 2026-12-04 13:20 IST — Slice 2B ("Bank Passbook, Payment Proof OCR, Tally Aliases, Adjustments, D23 Apply & Register PDF") (`v0.1.0-beta.4`)
- **Owner-Confirmed Features & Design Goals:** Added Bank of Baroda Current A/c (`20390200000408`) Passbook + multi-bank tracking, offline GPay/Cheque/Deposit-Slip photo OCR pre-fill, Tally-style Owner/Payee Alias auto-matching, `+/-` payment adjustments & standalone bank adjustments, D23 negative opening / On-Account credit application button, filtered/sorted Bill Register PDF export + `Today` / `This Week` / `This Month` presets, Today's date defaulted across payment/credit-note/opening-date/bank/manual-bill forms, unified single sans-serif font stack across UI & PDFs, and mobile `.table-scroll` polish.
- **What was built:**
  - **Schema & Migration `20261204_0005` (`app/ledger/models.py`, `migrations/versions/20261204_0005_slice_2b_bank_proofs_adjustments.py`):** Added `bank_accounts`, `bank_transactions`, and `advance_allocations` tables, plus `payments.adjustment_minor`, `payments.bank_account_id`, and `payments.document_id` with CHECK constraint `amount_minor - adjustment_minor > 0`.
  - **Bank Passbook Service & Routes (`app/ledger/bank_service.py`, `app/web/routes_bank.py`, `bank.html`, `base.html`, `start.html`):** Built Bank Account CRUD (with 1-click Bank of Baroda Current A/c setup), Deposit/Withdrawal/`+/-` Adjustment & auto-linked `supplier_payment` tracking (`record_payment` deducts `amount_minor` from selected non-Cash bank automatically), Deposit Slip photo OCR pre-fill, printable running Passbook ledger with `Today`/`This Week`/`This Month` presets, and Start Page **Bank Balance** card.
  - **Proof OCR & Tally Payee Aliases (`app/ocr/bank_ocr.py`, `app/ledger/supplier_service.py`, `app/web/routes_suppliers.py`, `suppliers.html`, `payment_form.html`):** Built `extract_bank_proof` (`gpay_upi`, `cheque`, `deposit_slip`) tested on real owner images in `sample/` (`Screenshot_2026-12-04...jpg` -> ₹1,000, `2026-12-03`, UTR `670335980158`, `MOHANKUMAR`, `Canara Bank 8241`; `IMG_20261204_123159.jpg` -> MICR `000864`, `Bank of Baroda`, `20390200000408`; `IMG_20261204_123127.jpg` -> ₹23,000, `2039020...`), added `/payments/new-from-proof` & `/suppliers/{id}/pay/read-proof` pre-fill, and `add_supplier_alias` + exact alias matching in `match_supplier`.
  - **Adjustments, D23 On-Account Credit Apply & Register PDF (`app/ledger/ledger_service.py`, `app/ledger/bill_service.py`, `app/ledger/pdf_export.py`, `app/web/routes_bills.py`, `app/web/deps.py`, `bill_register.html`):** Implemented `Payment.adjustment_minor`, `AdvanceAllocation` & `apply_on_account_credit` (`D23` fix preserving exact FR-LED-05 balance invariant and `D22` void return), 6 register sort orders (`date_desc`, `date_asc`, `total_desc`, `total_asc`, `pending_desc`, `supplier_asc`), shared `resolve_date_preset` & `/bills/pdf` filtered multi-supplier A4 report, manual bill today date default, unified `--font-sans` UI + Segoe UI/Arial PDF typography, and `.table-scroll` wrappers.
  - **Version & Docs:** Bumped `app_version` to **`0.1.0-beta.4`** in `app/core/config.py`, `pyproject.toml`, `CHANGELOG.md`, `AGENTS.md`, `README.md`, `app/ledger/README.md`, `app/ocr/README.md`, and `app/web/README.md`.
- **Verification (`2026-12-04 13:20 IST`, after final code edit):**
  - `.\.venv\Scripts\python.exe -m pytest -v`: **51 passed, 1 warning in 198.31s** (covers `tests/unit/test_bank_ocr_and_passbook.py` and `tests/integration/test_slice_2b_flows.py` including real owner GPay, Cheque, and Deposit Slip images plus all Phase 0–2 tests).
  - `.\.venv\Scripts\python.exe -m tests.golden.scenarios.fixtures`: **14/14 scenarios passed**, **20/20 (100.0%) bills grouped without edits**, **`0` confident-wrong on unsure cases**.
  - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder tests\golden`: **100.0% (`6/6` across all 7 fields, `4687 ms` avg)**.
  - `.\.venv\Scripts\python.exe -m app.ocr.eval --folder sample`: **100.0% (`22/22` supplier/gstin/bill_no/bill_date; `20/20` taxable/tax/total; `14730 ms` avg)**.
  - Static hygiene check: **`0` unused Python imports**, **`0` orphan `locales/en.json` keys**, **`0` missing dotted `t(...)` keys**, **`0` unused CSS classes**, Alembic head **`20261204_0005`**.
- **Finalized Summary (Slice 2B Complete):** **Slice 2B ("Bank Passbook, Proof OCR, Aliases, Adjustments & Register PDF")** is **100% complete and verified** (`v0.1.0-beta.4`). Next slice in `PRD v1.4` order is **Slice 2L ("Simple lines")** pending owner confirmation.

### 2026-12-04 14:03 IST — Unified Make Payment UX, Whole-App UI Polish & Architecture Note (`v0.1.0-beta.4`)
- **Owner Feedback Addressed:**
  - **Unified Payment Entry (`/payments/new` + `/api/suppliers/{id}/open-items` + `/suppliers/{id}/pay`):** Replaced disconnected payment flows with one coherent **Make Payment** tab in the main header (`base.html`, `start.html`, `payment_form.html`):
    - **From Main Nav (`/payments/new`):** Supplier starts unselected with a live type-to-search Supplier combobox (filters by Supplier Name, Owner Alias, or GSTIN as you type, e.g., `"S"`); picking a supplier dynamically loads Pending balance, On-Account credit, and open unpaid bills in place.
    - **From a Supplier (`/suppliers`):** Pre-selects the supplier cleanly without locking a bill; provides **Auto (Oldest First)**, **Select Latest Unpaid Bill**, and per-row **Pay This / Pay Full** picks for any past/last/earlier unpaid bill.
    - **From a Bill (`/bills/{id}`):** Pre-selects BOTH that Supplier and that exact Bill cleanly (`/payments/new?supplier_id=...&bill_id=...` or `?bill_id=...`).
    - Integrated GPay/Cheque Proof OCR right inside `/payments/new` (auto-matching or keeping extracted amount/date/UTR while choosing supplier cleanly).
  - **UI & Visual Cohesion (`app.css`, `start.html`, `suppliers.html`, `deps.py`):** Balanced Start Page KPI grid to symmetric 8 cards (`4 × 2`), removed redundant per-bill Apply Credit & top GPay bar clutter off `suppliers.html`, added live sidebar supplier/alias filter (`#supplier-sidebar-search`), highlighted active nav pills (`active_path`), styled native file inputs (`::file-selector-button`), hid raw `<details>` triangle markers cleanly, and tightened table button density.
  - **Database Architecture Note:** PharmaBill uses **SQLite** in WAL mode (`data/pharmabill.db`) managed via SQLAlchemy 2.x + Alembic migrations (local single-PC standalone app with zero external Tally dependency and portable single-folder `data/` backups; PostgreSQL / CA Tally XML/CSV export remain clean future options).
- **Verification (`2026-12-04 14:03 IST`, after final code edit):**
  - `.\.venv\Scripts\python.exe -m pytest -v`: **52 passed, 1 warning in 207.05s** (including `test_unified_make_payment_entries_and_searchable_supplier_api`).
  - Static hygiene check: **`0` unused Python imports**, **`0` orphan `locales/en.json` keys**, **`0` missing dotted `t(...)` keys**, **`0` unused CSS classes**, Alembic head **`20261204_0005`**.

### 2026-12-04 15:00 IST — Unified Reports & Exports Hub (`/reports` PDF & Excel CSV) (`v0.1.0-beta.4`)
- **What was built:**
  - **Unified Reports Service (`app/ledger/reports_service.py`):** Built period business analytics + UTF-8-BOM Excel CSV exporter (`render_report_csv_bytes`) and shared `resolve_period_dates` covering 8 presets (`Today`, `Yesterday`, `This Week`, `Last Week`, `This Month`, `Last Month`, `FY Apr-Mar`, `All Time`) across 6 reports:
    1. `summary`: Period Business Overview (Bills Count, Taxable, GST, Paid Out Cash vs Bank/UPI, Adjustments, Credit Notes, Bank Inflows/Outflows & Supplier Breakdown).
    2. `payments`: Payments Made Only (filters by Mode, Bank, Supplier, Amount Range, Search; 6 Groups & 6 Sorts).
    3. `dues`: Supplier Dues & Overdue Aging (`Not Due`, `1–15d`, `16–30d`, `31–60d`, `60+d`, `Open Bill Nos`, On-Account Credit, plus Unpaid Bills Detail Table).
    4. `bills`: Purchase Bills & CA GST Input Register (reusing `search_bill_register` + Taxable/GST/Pending columns).
    5. `credit_notes`: Credit Notes & Expiry Returns.
    6. `bank`: Single-bank Passbook or multi-bank Cash Flow statement.
  - **Shared PDF Engine & Web Workspace (`app/ledger/pdf_export.py`, `app/web/routes_reports.py`, `reports.html`, `base.html`, `start.html`, `bank.html`, `bill_register.html`, `suppliers.html`, `app/web/deps.py`, `app.css`, `locales/en.json`):** Added `render_report_pdf_bytes` (single Segoe UI/Arial sans font), `/reports`, `/reports/export.pdf`, `/reports/export.csv`, top nav **Reports** pill, Home **Reports & Exports** CTA button + direct Home card links to `Dues`, `Payments`, and `Bills`, plus contextual shortcuts from Suppliers, Bank, and Bill Register.
- **Verification (`2026-12-04 15:00 IST`, after final code edit):**
  - `.\.venv\Scripts\python.exe -m pytest -v`: **54 passed, 1 warning in 169.14s** (including `tests/integration/test_reports_and_exports.py` testing all 8 presets and PDF + UTF-8-BOM CSV exports across all 6 report types).
  - Static hygiene check: **`0` unused Python imports**, **`0` orphan `locales/en.json` keys**, **`0` missing dotted `t(...)` keys**, **`0` unused CSS classes**, Alembic head **`20261204_0005`**.





