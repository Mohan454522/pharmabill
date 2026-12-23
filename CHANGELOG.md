# Changelog

All notable changes to PharmaBill are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0-beta.28] - 2026-12-23

### Changed
- **Short lists on the phone and tablet:** a bill, payment, supplier or bank entry is now one row of two or three lines, not a big card. Change split, Void and Photo are behind the "⋯" of the row. The lists are about half as long.
- **Check bill on the phone:** the photo box is only as high as the photo, and the form has two fields per line.
- **Fits every screen:** sizes grow and shrink with the screen, and a wide PC screen shows more. Pages change with a soft fade; sections in Settings and medicine rows open smoothly.

### Fixed
- **Scrolling up past the top on the PC** no longer pushes the top bar over the menu.
- **A photo turned sideways** stays inside its box.
- **A wrong medicine name corrected on a bill** now leaves the Medicines list too, if no other bill and no MRP uses it. Old ones left from before are cleaned at the first start. The button to take a name off the list is now called "Remove from list".

## [0.1.0-beta.27] - 2026-12-23

### Added
- **Menus per person** (Settings, Staff and their menus): tick what each staff member sees. A menu without a tick is also blocked by its address. **The bank and its balance are only for you** until you tick "Bank (with balance)" for a person.
- **See the full database** (Settings, Data): the owner can look at every table and search in it. Nothing can be changed there.
- **Medicines, search in:** All, Medicine name or Batch no. It works while you type.

### Changed
- **Medicines has its own button in the main menu.**
- **Medicines rows stay closed.** Tap the left half to open the bill, the right half to see every bill and correct the name or MRP. The grey line shows the batch. After a batch search it shows that batch, and its bill has another colour.
- **Top bar over the full width** on the PC; the menu starts under it.
- **Settings is short:** one line per section, only the one you tap opens. Export, database, price data set, backup and Start fresh are together under Data.

### Fixed
- **Tax code in the medicine name:** "17023020 W BOLT ORG(250)" is now "W BOLT ORG(250)". The number is the HSN tax code; it goes to its own field. Names already in the list are cleaned at the first start. Old bills keep their text.
- **Bank passbook PDF:** a voided entry now says VOID, and a long reference no longer runs into the amount.

## [0.1.0-beta.26] - 2026-12-22

### Added
- **Your own medicine list** (Bills, Medicines): every medicine with its MRP and MRP history. Correct a name there, join two spellings of one medicine, or take a line off that is not a medicine. Batch and expiry stay on the bills.
- **Photos use the list:** a name you corrected once is right on the next photo. A name that only looks close shows a "Did you mean ...?" button; it is never changed by itself, because one letter or number can be another medicine.
- **The app asks before an MRP changes:** on the bill, when an MRP differs from your list, tick "New MRP, update my list". Not ticked: Home and Medicines ask "MRP changed?" (Yes / No). A jump of more than 10% gets a warning. A wrong MRP can be corrected or removed in the medicine itself.
- **"Photo says: ..."** shows beside a name the list corrected, so a wrong correction is seen.
- **Medicine price data set:** a CSV file of its own, `data/dataset/medicine_prices.csv`, with medicine, date, MRP, rate, old MRP and old rate. A new row is added each time the MRP or the rate changes. The app keeps it up to date and never deletes it, also not with Start fresh. **Download data set** (Medicines) gives the same file. No supplier, shop, batch or bill in it.
- **Pay with (chosen first)** (Settings): pick Cash, UPI or another way from a list; new payments start with it.
- **Start fresh** (Settings, owner): when testing is over, removes all bills, payments, credit notes and bank entries, after a full copy is saved on this PC. You choose: move the photos into that copy or delete them forever, and whether suppliers and bank accounts go too. The medicine list with its MRP history is never removed.

### Changed
- **One Suppliers page:** "All suppliers" and "Dues by age" were the same list twice. Choose All, To pay or Overdue only. The most overdue comes first.

### Fixed
- **Home: Total pending** is what you owe. An advance with one supplier no longer makes the dues to another look smaller.
- **Deposit slip:** the year in the date is no longer read as the amount, and amounts with a comma (7,500.00) are read.
- **UPI screenshot:** no longer sometimes read upside down, which lost the amount and the UPI number.
- A space the photo lost between two words (PAGEONECREAM) no longer makes a second medicine.

## [0.1.0-beta.25] - 2026-12-22

### Added
- **Your own defaults** (Settings, owner): the ways you pay (the first one is chosen by default) and how much a bill total may differ before it warns, next to the credit days for new suppliers.

### Fixed
- **The app no longer stops for everyone** while one phone uploads a payment photo, a bank slip or a bill.
- A bill no longer shows Paid when a supplier's opening advance was corrected and money is still owed.
- The due date follows when you correct the bill date or the supplier. A due date you typed stays. "Give them N days" also moves the due dates of bills already entered.
- The number on Bills counts only the bills that "Next bill" opens.
- Two phones can no longer confirm the same bill twice, and medicine lines are no longer doubled when the bill was read again.
- When a payment, credit note or bill cannot be saved, everything you typed stays on the page.
- Editing a confirmed bill keeps its old medicine lines in the history.
- Dues sorted by "Earliest due" puts the supplier with the earliest due date first.
- A wrong date in a link shows a message instead of an error page.

