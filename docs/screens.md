# Screens: what each screen shows and does

Look and components (colours, type, spacing, dialog, chips, tab bar) live in `docs/design.md`.
This file says **what** is on each screen and **in what order**.
Roles: **Owner** and **Staff**. `is_owner` is in every template context. Owner-only controls are
not rendered for staff (the server also blocks them: `OWNER_PATH_RE` in `app/web/access.py`).
"PIN" below means: the server may send the person to `/unlock` first (owner actions once a PIN is set;
staff money entries only while the owner's switch is ON). Screens never ask for the PIN themselves.

Menu (phone: bottom tab bar; PC: left rail): **Home, Bills, Medicines, Suppliers, Payments, Bank** + a raised
**+ Add bill** button. Settings is in the person menu (top right: name, "Switch person", Settings for owner).
Staff see the menus the owner ticked for them (`Staff.menus`; the bank and its balance on Home are off until ticked);
`_menus_of` in `app/web/access.py` blocks the pages and exports of the others.

---

## 0. Cross-cutting rules (every screen)

**Money.** Display as `₹1,84,200.00`: rupee sign, Indian grouping (last 3 digits, then pairs), always 2
decimals, minus as `−₹500.00`. Numbers right-aligned with tabular figures. Missing value shows `–`;
zero shows `₹0.00` only in totals. Inputs stay plain (`1842.50`, `inputmode="decimal"`, no ₹ in the box,
label says "Amount (₹)"); `to_paise` already strips commas and ₹ so pasted grouped text works.
Templates show money with the Jinja global `rupees(minor)` → `₹1,84,200.00` (Indian grouping from
`fmt_rupees(grouped=True)`, `–` for None); `format_minor` (ungrouped) only fills `value=""` of inputs.
PDFs use the same grouping (`core/pdf.fmt_rs_pdf`).

**Dates.** Show `19 Dec 2026`; in lists of this year `19 Dec`; timestamps `19 Dec, 4:05 pm` (local time,
never raw ISO), with the Jinja filters `dmy(iso_date)` and `dmy_time(iso_ts)`. Inputs stay
`type="date"` (ISO). Expiry stays `MM/YY` via `format_expiry`.

**Status chips (one label map, locale group `status`).** Bill: To check (draft), Unpaid, Part paid,
Paid, Overdue, Void, Discarded (void without `confirmed_at`). Payment / credit note / bank entry:
Void. Templates use the `status_chip` / `bill_chip` macros, never the raw status.

**Confirm dialog (one component).** Every destructive or owner action opens one `<dialog>`: title,
one sentence of consequence, a **Reason** box when the service needs one (all voids, edit, reopen,
duplicate override), Cancel + the action button (danger style for void/discard). No inline reason
boxes and no `window.confirm`. The dialog posts the form fields the routes read (`reason`,
`expected_version`, `supplier_id`, `account_id`).

**Export.** One "Export" menu button per list (top right of the list header), items only where a
route exists: **PDF** (new tab), **CSV** (download), **Print** (`window.print`, print CSS hides
chrome and filters). No separate export buttons.

**Search.** Every search box refreshes the list with each letter (`form[data-live]`, app.js).
**Filters.** On phones only the search box and one Filters button show (`filters_button()` + `.fold`). On PC:
search box + the 1-2 most used filters visible; everything else behind "More filters"
(sheet on phone, inline row on PC). Period chips use the existing `_period.html` macro (keeps
`preset`/`period`/`date_from`/`date_to` semantics). Show a "Clear" chip only when a filter is active.

**Lists.** One markup for phone and PC: table on PC, rows of two or three lines on phone and tablet (`.cards-on-phone`, see design.md).
The whole row is the link (no separate "View" button). Totals sit above the list, not as footers
that scroll away.

**States.** Empty: one sentence + the single action that fixes it. Loading: only where something is
async (OCR, live search, upload queue, submit "one press" busy state, already in `app.js`). Error:
one alert at top in plain words; field errors next to the field. 409 version conflict: "Someone
changed this on another phone. Reload to see it." + Reload button (forms keep typed values where the
route already re-renders them).

