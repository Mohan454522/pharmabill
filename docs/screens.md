# Screens: what each screen shows and does (UI revamp spec)

Scope: every screen is rebuilt; Python services, the data each route passes, and the database stay.
Look and components (colours, type, spacing, dialog, chips, tab bar) live in `docs/design.md`.
This file says **what** is on each screen, **in what order**, and **what goes away**.
Roles: **Owner** and **Staff**. `is_owner` is in every template context. Owner-only controls are
not rendered for staff (the server also blocks them: `OWNER_PATH_RE` in `routes_settings.py`).
"PIN" below means: the server may send the person to `/unlock` first (owner actions once a PIN is set;
staff money entries only while the owner's switch is ON). Screens never ask for the PIN themselves.

Menu (phone: bottom tab bar; PC: left rail): **Home, Bills, Suppliers, Payments, Bank** + a raised
**+ Add bill** button. Settings is in the person menu (top right: name, "Switch person", Settings for owner).

---

## 0. Cross-cutting rules (every package follows these)

**Money.** Display as `₹1,84,200.00`: rupee sign, Indian grouping (last 3 digits, then pairs), always 2
decimals, minus as `−₹500.00`. Numbers right-aligned with tabular figures. Missing value shows `–`;
zero shows `₹0.00` only in totals. Inputs stay plain (`1842.50`, `inputmode="decimal"`, no ₹ in the box,
label says "Amount (₹)"); `to_paise` already strips commas and ₹ so pasted grouped text works.
`fmt_rupees(grouped=True)` today gives Western grouping (`184,200.00`, Python `{:,}`), and templates call
`format_minor` which is ungrouped. **Needed (shell, before packages):** an `indian` grouping in
`app/core/money.py::fmt_rupees` and one Jinja global `rupees(minor)` → `₹1,84,200.00` (or `–` for None).
Keep `format_minor` only for `value=""` of inputs. PDF (`pdf_export.fmt_rs_pdf`) switches to the same grouping.

**Dates.** Show `19 Dec 2026`; in lists of this year `19 Dec`; timestamps `19 Dec, 4:05 pm` (local time,
never the raw ISO `2026-12-19T10:35:00` seen today in revisions and "confirmed at"). Inputs stay
`type="date"` (ISO). Expiry stays `MM/YY` via `format_expiry`. **Needed (shell):** Jinja filters
`dmy(iso_date)` and `dmy_time(iso_ts)`.

**Status chips (one label map, locale group `status`).** Bill: To check (draft), Unpaid, Part paid,
Paid, Overdue, Void, Discarded (void without `confirmed_at`). Payment / credit note / bank entry:
Void. Today templates print `computed_status | replace('_',' ')`: replace with the map.

**Confirm dialog (one component).** Every destructive or owner action opens one `<dialog>`: title,
one sentence of consequence, a **Reason** box when the service needs one (all voids, edit, reopen,
duplicate override), Cancel + the action button (danger style for void/discard). Replaces: the
per-row inline reason textboxes (payments, credit notes, bank), the void checkbox + reason `<details>`
on bills, the reopen `<details>`, and `window.confirm` (`data-confirm`). Dialog posts the same
form fields the routes read today (`reason`, `expected_version`, `supplier_id`, `account_id`).

**Export.** One "Export" menu button per list (top right of the list header), items only where a
route exists: **PDF** (new tab), **CSV** (download), **Print** (`window.print`, print CSS hides
chrome and filters). Remove the 2-3 separate buttons each page has now.

**Filters.** Search box + the 1-2 most used filters visible; everything else behind "More filters"
(sheet on phone, inline row on PC). Period chips use the existing `_period.html` macro (keeps
`preset`/`period`/`date_from`/`date_to` semantics). Show a "Clear" chip only when a filter is active.

**Lists.** One markup for phone and PC: table on PC, card rows on phone (`.cards-on-phone` idea).
The whole row is the link (no separate "View" button). Totals sit above the list, not as footers
that scroll away.

**States.** Empty: one sentence + the single action that fixes it. Loading: only where something is
async (OCR, live search, upload queue, submit "one press" busy state, already in `app.js`). Error:
one alert at top in plain words; field errors next to the field. 409 version conflict: "Someone
changed this on another phone. Reload to see it." + Reload button (forms keep typed values where the
route already re-renders them).

**Text.** All UI text in `locales/en.json`. Many templates hard-code English today
(`suppliers.html`, `payment_form.html`, `bank.html`, `report_page.html`, `supplier_statement.html`,
`credit_note_form.html`, revisions block): move to the package's locale group while rebuilding.

**Remove from the shell:** the version pill + release-notes hover card on every page (moves to
Settings, owner); footer "No login: anyone on this Wi-Fi can open PharmaBill" (wrong since the PIN;
drop the footer); the "Add bill" button inside the review header (the menu has it, AGENTS rule 3).

---

## 1. Home

**Purpose:** what needs doing today, at a glance. **Who:** everyone.
**Shows (priority):**
1. Action tiles: **Bills to check** (`summary.drafts_waiting`, → `/drafts`), **Pending to suppliers**
   (`summary.total_pending_minor`, → `/suppliers`) with **overdue** under it, **Bank balance** of the
   default account (`default_bank_summary`, → `/bank`; "No bank account yet" if none),
   **Confirmed today** (`summary.confirmed_today`, → `/bills?preset=today&date_field=confirmed&status_filter=confirmed`).