### Changed
- **Medicines and Batch search are one page:** type a medicine name or a batch no. in the same box.
- **Every search updates with each letter:** Medicines, All bills, Dues, Payments and GST.
- **Phones:** All bills, GST, Payments and Dues show the list first, with one Filters button, and the totals below it. The Bank page fits the screen. "Add bill" no longer covers amounts on Suppliers, Payments and Bank.
- Pages are sent compressed, so long lists load faster on Wi-Fi.

## [0.1.0-beta.24] - 2026-12-22

### Added
- **Export all data** (Settings, owner only): one ZIP with a spreadsheet for every list (opens in Excel, money in rupees) and a copy of the database. The PIN is never in it.

### Fixed
- **Cheque photos:** the amount comes from the rupee box and the date from the handwritten date boxes, never the printer's date in the corner.
- **Supplier and report numbers:** one meaning of Paid, Credit notes and Settled everywhere; cash vs bank decided the same way in every report; GST totals count the same bills; the all-banks report follows the chosen dates.
- Due dates are stored on each bill (old bills filled in when you start this version).
- Bank entries dated before the opening balance no longer break the Bank page; they show "In opening balance".
- Changing a confirmed bill's lines, or how a payment is split, keeps the before and after in the history.
- Amounts typed as 500/-, Rs.500/- or INR 500 are read right; a third decimal is refused.
- Old Reports bookmarks open the matching page instead of "not found".
- Your bank's name and account details are no longer in the program: a new bank account starts blank, and slips and cheques of any bank are read the same way.

### Changed
- The code is organised by feature (bills, suppliers, payments, bank, reports, people, OCR), with a test that keeps the parts apart. Nothing changes on screen.

## [0.1.0-beta.23] - 2026-12-20

### Changed
- **Every screen rebuilt in the new look.** Bills: Add bill (drop photos on PC), To check, Check bill (photo beside the form on PC, supplier search, Page menu), confirmed bill with owner actions in a side card. All bills, Medicines, Batch search and GST register with short filters ("More filters" for the rest) and tap-the-row lists that turn into cards on phones. Suppliers: a list, then one supplier's ledger with Bills / Payments / Credit notes tabs; Dues by age. Payments list with owner Change split / Void. Pay a supplier with one "start from photo". Bank passbook with tiles and one bank entry sheet. Settings in cards; big name tiles to pick who you are.
- Voiding and other "are you sure" steps use one Yes/No box with a reason.

### Fixed
- Your bank account number is no longer written into the add-account form.
- Staff can no longer edit a supplier from the bill screen or set an opening balance.
- A bank slip that shows a withdrawal (or a GPay screen) now fills in Withdrawal, not Deposit.
- Staff with no bank account see "ask the owner" instead of an empty page; the PIN switch waits until a PIN is set.

## [0.1.0-beta.22] - 2026-12-20

### Changed
- **New look, part 1:** calm white-and-teal design; on phones a bottom menu (Home, Bills, Suppliers, Payments, Bank) with a raised Add bill button, on PC a left menu. Your name menu (top right) has Switch person and Settings.
- **New Home:** bills to check, pending (with overdue), bank balance, confirmed today, and This month with Export. Backup turns into a warning when the last copy is old.
- Rupees shown Indian style (1,84,200.00), also in PDFs. Yes/No boxes replace the browser's pop-ups. Version notes moved to Settings.

### Fixed
- Bills added after midnight now count as "today" in All bills (the day was read in UTC until 5:30 am).

## [0.1.0-beta.21] - 2026-12-19

### Changed
- **Simpler menu: + Add Bill, Bills, Suppliers, Payments, Bank.** Bills has tabs: To check, All bills, Medicines, Batch search, GST register. Payments lists all payments and credit notes (with + Pay a supplier). Suppliers links to Dues by age. Each list exports PDF / Excel.
- The Reports page is gone: its reports live on those lists. Home shows today's work and a "This month" summary (with PDF); the phone QR code and app details moved to Settings.

## [0.1.0-beta.20] - 2026-12-19

### Fixed
- Stop (Control Panel option 2) no longer force-closes another program named by an old PID file; like Start, it only stops a PharmaBill that answers for that PID.
- Bill photos and PDFs open in the browser as before; any other stored file downloads instead and is never shown as a page.
- When two people save the same draft, the second person sees the warning with everything they typed still there (it was lost before).

## [0.1.0-beta.19] - 2026-12-19

### Changed
- **Suppliers opens as one table of all suppliers**: bills, billed, paid, pending and overdue, with totals and a search box. Tap a name to open that supplier's bills, payments and statement ("All suppliers" goes back).

## [0.1.0-beta.18] - 2026-12-19

### Added
- **Medicines page** (menu). Every medicine on your confirmed bills, with the latest MRP and rate and who supplied it. Tap one to see each purchase: supplier, bill, batch, expiry and price.

### Fixed
- One medicine, one row: "DOLO650", "Dolo 650 Tablet" and "DOLO-650 TAB" are now the same medicine.
- Batch Search finds a batch typed with any punctuation (e.g. "AB_12" when you search "AB12").

## [0.1.0-beta.17] - 2026-12-19

### Added
- **Owner and Staff.** The first person set up is the Owner. Only the Owner sees Settings and can add staff, cancel (void) or reopen bills, edit confirmed bills, change payment splits, cancel payments, credit notes and bank entries, and change opening balances and bank accounts. Staff see no such buttons.
- **The PIN is the owner's.** Picking the Owner's name asks for it. In Settings the Owner switches whether staff need the PIN for payments, bank entries and credit notes.