**Text.** All UI text in `locales/en.json`, never hard-coded in templates.

**Shell:** version and release notes live in Settings (owner), not on every page; no footer; no
second "Add bill" button inside screens (the menu has it).

---

## 1. Home

**Purpose:** what needs doing today, at a glance. **Who:** everyone.
**Shows (priority):**
1. Action tiles: **Bills to check** (`summary.drafts_waiting`, → `/drafts`), **Pending to suppliers**
   (`summary.total_pending_minor`, → `/suppliers`) with **overdue** under it, **Bank balance** of the
   default account (`default_bank_summary`, → `/bank`; "No bank account yet" if none),
   **Confirmed today** (`summary.confirmed_today`, → `/bills?preset=today&date_field=confirmed&status_filter=confirmed`).
2. This month: Billed (count, ₹, taxable + GST small), Paid (count, ₹, cash vs bank small), Credit notes
   (count, ₹); each links to the filtered list. Export menu: PDF (`/reports/export.pdf?report=summary&preset=month`).
3. Backup line: "Last copy 19 Dec, 9:00 pm" + "Back up now" (POST `/backup`). Shown as a warning card
   only when no backup in the last 2 days or `backup_second_place` is false; otherwise one muted line.
4. Owner only, when no PIN is set: a nudge card "Set an owner PIN" → `/settings`.
**Phone vs PC:** tiles 2×2 on phone, 4 across on PC.
**Actions:** none besides the tiles (+ Add bill is the menu button).
**States:** banner `backup_done`/`backup_failed` as a toast.
**Routes:** `GET /` `web/home.start_page` → `start.html`. Context: `summary`, `month`, `default_bank_summary`, `last_backup`, `backup_second_place`, `banner`.

---

## 2. Bills

Bills top tabs (`_bills_tabs.html`, To check shows its count): **To check · All bills · GST register**.

### 2.1 Add bill
**Purpose:** get bill photos/PDFs in fast; reading happens in the background. **Who:** everyone.
**Shows:** two big actions: **Take photo** (camera, `capture="environment"`) and **Choose files**
(images/PDF, multiple). On PC (`@media (pointer:fine)`) Choose files is primary and the area is a drop
zone. Below: "These pages are one bill" switch (`one_bill`), "Paper file no." (optional, `paper_file_no`),
"Stay here for the next photo" switch (kept on this device). Session box: "3 sent, 1 sending" + "Check bills" → `/drafts`.
Offline queue banner: "2 photos waiting to send" + Send now / Clear.
**Actions:** pick photo/files (auto-submits through the IndexedDB queue); secondary link "Type a bill without a photo" (POST `/bills/manual`).
**States:** upload error alert (`error`); queue banner while offline; skipped "same photo" count returned by the JSON.
**Routes:** `GET/POST /bills/new` → `bill_new.html`; `POST /bills/manual`; JSON reply `{redirect_url, created, skipped, errors}`. JS §1 upload queue.

### 2.2 To check (drafts)
**Purpose:** the work queue of bills read by OCR and waiting for a person. **Who:** everyone.
**Shows (per card):** first-page thumbnail (or "Typed" chip), supplier (or "Supplier not found"), bill no,
total, reading chip (Waiting / Reading 2 of 3 / Read / Could not read), pages count, warnings:
"Already entered" (link to that bill), "Same photo as another bill". Banners from query
(`queued`, `skipped`, `discarded`, `failed`) as one toast.
**Actions:** **Start checking** (→ `first_to_check`, primary, sticky on phone); tap a card to open it;
card menu: Discard (dialog).
**States:** empty "Nothing to check. Add a bill." + Add bill; live updates via `/drafts/poll` (keep JS §6).
**Routes:** `GET /drafts` → `drafts.html`; `GET /drafts/poll`; `POST /bills/{id}/discard`. Context: `draft_cards[]`, `banners`, `first_to_check`, `any_running`.

