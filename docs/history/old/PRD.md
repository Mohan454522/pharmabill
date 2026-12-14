# PharmaBill: Product Requirements Document v1.4 (Consolidated: v1.1 plus patches v1.2, v1.3, v1.4)

**Status:** Consolidated v1.4 (v1.1 plus patches v1.2, v1.3 and v1.4 merged; nothing left to apply). Reviewed once by Antigravity; its findings are applied below. Build may start after the owner glances at the `DEFAULT` items in section 3.
**Supersedes:** v0.1 to v1.1 and the separate patch files v1.2, v1.3 and v1.4. Anything in those that conflicts with this file is dropped.
**Scope of this build:** Phase 1 only (replace the shop's two paper notebooks). Later phases are summarised in section 12 and must not be built yet. Phase 2 (catalog and price history) is specified in Appendix B for planning only.

---

## 0. How to read this document

- IDs: `FR-*` functional requirement, `NFR-*` non-functional requirement, `D*` decision, `Q*` open question.
- Status of a decision:
  - `OWNER` = the owner decided it.
  - `DEFAULT` = the author chose it because the owner left it open or it came from the review. It can be changed by editing section 3.
  - `OPEN` = a real answer is still needed (section 14).
- **Rules for AI assistants and developers (read first):**
  1. Build Phase 1 only. Do not build Phase 2 or later screens, tables or code.
  2. Do **not** add any of these in Phase 1: login or PIN, cloud hosting, Cloudflare or any tunnel, domain setup, Postgres, S3, Redis, multi-tenant columns, SSE, ERPNext or Tally code, native mobile app, Docker as a requirement.
  3. Do not invent requirements. If something is missing or contradictory, add it to section 14 and ask the owner.
  4. Follow the engineering rules in section 11 exactly.
  5. **Fresh start.** Create a new, clean folder named `pharmabill/`. Existing folders in the workspace (`pharmacy_ocr/`, `frappe_docker/`, old `bills/`, `data/`, old `PRD.md`) are **not read, not reused and not migrated**. They may stay where they are or be deleted by the owner; the build must not depend on them.
  6. Build in the order given in section 12 (riskiest first: prove OCR on real bills before polishing screens).
  7. **Section 3 wins:** If any requirement, table, or example elsewhere in this PRD conflicts with Section 3 decisions (`D*`), Section 3 wins.
  8. **Line items shown in the UI are limited to medicine name, MRP and rate (`D24`).**
  9. Appendices A to C are part of this PRD. Section 3 still wins over them.

---

## 1. The product in one page

**PharmaBill** is a free, open-source app for an Indian retail pharmacy. It runs on **one Windows PC in the shop**. The shop PC and staff phones open it in a web browser over the shop Wi-Fi. There is one database file on that PC, so every device always sees the same data.

**Why it exists:** the pilot shop (the owner's uncle's retail pharmacy) keeps two paper notebooks. Notebook 1 lists every bill as it arrives, in date order. Notebook 2 has a page per supplier (5 to 10 sections) listing that supplier's bills by date, with amounts paid and pending. The same bill is written twice by hand.

**What Phase 1 does:** a staff member photographs a supplier bill with their phone (or uploads a PDF). The app reads it (OCR), shows a draft next to the image, the person checks and fixes it, and presses Confirm. From that single entry the app produces:
- the **Bill Register** (replaces notebook 1),
- the **Suppliers page** with paid and pending amounts (replaces notebook 2),
- payments, credit notes and monthly reports,
- a safe copy of every original bill image.

**Pilot shop facts:** about 10 suppliers, 500+ products, 10 to 20 or more bills a week, 3 people enter bills, all bills in English, regular GST taxpayer, one shop computer, the shop also sells veterinary products.

**Goals**
1. Enter each bill once. Everything else is a live view of that record.
2. The phone can do everything: scan, review, confirm, edit, record payments, check balances.
3. No duplicates, no stale screens, no data that disagrees between devices.
4. Never lose or trap data: backups, and a complete open-format export.
5. Make later phases (catalog, stock, billing) additions, not rewrites.

---

## 2. Scope: what is in and what is not

### 2.1 In Phase 1

| Area | Included |
|---|---|
| Capture | Phone camera photo, photo or PDF upload, PC upload, multi-page bills, originals kept unchanged, previews for PDFs |
| OCR | Local, offline OCR producing a draft with per-field confidence; header fields required, line items best-effort |
| Review | Image beside editable fields on desktop; image above stacked fields on phone; fix, save draft, confirm |
| Ledger | Suppliers, opening balances, payments (lump sum or per bill), on-account balance, credit notes, bill status |
| Views | Suppliers page (company list with bill dropdowns), Bill Register, sort and filters, totals, reports |
| Safety | Duplicate checks, retry-safe saving, edit history, audit log, backup and restore, open export |
| Ops | Start page with address and QR code, diagnostics page |
| Smart batch (Slice 1C) | Upload many photos at once; the app suggests which pages form each bill; the person confirms (Appendix A) |
| Simple lines (Slice 2L) | Medicine name, MRP and rate per line; quantity and free items hidden (`D24`) |

### 2.2 Not in Phase 1 (do not build)

| Not now | Why |
|---|---|
| Login, PIN, passwords | Owner decision `D2`. Phase 1 is local-only. |
| Cloud server, domain, Cloudflare tunnel, remote access | Owner decision `D3`. |
| ERPNext, the earlier prototype, Tally or CA exports | Owner decision `D4`. Export is the open ZIP only. |
| Product catalog, fuzzy matching, aliases, rate comparison, GSTR-2B | Phase 2 |
| Batches, stock, expiry alerts | Phase 3 |
| Customer billing (POS) | Phase 4 |
| Supplier-side billing mode | Phase 5 (optional) |
| Native mobile app, Play Store | Later, after the web app proves itself |
| Install-as-app, live camera preview, WhatsApp "share to app" | These need HTTPS. Plain HTTP on Wi-Fi does not allow them (4.4). |
| Live push (SSE) | Polling is enough for 3 users on one Wi-Fi (`D15`). |
| HEIC photo conversion | Not in Slice 1 (`D17`). |
| Multi-shop, multi-branch, tenants | Later. Each shop would be a separate install. |
| Month lock, roles | They need a login. Later. |
| Public medicine data pack | Parked as an optional Phase 2+ idea (12.4); not a goal. |
| Quantity, free items, expiry, batch, HSN, GST percent and discount in the UI | Deferred (`D24`); raw text is kept |
| Price history, price alerts, supplier price comparison | Phase 2b (Appendix B) |

---

## 3. Decisions

| ID | Status | Decision | Reason |
|---|---|---|---|
| D1 | OWNER | **Local only.** The app runs on the shop PC. The PC and phones on the same Wi-Fi use it in a browser. | One computer in the shop; keep it simple. |
| D2 | OWNER | **No login, no PIN, no password in Phase 1.** | Owner does not want it for now. |
| D2a | DEFAULT | Each phone or PC asks once "Who is using this device?" with a list of staff names (no password). The choice is remembered on that device and recorded as "entered by" on every change. "Keep user assets" is read as: keep staff names and bill files inside the **new** app. On first launch with no staff, the app asks for the shop name and the first staff name. The top bar shows "Using as: [Name] (Switch)". | Accountability with 3 people, without passwords. |
| D3 | OWNER | **No cloud, no tunnel, no domain, no in-app tunnel page, no Postgres.** | Later decision. |
| D4 | OWNER | **Fresh start.** No ERPNext, no earlier prototype code or data. Nothing is migrated. The new code lives in a new `pharmabill/` folder (rule 5 in section 0). | Owner decision. |
| D5 | DEFAULT | **Confirming a bill requires only:** supplier, bill number, bill date, total. Line items are saved as best-effort drafts and never block confirmation. | Keeps a bill under 90 seconds. |
| D6 | DEFAULT | Line items sit behind an "Expand line items (N)" toggle on the Review screen. | Keeps the screen clean. |
| D7 | DEFAULT | **One shop per install, one database file.** No `tenant_id` column. A future multi-shop host would use one database file per shop. | Removes complexity now; adding a column later is a normal migration. |
| D8 | DEFAULT | **Stack:** Python 3.12 (3.11 acceptable; avoid 3.13+ until all OCR wheels exist for Windows), FastAPI, SQLAlchemy 2.x with Alembic, SQLite in WAL mode. Frontend: server-rendered HTML (Jinja2) with HTMX and small vanilla JavaScript, mobile-first, no Node at runtime. OCR: PyMuPDF for PDF text and page previews, RapidOCR (onnxruntime) primary, OpenCV (headless) for image cleanup. | One language, no build step on the shop PC. |
| D9 | DEFAULT | **Money** is integer paise. **Dates** are ISO 8601. **IDs** are ULIDs. Quantities are paired with a unit. | Avoids rounding bugs and collisions; export-friendly. |
| D10 | DEFAULT | **Anyone can correct a confirmed bill or payment.** Every correction keeps the old values as a revision. Confirmed records are never hard-deleted. | Owner wants flexibility; history keeps it safe. |
| D11 | OWNER | Paper bills stay filed until the CA or drug inspector confirms the retention rule. | Compliance not verified. |
| D12 | OPEN | **License:** decide before the first public release (Q2). Keep the repository private until then. Does not block coding. | |
| D13 | OWNER | Payments can be a lump sum or bill by bill. The owner enters opening balances per supplier himself. The software defines its own screens and columns. | Owner answers. |
| D14 | DEFAULT | English UI. All user-visible text lives in `locales/en.json`. | Cheap now, expensive later. |
| D15 | DEFAULT | **Live refresh uses HTMX polling** (every 3 seconds, only on pages that need it: OCR running, open lists). Slices 1 to 3 and Slice 4 all use polling. SSE is optional and only if polling proves too slow. | Simpler and enough for this scale. |
| D16 | DEFAULT | **Currency** is one install-wide setting (`INR`), included in the export manifest. Rows carry no currency column. | One currency per install. |
| D17 | DEFAULT | Accepted uploads in Slice 1: JPG, PNG, WEBP, PDF. **No HEIC conversion** (adds native libraries on Windows). Phones usually send JPEG from a camera input. A rejected HEIC file shows a clear message. Add `pillow-heif` only if iPhones are actually used (Q4). | Avoids a risky dependency. |
| D18 | DEFAULT | **OCR engines:** RapidOCR is required. Tesseract is optional and used only if `tesseract.exe` is found; if not, the app logs a warning in Diagnostics and continues with RapidOCR only. The Slice 3 bundle includes Tesseract only if the evaluation shows it helps. | `pip` does not install `tesseract.exe` on Windows. |
| D19 | OWNER | **One-step capture & multi-page flow:** phone camera snap or file upload immediately creates draft bill(s) and queues OCR without a mandatory middle staging screen. Single-file upload (or combined multi-page upload) opens **Review** directly; multi-file upload offers **Each file is a separate bill** (default, opens **Drafts**) or **Combine files into one multi-page bill** (`single_bill`). During review, **+ Add Page** stores added pages and auto-queues OCR for them, and **Re-run OCR** re-reads all active pages (`reorder` and server-side rotate stay in Slice 1B). | Eliminates extra clicks during shop entry and supports batch uploads. |
| D20 | DEFAULT | **Confirmed bills open read-only** with an explicit **Edit** button. **Void** is a two-step confirmation. | Prevents accidental edits on a touchscreen. |
| D21 | DEFAULT | On the phone Review screen, the four required fields come first; the other header fields sit in a collapsible **More header details**. | Keeps Confirm under 90 seconds. |
| D22 | DEFAULT | **Voiding or editing a bill that already has payments:** in the same transaction, any allocation that no longer fits is moved to `on_account`, after a clear warning. | Keeps balances consistent. (Applies from Slice 2.) |
| D23 | DEFAULT | **A negative opening balance** means the shop had advance credit with that supplier; it is treated as available `on_account` credit. | Real-world case. |
| D24 | OWNER | **Line items in Phase 1 are limited to three visible fields: medicine name (as printed by the supplier), MRP, and rate (the printed supplier rate per unit).** Quantity and free items are **not** shown, not required, not corrected by staff, and not scored. The parser still reads quantity, free quantity and line amount internally and keeps them inside the stored raw line text and `BillLine` columns (hidden). This keeps them available later without re-photographing, and allows a hidden self-check (quantity x rate against line amount) to flag misread rates. HSN, batch, expiry, GST percent and discount stay out of the UI; their raw text is kept. | Owner wants a small, usable list now. |
| D25 | OWNER | **Slice order changes** (section D): 1B, then 1C (Smart batch), then 2 (ledger plus front-page totals plus date and company filters), then 2L (simple lines), then 3, then 4. The product catalog (Phase 2) starts after 2L. | Paid and pending retire the notebooks; filters and totals were wanted earlier; lines are only useful once measured. |
| D26 | DEFAULT | **Smart batch suggests, it never silently merges.** Weak signals alone never join pages. Uncertain pages are shown as "Not sure" and the person decides. | A wrong merge corrupts financial records. |
| D27 | DEFAULT | **Page order inside a bill** is decided by, in this order: a printed "Page x of y" marker, then the file's last-modified time sent by the browser (`File.lastModified`), then the selection order. The person can always reorder. | Phone galleries do not always upload in capture order. |
| D28 | OWNER | **Real-bill sample evaluation (`sample/`):** all 24 owner-supplied real photos live together in git-ignored `sample/` (`holdout/` retired on `2026-12-03` by owner decision). Every parser/rule change must preserve existing accuracy on `sample/` and `tests/golden/` (`expected.csv`). | Owner requested one real-bill folder (`sample/`) and full use of real bills to improve extraction cleanly. |
| D29 | DEFAULT | The Start page shows **bills confirmed and total billed this month** from Slice 1B (cheap, from confirmed bills). **Paid and pending** appear in Slice 2. | Gives early value without waiting for payments. |
| D30 | OWNER | The medicine database tracks **name, MRP and rate**, and a **dated timeline of price changes** per medicine and supplier. | Owner request. |
| D31 | DEFAULT | Price history is **append-only**. A new price never overwrites an old one. The "current price" is the latest verified observation by **bill date**, not by entry date. | Late-entered old bills must land in the right place in the timeline. |
| D32 | DEFAULT | Only **confirmed bills** and only **verified lines** create price observations. A line is verified when the hidden self-check passes (quantity x rate matches the line amount) or a staff member edited or ticked it. | OCR misreads must not create false price hikes. |
| D33 | DEFAULT | A change of **30 percent or more** (setting) is stored as `needs_check` and shown as "Check this rate" instead of an alert, until a person confirms it. A change of **1 percent or more** (setting) raises an alert. | Guards against misreads and ignores rounding noise. |
| D34 | DEFAULT | Different strength, form or pack size is a **different pack**, never a price change. | "Dolo 650, 15s" and "Dolo 650, 10s" are different items. |
| D35 | DEFAULT | All comparisons are labelled **"printed rate"**. They do not include discounts, free items or schemes, which are hidden in Phase 1. | Avoids a misleading "cheapest supplier". |

---

## 4. How it works

### 4.1 Architecture

```
  Shop PC (Windows 10/11)
  +------------------------------------------------+
  |  PharmaBill (one program)                       |
  |   - web server (FastAPI) : http://<pc>:8090     |
  |   - OCR worker (background thread, one job at a time)
  |   - SQLite file  : data/pharmabill.db           |
  |   - bills folder : data/bills/...               |
  +------------------------------------------------+
        ^                 ^                 ^
        |                 |                 |
   PC browser       Staff phone       Staff phone
   (same Wi-Fi: type the address or scan the QR code)
```

- There is **one database**. Phones and PCs are only browsers. No device keeps its own copy, so there is nothing to synchronise and nothing to duplicate.
- The PC must be on and awake while staff use the app. Sleep must be disabled while plugged in.

### 4.2 Guarantees against duplicates, overwrites and stale screens

1. **Duplicate bill checks:** SHA-256 of each uploaded file (warn if seen before) and the business key `(supplier_id, bill_no_normalised, bill_date)`. A duplicate is warned about on the draft and blocked at Confirm unless the person chooses "This is a different bill", which sets `is_duplicate_override` with a reason and is audited.
2. **Retry-safe saving:** the browser sends a unique request ID with every Confirm, Payment and Credit Note. A repeated tap or network retry returns the record already created.
3. **Edit collisions:** every editable record has an integer `version`. A save sends the version it read. If someone saved first, the person sees "Updated by [name] a few seconds ago. Reload" and nothing is overwritten.
4. **Atomic money updates:** confirming a bill, recording a payment, allocating it and updating balances happen in one database transaction.
5. **Live refresh by polling (`D15`):** pages that show OCR progress or live lists poll every 3 seconds. Polling must **never** reset zoom or scroll position or overwrite what the person is typing. On the Review screen, polling updates only a small status banner (see `FR-REV-09`).
6. **Upload retry queue:** if a phone loses Wi-Fi while taking photos, the browser keeps the un-uploaded photo and retries. This is an upload queue only, never ledger data.

### 4.3 Network and setup

- A **Start page** on the PC shows the address (for example `http://192.168.1.7:8090`) and a QR code. Staff scan the QR with the phone camera.
- The PC's address can change after a router restart. The setup guide recommends a fixed address (DHCP reservation in the router) and the Start page always shows the current address.
- The first run triggers a Windows Firewall prompt. The launcher explains it and the guide shows how to allow private networks.
- The router must **not** forward any port to the PC. The app is never exposed to the internet.

### 4.4 Plain HTTP limits (accepted for Phase 1)

On plain HTTP over Wi-Fi, a phone browser allows `<input type="file" accept="image/*" capture="environment">`, which opens the native camera. It does **not** allow: installing the page as an app, a live in-page camera preview, or "Share to PharmaBill" from WhatsApp.
- Workaround for WhatsApp PDFs: save the file on the phone, then pick it with the upload button.
- A browser shortcut on the phone home screen is allowed and recommended.
- HTTPS on the local network is a later option (12.4).

### 4.5 Security stance without a login

- Anyone who can reach the PC on the same Wi-Fi can open and change the data. This is accepted for Phase 1.
- Mitigations: password-protected shop Wi-Fi; a separate guest Wi-Fi for visitors and customers; no port forwarding; Settings shows a permanent notice "No login: anyone on this Wi-Fi can open PharmaBill."
- The audit log records the chosen staff name and a device label on every change.
- A simple shop passcode is the first thing to add when the owner wants it (12.4).
- Bill images are served only through unguessable ULIDs, never through a browsable folder.

---

## 5. How OCR works

### 5.1 Pipeline

1. **Upload.** Phone camera capture or file upload immediately saves each original **unchanged**, computes its SHA-256, creates a `Document` row, creates the `Draft` bill(s) (default: one bill per file when uploading multiple files, or one multi-page bill when combined), queues an `OcrJob` per page, and opens Review (single bill) or Drafts (multi-bill batch) right away. The person can move on to the next bill without waiting.
2. **Previews.** For every page the server also makes a preview PNG (resized, EXIF-rotated, or rendered from the PDF page with PyMuPDF), so phones show PDFs and photos in the same pinch-zoom viewer. Mobile browsers do not reliably zoom inline PDFs.
3. **Text source (per page).**
   - A PDF page with embedded text: extract text and positions with PyMuPDF. No OCR needed.
   - A photo or scanned PDF page: make a working copy (resized, upright, deskewed, contrast-enhanced), then run RapidOCR. If the result is empty or low confidence and Tesseract is installed, run Tesseract and keep the better result.
   - Output per page: text pieces with bounding boxes and confidence.
4. **Aggregate pages.** After all active pages of a bill are read, join their text in `page_no` order and extract fields from the combined text (supplier and bill number are often on page 1, the grand total on page 2).
5. **Header field extraction** (rules plus layout; no cloud services):
   - **GSTIN:** pattern `^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$` plus the check-character test; a failing GSTIN is flagged. The supplier is matched by GSTIN first, then by name similarity.
   - **Bill number:** value next to labels such as Invoice No, Bill No, Inv No.
   - **Bill date:** day-first patterns (dd/mm/yyyy, dd-mm-yy, dd-Mon-yyyy). Future dates, or dates more than a year old, are flagged.
   - **Totals and tax:** taxable value, CGST, SGST or IGST, round-off and grand total from labels such as Grand Total, Net Amount, Invoice Value. Prefer the candidate for which the arithmetic holds.
   - **Due date or credit days** when printed.
6. **Checks.** Taxable value plus taxes plus round-off must equal the total (tolerance is a setting). GSTIN check. Date sanity. Duplicate checks. Each field gets a confidence from 0 to 100.
7. **Line items (best-effort).** Detect the table header row, split rows by column positions, parse description, pack, HSN, batch, expiry (MM/YY), quantity, free quantity, MRP, rate, discount, tax percent and amount. Always store the raw line text. If an expiry cannot be parsed (for example "24M from MFG"), keep it in `expiry_raw`. Messy tables never block anything. In Slice 1, only header extraction is optimised and tested.
8. **Draft.** The draft is saved with confidences, the raw OCR text and a parser trace. **OCR never confirms anything.**
9. **Supplier rule files.** Each supplier prints the same layout every time. Layout rules are **data files** (YAML or JSON), not code branches, for example "total sits right of the label 'Net Amount'". Adding a rule must not need a code change.

### 5.2 Re-running and not clobbering edits

- **Re-run OCR** re-reads all active pages (after a rotate, add, reorder or delete).
- The bill records which fields the person has edited (`user_touched_fields_json`). A re-run or a late OCR result fills **only untouched fields**. If fields were already touched, the screen shows "OCR finished. Apply extracted fields?" instead of changing them.

### 5.3 Failure behaviour

- If OCR fails or times out, the draft opens with the image and a banner "Could not read this bill. Type the four required fields." Manual entry always works, and a manual bill may have zero documents.
- Only one OCR job runs at a time to protect RAM on the shop PC. Interrupted `running` jobs are re-queued at startup.
- Failed jobs can be retried from the bill screen.

### 5.4 Accuracy: measure first, then decide

- The 90% header-field target is a **target, not a promise**.
- The offline evaluation script takes a folder of masked sample bills and an `expected.csv` and prints per-field accuracy (supplier, GSTIN, bill number, date, taxable, tax, total) and timing.
- **Before building the review screens**, run it on about **30 real bills** from the pilot shop (names, phones and addresses masked if the owner wishes) on the actual shop PC.
- The OCR sits behind an `OcrEngine` interface. If local OCR misses the target, a cloud vision AI reader can be added as an optional engine, **only with the owner's opt-in**, because bill images would leave the shop.

### 5.5 Evaluation rules: real samples, training and line accuracy

1. **Sample files:** `sample/` (git-ignored; consolidated on `2026-12-03` per owner decision removing `holdout/`) holds the real bill photos alongside ground-truth `expected.csv` (`file`, `bill_group`, `pages`, `supplier`, `supplier_gstin`, `bill_no`, `bill_date`, `taxable`, `tax_total`, `total`). `app/ocr/prefill.py` can pre-fill `expected.csv` from OCR for correction.
2. **Baseline & regression:** record baseline per-field accuracy and timing in `TIMELINE.md` before changing `parser.py` or `preprocess.py` for any new bill batch. Re-check `sample/` and `tests/golden/` after every change; no regression is allowed (`D28`).
3. **`expected_lines.csv`** (for 2L): `file`, `bill_group`, `line_no`, `name`, `mrp`, `rate`. Pre-fill from OCR and let the owner correct it. Report: rows found versus expected, name match (normalised text equality, plus fuzzy score shown separately), MRP exact, rate exact. Thresholds are set by the owner after the first baseline.
4. **Grouping accuracy** (for 1C): report the share of bills whose suggested group needed no edit.

### 5.6 Multi-page and multi-bill scenarios

Page roles, the scenario table S1 to S15 and the grouping algorithm are in **Appendix A** and in `FR-CAP-10` to `FR-CAP-21`, `FR-OCR-13` to `FR-OCR-15`.

---

## 6. Screens and flows (Phase 1)

### 6.1 Screens

| Screen | Purpose |
|---|---|
| Start (home) | Address and QR code, drafts waiting, bills confirmed today, "Add bill" button. Paid and pending totals appear from Slice 2. |
| Add Bill | Phone-only camera snap, one-step photo/PDF upload (separate bills default or combined multi-page bill) starting OCR immediately, optional `/bills/{id}/capture` staging, manual entry |
| Draft list | Bills still processing or waiting for review, with OCR status |
| Group review (Slice 1C) | After a Smart batch upload: suggested bills as thumbnail strips with reasons and confidence (`Sure`, `Likely`, `Not sure`); merge, split, move, reorder, rotate, delete, mark as separate; **Create bills** |
| Review and Confirm | Image plus fields; the four required fields first; **More header details** collapsible; **Expand line items (N)** (compact editable list of name, MRP and rate only, with a warning badge when the hidden self-check `quantity x rate vs amount` fails; `D24`); Save draft, Confirm, Re-run OCR |
| Bill view | Confirmed bills open read-only with **Edit** and a two-step **Void** |
| Bill Register | All bills in a sortable, filterable table (cards on phone) with a totals bar. Paid and pending columns appear from Slice 2. |
| Suppliers (Slice 2) | Company list down the side (above the bills on a phone) showing bill count, billed, paid, credit notes, pending; select or expand a company to see its bills newest first, with Record Payment and printable Statement |
| Record Payment (Slice 2) | Pay chosen bills, or a lump sum split oldest-first with manual override, or leave on account |
| Credit Notes (Slice 2) | Credit note or expiry return, allocated to bills or on account |
| Reports (Slice 3) | Monthly purchases by supplier, pending by supplier, due this week, overdue |
| Settings | Staff names, shop name, payment modes, default credit days, total-check tolerance, backup and export, no-login notice |
| Diagnostics (Slice 3) | App version, migration version, OCR engine status (Tesseract found or not), free disk space, last backup, recent errors (no secrets) |

### 6.2 Core flows

1. **Add a bill:** On Add Bill, snap a photo (phone) or select photo(s)/PDF(s) (`Each file is a separate bill` by default, or `Combine into one multi-page bill`); OCR starts immediately in the background and opens Review (1 bill) or Drafts (batch). Add extra pages on Review via **+ Add Page** (which auto-queues OCR), fix any highlighted fields, and Confirm.
2. **Pay a supplier (Slice 2):** Suppliers, select company, Record Payment, enter amount, check the proposed split, Save.
3. **Correct a mistake:** open the bill, tap **Edit**, change a value, Save. The old values are kept as a revision.
4. **Find a bill in under 10 seconds:** Bill Register, search by supplier, bill number, date or paper file number; tap to see the image.
5. **Upload many bills at once (Slice 1C):** Add Bill, select all photos, choose **Smart batch**; wait while every page is read; on Group review fix any wrong suggestion; press **Create bills**; the drafts appear in the Draft list.

---

## 7. Functional requirements (Phase 1)

Each requirement shows its slice in brackets: 1A, 1B, 1C, 2, 2L, 3, 4 (or Phase 2b; see section 12).

### 7.1 Capture

- `FR-CAP-01` [1A] Add bills from a mobile phone camera (`capture="environment"`, shown on phone browsers) or PC/phone multi-file upload (JPG, PNG, WEBP, PDF) (`D17`). Upload starts OCR immediately and offers `Each file is a separate bill` (`upload_mode=separate`, default when multiple files selected -> opens Drafts) or `Combine files into one multi-page bill` (`upload_mode=single_bill` -> opens Review).
- `FR-CAP-02` [1A add and delete; 1B reorder and rotate] One-step capture & multi-page bills (`D19`): single-bill uploads open Review directly with OCR running; **+ Add Page** during review stores the new page(s) and auto-queues OCR for them, **Re-run OCR** re-reads all active pages, and optional pre-OCR page staging (`/bills/{id}/capture` + **Save & Read Bill**) remains supported when `action_mode=stage` is explicitly posted.
- `FR-CAP-03` [1A] Originals are stored unchanged with SHA-256 and never overwritten. Previews and rotated or cropped copies are stored separately and reference the original.
- `FR-CAP-04` [1A warn; 1B business-key block and override] Duplicate warnings on file hash or on (supplier, normalised bill number, bill date). Normalisation: trim, uppercase, collapse spaces.
- `FR-CAP-05` [1A] `paper_file_no` field.
- `FR-CAP-06` [1A] Record how each bill arrived (`phone_camera`, `file_upload`, `manual`) and the device type.
- `FR-CAP-07` [1A] Limits: 25 MB per file; validate type by content (magic bytes), not by file name; sanitise file names.
- `FR-CAP-08` [1A] Server-side preview PNG for every page, including PDF pages.
- `FR-CAP-09` [1B] Browser upload retry queue.
- `FR-CAP-10` [1C] Multi-file upload offers a third mode, **Smart batch (suggest bills)**, which becomes the default when two or more files are selected. The existing modes (**Each file is a separate bill**, **Combine into one bill**) remain.
- `FR-CAP-11` [1C] **Flow:** all files are saved (originals unchanged), previews are made, and every page is read by the one-at-a-time OCR worker with visible progress. When all pages are read, a **Group review** screen lists the suggested bills as thumbnail strips, each labelled with supplier, bill number and a confidence note. Nothing becomes a draft bill until the person presses **Create bills**.
- `FR-CAP-12` [1C] **Grouping algorithm** (runs after every page has been read):
  1. Classify every page (Appendix A.3).
  2. **Cluster by identity:** pages sharing supplier GSTIN and bill number form one cluster.
  3. **Attach header-less pages** using, in order, printed page markers, continuing item serial numbers, "Contd." or "B/F" and "C/F" lines, and (only together with at least one of those) arithmetic reconciliation, capture time and order.
  4. **Validate by arithmetic:** page subtotals add up, and taxable plus tax plus round-off equals the total, within the tolerance setting. A cluster that reconciles gets higher confidence; one that fails gets a warning badge.
  5. **Resolve duplicates:** duplicate pages and duplicate copies (S8, S9) are proposed for removal, never removed silently.
  6. **Classify non-bill pages** (S11, S12) and propose what to do with them.
  7. Give each group a confidence label (`Sure`, `Likely`, `Not sure`) and show the reasons ("same bill number", "serial numbers continue", "totals add up"). Only `Sure` and `Likely` groups are pre-selected for **Create bills**.
- `FR-CAP-13` [1C] **Controls on the Group review screen:** merge two bills, split a bill at a page, move a page to another bill, reorder pages, rotate or delete a page, and mark a page as a separate bill. Every wrong suggestion must be fixable in three taps or fewer.
- `FR-CAP-14` [1C] Per-page features used for grouping (supplier GSTIN, bill number, page marker, header present, grand total present, page-level arithmetic result, capture time) are stored on `OcrJob.result_json` so grouping can be re-run and tested without re-reading images.
- `FR-CAP-15` [1C] Batch size: at least 20 photos per upload. Page order follows `D27`.
- `FR-CAP-16` [1C] Tests: synthetic batches (single-page bills, two-page bills, two bills from one supplier, a duplicate) with expected groupings in `tests/golden/`; real batches only in the git-ignored holdout. Report "bills grouped correctly without edits" as a percentage.
- `FR-CAP-17` [1C] **Duplicate pages and copies:** compare pages by bill number, serial range and text similarity. Propose removing the duplicate and keep the page with the better OCR confidence unless the person chooses otherwise.
- `FR-CAP-18` [1C] **Non-bill pages:** show "Not a purchase bill" with the three actions in S11 and S12. Never create a purchase bill from them.
- `FR-CAP-19` [1C] **Same page order for PDFs:** pages of a PDF are processed with the same grouping rules, so a PDF with several bills can be split.
- `FR-CAP-20` [1C] **Correction log.** For every batch, store the suggested grouping and the final grouping the person confirmed (`GroupingLog`: `id`, `batch_id`, `suggested_json`, `final_json`, `edits_count`, `created_at`). Provide a small report: share of batches confirmed with no edits, and the most frequent edit types. Every new real-world scenario discovered this way is added to `docs/scenarios.md`.
- `FR-CAP-21` [1C] The Group review screen explains each decision in plain words and highlights pages marked "Not sure".

### 7.2 Extraction

- `FR-OCR-01` [1A] Follows section 5.1. Digital PDFs use embedded text first.
- `FR-OCR-02` [1A] OCR jobs are non-blocking, stored in the database so they survive a restart, one at a time, and their status is shown by polling.
- `FR-OCR-03` [1A] OCR output is always a Draft with a confidence per field. OCR never confirms.
- `FR-OCR-04` [1A] Header fields: supplier, GSTIN, bill number, bill date, due date or credit days, discount, taxable value, tax breakdown, round-off, total.
- `FR-OCR-05` [1A parse; 2L accuracy and display] Line items (best-effort). **Visible and scored fields:** `description` (name as printed), `mrp_minor`, `rate_minor`. **Hidden, kept for later and for self-checks:** raw line text, `qty`, `free_qty`, `amount_minor`, and any other parsed columns. Lines never block Confirm (`D5`).
- `FR-OCR-06` [1A] Total-check warning badge (non-blocking).
- `FR-OCR-07` [1A interface; 1B rule loader] `OcrEngine` interface; supplier layout rules as data files.
- `FR-OCR-08` [1A, first] Evaluation script (section 5.4).
- `FR-OCR-09` [1A] Multi-page aggregation and **Re-run OCR** (5.1, 5.2).
- `FR-OCR-10` [1B] Save the OCR draft values (`ocr_draft_json`) on each bill, so draft versus confirmed accuracy can be measured on real use (stored from Slice 1A so trial bills capture baseline accuracy).
- `FR-OCR-11` [1C] **Multi-page totals:** when a bill has several pages, header fields are extracted from the combined text, so a total printed only on the last page is found. Add automated tests with a synthetic two-page bill whose grand total appears only on page 2, and re-test with real two-photo bills from the holdout.
- `FR-OCR-12` [2L] **Line evaluation:** the evaluation script also scores line items using an `expected_lines.csv` (see section 5.5).
- `FR-OCR-13` [1C] **Page-level parsing.** For every page, extract and store in `OcrJob.result_json`: `page_role`, `page_marker` (x of y), `serial_range` (first and last item serial number), `page_subtotal`, `has_tax_summary`, `has_grand_total`, `is_final_page`, `copy_label` (Original, Duplicate or Triplicate), `doc_type` (purchase bill, credit note, debit note, delivery challan, other).
- `FR-OCR-14` [1C] **Subtotal versus grand total.** A page subtotal is never chosen as the bill total. A page with a marker "x of y" where x is less than y is not the final page. The bill total and tax summary are read from the final page. Store all `page_subtotals` and check that they add up to the bill's taxable or subtotal value.
- `FR-OCR-15` [1C] Implement page roles in a **new module** (`app/ocr/pages.py`). Changes to `parser.py` are allowed only for the subtotal-versus-total rule, and after every change `sample/`, `tests/golden/` and the untouched holdout must keep their recorded accuracy (`D28`).
- `FR-LINE-01` [2L] Each `BillLine` has `verified` (true or false) and `verified_by` (`auto_check`, `staff` or null). The hidden self-check sets `auto_check`; an edit or a "Lines checked" tick sets `staff`.

### 7.3 Review and confirm

- `FR-REV-01` [1A] Desktop: zoomable, rotatable image on the left; keyboard-friendly form on the right.
- `FR-REV-02` [1A basic zoom; 1B pinch-zoom polish] Phone: image viewer at the top, thumb-friendly stacked form below; line items as expandable cards, not wide tables; **More header details** collapsible (`D21`).
- `FR-REV-03` [1A highlights only; 4 tap-to-scroll] Low-confidence fields are highlighted. Tapping a field to scroll the image to its box is deferred to Slice 4 because coordinate mapping across rotation, resize and zoom is fragile.
- `FR-REV-04` [1A] Confirm requires supplier, bill number, bill date and a non-negative total. Nothing else blocks it. While `status = draft` those four fields may be empty.
- `FR-REV-05` [1A Save draft and Confirm; 1B Void] Buttons: Save draft, Confirm, Void (two-step confirmation; never a hard delete of confirmed records).
- `FR-REV-06` [1B] Editing a confirmed bill sends the expected `version`, writes an immutable `BillRevision` (before and after, who, when, optional reason) and an audit entry.
- `FR-REV-07` [1B] PC shortcuts: `Ctrl+Enter` confirm, `Tab` flow, `Alt+R` rotate.
- `FR-REV-08` [1A] If the supplier is not in the list, an inline **Add supplier** opens, pre-filled from OCR (name, GSTIN). An inline **Edit selected supplier** updates the saved supplier's name, GSTIN, phone, and credit days (audited). Full supplier management is Slice 2.
- `FR-REV-09` [1A] **Non-destructive polling:** while a person types or zooms, polling only updates a status banner; it never resets zoom, scroll or typed text (5.2).
- `FR-REV-10` [1B] Confirmed bills open read-only with an explicit **Edit** button (`D20`).
- `FR-REV-11` [2] Void or edit of a bill with payments follows `D22`, with a warning before saving.
- `FR-REV-12` [1A] A **Reopen as draft** button on a confirmed bill for a mistaken confirm, returning it to `draft` with an audit log entry, since Edit and Void arrive in Slice 1B.

### 7.4 Ledger, payments and credit notes (Slice 2)

- `FR-LED-01` [2] Supplier: name, GSTIN, phone, email, address, drug licence number (optional), default credit days, opening balance (may be negative, `D23`) with go-live date, notes, active flag.
- `FR-LED-02` [2] Payment: date, amount, mode (editable list: Cash, UPI, Bank transfer, Cheque, Card), reference, notes. Supports paying chosen bills; a lump sum split across the oldest unpaid items first (the opening balance counts as the oldest item) with preview and manual override; and leaving any excess "on account". Allocations can be changed afterwards.
- `FR-LED-03` [2] Credit notes and expiry returns reduce the supplier balance against specific bills or on account (header-level only in Phase 1).
- `FR-LED-04` [2] Computed bill status: `draft`, `unpaid`, `part_paid`, `paid`, `overdue`, `void`.
- `FR-LED-05` [2] Supplier balance = opening balance + confirmed bills - payments - credit notes. Per-bill pending = total - allocated payments - allocated credit notes. Both must always agree.
- `FR-LED-06` [2] Supplier Statement: opening balance, bills, payments, credit notes, closing balance; printable and PDF.

### 7.5 Views

- `FR-VIEW-01` [2] **Suppliers page** as in 6.1, showing bill count per company.
- `FR-VIEW-02` [1A basic search; 2 full filters] **Bill Register:** filter by date range, supplier, month, status, amount range, paper file number; search by bill number or supplier; group by supplier or month.
- `FR-VIEW-03` [2] A totals bar for whatever is filtered: count, total, paid, pending.
- `FR-VIEW-04` [3] Reports: monthly purchases by supplier, pending by supplier, due this week, overdue.
- `FR-VIEW-05` [1B] Corrections go through the **Edit** button on the bill view, not by tapping numbers in tables (`D20`).
- `FR-VIEW-06` [3] Editable settings: payment modes, supplier groups, visible columns, page size, staff names. Nothing supplier-specific is hard-coded.
- `FR-VIEW-07` [1B] Start page shows bills confirmed and total billed this month (`D29`).
- `FR-VIEW-08` [2] Start page also shows total paid and total pending, from payments.
- `FR-VIEW-09` [2] **Counts by day and by company:** the Bill Register can group by date and by supplier, showing the number of bills and the billed total for each group, with a date-range filter. This answers "how many bills came on this date" and "how many came from this company".

### 7.6 Data safety and operations

- `FR-BAK-01` [3] One-click full backup (database snapshot plus all bill files) to a chosen folder or USB drive.
- `FR-BAK-02` [3] **Automatic daily backup** makes a compressed SQLite online-backup snapshot (`pharmabill_YYYYMMDD.db.gz`, keep the last 14) and **copies only new bill files** to the backup folder, never re-zipping every photo and never deleting old files automatically. An optional second target folder (for example a cloud-synced folder the owner controls) is supported.
- `FR-BAK-03` [3] Restore, tested on a different PC.
- `FR-BAK-04` [3] Full open export and import (section 10).
- `FR-OPS-01` [3] Diagnostics screen (6.1).
- `FR-OPS-02` [4] "Report OCR issue" button on a bill packages image, raw OCR text and parser trace into a ZIP.
- `FR-OPS-03` [1A] Start page with address and QR code; [3] Windows launcher `Start-PharmaBill.bat` with portable Python; update flow makes an automatic backup first and migrates the schema at startup.
- `FR-SEC-01` [1A] No login (D2); staff bootstrap and picker (D2a); notice in Settings (4.5).

### 7.7 Medicine database and price timeline (Phase 2; details in Appendix B)

- `FR-PRC-01` [2b] When a bill is confirmed, create one `PriceObservation` per verified line whose pack is known. Lines whose pack is not yet matched wait in the review queue and are observed after matching.
- `FR-PRC-02` [2b] **Change detection:** compare each new observation with the previous observation (by `bill_date`) for the same pack and supplier, separately for rate and for MRP. If it differs, create a `PriceChange` with old value, new value, percentage and the bill date.
- `FR-PRC-03` [2b] **Late entry:** an older bill entered later is inserted at its bill date, and the `PriceChange` records of its neighbours are recomputed.
- `FR-PRC-04` [2b] **Thresholds (`D33`):** changes at or above `price_check_min_bps` are `needs_check` and shown as "Check this rate" with the image of the line. Changes at or above `price_alert_min_bps` are `alert`. Smaller changes are stored but not alerted.
- `FR-PRC-05` [2b] **Review screen:** each line shows a badge such as "Last rate Rs 84.00 on 12 Nov (Supplier A): up 8 percent", or "No earlier price".
- `FR-PRC-06` [2b] **Medicine page:** name, packs, suppliers who supply it, MRP timeline, and a rate timeline per supplier (table and simple line chart), with the cheapest current supplier marked and "printed rate only" noted (`D35`).
- `FR-PRC-07` [2b] **Price changes report:** all changes in a date range, filterable by supplier, direction (up, down), size, and status; sortable by percentage; export to CSV.
- `FR-PRC-08` [2b] **Start page** shows "N price increases this week" with a link to the report.
- `FR-PRC-09` [2b] **Supplier page** shows medicines whose rate changed since the last bill from that supplier.
- `FR-PRC-10` [2b] A person can **confirm, correct or dismiss** a `needs_check` change. Correcting the line updates the observation and the timeline.
- `FR-PRC-11` [2b] **Rebuild:** an admin action rebuilds all observations and changes from confirmed lines and matches, and reports differences. Used after matching improves.
- `FR-PRC-12` [2b] **Export:** the price timeline is included in the open export (`PriceObservation`, `PriceChange`) with the same ID rules.

---

## 8. Non-functional requirements

- `NFR-01` Runs on Windows 10/11 without Docker and without administrator rights. A portable Python bundle is part of Slice 3. If `tesseract.exe` is absent the app degrades to RapidOCR only (`D18`).
- `NFR-02` Works with no internet. All OCR is local.
- `NFR-03` Crash and power-cut safe: transactional commits, SQLite WAL, safe file writes, daily backups.
- `NFR-04` Mobile ergonomics: touch targets at least 44 by 44 px, no horizontal page scrolling at 360 px width, primary actions reachable by thumb.
- `NFR-05` Speed targets, measured in the pilot: a bill confirmed in 90 seconds or less after OCR; pages load in under 2 seconds on the shop Wi-Fi; header OCR result within about 60 seconds on the shop PC. The shop PC specification is unknown (Q4), so these are targets.
- `NFR-06` Capacity: 10,000+ bills and several years of data on one SQLite file without slowdown.
- `NFR-07` Upload hardening: size limits, content-type checks, no path traversal.
- `NFR-08` Everything user-visible is in `locales/en.json` (English only at launch).

---

## 9. Data model (Phase 1 tables)

All IDs are ULIDs. Money fields end in `_minor` (paise). Timestamps are UTC ISO 8601. Editable records carry an integer `version`. Currency comes from `Setting['currency']` (`D16`).

| Entity | Key fields |
|---|---|
| Staff | `id`, `name`, `active` (names only, no passwords) |
| Setting | `key`, `value_json` (keys include `shop_name`, `currency`, `total_tolerance_minor`, `payment_modes`) |
| AuditLog | `id`, `time`, `staff_id`, `device_label`, `entity`, `entity_id`, `action`, `before_json`, `after_json`, `reason` |
| Supplier | `id`, `name`, `gstin`, `phone`, `email`, `address`, `licence_no`, `credit_days`, `opening_balance_minor` (may be negative), `opening_balance_date`, `aliases_json`, `notes`, `active`, `version` |
| Document | `id`, `bill_id` (nullable), `page_no`, `storage_path`, `preview_path`, `sha256`, `mime`, `width`, `height`, `rotation_deg`, `source_channel`, `is_original`, `derived_from_doc_id`, `deleted_at` (soft delete of a page), `created_by`, `created_at` |
| OcrJob | `id`, `bill_id`, `document_id` (one job per page), `status` (`queued`, `running`, `done`, `failed`), `engine`, `attempts`, `raw_text`, `result_json` (boxes, confidences), `error_message`, `started_at`, `finished_at` |
| Bill | `id`, `supplier_id` (nullable while draft), `bill_no` (nullable while draft), `bill_no_normalised`, `bill_date` (nullable while draft), `received_date`, `due_date`, `paper_file_no`, `subtotal_minor`, `discount_minor`, `taxable_minor`, `tax_breakdown_json`, `tax_total_minor`, `round_off_minor`, `total_minor` (nullable while draft), `status` (`draft`, `confirmed`, `void`), `ocr_confidence`, `ocr_raw_text`, `ocr_draft_json`, `user_touched_fields_json`, `is_duplicate_override` (default false), `duplicate_override_reason`, `request_id`, `entered_by`, `confirmed_by`, `confirmed_at`, `version`, `updated_at` |
| BillRevision | `id`, `bill_id`, `revision_no`, `snapshot_json`, `changed_by`, `changed_at`, `reason` |
| BillLine | `id`, `bill_id`, `line_no`, `raw_text`, `description`, `pack_text`, `hsn`, `batch_no`, `expiry_date` (last day of month), `expiry_raw`, `qty`, `free_qty`, `unit`, `mrp_minor`, `rate_minor`, `discount_pct_bps`, `tax_pct_bps`, `amount_minor`, `parse_confidence` |
| Payment (Slice 2) | `id`, `supplier_id`, `payment_date`, `amount_minor`, `mode`, `reference`, `notes`, `request_id`, `entered_by`, `version`, `created_at` |
| PaymentAllocation (Slice 2) | `id`, `payment_id`, `bill_id` (null for opening or on account), `target` (`bill`, `opening`, `on_account`), `amount_minor` |
| CreditNote (Slice 2) | `id`, `supplier_id`, `date`, `number`, `amount_minor`, `reason`, `status` (`draft`, `confirmed`, `void`), `request_id`, `entered_by`, `version` |
| CreditNoteAllocation (Slice 2) | `id`, `credit_note_id`, `bill_id`, `target`, `amount_minor` |

**Constraints**
- A confirmed bill must have `supplier_id`, `bill_no`, `bill_date` and `total_minor` (database `CHECK`: `status <> 'confirmed'` or all four are not null).
- Partial unique index on `(supplier_id, bill_no_normalised, bill_date)` where `status = 'confirmed'` and `is_duplicate_override = 0`.
- `request_id` is unique where not null on Bill, Payment and CreditNote.
- A payment's allocations sum to at most its amount; any remainder is `on_account`.
- A manual bill may have zero `Document` rows.

**Reserved for later phases (do not create tables yet):** Product, Variant, Pack, Barcode, Alias, Batch, StockMovement, Customer, SaleInvoice, SaleLine.

### 9.1 Additions from patches v1.3 and v1.4

| Entity or field | Key fields | Slice |
|---|---|---|
| `OcrJob.result_json` (content only) | `page_role`, `page_marker`, `serial_range`, `page_subtotal`, `has_tax_summary`, `has_grand_total`, `is_final_page`, `copy_label`, `doc_type` | 1C |
| `Document` (new nullable fields) | `page_role`, `copy_label`; extra pages (annexure, challan) use `page_role = 'extra'` | 1C |
| GroupingLog | `id`, `batch_id`, `suggested_json`, `final_json`, `edits_count`, `created_at` | 1C |
| `BillLine` (new fields) | `verified` (bool), `verified_by` (`auto_check`, `staff` or null) | 2L |
| PriceObservation | `id`, `pack_id`, `supplier_id`, `bill_id`, `bill_line_id`, `bill_date`, `mrp_minor`, `rate_minor`, `pack_text`, `verified_by`, `created_at` | 2b |
| PriceChange | `id`, `pack_id`, `supplier_id`, `kind` (`rate`, `mrp`), `old_minor`, `new_minor`, `change_bps`, `changed_on`, `bill_id`, `from_observation_id`, `to_observation_id`, `status` (`alert`, `needs_check`, `confirmed`, `dismissed`), `created_at` | 2b |
| Setting keys | `price_alert_min_bps` (default 100), `price_check_min_bps` (default 3000) | 2b |

`PriceObservation` is derived and rebuildable from confirmed, verified `BillLine` rows plus catalog matches (`FR-PRC-11`).

---

## 10. Open export format and backups

Export package `pharmabill_export_<timestamp>.zip`:
- `manifest.json`: schema version, app version, currency, created time (UTC), record counts, SHA-256 of every file.
- `data/*.jsonl`: one JSON Lines file per entity. **Exported entities (the contract for the round-trip test):** `staff`, `settings`, `suppliers`, `documents`, `bills`, `bill_revisions`, `bill_lines`, `payments`, `payment_allocations`, `credit_notes`, `credit_note_allocations`, `audit_logs`. **Not exported:** `ocr_jobs` (rebuildable), preview images (derived), backups.
- `csv/*.csv`: the same data flat, with `data_dictionary.md`.
- `documents/`: every original bill file named `<document_id>_<sha256>.<ext>`.
- `schema/*.schema.json`: JSON Schema per entity.
- `README.md`: the format in plain English.

Rules:
- `FR-EXP-01` [3] IDs never collide or get reused.
- `FR-EXP-02` [3] Money in minor units; currency in the manifest; dates in ISO 8601.
- `FR-EXP-03` [3] **Round-trip test in CI:** export, import into a fresh database, export again; logical records and file hashes must be identical.
- `FR-EXP-04` [3] A breaking schema change raises the major schema version and ships a migration.

---

## 11. Engineering rules (for AI assistants and developers)

**Project layout** (annotations show the slice that first needs each part)

```
pharmabill/
  AGENTS.md  README.md  CHANGELOG.md  pyproject.toml  Makefile  run.ps1
  Start-PharmaBill.bat      (Slice 3 adds portable Python)
  .env.example  .gitignore  (ignores data/, *.db, .env, real bill images)
  app/
    main.py                 startup: migrations, OCR worker, LAN IP + QR
    core/                   shared infrastructure only
      config.py  db.py  ids.py  i18n.py  storage.py  audit.py
      diagnostics.py        (Slice 3)
    capture/                models.py (Document), schemas.py, image_ops.py, service.py
    ocr/                    models.py (OcrJob), engine.py, preprocess.py, parser.py,
                            worker.py, eval.py, rules_loader.py (1B), rules/
    ledger/                 models.py, schemas.py, staff_service.py, supplier_service.py,
                            bill_service.py, payment_service.py (2), report_service.py (2-3)
    export/                 exporter.py, importer.py, backup.py          (Slice 3)
    web/                    deps.py, routes_home.py, routes_bills.py,
                            routes_suppliers.py (2), routes_ops.py (3),
                            templates/, static/css/app.css,
                            static/js/ (capture.js, viewer.js, app.js)
  locales/en.json
  migrations/               Alembic
  docs/                     architecture.md, setup-windows.md, user-guide.md, adr/
  tests/                    unit/, integration/, golden/ (synthetic or redacted bills + expected.csv)
  data/                     git-ignored: pharmabill.db, bills/, previews/, backups/
```

There is no `events.py` and no SSE in Phase 1 (`D15`). Every module folder has its own `README.md`.

**Rules**
1. Modules talk through documented service functions. A module never reads or writes another module's tables directly.
2. Schema changes only through Alembic migrations. No manual database edits. No SQLite-only raw SQL in app code except where unavoidable (partial index, backup API), and then isolated and commented.
3. Money in integer paise; dates ISO 8601; IDs ULIDs; expiry stored as the last day of the month and shown as MM/YY.
4. Confirmed financial records are never overwritten or hard-deleted. Changes create `BillRevision` and `AuditLog` rows.
5. Totals and balances are computed or updated in the same transaction as the change that affects them.
6. Supplier layout rules are data files, never `if supplier == ...` code.
7. **No real shop data in Git.** Tests use synthetic or fully redacted bills only.
8. Every behaviour change updates the relevant README or docs and `CHANGELOG.md` (Keep a Changelog, Semantic Versioning) in the same commit.
9. Tests: unit tests, parser golden tests on synthetic bills, the export round trip, and CI running all of them.
10. Small commits with clear messages. Add a dependency only with a reason in a decision record under `docs/adr/`.
11. OCR engine and file storage sit behind small interfaces so they can be swapped later.
12. If a requirement is unclear, stop and add it to section 14; do not guess.

**Commands the project must provide:** `make run` (or `run.ps1 run`), `make test`, `make migrate`, `make eval-ocr FOLDER=...`, and the Windows launcher `Start-PharmaBill.bat`.

---

## 12. Roadmap and phases

### 12.1 Phase 0: minimal foundation (first part of Slice 1A)

Repository skeleton, config, database with Alembic, ULIDs, file storage, audit log, staff bootstrap and picker, Start page with QR code, test setup. **Done when:** the app starts on a Windows PC, a phone opens it over Wi-Fi, and migrations run from empty.

### 12.2 Phase 1: replace the notebooks (this build), in slices

Riskiest first: the OCR is proved on real bills before screens are polished.

| Slice | Content | Done when |
|---|---|---|
| **1A** | Done: foundation, OCR, capture, review, confirm, reopen as draft, simple register | Trial alongside the notebooks only |
| **1B: "Make it safe"** | Retry-safe Confirm, business-key duplicate block with override, edit-collision versions, read-only bill view with **Edit**, revisions, audit, two-step Void, page reorder and rotate, supplier rule loader, `FR-VIEW-07` (billed this month), optional "Back up now" button if the owner approves pulling it forward from Slice 3 | The uncle can rely on it for bill entry |
| **1C: "Smart batch"** | `FR-CAP-10` to `FR-CAP-21` and `FR-OCR-11`, `FR-OCR-13` to `FR-OCR-15` | A batch of 10 or more photos, including two-page bills and two same-supplier bills, is grouped correctly on the holdout with the agreed percentage, and every error is fixable in three taps; section 13 items 14 to 17 (scenarios) also pass |
| **2: Ledger and front page** | Suppliers and opening balances, payments (lump sum, per bill, on account), credit notes, void/edit allocation rule, pending amounts, Suppliers page with bill counts and dropdowns, Statement, `FR-VIEW-02`, `FR-VIEW-03`, `FR-VIEW-08`, `FR-VIEW-09` | Pending per supplier matches the notebooks; the owner can see paid, pending, counts by day and by company |
| **2L: "Simple lines"** | Measure line accuracy first (`FR-OCR-12`), then limit parsed output to name, MRP, rate (`D24`), compact editable list on Review, hidden self-check badge, `FR-LINE-01`. Lines never block Confirm | Line accuracy reported on the holdout; staff can correct a wrong name, MRP or rate in two taps |
| **3** | Reports, backup and restore, open export and import, diagnostics, Windows launcher with portable Python | A restore works on another PC; the export round trip passes |
| **4** | Tap-to-scroll to the image region, "Report OCR issue", phone polish, speed measurement | Section 13 passes |

**After 2L:** Phase 2 (catalog, fuzzy name matching, price history and rate comparison). Quantity, free items, batch, expiry and stock return in Phase 3.

### 12.3 Later phases (do not build now)

| Phase | Name | Content | Starts only after |
|---|---|---|---|
| 2 | Catalog and price intelligence | Product, Variant, Pack, Barcode; kinds `medicine`, `veterinary`, `general` with optional species; catalog grows from confirmed bills (new items flagged for review, merge tool); aliases (global with supplier overrides, plus negative aliases); fuzzy match on brand text only, with strength, form and pack matched exactly; rate history and comparison across suppliers; GSTR-2B JSON check | Phase 1 in daily use |
| 3 | Stock and expiry | Batches, derived stock movements, opening stock import, near-expiry list (30, 60, 90 days), return to supplier linked to credit notes, stock-take. Stock stays approximate until Phase 4 or regular stock-takes | Phase 2 |
| 4 | Customer billing (POS) | Search by brand, salt, barcode; nearest-expiry batch first; loose strips; receipts; daily cash and UPI summary; stock falls automatically | Phase 3 |
| 5 | Supplier-side mode (optional) | Bills issued to others, receivables, schemes and freebies | Decided after Phase 4 |
| 6 | Connectors | Tally XML and CA monthly pack | The CA says which formats are needed |

**Phase 2 is split:** 2a is the catalog and name matching; 2b is price observations, the timeline, alerts and supplier comparison (Appendix B). Quantity, free items, batch, expiry and stock return in Phase 3.

### 12.4 Idea parking lot (not planned; each has a trigger)

| Idea | Trigger |
|---|---|
| Simple shop passcode or login | The owner wants it, or before anything is reachable outside the shop |
| HTTPS on the local network (installable app, live camera, WhatsApp share) | Staff ask for it |
| Remote access through a tunnel and your domain | The developer needs remote support, or the owner wants access from home |
| Cloud-hosted version and a paid plan | After about three months of daily use at the pilot shop and a decision about support and data responsibility |
| Play Store wrapper | After the web app works over HTTPS |
| Cloud vision AI reader as an OCR fallback | Measured local accuracy misses the target and the owner opts in |
| HEIC support (`pillow-heif`) | Staff use iPhones and uploads fail |
| SSE live push | Polling proves too slow |
| Month lock and roles | A login exists |
| Multi-shop | A real second shop |
| Public medicine data pack | Optional, licence-checked, never baked into migrations |

---

## 13. Phase 1 acceptance criteria

1. The shop's real bills for one month are entered in PharmaBill alongside the notebooks.
2. At month end, the pending amount for every supplier matches the notebooks exactly, after opening balances are entered.
3. Any bill and its image can be found by supplier, date, bill number or paper file number in under 10 seconds on phone and PC.
4. **Phone end to end:** camera scan, PDF upload, review, confirm, edit, record a payment and check a supplier balance all work on a phone with no PC involved.
5. **Consistency:** a bill saved on Phone A appears on the PC and on Phone B within a few seconds (polling), with no duplicate, even after a double tap or a brief Wi-Fi drop.
6. Staff confirm a typical bill in 90 seconds or less once OCR has finished.
7. Header OCR meets the target measured on the 30-bill baseline (default target 90% per header field), and every miss can be fixed on the review screen.
8. A backup restores on a different PC; the export round-trip test passes.
9. The owner and two staff use it for 7 consecutive days without touching the paper notebooks.
10. A two-page bill whose total is only on page 2 reads the correct total when its pages are in one bill.
11. A batch upload of 10 or more photos produces suggested groups; the owner can confirm them in a few taps and every wrong suggestion is fixable in three taps or fewer.
12. Line items show name, MRP and rate; the holdout line accuracy is reported (thresholds decided after the baseline).
13. The Start page and Bill Register show the counts and totals described in `FR-VIEW-07` to `FR-VIEW-09`.
14. Scenarios S1 to S15 behave as in Appendix A.4 on the synthetic set, with zero confidently wrong groups.
15. On the real scenario folders the owner provides, no group is marked `Sure` or `Likely` when it is wrong; wrong or unclear groups are `Not sure`.
16. A page subtotal is never stored as the bill total (test with S3).
17. Every manual correction on the Group review screen is logged, and the correction report can be viewed.
18. After confirming bills with a changed rate for a matched medicine, the medicine page shows a dated timeline with the old rate, the new rate, the percentage and the bill.
19. A rate increase of 1 percent or more shows on the Review screen, the Start page and the Price changes report.
20. A misread rate that jumps 30 percent or more is flagged "Check this rate" and does not appear as an alert.
21. The same medicine from two suppliers can be compared, labelled "printed rate".

---

## 14. Risks and open questions

### 14.1 Honest risks

| Risk | Response |
|---|---|
| Anyone on the Wi-Fi can open the data (no login) | 4.5: protected Wi-Fi, guest network, no port forwarding, notice, audit of who and which device |
| The shop PC is the single point of failure | Daily automatic backup, second backup target, tested restore, sleep disabled, power-cut-safe saves |
| Local OCR may miss the target on faded, dot-matrix or crumpled bills | Manual entry always works; measure on 30 real bills before building screens; optional AI reader later with owner opt-in |
| Plain HTTP limits: no installable app, no live preview, no WhatsApp share | Accepted; file-picker workaround; HTTPS later |
| The PC's Wi-Fi address changes | Fixed address in the router; Start page always shows the current address |
| Slow or low-RAM shop PC | One OCR job at a time; timeouts; instant manual entry; collect specs early (Q4) |
| Messy line-item tables delay delivery | Slice 1 optimises header extraction only; raw lines are saved |
| Tapping numbers on a phone causes accidental edits | Read-only bill view with an explicit Edit button (`D20`) |
| Paper retention rules unknown | `D11` |

### 14.2 Open questions

- **Q1** (`D2a`): Confirm: "keep user assets" means staff names and bill files inside the new app, and nothing from the old workspace is kept.
- **Q2** (`D12`): License. Lean: Apache-2.0 if hosting will never be sold; AGPL-3.0 if it might. Keep the repository private until decided.
- **Q3:** What does the CA need each month? Not needed before Phase 6.
- **Q4:** Specs of the shop PC (RAM, CPU, Windows version) and staff phones, **including whether any staff use iPhones** (decides HEIC, `D17`).
- **Q5:** About 30 real supplier bills for the OCR baseline (masked if the owner wishes), covering every regular supplier.
- **Q6:** Which paper originals must be kept, and for how long? Ask the CA and the drug inspector.
- **Q7:** How is the paper filing organised today (by month, by supplier, numbered)? Used for `paper_file_no`.
- **Q8:** What share of bills is paper versus digital PDF? Logged automatically from Slice 1A.
- **Q9:** Are free items deferred together with quantity? **Assumed yes (`D24`).**
- **Q10:** On a two-page bill, does page 2 repeat the supplier name and bill number, or only item rows and the total? Decides how much Smart batch can rely on headers.
- **Q11:** How many bills does the owner photograph at once when busy? **Assumed up to 20 photos.**
- **Q12:** "Rate" means the printed supplier rate per unit. A net cost after discount and free items is a later, calculated figure. **Assumed.**
- **Q13:** Mark which holdout bills have more than one page, and which suppliers send two bills in one day.
- **Q14:** Which of S1 to S15 happen in the real shop, and how often? The owner marks them and drops real examples into `holdout/scenarios/<code>/`.
- **Q15:** Which suppliers print page subtotals or "Carried forward / Brought forward"? Which print "Page x of y"?
- **Q16:** Do any suppliers send credit notes or delivery challans with the parcel?
- **Q17:** Do any suppliers send a daily PDF containing several bills?
- **Q18:** How are Schedule H or cold-chain items billed: on the same bill, or on a separate bill number?
- **Q19:** Alert on price **drops** as well as hikes? Assumed yes, with hikes shown first.
- **Q20:** Are the alert (1 percent) and check (30 percent) thresholds right for the shop?
- **Q21:** Does the shop sell at MRP, so that MRP changes also matter? Assumed yes (tracked separately from rate).
- **Q22:** Do any suppliers print the rate per box instead of per strip?
- **Q23:** Which suppliers' rates usually include or exclude GST?

---

## 15. Changes from v1.0 (Antigravity review applied)

- **Contradictions fixed:** fresh folder location stated (rule 5); polling in all slices instead of SSE (`D15`); currency kept in Settings and the manifest (`D16`); Slice 1 versus Slice 2 boundaries clarified (paid and pending appear in Slice 2; minimal Supplier in Slice 1A); HEIC dropped (`D17`); public data pack wording aligned; `expiry_raw` added.
- **Gaps filled:** duplicate-override fields and partial unique index; draft nullability and manual bills with no documents; multi-page OCR aggregation and Re-run OCR; PDF preview PNGs; optional Tesseract (`D18`); void and edit with payments (`D22`); negative opening balance (`D23`); first-run staff bootstrap; incremental bill-file backup; exact export entity list; non-destructive polling.
- **Risky items deferred:** tap-to-scroll image region moved to Slice 4; read-only bill view with an Edit button.
- **Changed from the review:** the review's currency column was replaced by a Settings value; Slice 1 was split into 1A and 1B and the OCR evaluation moved to the front, so real-bill accuracy is known before screens are polished; SSE was dropped instead of upgraded in Slice 4.
- **Adopted from the review:** the folder structure (section 11) and the Slice 1 task list (now inside the 1A and 1B rows of 12.2).

### Changes from v1.1 to v1.4 (patches merged)

- **v1.2:** line items limited to name, MRP and rate (`D24`); new slice order with 1C (Smart batch) and 2L (simple lines) and the date and company filters moved into Slice 2 (`D25`); suggest-never-merge rule (`D26`); page order rule (`D27`); holdout and training process (`D28`); billed totals on the Start page earlier (`D29`); `FR-OCR-05` updated, `FR-OCR-11`/`12`, `FR-CAP-10`–`16`, `FR-VIEW-07`–`09`, evaluation rules (`5.5`), acceptance items (`10`–`13`), open questions (`Q9`–`Q13`).
- **v1.3:** multi-page and multi-bill scenarios S1 to S15, page roles, new grouping algorithm replacing the first `FR-CAP-12`, subtotal versus grand total handling (`FR-OCR-13`–`15`), duplicate copies, non-bill pages, correction log (`FR-CAP-17`–`21`, `GroupingLog`, Appendix A), acceptance items (`14`–`17`), open questions (`Q14`–`Q18`).
- **v1.4:** medicine database and dated price timeline with alerts and supplier comparison (`D30` to `D35`, `FR-LINE-01`, `FR-PRC-01`–`12`, `PriceObservation`, `PriceChange`, Appendix B), bill inventory (`Appendix C`), acceptance items (`18`–`21`), open questions (`Q19`–`Q23`).

---

## 16. Glossary

- **SSOT (single source of truth):** one database all devices read and write, so totals never disagree.
- **OCR:** software that reads printed text from a photo.
- **GSTIN:** 15-character GST registration number of a business.
- **HSN:** product classification code on GST invoices.
- **MRP:** maximum retail price printed on the pack. **PTR / PTS:** price to retailer / stockist.
- **Free quantity (scheme):** extra units given at no charge, for example 10 + 1.
- **Credit note:** a document that reduces what the shop owes a supplier, for example after an expiry return.
- **On account:** money paid to a supplier but not yet matched to a particular bill.
- **Idempotent request:** a repeated request that cannot create a second record.
- **Polling:** a page asking the server for updates every few seconds.
- **WAL:** SQLite's write-ahead log mode, safer for many readers and one writer.
- **ADR:** a short written record of why a technical choice was made.
- **Golden test:** a test that compares output against a saved, known-correct result.
- **Smart batch:** one upload of many photos; the app suggests which pages belong to the same bill and the person confirms.
- **Holdout:** real bills the parser has never been tuned on, used to measure true accuracy.
- **Self-check:** an internal check (for example quantity x rate against the line amount) used to flag likely misreads without showing quantity to staff.
- **Page subtotal:** a running or page-level amount printed at the bottom of a page of a multi-page bill. It is not the bill total.
- **Carried forward / Brought forward (C/F, B/F):** running amounts printed at the end of one page and the start of the next.
- **Page role:** the kind of page (header, continuation, final, duplicate copy, non-bill).
- **Correction log:** a record of the app's suggested grouping and the person's final grouping, used to find new scenarios.
- **Price observation:** one recorded rate and MRP for one pack from one supplier on one bill date.
- **Price change:** a difference between two consecutive observations for the same pack and supplier.
- **Verified line:** a bill line whose numbers passed the hidden self-check or were checked by staff.
- **Printed rate:** the rate printed on the bill before any discount, free item or scheme.

---

## Appendix A: Multi-page and multi-bill scenarios

### A.1 Why

Real suppliers send bills in many shapes: one bill over two pages with a subtotal on each page, two bills in one parcel, a bill with no subtotal on page 1, repeated copies, credit notes stapled on, and so on. Nobody can list every case in advance. So the design has three layers:

1. **Rules** for the common cases (A.4), so most batches group correctly.
2. **"Not sure" instead of guessing** for anything else, shown clearly on the Group review screen.
3. **Fast manual fixes** (merge, split, move, reorder) plus a **correction log**, so every manual fix teaches us a new scenario.

### A.2 The decision principle

Decide in this order, and stop as soon as a strong decision is reached:

1. **Identity first:** same supplier GSTIN and same bill number means the same bill. A different bill number from the same supplier means a different bill.
2. **Continuity second:** printed page markers, item serial numbers that continue (1 to 25 on page 1, 26 to 40 on page 2), "Carried forward" and "Brought forward" lines, "Contd.", and a header-less page that follows a page without a final total.
3. **Arithmetic third:** the combined pages' amounts must reconcile (page subtotals add up to the bill's taxable or subtotal value, and taxable plus tax plus round-off equals the total).
4. **Time and order last:** photos taken seconds apart, in capture order. Never decide on time or order alone.
5. **If still unsure, ask.** A wrong merge corrupts financial records (`D26`).