2. This month: Billed (count, ₹, taxable + GST small), Paid (count, ₹, cash vs bank small), Credit notes
   (count, ₹); each links to the filtered list (links exist today). Export menu: PDF (`/reports/export.pdf?report=summary&preset=month`).
3. Backup line: "Last copy 19 Dec, 9:00 pm" + "Back up now" (POST `/backup`). Shown as a warning card
   only when no backup in the last 2 days or `backup_second_place` is false; otherwise one muted line.
4. Owner only, when no PIN is set: a nudge card "Set an owner PIN" → `/settings`.
**Phone vs PC:** tiles 2×2 on phone, 4 across on PC.
**Actions:** none besides the tiles (+ Add bill is the menu button).
**States:** banner `backup_done`/`backup_failed` as a toast.
**Today:** `GET /` `routes_home.start_page` → `start.html`. Context: `summary`, `month`, `default_bank_summary`, `last_backup`, `backup_second_place`, `banner`.
**Remove/merge:** nothing removed; QR/LAN info already lives in Settings.
**Backend needed:** `overdue_minor` (from `build_dues_aging_report(db, status_filter="all")["totals"]["overdue_minor"]`); `pin_set` (owner nudge).

---

## 2. Bills

Bills top tabs (all five are one menu item; keep `_bills_tabs.html` idea, To check shows its count):
**To check · All bills · Medicines · Batch search · GST register**.

### 2.1 Add bill
**Purpose:** get bill photos/PDFs in fast; reading happens in the background. **Who:** everyone.
**Shows:** two big actions: **Take photo** (camera, `capture="environment"`) and **Choose files**
(images/PDF, multiple). On PC (`@media (pointer:fine)`) Choose files is primary and the area is a drop
zone. Below: "These pages are one bill" switch (`one_bill`), "Paper file no." (optional, `paper_file_no`),
"Stay here for the next photo" switch (kept on this device). Session box: "3 sent, 1 sending" + "Check bills" → `/drafts`.
Offline queue banner: "2 photos waiting to send" + Send now / Clear.
**Actions:** pick photo/files (auto-submits through the IndexedDB queue); secondary link "Type a bill without a photo" (POST `/bills/manual`).
**States:** upload error alert (`error`); queue banner while offline; skipped "same photo" count returned by the JSON.
**Today:** `GET/POST /bills/new` → `bill_new.html`; `POST /bills/manual`; JSON reply `{redirect_url, created, skipped, errors}`. JS §1 upload queue.
**Remove/merge:** helper paragraph `capture.upload_help` becomes one hint line; noscript button stays.
**Backend needed:** none.

### 2.2 To check (drafts)
**Purpose:** the work queue of bills read by OCR and waiting for a person. **Who:** everyone.
**Shows (per card):** first-page thumbnail (or "Typed" chip), supplier (or "Supplier not found"), bill no,
total, reading chip (Waiting / Reading 2 of 3 / Read / Could not read), pages count, warnings:
"Already entered" (link to that bill), "Same photo as another bill". Banners from query
(`queued`, `skipped`, `discarded`, `failed`) as one toast.
**Actions:** **Start checking** (→ `first_to_check`, primary, sticky on phone); tap a card to open it;
card menu: Discard (dialog).
**States:** empty "Nothing to check. Add a bill." + Add bill; live updates via `/drafts/poll` (keep JS §6).
**Today:** `GET /drafts` → `drafts.html`; `GET /drafts/poll`; `POST /bills/{id}/discard`. Context: `draft_cards[]`, `banners`, `first_to_check`, `any_running`.
**Remove/merge:** "Open" button per card (the card is the link); `window.confirm` → dialog.
**Backend needed:** none.

### 2.3 Check a bill (draft review)
**Purpose:** compare the photo with what was read, fix, confirm. The most used screen. **Who:** everyone.
**Layout:** PC: photo left (≈55%), form right, both full height. Phone: photo on top at ~40% height
(tap to expand full screen with pinch-zoom), form below, **action bar fixed at the bottom**.
**Photo viewer:** page chips 1..n, zoom −/fit/+, rotate view. Draft-only "Page ⋯" menu: Add page
(`POST /bills/{id}/pages`), Rotate and save (`.../rotate`), Move left/right (`.../move`, only if >1 page),
Read again (`POST /bills/{id}/rerun-ocr`), Delete page (dialog, `.../delete`).
**Status strip above the form (one place for all warnings, in this order):**
reading progress (`ocr_status`, polled), "New reading ready: Use it" (POST `/bills/{id}/apply-ocr`),
"Already entered as bill X" / same supplier+no+date (`biz_dup`/`entered_as`), "Same photo as bill X"
(`hash_dups`), "Lines add up to ₹X less than total" (`total_mismatch`).
**Form (priority):**
1. **Supplier**: searchable picker (same combobox as Pay form) with "+ New supplier" in its menu; low-
   confidence badge from `field_confidences`. "Edit supplier" link: owner only (see backend).
2. **Bill no**, **Bill date**, **Total (₹)**: each with a low-confidence badge under 80%.
3. "More details" (collapsed unless filled): Taxable, GST, Discount, Round off, Subtotal, Due date,
   Received date, Paper file no., GSTIN read from bill (valid/invalid).