### 2.3 Check a bill (draft review)
**Purpose:** compare the photo with what was read, fix, confirm. The most used screen. **Who:** everyone.
**Layout:** PC: photo left (≈55%), form right, both full height. Phone: photo on top, as high as the photo, 40% of the screen at most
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
**Routes:** `GET /bills/{id}` → `bill_review.html` (draft branch). POST `/save`, `/confirm`; JSON `/ocr-status`, `/ocr-data`.
Context: `bill`, `form_values`, `suppliers`, `current_supplier`, `pages_view`, `active_docs`, `lines`, `ocr_draft`,
`field_confidences`, `ocr_status`, `hash_dups`, `biz_dup`, `entered_as`, `total_mismatch(_diff)`, `request_id`,
`error`, `banner`, `next_draft_id`, `drafts_waiting`, `prev_bill_id`, `moved_warning`.

### 2.4 Confirmed bill (view; owner: edit / void / reopen / history)
**Purpose:** see a confirmed bill and its payment state; owner corrections keep history. **Who:** view everyone; changes owner.
**Shows (priority):** header: supplier, bill no, date, **total**, status chip, "Paid ₹X · Pending ₹Y"
(`settlement`), confirmed by/at (`confirmed_staff_name`, `bill.confirmed_at`). Photo viewer (view only).
Details list (taxable, GST, round off, file no). Medicines (read-only; batch links to Medicines).
**History (n)** collapsed: per revision "19 Dec, 4:05 pm · Ravi · Reason", before-values (`revisions`).
**Actions:** **Pay this bill** (primary, only if pending > 0 → `/payments/new?supplier_id=&bill_id=`).
Owner "⋯" menu: **Edit** (→ `?edit=1`), **Reopen as draft** (dialog + reason → `/reopen`), **Void** (danger
dialog + reason → `/void`, sends `expected_version`).
**Edit mode (owner):** same form as 2.3 with heading "Edit confirmed bill"; bottom bar Cancel / **Save changes**;
Save opens dialog asking the Reason (`reason`). Page tools hidden.
**Void / discarded:** banner "Voided on … · reason" or "Discarded draft"; no actions.
**Routes:** same route/template (`bill.status` branches, `edit_mode`), POST `/edit`, `/void`, `/reopen`.

### 2.5 All bills (register)
**Purpose:** find any bill; see billed/paid/pending for a filter. **Who:** everyone.
**Shows:** search (bill no, supplier, file no), Supplier, Status (All, Unpaid, Part paid, Paid, Overdue,
Confirmed, To check, Void), period chips. More filters: date means (entered / bill / confirmed), min/max
total, paper file no, group by (none/date/supplier/month), sort. Totals line: "42 bills · Billed ₹… · Paid ₹… ·
Pending ₹…" (+ "3 drafts not counted"). Group summary table when grouped. Rows: supplier, bill no, bill
date, total, pending, status chip, "Already entered" warning; PC adds entered date, file no, paid.
**Actions:** row → bill. Export: PDF (`pdf_url`), Print.
**States:** empty "No bills match. Clear filters."; `filter_error` alert.
**Routes:** `GET /bills` → `bill_register.html`; `GET /bills/pdf`. Context: `entries`, `totals`, `groups`, filter echo values, `pdf_url`, `has_active_filters`, `filter_error`, `suppliers`.