## [0.1.0-beta.16] - 2026-12-19

### Fixed
- Start no longer force-closes another program after a power cut (an old PID file could name Chrome or Tally); it stops only a PharmaBill that answers for that PID.
- A confirmed bill can no longer be cancelled without the PIN: Reopen now asks for the PIN, and a bill that was confirmed before cannot be Discarded (confirm it again and Void it with a reason).

## [0.1.0-beta.15] - 2026-12-15

### Fixed
- **One way to run it: the PharmaBill Control Panel (`Start-PharmaBill.bat`).** "1 Start" (or just Enter) now replaces an older version that is still running after an update; before, it said "already running" and kept serving the old code. It also stops a PharmaBill started from another window.
- The menu is down to Start, Stop, Status and Wi-Fi address, Open in browser, Run tests. OCR evaluation, prefill and learn are developer tools (`python -m app.ocr.eval` etc.).
- `run.bat` is now only a pass-through to the Control Panel (double-clicking it used to start a second kind of server the menu could not stop).

## [0.1.0-beta.14] - 2026-12-15

From the audit report's "Do this week" list. Each fix has a test that failed before it.

### Fixed
- **Confirm pressed twice** no longer saves the medicine lines twice, and the buttons go grey after one press.
- **An old page on another phone** can no longer change or empty the lines of a bill already confirmed; it says "already confirmed" instead of "all done".
- **Wrong supplier picked by a similar name:** when the bill shows a valid GSTIN that belongs to no supplier, a supplier with a different GSTIN is never picked by name (GRAND PHARMA was set to RAJA PHARMA).
- **No bill could ever be overdue:** new suppliers get the shop's default credit days (21) instead of 0.
- **Register totals** (and group totals) count confirmed bills only; drafts are still listed and counted apart.
- **Next bill to check** skips drafts already entered and photos that were never read.

### Added
- **Settings page** (link at the top, next to Switch): shop name (bill reading uses it to skip your own name), default credit days, and a button to give suppliers with 0 credit days the default.
- **Shop PIN (optional, 4 digits):** once set in Settings, payments, cancelling a bill, payment, credit note or bank entry, and Settings ask for it. Each phone or PC stays open for 30 minutes. Five wrong tries wait a minute. The PIN is stored only as a salted hash.
- Discarded drafts show "Discarded", not "Void".

## [0.1.0-beta.13] - 2026-12-15

### Changed
- **Batch Search rows update while you type** (every letter, no Enter needed), and when you change Both / Medicine name / Batch no. The suggestion pop-up from beta.11 is removed (owner preferred the full rows). The address keeps the search, so Back and refresh work.

## [0.1.0-beta.12] - 2026-12-15