4. **Medicines (n)**: lines table (`_lines_table.html`, editable): medicine, batch, expiry MM/YY, MRP,
   rate, qty; 2 empty rows to add. Phone: each line a compact card with 2 rows of inputs.
5. "Text read from the bill" (collapsed, `ocr_raw_text`).
**Actions (bottom bar):** **Confirm** (primary, Ctrl+Enter), Save draft, ⋯ Discard (dialog,
`/discard?then=next`). Header: "Next bill (n left)" (`next_draft_id`, `drafts_waiting`).
After confirm the route already jumps to the next draft with banner `next` + "View previous" link (`prev_bill_id`).
**Duplicate on confirm (409, `duplicate_error_bill_id`):** dialog "This looks like bill X already entered"
with link, "It is a different bill" + Reason → resubmits with `is_duplicate_override=1` + `duplicate_override_reason`.
**New / edit supplier:** a sheet (phone) / side panel (PC) with Name, GSTIN, Phone, Credit days; AJAX to
`/bills/{id}/suppliers/inline` and `/inline-edit` (keep JS §4 behaviour: typed bill fields survive).
**States:** reading (fields fill in live, never overwriting touched fields: JS §3/§5); failed reading →
"Could not read. Type it, or Read again."; save/confirm errors at top with typed values kept.
**Today:** `GET /bills/{id}` → `bill_review.html` (draft branch). POST `/save`, `/confirm`; JSON `/ocr-status`, `/ocr-data`.
Context: `bill`, `form_values`, `suppliers`, `current_supplier`, `pages_view`, `active_docs`, `lines`, `ocr_draft`,
`field_confidences`, `ocr_status`, `hash_dups`, `biz_dup`, `entered_as`, `total_mismatch(_diff)`, `request_id`,
`error`, `banner`, `next_draft_id`, `drafts_waiting`, `prev_bill_id`, `moved_warning`.
**Remove/merge:** "Add bill" header button (menu has it); the shortcuts hint (PC tooltip on Confirm instead);
inline duplicate-override box → dialog; the 5 loose page-tool buttons under the photo become one Page
menu (JS already retargets them to the page on screen: keep `updatePageActionForm`).
**Backend needed:** route regex so `POST /bills/{id}/suppliers/inline-edit` is owner-only like `/suppliers/{id}/edit` (staff can still add a new supplier inline).

### 2.4 Confirmed bill (view; owner: edit / void / reopen / history)
**Purpose:** see a confirmed bill and its payment state; owner corrections keep history. **Who:** view everyone; changes owner.
**Shows (priority):** header: supplier, bill no, date, **total**, status chip, "Paid ₹X · Pending ₹Y"
(`settlement`), confirmed by/at (`confirmed_staff_name`, `bill.confirmed_at`). Photo viewer (view only).
Details list (taxable, GST, round off, file no). Medicines (read-only; batch links to Batch search).
**History (n)** collapsed: per revision "19 Dec, 4:05 pm · Ravi · Reason", before-values (`revisions`).
**Actions:** **Pay this bill** (primary, only if pending > 0 → `/payments/new?supplier_id=&bill_id=`).
Owner "⋯" menu: **Edit** (→ `?edit=1`), **Reopen as draft** (dialog + reason → `/reopen`), **Void** (danger
dialog + reason → `/void`, sends `expected_version`).
**Edit mode (owner):** same form as 2.3 with heading "Edit confirmed bill"; bottom bar Cancel / **Save changes**;
Save opens dialog asking the Reason (`reason`). Page tools hidden.
**Void / discarded:** banner "Voided on … · reason" or "Discarded draft"; no actions.
**Today:** same route/template (`bill.status` branches, `edit_mode`), POST `/edit`, `/void`, `/reopen`.
**Remove/merge:** void checkbox + `<details>`, reopen `<details>` → dialogs; "v{{ bill.version }}" text (internal).
**Backend needed:** none.

### 2.5 All bills (register)
**Purpose:** find any bill; see billed/paid/pending for a filter. **Who:** everyone.
**Shows:** search (bill no, supplier, file no), Supplier, Status (All, Unpaid, Part paid, Paid, Overdue,
Confirmed, To check, Void), period chips. More filters: date means (entered / bill / confirmed), min/max
total, paper file no, group by (none/date/supplier/month), sort. Totals line: "42 bills · Billed ₹… · Paid ₹… ·
Pending ₹…" (+ "3 drafts not counted"). Group summary table when grouped. Rows: supplier, bill no, bill
date, total, pending, status chip, "Already entered" warning; PC adds entered date, file no, paid.
**Actions:** row → bill. Export: PDF (`pdf_url`), Print.
**States:** empty "No bills match. Clear filters."; `filter_error` alert.
**Today:** `GET /bills` → `bill_register.html`; `GET /bills/pdf`. Context: `entries`, `totals`, `groups`, filter echo values, `pdf_url`, `has_active_filters`, `filter_error`, `suppliers`.
**Remove/merge:** thumbnail inside the View button and the View button itself; inline `style="width:90px"`.
**Backend needed:** none.