### 2.6 Medicines
**Purpose:** "which medicines do we buy, from whom, at what MRP/rate" and "which bill had batch X" (recalls, expiry,
supplier disputes), from the bills (no new table). **Who:** everyone.
**Shows:** one search box with a drop-down (All / Medicine name / Batch no., `by`), live; rows, never open by themselves: medicine name, latest MRP (+ "was ₹X" when it changed), latest
rate, and in grey: suppliers, bills count, batch of the newest bill (or the batch searched for). Left half: a link to that
bill. Right half: opens every purchase (supplier, bill no + date, batch, expiry, MRP, rate, qty; the batch searched for in
another colour) and the form for name and MRP. A tax code (HSN) in front of a name is not part of it. A search also finds bills still to check (chip).
**States:** nothing found; no bills yet; first 200 of many, type to find the others.
**Actions:** Save name (an existing name asks "same medicine?" and joins the two); Remove from list / Put back; Download data set
(CSV: medicine, date, MRP, rate, old MRP, old rate; a row per change; also kept as `data/dataset/medicine_prices.csv`). Confirmed bills are not rewritten. On the bill, "New MRP, update my list" under an MRP that
differs; not ticked, the **MRP changed?** card asks Yes (into the history) or No (another batch, misread; not asked again).
Home and the menu button show how many wait. In the medicine: MRP now, and Remove per MRP in the history.
**Routes:** `GET /medicines` → `medicines.html`; `GET /medicines/export.csv`; `POST /medicines/{id}/name` (name and MRP now), `/remove-mrp`, `/hidden`; `POST /medicines/mrp/{price_id}`. Context: `query`, `by`, `medicines[]`, `found`, `hidden[]`, `questions[]`, `join`. `/batch-search` redirects here.

### 2.7 GST register
**Purpose:** purchase register for the accountant: confirmed bills by invoice date. **Who:** everyone.
**Shows:** period chips (default this month), supplier, search; more: group by (supplier/date/month), sort.
Totals: bills, taxable, GST, total. Rows: bill date, supplier, GSTIN, bill no, taxable, GST, total.
**Actions:** row → bill. Export: PDF, CSV, Print (`/reports/export.*?report=bills&…`, `export_qs`).
**Routes:** `GET /gst` → `report_page.html` (report `bills`). Context: `data.entries`, `data.totals`, `data.groups`, `params`, `filters_desc`, `export_qs`, `suppliers`.

---

## 3. Suppliers

### 3.1 All suppliers
**Purpose:** everyone we buy from, and who to pay first; open one for its ledger. **Who:** everyone.
**Shows:** All (default) / To pay / Overdue only; live search (name, GSTIN, aliases), min ₹, sort (highest dues, most
overdue, earliest due, A-Z). Totals: suppliers, open bills, **overdue now**, net dues (advance small). Table per supplier:
not yet due (+opening), 1-15 days, 16-30, 31+ overdue, advance, **net dues**. Not on "All": a second list of the open
bills (supplier, bill no, bill date, due date, days overdue, total, pending). Phone: supplier cards with a small
4-segment bar instead of 5 money columns.
**Actions:** **+ Supplier** (sheet: name, GSTIN, phone, credit days, email, drug licence no, payee aliases,
address, notes; owner also opening balance + date). Row → ledger; row Pay (→ `/payments/new?supplier_id=` / `&bill_id=`).
Export: PDF, CSV, Print.
**States:** empty "No suppliers yet. They are added while checking bills, or here."; `error`/`banner` toasts.
**Routes:** `GET /suppliers` (no `supplier_id`) → `suppliers_list.html`; `POST /suppliers`. `/dues` redirects here. Context: `data.rows`, `data.open_bill_rows`, `data.totals`, `params`, `export_qs`, `suppliers_count`, `aliases_by_supplier_id`, `default_opening_date`, `banner`, `error`.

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
**Routes:** `GET /suppliers?supplier_id=X` → `suppliers.html` (selected branch). Context: `selected` (summary), `selected_aliases_csv`, `has_open_items`, `bills_rows`, `payments_rows`, `credit_notes_rows`, `bank_name_by_id`, `banner`, `error`.

### 3.3 Statement
**Purpose:** a printable running-balance statement to send to or check with the supplier. **Who:** everyone.
**Shows:** supplier name, GSTIN, phone; period (from/to; add the period chips); table: date, entry
(+details), reference, billed (+), paid/credit (−), balance; first row opening, footer totals + closing.
**Actions:** Export: PDF (`/statement.pdf?date_from=&date_to=`), Print. Back to ledger.
**Routes:** `GET /suppliers/{id}/statement` → `supplier_statement.html`. Context: `statement`, `date_from`, `date_to`, `error`.