### Fixed
- **Batch Search "Both" looks and works like before beta.11:** just the list of bill lines. The medicine price list shows only under "Medicine name".
- One letter now searches (it showed nothing): it finds medicines and batch numbers starting with that letter.
- When nothing is found under Medicine name or Batch no. but something is under Both, a button offers it.
- Picking a suggestion searches only when the text is exactly a suggestion (a keyboard's word prediction could start a search on a half-typed word).
- Example names in the search box (not in this shop's bills) replaced with plain hints.

## [0.1.0-beta.11] - 2026-12-15

### Added
- **Batch Search choices:** "Search in" Both (default), Medicine name, or Batch no. Changing the choice searches again straight away.
- **Suggestions as you type** (medicine names and batch numbers, most used first, two spellings of one medicine shown once). Picking one searches.
- **Medicine price list** on Batch Search: one row per medicine from confirmed bills with the last MRP, last rate, suppliers, last bill and how many bills; when the MRP changed it shows "was ₹…", so a wrong OCR MRP stands out.

### Changed
- Medicine name search matches every typed word in any order ("500 para" finds "PARACETAMOL 500MG"). Before, the words had to be typed exactly as on the bill.

## [0.1.0-beta.10] - 2026-12-15

### Added
- **Fast capture:** Add bill has "Take photo" and "Choose photos or PDF" buttons and a switch "Stay here for the next photo" (each phone or PC remembers it, on by default). With it on, each photo uploads in the background and becomes its own draft, a counter shows how many were sent, and "Check them now" opens Drafts. Off = go to the bill after each photo, as before.
- **Drafts list is live:** new drafts from another phone appear, checked ones disappear, without reloading. "Start checking (oldest first)" and "+ Add bill" buttons.
- Discard on the review screen goes on to the next draft.

### Fixed
- One unreadable file (HEIC, too big, not a photo) no longer fails the whole upload; the others are added and the bad one is named.
- The same photo picked twice in one go makes one draft, not two.
- Medicine lines typed on the review screen are kept when Save or Confirm shows an error (they were lost).

## [0.1.0-beta.9] - 2026-12-15

### Fixed
- **Today / Week / Month buttons on the Register, Reports and Bank** now work the same everywhere (one shared date picker): the pressed button is highlighted; a leftover Month value no longer overrides it; pressing Enter in a search or date box applies the filter instead of jumping to "Today"; "All time" stays after Apply; typed From/To dates win once changed.
- Dates mean the day a bill was **received** (set when it is added, editable on review) on the Register and the Reports summary, so today's bills show under Today. The GST / Bills report keeps the invoice date.
- **GST / Bills report and its CSV/PDF include confirmed bills only** (drafts were counted, so a bill could appear twice).
- Dues report is always as of today (a period chosen on another tab no longer changes it).
- Every page loads faster: the menu's drafts count is one query instead of re-adding every supplier's balance.
- `run.bat` always works in its own folder (a shortcut started elsewhere could create a new empty database).

### Added
- **Automatic daily backup** of the database (newest 14 kept in `data\backups\`), a **Backup now** button and the last backup time on the home page, and an optional second place (`PHARMABILL_BACKUP_COPY_DIR`, e.g. Google Drive or USB) that also receives new bill photos.
- **Confirm opens the next bill waiting to be checked**; the review screen has "Next bill to check" and "+ Add bill" buttons.

## [0.1.0-beta.8] - 2026-12-15

### Fixed
- **Bill Register "Today / Week / Month" showed nothing for new bills:** the filter used the supplier's invoice date (usually days earlier). Dates now mean the day the bill was **added** by default, newest on top; "Bill date" and "Confirmed on" are still a choice. The table shows both "Added on" and "Bill date". GST reports still go by invoice date.

### Removed
- Old copies and unused files: `docs/history/` (old PRD, rules and timelines, still in git history), `docs/scenarios.md` (Smart batch), `Makefile`, `run.ps1` (use `run.bat`).

## [0.1.0-beta.7] - 2026-12-14

### Fixed
- **Medicine line MRP and rate:** numbers from neighbouring columns (UPC pack count, PKM packed month, an expiry date) no longer land in MRP or Rate. A price with paise wins, dates are never a price, "169:88" is read as 169.88, and an MRP below the rate is left blank instead of wrong. On bills without an expiry column, amounts like "8.32" are no longer read as dates.
- Stored bills get their medicine lines re-read once with the fixed parser (lines staff corrected are kept).

## [0.1.0-beta.6] - 2026-12-14

### Added
- **"Already entered" tag:** a draft whose bill number matches a confirmed bill (same supplier or same total) is tagged on Drafts, the Bill Register and the review screen, on phone and PC, with a link to the existing bill.
- **Discard draft:** removes a re-photo or wrong upload from Drafts (kept in the record, not deleted).
- **Same photo is skipped:** uploading a photo that is already in the app makes no new bill and opens the existing one.

### Changed
- **One Add Bill form for phone and PC:** one button (camera or files) and one tick box, "these photos are pages of one bill". No more separate phone form or upload modes.
- **Bill Register:** one layout; on a phone the rows show as cards.
- **Home:** one big Add Bill button; menu duplicates and two little-used cards removed.

### Removed
- **Smart batch** (automatic grouping of many photos into bills): it was never used and switched itself on for 2 or more photos. Its tables are dropped by migration `20261214_0007`, which stops if any batch data exists.
- The unused "Bill Pages Ready" upload screen, and unused code, labels and styles.

### Fixed
- OCR that finished after Confirm could overwrite a confirmed bill's lines; a confirmed bill now only changes through Edit.
- A "save as duplicate" choice no longer carries over when the bill number, supplier or date is changed later.
- "Today" and "confirmed today" now use shop time (IST) even if the PC clock is set to another zone.
- Leaving "Credit days" blank on a supplier no longer shows an error page.
- A page on a voided bill no longer counts as a duplicate photo.

## [0.1.0-beta.5] - 2026-12-09

### Added
- **Batch Search** (top menu): type a batch number or medicine name to see the medicine, MRP, rate, expiry, supplier and bill, and open the bill in one tap. Dashes, slashes and spaces in batch numbers do not matter.
- **Medicine lines read by column:** OCR now reads name, batch, expiry, MRP, rate and qty from each bill line (two-line headers and upside-down photos included). Staff can correct or add lines on the review screen; corrected lines are never overwritten by a later OCR run. Bills already stored are re-read once at start-up.
- **Void a payment** with a reason on the supplier page: its bills become pending again and the linked bank entry is reversed.

### Fixed
- Home "Confirmed today" opened a register filtered by invoice date, so bills seemed missing; the register can now filter by confirm date ("Date means").
- Home total paid and pending now match the supplier pages exactly.
- Bill numbers such as INV/12, INV-12 and INV 12 are now caught as duplicates.
- Reopening a confirmed bill as a draft now keeps a revision.
- Amounts with commas or the rupee sign are read correctly everywhere; one shared money helper replaces six copies.
- Two payments saved at the same moment on one bill can no longer over-pay it.

## [0.1.0-beta.4] - 2026-12-04

### Added
- **Slice 2B ("Bank Passbook, Proof OCR, Aliases, Adjustments & Register PDF"):**
  - **Shop Bank Accounts & Passbook (`app/ledger/bank_service.py`, `app/web/routes_bank.py`, `bank.html`, `migrations/20261204_0005`):** Added `BankAccount` (1-click setup + multi-bank support), `BankTransaction` (`deposit`, `withdrawal`, `+/- adjustment`, linked `supplier_payment`), Deposit Slip upload & OCR pre-fill, live Start Page Bank Balance card, and printable Passbook with `Today` / `This Week` / `This Month` presets.
  - **Payment Proof OCR & Tally-Style Payee Aliases (`app/ocr/bank_ocr.py`, `app/ledger/supplier_service.py`, `payment_form.html`):** Attach GPay screenshots or Cheque photos (`Document`) when recording Payments; offline OCR pre-fills amount, date, UTR/cheque reference, bank hint, and payee name, and saves personal/owner payee aliases (`aliases_json`) onto Suppliers for automatic 1-click matching next time.
  - **Record Payment `+/-` Adjustments & D23 On-Account Credit Apply (`app/ledger/ledger_service.py`, `suppliers.html`):** Added `Payment.adjustment_minor` (e.g. `-266` cash discount or `+200` extra charge) settling bills while deducting exact cash/bank outflow, plus `AdvanceAllocation` & **Apply Credit to Open Bills** (`D23` fix) so negative opening balances and On-Account credits apply cleanly without new cash.
  - **Unified Make Payment Workspace, Bill/Supplier Prefill & UI Polish (`app/web/routes_suppliers.py`, `payment_form.html`, `base.html`, `start.html`, `app.js`, `app.css`):** Consolidated payment recording into `/payments/new` (main nav **Make Payment** tab) with live type-to-search Supplier Picker (`/api/suppliers/{id}/open-items`), automatic Supplier + Bill pre-selection when launched from a bill, flexible Oldest/Latest/Pick-Any-Bill selection when launched from a supplier, integrated GPay/Cheque proof reader, balanced 8-card Home KPI layout, searchable supplier sidebar, and polished form/file/table controls.
  - **Unified Reports & Exports Hub (`app/ledger/reports_service.py`, `app/web/routes_reports.py`, `reports.html`, `start.html`):** Added central `/reports` workspace (linked on Home and Top Nav) covering **Period Summary**, **Payments Made**, **Dues Left & Overdue Aging** (0–15d / 16–30d / 31–60d / 60+d), **Purchase Bills & CA GST Input Register**, **Credit Notes & Expiry Returns**, and **Bank Passbook**, with 8 quick period presets (`Today`, `Yesterday`, `This Week`, `Last Week`, `This Month`, `Last Month`, `FY`, `All`), grouping/sorting filters, A4 PDF (`/reports/export.pdf`), and Excel-ready UTF-8-BOM CSV (`/reports/export.csv`).
  - **Filtered Bill Register PDF Export, Sorting & Default Today Dates (`app/ledger/pdf_export.py`, `app/web/routes_bills.py`, `bill_register.html`):** Added multi-supplier filtered & sorted A4 PDF export (`/bills/pdf`), 6 sort orders, `Today` / `This Week` / `This Month` quick filter presets, Today's date defaulted across payment/credit/opening/bank/manual-bill forms, and unified single sans-serif font (`--font-sans` in CSS and Segoe UI / Arial in PDFs).

## [0.1.0-beta.3] - 2026-12-04

### Added
- **Slice 2 ("Ledger and front page" — Suppliers, Payments, Credit Notes, Statements & Register Filters):**
  - **Supplier Ledger & Opening Balances (`app/ledger/models.py`, `app/ledger/supplier_service.py`, `migrations/20261204_0004`, `FR-LED-01`–`05`, `D23`):** Added `Payment`, `PaymentAllocation`, `CreditNote`, and `CreditNoteAllocation` tables; extended Suppliers with email, address, drug licence number, signed `opening_balance_minor` (negative opening balances treated as On-Account credit), opening date, and notes.
  - **Payments, Oldest-First Splits & Credit Notes (`app/ledger/ledger_service.py`, `app/web/routes_suppliers.py`):** Record lump-sum or per-bill payments with live oldest-first split waterfall preview (opening balance oldest, excess saved On Account), change allocations afterwards (`/payments/{id}/edit`), record header-level Credit Notes & Expiry Returns (`kind`), compute per-bill status (`draft`, `unpaid`, `part_paid`, `paid`, `overdue`, `void`), and auto-rebalance excess/voided allocations to `on_account` in the same transaction (`D22`).
  - **Printable & PDF Supplier Statements (`FR-LED-06`):** Added `/suppliers/{id}/statement` (date-range filter + browser print CSS) and `/suppliers/{id}/statement.pdf` generating offline A4 multi-page PDF statements via Pillow.
  - **Start Page Totals & Full Bill Register (`app/ledger/bill_service.py`, `start.html`, `bill_register.html`, `FR-VIEW-02/03/08/09`):** Added **Total paid** and **Total pending** cards to Start Page; upgraded Bill Register with supplier, date range, month, min/max amount, paper file, and computed payment-status filters, live **Totals Bar**, and **Group By Date / Supplier / Month** purchase count/total summaries.

## [0.1.0-beta.2] - 2026-12-04

### Added
- **Slice 1C ("Smart batch" — multi-bill auto-grouping & Group Review):**
  - **Smart batch capture & chronological ordering (`FR-CAP-10`, `FR-CAP-15`, `D27`):** Added 3rd upload option **Smart batch (suggest bills — default for 2+ files)** in `bill_new.html` + `app.js`, sending `File.lastModified` timestamps cleanly (`last_modified_json` in both live upload and IndexedDB retry queue) and sorting chronologically before selection order.
  - **Page classifier & `S1`–`S15` grouping engine (`app/ocr/pages.py`, `FR-OCR-13`, `FR-CAP-12`–`21`, `D26`):** Classifies every OCR'd page (`PageFeatures` persisted in `OcrJob.result_json`), detects duplicates & printed copies (`S8`/`S9`), non-bills & credit notes (`S11`/`S12`), annexures (`S14`), and multi-page continuations (`S2`–`S7`), always leaving ambiguous/low-confidence items unchecked as `Not sure`.
  - **Group Review UI & `<= 3`-tap controls (`app/capture/batch_service.py`, `app/web/routes_batches.py`, `batch_review.html`):** Shows live reading progress before opening Group Review; nothing creates `Bill` drafts until staff press **Create bills**. Supports Merge, Split here, Move page, Reorder (`<` / `>`), Rotate `90°` (`rotate_document`), New bill, Delete, click-to-zoom preview, Duplicate review, Non-bill attachment, and lossless single-page PDF splitting (`FR-CAP-19` via `pypdfium2` keeping originals intact).
  - **Subtotal-vs-total guard & multi-page parsing (`FR-OCR-11`, `FR-OCR-14`, `FR-OCR-15`):** Excludes `Page Total`, `Carried Forward`, `C/F`, `B/F`, and `Sub Total` from grand totals and picks the first header page + final non-annexure summary page when aggregating multi-page bills.
  - **Grouping accuracy telemetry & benchmarks (`GroupingLog`, `/batches/report`, `docs/scenarios.md`, `tests/golden/scenarios/`):** Records `suggested_json` vs `final_json` edits per confirmed batch and adds full `S1`–`S15` benchmark and real 2-page `sample/` integration coverage.

## [0.1.0-beta.1] - 2026-12-03

### Added (24-Image Sample Benchmark, Universal OCR Fixes & Correction Learner — 2026-12-03)
- **Full 24-photo `sample/` coverage & general OCR upgrades (`app/ocr/parser.py`, `app/ocr/eval.py`, `app/ocr/rules/`):** Expanded `sample/expected.csv` to all `24` real photos (`22` bills including `2` two-page bills), aligned `eval.py` with `prefill.py` (`file`, `supplier_gstin`, `tax_total`, `bill_group`), fixed `GSTIN` 15-char repair & 14-char check-digit completion, excluded logged-in shop/buyer blocks (`worker.py` `buyer_name`), merged `<Series><Digits>` bill numbers, fixed `CGST/IGST` & `GST/IGST` double-counting, summed multi-slab GST summary tables, and added 3 YAML rules (`d_d_associates.yaml`, `palepu_pharma.yaml`, `eswari_pharma.yaml`).
- **OCR correction report & YAML rule suggester (`app/ocr/learn.py`, `run.bat learn`, `Start-PharmaBill.bat [B]`):** Compares saved `ocr_draft_json` against confirmed bills (`FR-OCR-10`) to report per-field accuracy, surface manual corrections, and generate draft supplier YAML rules (`--write-rules`).

### Added (Rules, Hygiene & Hover Release Notes — 2026-12-03)
- **Top-corner version hover release card (`app/core/release_notes.py`, `base.html`, `app.css`):** Hovering or focusing the `v0.1.0-beta.1` badge in the top-right header highlights the badge and reveals main changes parsed centrally from `CHANGELOG.md` (no modal popup or duplicated UI copy).
- **Engineering & AI handoff standards (`rules.md`, `AGENTS.md`, `README.md`):** Documented mandatory `TIMELINE.md`/`CHANGELOG.md` updates, zero-dead-code rules, modular boundaries, central CSS/i18n/config control, modern Python/SQLAlchemy 2.x conventions, and AI-readable module maps.
- **Dead-code & orphan-asset cleanup:** Removed unused `app/capture/schemas.py` (`UploadedPageMeta`), unused `StaffOut` & `SupplierCreate` (`app/ledger/schemas.py`), unused `UnsupportedFileError` re-export (`app/capture/service.py`), and 8 unused keys from `locales/en.json`.

### Changed (Workspace Relocation — 2026-12-03 21:58 IST)
- **Moved project root to Desktop:** Relocated from `C:\Users\mohan\Desktop\project\random\pharmabill\` to **`C:\Users\mohan\Desktop\pharmabill\`**, refreshed `.venv` editable install and script paths, and added relocation notes in `TIMELINE.md` and `README.md`.

### Added
- **Slice 1B ("Make it safe"):**
  - **Optimistic-lock version protection & immutable revisions (`FR-REV-06` / `D10`):** `expected_version` enforcement (`VersionConflictError` naming who updated first and when) across Draft Save, Confirm, Confirmed Edit, and Void; read-only Confirmed bill view with **Edit Bill** (`GET /bills/{id}?edit=1`, `POST /bills/{id}/edit`) capturing pre-change `BillRevision` snapshots and `AuditLog` entries, plus collapsible **Revision History**.
  - **Two-step Void (`FR-REV-05` / `D20`):** `void_bill` (`POST /bills/{id}/void`) requiring confirmation checkbox + reason, recording a `BillRevision` snapshot + `bill.void` audit entry, never hard-deleting, releasing business keys for replacement bills, and adding `Void` status filter in Bill Register.
  - **Duplicate Confirm Override & Retry-Safe Confirm (`FR-CAP-04` / `PRD 4.2`):** `confirm_bill` recovers cleanly on concurrent `request_id` retries, blocks matching `(supplier_id, bill_no_normalised, bill_date)` (`409` preserving typed values), and offers **Confirm as Different Bill** override (`is_duplicate_override=True` + mandatory audited reason).
  - **Server-side Page Rotate & Page Reorder (`FR-CAP-02` / `FR-CAP-03`):** `rotate_bill_document` (`POST /bills/{id}/pages/{doc_id}/rotate`) keeps original bytes & SHA-256 unchanged while storing rotated previews (`previews/`) and full-resolution derived PNGs (`derived/` via `FileStorage.save_derived`), and OCR (`engine.py` + `worker.py`) honors saved `Document.rotation_deg`. `reorder_bill_documents` and `move_bill_document` (`POST /bills/{id}/pages/{doc_id}/move`) allow moving pages cleanly.
  - **Browser Upload Retry Queue (`FR-CAP-09`):** `IndexedDB` queue (`pharmabill_upload_queue` in `app.js`) preserves un-uploaded camera/file uploads if Wi-Fi drops, auto-retries on reconnect, and works with `x-pharmabill-ajax` JSON upload responses on `/bills/new` and `/bills/{id}/pages`.
  - **Viewer Pinch-Zoom & PC Shortcuts (`FR-REV-02` / `FR-REV-07`):** two-finger pinch-zoom + double-tap zoom in `#viewer-canvas`, `Ctrl+Enter` confirm/save shortcut, and `Alt+R` image rotate shortcut.
  - **Supplier YAML Rule Loader (`FR-OCR-07`):** dynamic `load_rules(Settings.rules_dir)` per OCR job in `worker.py`, literal special-char label escaping + `+25.0` supplier rule score boost in `parser.py`, plus `exclude_total_labels`, `min_total_y`, and `supplier_name_override` YAML fields.
  - **Start-Page Monthly Totals (`FR-VIEW-07` / `D29`):** `Confirmed this month` and `Billed this month` (`₹`) cards on Start page (`start.html`, `DashboardSummary`).
  - **One-Place Start / Stop / Control Menu:** Added `app/core/ctl.py` (`start`, `stop`, `restart`, `status` with `data/pharmabill.pid` + `data/pharmabill.log`), double-clickable `Start-PharmaBill.bat` interactive menu, unified `run.bat` & `run.ps1` commands, and desktop **PC Start / Stop Menu & Commands** reference card on Start page (`start.html`, `locales/en.json`).
- Inline **Edit selected supplier** (`update_supplier` in `app/ledger/supplier_service.py`, `POST /bills/{bill_id}/suppliers/inline-edit` in `app/web/routes_bills.py`, `bill_review.html`, `app.js`, `app.css`, `locales/en.json`) to fix supplier name, GSTIN, phone, and credit days directly from the Review screen with optimistic `version` bump and `supplier.update` audit log, completing Slice 1A (`PRD FR-REV-08`).

### Changed
- Replaced `pymupdf==1.27.2.3` with `pypdfium2==5.15.2` across `pyproject.toml`, `app/capture/image_ops.py` (`render_pdf_previews_png`), `app/ocr/engine.py` (`_extract_pdf_word_spans`, `extract_file`), `tests/unit/test_capture.py`, and `tests/golden/generate_golden.py` because Windows Application Control blocked `pymupdf\_mupdf.pyd` (documented in `docs/adr/0003-replace-pymupdf-with-pypdfium2.md`, `docs/setup-windows.md`, `README.md`, `app/capture/README.md`, `app/ocr/README.md`, `app/core/README.md`, `app/ledger/README.md`, `app/web/README.md`, `app/ocr/rules/README.md`, and `tests/golden/README.md`).
- Consolidated `PRD.md` to **v1.4** (`D1`–`D35`, `FR-CAP-01`–`21`, `FR-OCR-01`–`15`, `FR-LINE-01`, `FR-PRC-01`–`12`, Appendices A–C), merged the 19 `IMG_20261203_*` photos back into git-ignored `sample/` and removed `holdout/` per owner decision (`D28`), and added `app/ocr/prefill.py` (`python -m app.ocr.prefill --folder <dir>`).

## [0.1.0-alpha.4] - 2026-12-02

### Changed
- Streamlined Add Bill (`app/web/routes_bills.py`, `app/web/templates/bill_new.html`, `locales/en.json`) into a 1-step flow:
  - Camera snaps and single-file uploads now queue OCR immediately and open Review (`/bills/{id}`) directly, skipping the extra `Bill Pages Ready` staging screen.
  - Multi-file uploads offer a choice between **Each file is a separate bill** (default: creates separate drafts, queues OCR for all of them, and opens `/drafts?queued=N`) and **Combine files into one multi-page bill** (`upload_mode=single_bill`).
  - `+ Add Page` inside Review now automatically queues OCR for the added pages.
  - Enhanced `/drafts` (`drafts.html`, `app.js`) to update badge state/color, supplier name, bill number, and total live every 1.2s while batch OCR jobs finish.
  - Added `is_mobile_request()` in `app/web/deps.py` so desktop browsers hide the phone-only `capture="environment"` button (which opens Windows folders) and auto-submit directly on `Choose Photo / PDF & Start OCR`.
  - Added live business-key duplicate warning (`biz_dup_url`, `biz_dup_message` -> `#biz-dup-banner`) to `/bills/{bill_id}/ocr-data`, `bill_review.html`, and `app.js` so duplicate bills from different photo files warn immediately when OCR completes.
  - Displayed **App Version** (`0.1.0-alpha.4` in `app/core/config.py`) and **Server Started** local timestamp (`app/main.py` + `routes_home.py` + `start.html`) on the Start page, updated `PRD.md` (`D19`, `5.1`, `6.1`, `6.2`, `FR-CAP-01`, `FR-CAP-02`) for the 1-step capture flow, and added the mandatory server-restart step to `docs/setup-windows.md`.

## [0.1.0-alpha.3] - 2026-12-02

### Fixed
- Added `[hidden] { display: none !important; }` in `app/web/static/css/app.css` so `.ocr-apply-box` (`display: flex`) stays hidden while OCR runs and only appears when OCR conflicts with user-edited fields.
- Expanded `/bills/{bill_id}/ocr-data` (`app/web/routes_bills.py`) and Review polling (`app/web/static/js/app.js` + `bill_review.html`) to update all untouched sections live on OCR completion (~1.2s polling): header fields, low-confidence highlights, total-mismatch warnings, `More header details` (`OCR GSTIN` + open state), `Expand line items (N)` cards, and `Raw OCR Text`.
- Added mtime-based static asset versioning (`?v={{ static_version }}` in `app/web/deps.py` + `base.html`) so browsers immediately pick up CSS/JS updates.
- Added background `warmup_ocr_engine()` on OCR worker startup (`app/ocr/engine.py`, `app/ocr/worker.py`) to eliminate the ~1.2s cold ONNX model load from the first bill.

## [0.1.0-alpha.2] - 2026-12-02

### Added
- Migration `20261202_0002`: `bills.ocr_draft_json` column (`FR-OCR-10`) to preserve original OCR extraction values alongside confirmed bill values for real-use accuracy measurement.
- Persistent single-thread FIFO background OCR worker (`app/ocr/worker.py`) with startup re-queue of interrupted jobs and multi-page aggregation.
- Slice 1A web flows (`app/web/routes_bills.py`, templates, `app.js`, `app.css`):
  - Add Bill screen (phone camera capture, JPG/PNG/WEBP/PDF upload, manual entry).
  - Multi-page staging screen (page previews, add/delete page with re-numbering, SHA-256 duplicate warnings, Save & Read Bill).
  - Drafts list with live 3s OCR status polling.
  - Review & Confirm screen (desktop side-by-side / mobile 360px stacked layout, zoom/rotate image viewer, 4 required fields first, inline Add Supplier, More header details, Expand line items cards with `MM/YY` expiry, low-confidence highlights, total-mismatch badge, non-destructive 3s OCR polling, Re-run OCR, Apply Extracted Fields, retry-safe Confirm).
  - Reopen as Draft button (`FR-REV-12`) on confirmed bills with audit trail.
  - Simple Bill Register with search (bill no, supplier, GSTIN, paper file no), status filter, and preview links.
- Updated `PRD.md` (`Section 3 wins` rule, `FR-REV-12 [1A]`, `FR-OCR-10 [1B]`, `FR-LED-* [2]`, `FR-EXP-* [3]`) and `docs/adr/0001-tech-stack-and-dependencies.md` (Python 3.14.4 deviation + Windows Application Control pins).
- One-page shop PC setup checklist in `docs/setup-windows.md`, optional port argument in `run.bat run [port]`, and `disable_existing_loggers=False` in `migrations/env.py` so Uvicorn startup & LAN logs remain visible.

## [0.1.0-alpha.1] - 2026-12-01

### Added
- Initial project skeleton (`pyproject.toml`, `Makefile`, `run.ps1`, `run.bat`, `.gitignore`, `.env.example`, `AGENTS.md`, `README.md`, `TIMELINE.md`).
- Architectural Decision Records in `docs/adr/` documenting stack, dependency choices, and Windows wheel compatibility pins (`opencv-python-headless==4.11.0.86`, `pymupdf==1.27.2.3`).
- Phase 0 core infrastructure (`app/core/`): configuration, SQLite WAL engine, ULIDs, `locales/en.json` i18n loader, SHA-256 file storage interface, and immutable audit log service.
- Slice 1A SQLite schema and initial Alembic migration (`20261201_0001`: `staff`, `settings`, `audit_logs`, `suppliers`, `documents`, `ocr_jobs`, `bills`, `bill_revisions`, `bill_lines`).
- Phase 0 staff bootstrap/picker and mobile-friendly Start page with shop LAN IP and QR code (`/qr.png`, `/health`, `/bootstrap`, `/staff/pick`).
- Capture validation & storage service (`app/capture/`): magic-byte validation (JPG, PNG, WEBP, PDF; explicit HEIC notice), SHA-256 duplicate check, and PNG preview rendering.
- OCR pipeline (`app/ocr/`): `OcrEngine` interface, PyMuPDF embedded text + rasterization, OpenCV EXIF + 90°/180°/270° orientation detection + deskew + contrast cleanup, RapidOCR primary (+ optional Tesseract fallback), Indian GST invoice parser with Mod-36 GSTIN verification & YAML rule loader, and offline evaluation CLI (`app/ocr/eval.py`).
- Synthetic golden dataset (`tests/golden/`: 6 multi-orientation/multi-format bills + `expected.csv`) and automated unit/integration test suite.