### 2.6 Medicines
**Purpose:** "which medicines do we buy, from whom, at what MRP/rate" from confirmed bills (no new table). **Who:** everyone.
**Shows:** search; count; rows: medicine name, latest MRP (+ "was ₹X" when MRP changed), latest rate,
suppliers, bills count. Expand a row: purchases (supplier, bill no + date, batch, expiry, MRP, rate, qty).
**Actions:** row expand; bill link; "See batches" → `/batch-search?mode=medicine&q=<name>`.
**States:** empty with query "No medicine matches …"; without query and no bills: "Medicines appear after bills are confirmed."
**Today:** `GET /medicines` → `medicines.html`. Context: `query`, `medicines[]` (`name`, `mrp_minor`, `previous_mrp_minor`, `rate_minor`, `supplier_names`, `bill_count`, `purchases[]`).
**Remove/merge:** none. **Backend needed:** none (live search like Batch search is optional; skip).

### 2.7 Batch search
**Purpose:** "which bill had batch X / medicine Y" (recalls, expiry, supplier disputes). **Who:** everyone.
**Shows:** segmented **Both / Medicine / Batch** (`mode`), search box (autofocus); results refresh while
typing (`partial=1`, JS section kept). Rows: batch (exact match highlighted), medicine, expiry, MRP, rate,
qty, supplier, bill no + date (+ "To check" chip for drafts). Phone: card per line.
**States:** "No match for X" + "Found N with Both" shortcut (`found_in_both`).
**Today:** `GET /batch-search` → `batch_search.html` + `_batch_results.html`. Context: `query`, `mode`, `modes`, `results`, `found_in_both`.
**Remove/merge:** subtitle link to Medicines (it is the neighbouring tab). **Backend needed:** none.

### 2.8 GST register
**Purpose:** purchase register for the accountant: confirmed bills by invoice date. **Who:** everyone.
**Shows:** period chips (default this month), supplier, search; more: group by (supplier/date/month), sort.
Totals: bills, taxable, GST, total. Rows: bill date, supplier, GSTIN, bill no, taxable, GST, total.
**Actions:** row → bill. Export: PDF, CSV, Print (`/reports/export.*?report=bills&…`, `export_qs`).
**Today:** `GET /gst` → `report_page.html` (report `bills`). Context: `data.entries`, `data.totals`, `data.groups`, `params`, `filters_desc`, `export_qs`, `suppliers`.
**Remove/merge:** pay-status filter (unpaid/paid/void), Pending and Status columns and the "Pending left"
card: payment state is All bills' job, not a GST register's. Becomes its own template `gst.html`.
**Backend needed:** none.

---

## 3. Suppliers

Top tabs: **All suppliers · Dues by age**. (Dues today hides behind a subtitle link.)

### 3.1 All suppliers
**Purpose:** everyone we owe, in one table; open one for its ledger. **Who:** everyone.
**Shows:** search (name, GSTIN, aliases; instant, client-side, keep `data-supplier-search`), sort chips
(Pending high-low default, Overdue, Name). Totals: pending, overdue. Rows: **name**, **pending** (warn colour
if > 0), overdue, bills (unpaid n); PC adds billed and paid.
**Actions:** **+ Supplier** (sheet: name, GSTIN, phone, credit days, email, drug licence no, payee aliases,
address, notes; owner also opening balance + date). Row → ledger.
**States:** empty "No suppliers yet. They are added while checking bills, or here."; `error`/`banner` toasts.
**Today:** `GET /suppliers` (no `supplier_id`) → `suppliers.html`; `POST /suppliers`. Context: `summaries[]`, `overdue_by_id`, `aliases_by_supplier_id`, `default_opening_date`, `banner`, `error`.
**Remove/merge:** the always-present add form `<details>` → sheet.
**Backend needed:** `POST /suppliers` must ignore `opening_balance_*` unless `staff.is_owner` (opening balances are owner-only by decision; today any staff can set one).

### 3.2 Supplier ledger (one supplier)
**Purpose:** what we owe this supplier and why; pay from here. **Who:** everyone; owner changes.
**Shows:** back to All suppliers; name, GSTIN, phone, credit days, DL no, aliases (one muted line).
Figures: **Pending** (large), then Opening, Billed, Paid, Credit notes, Advance (on account). Advance note
"₹X advance not used yet" + owner **Use advance on bills** (POST `/apply-credit`, only if `has_open_items`).
Inner tabs: **Bills** (date, bill no, due date, total, paid, pending, status; unpaid first) · **Payments**
(date, mode + bank, reference, amount, adjustment, "went to" bill chips from `alloc_labels`, proof link,
Void chip + reason) · **Credit notes** (date, type, number, amount, went to, status).
**Actions:** **Pay** (primary → `/payments/new?supplier_id=`), **+ Credit note** (→ `/suppliers/{id}/credit-notes/new`),
**Statement** (→ `/statement`). Row actions: bill → open; per-bill **Pay** if pending. Owner "⋯": Edit
supplier (sheet → `/suppliers/{id}/edit`, with `expected_version`); per payment: Change split
(→ `/payments/{id}/edit`), Void (dialog); per credit note: Void (dialog, sends `supplier_id`).
**States:** empty tab texts ("No bills yet", "No payments yet", "No credit notes yet"); banners
(`payment_saved`, `split_saved`, `cn_saved`, `moved_opening`…) as toast.
**Today:** `GET /suppliers?supplier_id=X` → `suppliers.html` (selected branch). Context: `selected` (summary), `selected_aliases_csv`, `has_open_items`, `bills_rows`, `payments_rows`, `credit_notes_rows`, `bank_name_by_id`, `banner`, `error`.
**Remove/merge:** the sidebar list of all suppliers next to the ledger (duplicates 3.1; on a phone it
pushes the ledger below the whole list); inline void reason textboxes → dialog. Split into its own
template `supplier_detail.html` (route picks the template by `selected`).
**Backend needed:** none.