### 3.4 Credit note / expiry return form
**Purpose:** record a credit note or expiry return that lowers what we owe. **Who:** everyone (PIN if switch ON).
**Shows:** supplier (fixed), Type (Credit note / Expiry return, segmented), Date, Number, **Amount (₹)**, Reason.
"Use it for": **Oldest bills first** (default) / **Keep as advance** / **Pick bills** → table of open items
(opening balance row + bills: no, date, pending, apply ₹). Live line "₹X to bills, ₹Y kept as advance".
**Actions:** **Save credit note** (primary); Cancel → ledger.
**States:** `error` alert from redirect; empty open items → only first two choices shown.
**Routes:** `GET/POST /suppliers/{id}/credit-notes(/new)` → `credit_note_form.html`. Context: `supplier`, `opening_pending`, `open_bills`, `default_date`, `request_id`, `error`.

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
**Routes:** `GET /payments` → `report_page.html` (reports `payments`, `credit_notes`). Context: `data.rows` (`payment`, `supplier`, `bank_name`, `adjustment_minor`, `effective_settled_minor`, `bill_summary`; credit notes `credit_note`, `supplier`), `data.totals`, `data.groups`, `params`, `export_qs`, `tab_base_qs`, `suppliers`, `modes`, `bank_accounts`.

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
**Routes:** `GET/POST /payments/new`, `POST /payments/new-from-proof` → `payment_form.html`; JS §7. Context: see `_build_payment_form_context` (`supplier`, `supplier_picker_items`, `summary`, `opening_pending`, `open_bills`, `latest_bill_id`, `modes`, `bank_accounts`, `default_*`, `proof_document_id`, `proof_preview_url`, `detected_payee`, `suggest_alias`, `preselect_bill_id`, `request_id`, `error`, `banner`).

### 4.3 Change split (owner)
**Purpose:** move an existing payment between bills without re-entering it. **Who:** owner (PIN).
**Shows:** read-only payment facts (date, mode, amount, adjustment, supplier); the same "Which bills" block
with existing amounts filled (`existing_bill_allocs`, `existing_open_alloc`).
**Actions:** **Save split** (POST `/payments/{id}/allocations`, `expected_version`); Cancel.
**Routes:** `GET /payments/{id}/edit` → `payment_form.html` (`edit_payment` branch).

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
bank account yet.". Empty period: "No entries in this period."
**Routes:** `GET /bank` → `bank.html`. Context: `summaries`, `selected`, `passbook` (`rows[].tx`, `running_minor`, `period_opening_minor`, `closing_minor`), `sup_by_tx_id`, `date_from`, `date_to`, `active_preset`, `default_date`, `request_id`, `slip_prefill`, `banner`, `error`.

### 5.2 Bank entry (deposit / withdrawal / adjustment)
**Purpose:** record cash/cheque deposits, withdrawals, charges/interest, fastest from a slip photo. **Who:** everyone (PIN if switch ON).
**Shows (sheet on phone, panel on PC):** "Start from a slip photo" (one input → POST `/bank/{id}/read-slip`;
then thumbnail + prefilled fields + `banner`). Type: **Deposit / Withdrawal / Adjustment** (segmented);
for Adjustment only: **Add (+) / Take away (−)** (`adj_sign`). Date, **Amount (₹)**, Reference/slip no, Notes.
**Actions:** **Save entry** (POST `/bank/{id}/tx`, `request_id`, `slip_document_id`).

### 5.3 Accounts (owner)
**Purpose:** add or correct bank accounts and opening balance; choose the default for payments. **Who:** owner (PIN).
**Shows:** list of accounts (name, bank, last 4, default chip, balance); Add / Edit sheet: account name,
bank name, account no, IFSC, opening balance (₹) + date, "Default for UPI/cheque/transfer payments", notes.
**Actions:** Save (POST `/bank/accounts`, `/bank/accounts/{id}/edit` with `expected_version`).

---