Grouping is by **identity**, not by adjacency alone. Photos may be uploaded in scrambled order, with several suppliers interleaved.

### A.3 Page roles

Each page is classified before grouping. A page can have one role.

| Role | Meaning | Typical signals |
|---|---|---|
| `header_page` | Starts a bill | Supplier name, GSTIN, bill number, bill date, "Page 1 of n" |
| `continuation_page` | Continues items; may carry a page subtotal | No new bill number, serial numbers continue, "Contd." or "B/F", "Page 2 of n" |
| `final_page` | Carries the bill total | Tax summary (CGST/SGST/IGST lines), "Amount in words", Grand Total, Net Payable |
| `single_page_bill` | Header and final total on one page | Both sets of signals |
| `duplicate_copy` | Another copy of a bill already in the batch | "Original", "Duplicate", "Triplicate", same bill number and near-identical text |
| `non_bill_page` | Not a purchase bill | "Credit Note", "Debit Note", "Sales Return", "Delivery Challan", terms and conditions, e-invoice QR page, empty page |

### A.4 Scenario table

"Suggest" means the app proposes it on the Group review screen. The person always confirms (`D26`).

| # | Scenario | Rule | Result |
|---|---|---|---|
| S1 | One-page bill with header and total | `single_page_bill` | One bill |
| S2 | One bill over two pages; **page 1 has no subtotal or total**; page 2 has the total | Page 1 has a header and no grand total; page 2 is a `final_page` with or without a header; combined arithmetic reconciles | Suggest one bill. The total is taken from the final page. |
| S3 | One bill over two pages; **a subtotal on each page**; grand total only on the last page | Page-level subtotals (labels such as Sub Total, Page Total, Carried Forward, C/F, B/F, Brought Forward) are **not** the bill total. Join on shared bill number, page marker or continuing serial numbers; confirm that page subtotals add up to the bill's taxable or subtotal value | Suggest one bill. The total comes from the final page only. |
| S4 | Two bills from the **same supplier**, same day (two parcels or two invoices) | Different bill numbers, each with its own header and total | Two bills |
| S5 | Page 2 repeats the full header and "Page 2 of 2" | Strong identity and marker | One bill |
| S6 | Page 2 has **no header**, only item rows and the total | Join only if page 1 has no grand total **and** serial numbers continue or arithmetic reconciles. Time and order alone are not enough | Suggest one bill if the supporting signals agree, otherwise "Not sure" |
| S7 | Photos of several suppliers' bills in scrambled order | Cluster by GSTIN and bill number first, then place header-less pages by markers, serial numbers and arithmetic | Correct groups, or "Not sure" for pages that cannot be placed |
| S8 | **Same page photographed twice** (a retake) | Same bill number and near-identical text and the same serial range. Page markers do not differ | Suggest "Remove duplicate page, keep the clearer one" |
| S9 | **Printed copies** of one bill ("Original", "Duplicate", "Triplicate") | Same bill number and near-identical item rows | Keep one copy, suggest removing the others |
| S10 | Two bills whose numbers are consecutive (1234 and 1235) | Different numbers, even if a digit might be misread | Two bills; if the numbers differ by one character and OCR confidence is low, mark "Check bill numbers" |
| S11 | A **credit note, debit note or sales return** in the parcel | `non_bill_page` | Not created as a purchase bill. Offer: ignore, attach to a bill as an extra page, or (from Slice 2) create a credit note |
| S12 | A **delivery challan** or a terms page | `non_bill_page` | Offer: ignore, or attach to the matching bill as an extra page |
| S13 | A **PDF containing several bills** (a supplier's daily file) | Run the same grouping over the PDF's pages | Suggested split into bills |
| S14 | A bill split into **item pages plus a separate summary page** (batch or expiry annexure) | Same bill number or a page marker; the annexure has no totals | Suggest one bill, mark the annexure page as an extra page |
| S15 | Anything else | No rule matches | Each page becomes its own bill with the note "Not sure", and the correction is logged |

### A.5 Tests and the scenario library

1. **Synthetic scenario set** in `tests/golden/scenarios/`: at least one synthetic example for each of S1 to S14, as images or PDFs, each with an expected grouping. Include a scrambled-order batch (S7) and a mixed batch (several suppliers, a two-page bill, a duplicate, a credit note).
2. **Real scenario set** in `holdout/scenarios/<code>/` (git-ignored), one folder per scenario code, for example `holdout/scenarios/S3/`. The owner drops real photos there. Even one or two real sets for S2, S3, S4 and S6 are valuable.
3. **Metrics:** report, for each scenario code, whether the suggested grouping equals the expected one. Report the share of groups that needed no edit, and the number of **wrong groups marked `Sure` or `Likely`**. That number must be **zero** on the synthetic set. Any unknown case must be `Not sure`, not a confident wrong answer.
4. **Regression:** `sample/` and `tests/golden/` header accuracy must not drop (`D28`).

---

## Appendix B: Medicine database and price timeline (Phase 2)

### B.1 What the owner needs

**Needed now (three fields):**
1. **Medicine name** as printed by the supplier.
2. **MRP** (maximum retail price printed on the pack).
3. **Rate** (the printed price the supplier charges the shop, per unit).

**Not now (seen later):** quantity, free items, expiry, batch, HSN, GST percent, discount. Their raw text stays stored with each line, so they can be shown later without re-photographing (`D24`).

**What the owner wants from these three fields:**
- A **medicine database** that fills itself from confirmed bills (`FR-CAT-07` to `FR-CAT-11` in v1.1).
- **Automatic price tracking:** if a supplier changes a medicine's price (for example raises it), the new price is recorded automatically and a **dated timeline** of every change is kept, so the owner can see when a price went up and by how much.
- **Comparison across suppliers:** which supplier is cheapest for the same medicine right now.

### B.2 Dependencies and slices

Price history needs to know that two printed names are the **same medicine**. So it depends on the catalog and name matching.

| Slice | Content |
|---|---|
| **2L: Simple lines** (v1.2) | Show name, MRP, rate; a `verified` flag on each line; hidden self-check. **From this slice on, keep storing every line from confirmed bills** (no history is lost; it can be rebuilt later). |
| **Phase 2a: Catalog and matching** | Product, Variant, Pack, aliases, fuzzy match on brand text only (strength and pack exact), review queue, merge tool, kinds `medicine`, `veterinary`, `general` (v1.1 section 7.1 and 12.3). |
| **Phase 2b: Prices** | `PriceObservation`, `PriceChange`, alerts, medicine page with timeline, supplier comparison, "Price changes" report (`FR-PRC-*`). |

`PriceObservation` is **derived** from confirmed, verified `BillLine` rows plus their catalog matches. It can be rebuilt at any time, which is why lines must be stored from Slice 2L onward even before matching exists.

### B.3 Pitfalls the design must cope with

1. **Printed rate is not the real cost.** Discounts, free items ("10+1") and schemes change what the shop truly pays, and they are hidden in Phase 1 (`D35`).
2. **Same medicine, different pack or unit.** Rate per strip versus per box, and 10s versus 15s. Pack text must be kept and matched exactly (`D34`).
3. **GST inclusive or exclusive.** Rates are usually printed before GST. Store as printed and never mix.
4. **OCR misreads** create false hikes. Verification (`D32`) and the 30 percent check (`D33`) exist for this.
5. **Supplier name variants** for the same medicine need aliases (Phase 2a) before comparison means anything.
6. **Late-entered bills** (`FR-PRC-03`).

### B.4 Tests

- Synthetic price sequences: up, down, unchanged, same price from two suppliers.
- A 40 percent spike caused by a misread digit becomes `needs_check`, not an alert.
- A late-entered older bill reorders the timeline and recomputes neighbours.
- 10s and 15s packs of one brand do not produce a price change.
- Rebuild from lines gives the same observations as incremental creation.
- Cross-supplier comparison picks the right cheapest supplier and shows "printed rate".

---

## Appendix C: Bill inventory (keep this table in TIMELINE.md up to date)

Record every set of real bills, its purpose, and whether the parser was ever tuned on it. This prevents an over-optimistic accuracy number (`D28`).

| Set | Location | Contents | Purpose | Tuned on? |
|---|---|---|---|---|
| Real samples | `sample/` (git-ignored) | 5 original tuned photos + 19 new real photos (`holdout/` merged back on `2026-12-03`) | Parser tuning & real-bill regression checks (`sample/expected.csv`) | Original 5 yes; new 19 queued for baseline/tuning |
| Synthetic | `tests/golden/` | 6 generated bills | Regression tests | Yes (written with the parser) |
| Scenario examples | `sample/scenarios/S1` to `S15` | Owner's real multi-page and multi-bill examples | Test Smart batch rules (v1.3) | No |
| Trial bills | database | Bills confirmed in daily use, with `ocr_draft_json` beside the confirmed values | Live accuracy measurement (`FR-OCR-10`) | No |
| Line truth | `sample/expected_lines.csv` | Pre-filled from OCR, corrected by the owner: `file`, `bill_group`, `line_no`, `name`, `mrp`, `rate` | Measure line accuracy (`FR-OCR-12`) | No |