### 3.3 Statement
**Purpose:** a printable running-balance statement to send to or check with the supplier. **Who:** everyone.
**Shows:** supplier name, GSTIN, phone; period (from/to; add the period chips); table: date, entry
(+details), reference, billed (+), paid/credit (−), balance; first row opening, footer totals + closing.
**Actions:** Export: PDF (`/statement.pdf?date_from=&date_to=`), Print. Back to ledger.
**Today:** `GET /suppliers/{id}/statement` → `supplier_statement.html`. Context: `statement`, `date_from`, `date_to`, `error`.
**Remove/merge:** "Filter" button (period chips submit). **Backend needed:** none.

### 3.4 Credit note / expiry return form
**Purpose:** record a credit note or expiry return that lowers what we owe. **Who:** everyone (PIN if switch ON).
**Shows:** supplier (fixed), Type (Credit note / Expiry return, segmented), Date, Number, **Amount (₹)**, Reason.
"Use it for": **Oldest bills first** (default) / **Keep as advance** / **Pick bills** → table of open items
(opening balance row + bills: no, date, pending, apply ₹). Live line "₹X to bills, ₹Y kept as advance".
**Actions:** **Save credit note** (primary); Cancel → ledger.
**States:** `error` alert from redirect; empty open items → only first two choices shown.
**Today:** `GET/POST /suppliers/{id}/credit-notes(/new)` → `credit_note_form.html`. Context: `supplier`, `opening_pending`, `open_bills`, `default_date`, `request_id`, `error`.
**Remove/merge:** none; all text to locales. **Backend needed:** none.

### 3.5 Dues by age
**Purpose:** who to pay first. **Who:** everyone.
**Shows:** filter Open / Overdue only / All; min ₹; search; sort (highest dues, most overdue, earliest due, A-Z).
Totals: suppliers with dues, open bills, **overdue now**, net dues (advance small). Table per supplier:
not yet due (+opening), 1-15 days, 16-30, 31+ overdue, advance, **net dues**. Second list: open bills
(supplier, bill no, bill date, due date, days overdue, total, pending). Phone: supplier cards with a small
4-segment bar instead of 5 money columns.
**Actions:** row Pay (→ `/payments/new?supplier_id=` / `&bill_id=`). Export: PDF, CSV, Print.
**Today:** `GET /dues` → `report_page.html` (report `dues`). Context: `data.rows`, `data.open_bill_rows`, `data.totals`, `params`, `export_qs`, `suppliers`.
**Remove/merge:** the "All suppliers" option of the filter (that is tab 3.1). Own template `dues.html`.
**Backend needed:** none.

---

## 4. Payments

### 4.1 Payments and credit notes (list)
**Purpose:** everything paid out, by any filter, and the place to start a payment. **Who:** everyone.
**Shows:** tabs **Payments · Credit notes**. Period chips (default this month), supplier, search; more:
mode, bank (incl. "Cash only"), min amount, group by (supplier/mode/bank/date/month), sort.
Totals (payments): count, **paid out** (cash ₹ · bank/UPI ₹), adjustments, net settled. Rows: date,
supplier (link to ledger), mode + bank, ref/UTR, amount, adj, bills paid (`bill_summary`), proof icon.
Credit notes tab totals: count, credit notes ₹, expiry returns ₹, total; rows: date, supplier, type, number, reason, amount, status.
**Actions:** **+ Pay a supplier** (primary → `/payments/new`); on credit notes tab **+ Credit note**
(small supplier-picker dialog → `/suppliers/{id}/credit-notes/new`). Row "⋯" (owner): Change split
(→ `/payments/{id}/edit`), Void payment (dialog), Void credit note (dialog). Proof icon opens
`/documents/{document_id}/preview?page=1`. Export: PDF, CSV, Print.
**States:** empty "No payments in this period."; `error` alert.
**Today:** `GET /payments` → `report_page.html` (reports `payments`, `credit_notes`). Context: `data.rows` (`payment`, `supplier`, `bank_name`, `adjustment_minor`, `effective_settled_minor`, `bill_summary`; credit notes `credit_note`, `supplier`), `data.totals`, `data.groups`, `params`, `export_qs`, `tab_base_qs`, `suppliers`, `modes`, `bank_accounts`.
**Remove/merge:** nothing lost; gains row actions that today exist only inside one supplier's ledger.
Own template `payments_list.html`.
**Backend needed:** void payment / void credit note / save split redirect to a safe `next` (e.g. back to
`/payments?...`) instead of always the supplier ledger; reuse `_safe_next` from `routes_settings.py`.

### 4.2 Pay a supplier
**Purpose:** record one payment and which bills it settles, fastest from a GPay/cheque photo. **Who:** everyone (PIN if switch ON).
**Shows (order):**
1. **Start from a photo** (optional): one file input "GPay / cheque photo" → POST `/payments/new-from-proof`
   (sends `fallback_supplier_id`, `bill_id`). After reading: thumbnail + "Read: ₹X, 19 Dec, UTR …, payee
   'Rajendran'"; fields below prefilled; `banner`.
2. **Supplier**: searchable combobox (name, aliases, GSTIN; shows pending) → loads open items live from
   `/api/suppliers/{id}/open-items`. Under it: "Pending ₹X · Advance ₹Y".