## 6. Settings (owner only)
**Purpose:** the few owner switches, people and phone connection. **Who:** owner (PIN once set).
**Sections (`<details name="settings">`: one line each, only the tapped one is open; `?section=staff` opens one), in this order:**
1. **Shop**: shop name (+hint), credit days for new suppliers, allowed difference. **Ways to pay**: first choice, all ways. If `zero_credit_suppliers`: "N suppliers have 0
   credit days" + "Give them N days" (POST `/settings/apply-credit-days`).
2. **Owner PIN**: status line (`pin_set`); New PIN + again (4 digits, numeric keypad); Remove PIN (dialog).
   Switch **"Ask PIN for payments, bank entries and credit notes"** (`pin_for_staff_money`); disabled with
   hint "Set a PIN first" when `pin_set` is false.
3. **Staff and their menus**: list (Owner chip); per person tick boxes for the menus, "Bank (with balance)" off at first
   (POST `/settings/staff/{id}/menus`); "Add staff member" (POST `/staff/add`).
4. **Connect a phone**: QR (`/qr.png`), shop Wi-Fi address (`lan_url`), this PC address (`local_url`).
5. **Data**: Export all data (`/settings/export.zip`); See the full database (`/settings/database` → `database.html`: pick a table,
   search, newest first, read only, no PIN values); price data set; backup. **Start fresh**: type START FRESH; copies the database to `data/before-fresh-start-<date>/`, then empties bills, payments,
   credit notes and bank entries; photos are moved to that folder or deleted, suppliers and bank accounts go if ticked,
   the medicine list never (POST `/settings/start-fresh`). Going back: `app/reports/fresh_start.py`.
6. **About**: version, what's new (`release_notes`, moved from the header pill), bill reading status
   (`tesseract_found`), server started (`server_started_at`).
**Actions:** **Save settings** (Shop, Ways to pay and PIN are one form, POST `/settings`); the others have own buttons.
**States:** `banner` (saved / staff added / credit applied) toast; `error` alert at the field.
**Routes:** `GET/POST /settings` → `settings.html`. Context: `shop_name_value`, `credit_days_value`, `pin_set`, `pin_for_staff_money`, `staff_list`, `all_menus`, `section`, `zero_credit_suppliers`, `lan_url`, `local_url`, `tesseract_found`, `server_started_at`, `release_notes`, `app_version`.

---

## 7. Who is using this phone

### 7.1 Pick person (`/staff/pick`)
**Purpose:** say who is entering (every record stores it). **Who:** anyone.
**Shows:** shop name; big name tiles (Owner chip on the owner). Tapping a staff name signs in at once.
Tapping the owner (when `pin_set`) slides in a 4-digit PIN pad for that tile only, then submits.
**Actions:** POST `/staff/select` (`staff_id`, `pin`). **States:** `error` (wrong PIN / locked for N seconds) under the PIN pad.
**Routes:** `pick_staff.html`. Context: `staff_list`, `pin_set`, `error`.

### 7.2 Owner PIN (`/unlock`)
**Purpose:** owner confirms before an owner action / money entry. **Who:** anyone asked.
**Shows:** "Owner PIN needed", why (`pin.subtitle`, unlock lasts `minutes`), PIN pad (4 dots), Cancel.
After a POST was intercepted the person returns to the page and presses again: say so ("Then press the
button again"). **Routes:** `GET/POST /unlock` → `unlock.html`. Context: `next_url`, `minutes`, `error`.

### 7.3 First setup (`/bootstrap`)
**Purpose:** first run: shop name and owner name. **Who:** first person.
**Shows:** welcome line; Shop name (as printed on supplier bills); Your name (you become the Owner); Start.
After it, Home shows the "Set an owner PIN" nudge (1. Home). **Routes:** `bootstrap.html` (`error`, `shop_name_input`, `staff_name_input`).

### 7.4 Owner only (403)
**Purpose:** staff reached an owner page (old link). **Shows:** "Only the owner can do this." + "Switch
person" (→ `/staff/pick`) + Back. **Routes:** `owner_only.html` (from `pin_middleware`).