3. **Amount (₹)**, **Date**, **Mode** (from `modes`), **Bank account** (hidden when mode is Cash; "Don't take
   from bank" option kept), **Reference / UTR / cheque no**.
4. "Discount or extra" (collapsed): **Adjustment** (−200 discount / +50 extra) with one-line explanation; Notes.
5. Payee alias offer (only when `detected_payee` and `suggest_alias`): "Remember 'Rajendran' as this supplier" switch.
6. **Which bills**: Oldest first (default) / Pick bills; "Latest bill" quick pick (`latest_bill_id`);
   table: opening balance row + open bills (bill no, date, due, pending, apply ₹, "Pay full"). Live summary:
   "₹X to 3 bills · ₹Y kept as advance" (`pay-on-account-preview`).
**Actions:** **Save payment** (primary, sticky bottom). Cancel → back.
**States:** no supplier yet → bills area says "Choose a supplier to see bills"; supplier with nothing open →
"Nothing pending; the whole amount is kept as advance"; proof unreadable → `error` alert, form still usable.
**Today:** `GET/POST /payments/new`, `POST /payments/new-from-proof` → `payment_form.html`; JS §7. Context: see `_build_payment_form_context` (`supplier`, `supplier_picker_items`, `summary`, `opening_pending`, `open_bills`, `latest_bill_id`, `modes`, `bank_accounts`, `default_*`, `proof_document_id`, `proof_preview_url`, `detected_payee`, `suggest_alias`, `preselect_bill_id`, `request_id`, `error`, `banner`).
**Remove/merge:** the second proof input "Attach proof pic" inside the main form (the photo at step 1 is
both read and attached; `proof_document_id` already carries it); "Back to suppliers" button (back arrow).
Delete legacy duplicate routes `GET/POST /suppliers/{id}/pay` and `POST /suppliers/{id}/pay/read-proof`
(no template uses them; 3 integration tests do: point them at `/payments/new`).
**Backend needed:** none beyond the route deletion.

### 4.3 Change split (owner)
**Purpose:** move an existing payment between bills without re-entering it. **Who:** owner (PIN).
**Shows:** read-only payment facts (date, mode, amount, adjustment, supplier); the same "Which bills" block
with existing amounts filled (`existing_bill_allocs`, `existing_open_alloc`).
**Actions:** **Save split** (POST `/payments/{id}/allocations`, `expected_version`); Cancel.
**Today:** `GET /payments/{id}/edit` → `payment_form.html` (`edit_payment` branch).
**Remove/merge:** the "Editing split for…" info alert becomes the header. **Backend needed:** `next` redirect (4.1).

### 4.4 Void payment (owner)
Not a screen: the confirm dialog (Reason required) from the payments list or ledger, POST
`/payments/{id}/void` with `expected_version`, `reason`. Text: "The bills it paid become unpaid again.
The payment stays in the records as Void."

---

## 5. Bank

### 5.1 Passbook
**Purpose:** the bank balance as the bank sees it: deposits, withdrawals, supplier payments. **Who:** everyone.
**Shows:** account switcher (chips; hidden if one account) with balance; header: account name, bank, last
4 digits; figures: **Balance** (large), Opening, In (+), Out (−). Period chips (today, week, month, last
month, all). Line "Period opening ₹X · Closing ₹Y". Rows: date, what (Deposit / Withdrawal / Adjustment /
Supplier payment + supplier link from `sup_by_tx_id`, notes), reference, in, out, balance (or Void chip),
proof icon.
**Actions:** **+ Bank entry** (primary → 5.2). Owner row "⋯": Void (dialog; not for supplier payments,
which show "From payment" and are voided via the payment). Export: PDF, CSV, Print.
Owner "⋯" in header: **Accounts** (5.3).
**States:** no account: owner sees the setup form inline (5.3 fields); staff see "The owner has not added a
bank account yet." (today staff see an empty two-column layout). Empty period: "No entries in this period."
**Today:** `GET /bank` → `bank.html`. Context: `summaries`, `selected`, `passbook` (`rows[].tx`, `running_minor`, `period_opening_minor`, `closing_minor`), `sup_by_tx_id`, `date_from`, `date_to`, `active_preset`, `default_date`, `request_id`, `slip_prefill`, `banner`, `error`.
**Remove/merge:** the account sidebar (same pattern as suppliers) → chips; entry form always open on the
page → sheet; inline void reason boxes → dialog.
**Backend needed:** none.

### 5.2 Bank entry (deposit / withdrawal / adjustment)
**Purpose:** record cash/cheque deposits, withdrawals, charges/interest, fastest from a slip photo. **Who:** everyone (PIN if switch ON).
**Shows (sheet on phone, panel on PC):** "Start from a slip photo" (one input → POST `/bank/{id}/read-slip`;
then thumbnail + prefilled fields + `banner`). Type: **Deposit / Withdrawal / Adjustment** (segmented);
for Adjustment only: **Add (+) / Take away (−)** (`adj_sign`). Date, **Amount (₹)**, Reference/slip no, Notes.
**Actions:** **Save entry** (POST `/bank/{id}/tx`, `request_id`, `slip_document_id`).
**Remove/merge:** second "Attach slip" file input (photo at the top is both read and attached); the
adjustment-sign select shown for every type.
**Backend needed:** in `read_deposit_slip_route`, `slip_prefill["kind"]` is `"deposit" if … else "deposit"`
(always deposit): drop the expression (deposit default) or map `proof_kind` properly.

### 5.3 Accounts (owner)
**Purpose:** add or correct bank accounts and opening balance; choose the default for payments. **Who:** owner (PIN).
**Shows:** list of accounts (name, bank, last 4, default chip, balance); Add / Edit sheet: account name,
bank name, account no, IFSC, opening balance (₹) + date, "Default for UPI/cheque/transfer payments", notes.
**Actions:** Save (POST `/bank/accounts`, `/bank/accounts/{id}/edit` with `expected_version`).
**Remove/merge:** **the real account number, IFSC and bank name hard-coded as default input values in
`bank.html`** (twice): empty fields with placeholders instead. Duplicate quick-setup form = same sheet.
**Backend needed:** none.

---

## 6. Settings (owner only)
**Purpose:** the few owner switches, people and phone connection. **Who:** owner (PIN once set).
**Sections (one page, cards in this order):**
1. **Shop**: shop name (+hint), credit days for new suppliers; if `zero_credit_suppliers`: "N suppliers have 0
   credit days" + "Give them N days" (POST `/settings/apply-credit-days`).
2. **Owner PIN**: status line (`pin_set`); New PIN + again (4 digits, numeric keypad); Remove PIN (dialog).
   Switch **"Ask PIN for payments, bank entries and credit notes"** (`pin_for_staff_money`); disabled with
   hint "Set a PIN first" when `pin_set` is false (today it shows and does nothing).
3. **People**: list (Owner chip); "Add staff member" (POST `/staff/add`).
4. **Connect a phone**: QR (`/qr.png`), shop Wi-Fi address (`lan_url`), this PC address (`local_url`).
5. **About**: version, what's new (`release_notes`, moved from the header pill), bill reading status
   (`tesseract_found`), server started (`server_started_at`).
**Actions:** **Save settings** (one form for sections 1-2, POST `/settings`, sticky on phone); section 3/4 own buttons.
**States:** `banner` (saved / staff added / credit applied) toast; `error` alert at the field.
**Today:** `GET/POST /settings` → `settings.html`. Context: `shop_name_value`, `credit_days_value`, `pin_set`, `pin_for_staff_money`, `staff_list`, `zero_credit_suppliers`, `lan_url`, `local_url`, `tesseract_found`, `server_started_at`, `release_notes`, `app_version`.
**Remove/merge:** nothing lost. **Gap to flag (not to build without owner approval):** no way to remove or rename a staff member.
**Backend needed:** none.

---

## 7. Who is using this phone

### 7.1 Pick person (`/staff/pick`)
**Purpose:** say who is entering (every record stores it). **Who:** anyone.
**Shows:** shop name; big name tiles (Owner chip on the owner). Tapping a staff name signs in at once.
Tapping the owner (when `pin_set`) slides in a 4-digit PIN pad for that tile only, then submits.
**Actions:** POST `/staff/select` (`staff_id`, `pin`). **States:** `error` (wrong PIN / locked for N seconds) under the PIN pad.
**Today:** `pick_staff.html`. Context: `staff_list`, `pin_set`, `error`.
**Remove/merge:** a PIN box rendered inside every owner form before tapping. **Backend needed:** none.

### 7.2 Owner PIN (`/unlock`)
**Purpose:** owner confirms before an owner action / money entry. **Who:** anyone asked.
**Shows:** "Owner PIN needed", why (`pin.subtitle`, unlock lasts `minutes`), PIN pad (4 dots), Cancel.
After a POST was intercepted the person returns to the page and presses again: say so ("Then press the
button again"). **Today:** `GET/POST /unlock` → `unlock.html`. Context: `next_url`, `minutes`, `error`.
**Remove/merge:** none. **Backend needed:** none.

### 7.3 First setup (`/bootstrap`)
**Purpose:** first run: shop name and owner name. **Who:** first person.
**Shows:** welcome line; Shop name (as printed on supplier bills); Your name (you become the Owner); Start.
After it, Home shows the "Set an owner PIN" nudge (1. Home). **Today:** `bootstrap.html` (`error`, `shop_name_input`, `staff_name_input`).
**Remove/merge:** none. **Backend needed:** none.

### 7.4 Owner only (403)
**Purpose:** staff reached an owner page (old link). **Shows:** "Only the owner can do this." + "Switch
person" (→ `/staff/pick`) + Back. **Today:** `owner_only.html` (from `pin_middleware`). **Backend needed:** none.

---

## 8. Summary of removals and merges (one line each)

- Version pill + release card in header → Settings/About. Footer "No login" notice → removed (untrue with PIN).
- Supplier sidebar list beside the ledger, bank account sidebar → back link / account chips.
- Inline per-row void reason textboxes (payments, credit notes, bank) + void checkbox → one confirm dialog.
- Two file inputs on Pay and on Bank entry → one "start from photo" input that reads and attaches.
- Legacy `/suppliers/{id}/pay` (GET/POST) and `/suppliers/{id}/pay/read-proof` → deleted; `/payments/new` is the one pay route.
- "Add bill" button in review header, "View" buttons in lists, "Open" on draft cards → menu / whole-row links.
- GST register's pay-status filter, Pending/Status columns → removed (All bills covers it).
- Dues: subtitle link → Suppliers tab; its "All suppliers" filter option → removed.
- Hard-coded real bank account number/IFSC defaults in `bank.html` → removed.
- Five loose page-tool buttons under the review photo → one Page menu.
- `report_page.html` (one template, three pages via `if`) → `gst.html`, `payments_list.html`, `dues.html`.
- `suppliers.html` (list + ledger via `if`) → `suppliers_list.html`, `supplier_detail.html`.
- Raw ISO dates/timestamps and `replace('_',' ')` statuses → `dmy` filters and the status label map.

## 9. Backend changes the new screens need (the full list)

Shell (before packages): `fmt_rupees` Indian grouping + `rupees()` Jinja global; `dmy`/`dmy_time` filters;
`get_static_version` covering every static file; Home `overdue_minor` and `pin_set`.
P1: none in Python except tests. P2: none. P3: `next` redirect on void/split/credit-note void; `POST /suppliers`
ignores opening balance for staff; delete legacy pay routes (+ tests); template-name switch for
`suppliers.html` split and `REPORT_PAGES` template per path. P4: add `bills/[^/]+/suppliers/inline-edit` to
`OWNER_PATH_RE`; drop `suppliers/[^/]+/pay` from `STAFF_MONEY_PATH_RE` once P3 deletes the routes;
fix the no-op `slip_prefill["kind"]`.

---

## 10. Rebuild split: 4 parallel packages, no shared files

**Step 0 (shell, the design-system agent, merged first):** `docs/design.md`, `base.html` (tab bar/rail,
person menu, toast, the confirm `<dialog>`, Export menu), new macro file `_ui.html` (`export_menu`,
`confirm_button`, `status_chip`, `empty_state`, `money`), `_period.html`, `start.html` + `routes_home.py`,
`deps.py`, `app/core/money.py`, the shared parts of `app.css` and `app.js`. It also **pre-creates**, in order,
empty marked sections in `app.css` and `app.js` and the empty locale groups below, so each package only
edits between its own markers (non-adjacent hunks merge cleanly). Shell owns locale groups `app`, `nav`,
`ui` (Export, PDF, CSV, Print, Cancel, Save, Reason, Back, More filters, Clear), `status`, `period`, `start`, `errors`.

| Package | Templates (owns, may create/delete) | Python (owns) | `app.js` section | Locale groups |
|---|---|---|---|---|
| **P1 Bill check** (2.1-2.4) | `bill_new.html`, `drafts.html`, `bill_review.html`, `_lines_table.html` | `routes_bills.py` | `// == P1 bills-check ==` (today §1-§6: upload queue, viewer, touched fields, inline supplier, OCR polling, drafts polling) | `capture`, `drafts`, `review`, `lines` |
| **P2 Bill lists** (2.5-2.8) | `bill_register.html`, `medicines.html`, `batch_search.html`, `_batch_results.html`, `_bills_tabs.html`, new `gst.html` | none (needs no route change) | `// == P2 bills-lists ==` (batch live search) | `register`, `medicines`, `batch_search`, `bills_tabs`, new `gst` |
| **P3 Suppliers + Payments** (3.x, 4.x) | `suppliers.html` → `suppliers_list.html` + `supplier_detail.html`, `supplier_statement.html`, `credit_note_form.html`, `payment_form.html`, new `payments_list.html`, `dues.html`; deletes `report_page.html` last | `routes_suppliers.py`, `routes_reports.py` | `// == P3 money ==` (§7 pay form combobox/split, supplier search, statement print) | `suppliers`, `payments`, `payments_list`, `reports`, new `dues` |
| **P4 Bank + Settings + People** (5.x, 6, 7.x) | `bank.html`, `settings.html`, `pick_staff.html`, `unlock.html`, `bootstrap.html`, `owner_only.html` | `routes_bank.py`, `routes_settings.py` | `// == P4 bank-people ==` (bank entry sheet, PIN pad) | `bank`, `settings`, `pin`, `staff_picker`, `bootstrap`, `owner_only` |

Rules for shared files:
1. **`app.css`**: add rules only between `/* == Pn … == */` and `/* == end Pn == */`; class names prefixed
   per package (`.bc-`, `.bl-`, `.sp-`, `.bk-`) or scoped under the page's root class. Use only design tokens
   from the shell section; never edit another section. Need a new shared component? Ask the coordinator, the shell adds it.
2. **`app.js`**: same marker rule; each section starts with an `if (!document.querySelector(...)) return`-style
   guard for its own page. Shared helpers (dialog, one-press submit, queue) are read-only for packages.
3. **`locales/en.json`**: add/remove keys only inside your groups; take shared words from `ui`/`status`/`period`;
   never rename another group's key. Dead keys you find elsewhere: list them in your report.
4. **`base.html`, `_ui.html`, `_period.html`, `deps.py`, `money.py`**: read-only for packages.
5. **Tests**: each package updates the integration tests that hit its own routes; P3 owns the three tests
   that post to `/suppliers/{id}/pay`. Everyone runs the full `pytest` before handing back.
6. **`report_page.html`**: P2 copies the GST part to `gst.html`, P3 the rest; `routes_reports.py` (P3)
   maps `/gst` → `gst.html` from the start; P3 deletes `report_page.html` once P2 reports done.
7. Old CSS/JS that only served a screen is deleted by that screen's package in the same change (AGENTS rule 6).
