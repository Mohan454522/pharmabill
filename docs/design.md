# PharmaBill design system

Calm and clinical: white and soft-grey surfaces, one teal accent, clear status colours, big rupee
figures. Phone first; PC adds columns. Everything lives in `app/web/static/css/app.css` (tokens at
the top), `app/web/templates/base.html` (shell), `_ui.html` (macros), `_period.html` (date filter)
and the shared part of `app/web/static/js/app.js`. What each screen shows: `docs/screens.md`.
Reference page: `start.html` (Home) uses only what is below.

## 1. Tokens (CSS custom properties)

| Group | Tokens |
|---|---|
| Surface | `--bg` #f5f6f8 page, `--surface` #fff cards, `--surface-2` #f0f2f5 fills/table heads, `--border` #e2e5ea, `--border-strong` #cdd2d9 inputs |
| Text | `--text` #111827, `--text-2` #546070 (secondary; 5.9:1 on white) |
| Accent | `--accent` #0f766e, `--accent-hover` #0b5f58, `--accent-soft` #e5f3f1, `--accent-ring` focus ring |
| Status | paid `--ok`/`--ok-soft` green, due `--due`/`--due-soft` amber, overdue `--bad`/`--bad-soft` red, draft `--draft`/`--draft-soft` grey |
| Space | `--s-1` 4px, `--s-2` 8, `--s-3` 12, `--s-4` 16, `--s-5` 24, `--s-6` 32, `--s-7` 48 (the last three shrink on small screens, `clamp()`) |
| Radius | `--r-sm` 8px (inputs, buttons), `--r-md` 12 (rows, alerts, menus), `--r-lg` 16 (cards, tiles, dialogs), `--r-pill` |
| Shadow | `--shadow-1` resting card, `--shadow-2` hovered card, `--shadow-3` floating (menu, dialog, toast) |
| Type | system font (`--font-sans`, no downloads). `--fs-xs` 12, `--fs-sm` 14, `--fs-md` 16, `--fs-lg` 18, `--fs-xl` 22, `--fs-2xl` up to 28 fluid, `--fs-money` 24-32 fluid. Headings 650 weight with negative tracking; figures `tabular-nums` |
| Motion | `--ease-out` cubic-bezier(0.23,1,0.32,1); `--dur-press` 120ms, `--dur-fast` 160ms, `--dur-base` 220ms |
| Shell | `--page-max` 1440px, `--tabbar-h` 64px, `--rail-w` 96px |

Rules: use tokens, never raw colours. Only one accent; status colours only for status.
Breakpoints: 600px (small tablet), 760px (bill line inputs in one row), 900px (rail instead of tab bar), 1000px (two-column layouts), 1024px (lists become tables).

## 2. Motion rules

Only `transform` and `opacity` move; the one exception is a `<details>` section opening its height (`::details-content`). Press: buttons/tiles `scale(0.97-0.985)` in 120ms. Hover effects
only under `(hover: hover) and (pointer: fine)`. Enter: menus, dialogs and toasts use `@starting-style`
(fade + slight scale/slide, 160-360ms). Exits faster than entries. Page change: a 120ms cross-fade (`@view-transition`), nothing slides. `prefers-reduced-motion` keeps colour/opacity changes only (the spinner still turns);
`prefers-reduced-transparency` makes the blurred tab bar solid.

## 3. App shell (`base.html`)

```html
<body class="has-nav">                      <!-- has-nav only when a person is picked -->
  <header class="appbar"><div class="appbar-inner">
    <a class="brand" href="/"><span class="brand-mark">…</span><span class="brand-name">Shop</span></a>
    <nav class="mainnav" aria-label="Main menu">
      <a class="btn btn-primary addbill" href="/bills/new">+ Add bill</a>
      <a class="mainnav-link" href="/bills" aria-current="page">icon <span class="mainnav-label">Bills</span><span class="nav-count">3</span></a>
      …Home, Suppliers, Payments, Bank
    </nav>
    <div class="appbar-tools"><details class="menu staff-badge">person menu</details></div>
  </div></header>
  <main class="page" id="main">{% block content %}</main>
  <div class="toast-region">{% block toasts %}</div>
  <dialog class="dialog" id="confirm-dialog">…</dialog>
</body>
```

- Phone (<900px): `.mainnav` is a bottom tab bar (blurred, safe-area aware); `.addbill` is a raised pill above it on the right.
- PC (900px+): the top bar is full width (`--appbar-h`); `.mainnav` is a left rail (`--rail-w`) that hangs on the bar (`position: absolute; top: 100%`), so both always move together; never make it `fixed`. `.addbill` sits at its top. The top bar keeps brand + person menu.
- Active item: `aria-current="page"` (no `active` class). `.addbill` is left out on `/bills/*` (it would cover the bill form).
- Person menu (top right): name, Switch person, Settings (owner only). No footer, no version pill: release notes are in Settings (`release_notes_card()`).
- Blocks: `title`, `content`, `toasts`. Context used: `shop_name`, `current_staff`, `is_owner`, `menus`, `drafts_count`, `active_path`, `static_version`.
- Icons: `{{ icon("name") }}` from `_ui.html`; sprite in `base.html`: `home bills medicines suppliers payments bank plus settings switch chevron download backup lock check alert`. Add new icons to the sprite (shell change).

## 4. Components

### Page header
```html
{{ page_header(t("register.title"), sub) }}
{% call page_header(t("register.title"), sub) %}{{ export_menu(pdf_url=…, csv_url=…) }}{% endcall %}
```
Renders `.page-head` > `h1.page-title` + `p.page-sub` + `.page-actions`. One per page.

### Section
`<section class="section"><div class="section-head"><h2 class="section-title">…</h2> actions</div> … </section>`

### Card and card grid
```html
<div class="grid">            <!-- auto-fill columns, min 260px; .grid-stats min 160px; .grid-wide min 340px -->
  <article class="card"><h3 class="card-title">…</h3>…</article>
  <a class="card" href="…">whole card is the link</a>
</div>
```
Cards never sit inside cards. Use a section heading instead of an outer card.

### Stat tile
```html
{{ stat_tile(label, money(minor), href="/suppliers", sub="₹2,000.00 overdue", tone="bad", icon_name="suppliers") }}
```
Markup: `a.stat(.is-ok|.is-due|.is-bad)` > `.stat-label` (+ icon), `.stat-value` (big, tabular), `.stat-sub`.
Tone tints the tile only when something needs attention (due/overdue).

### Money and dates
- `{{ money(minor) }}` → `<span class="money">₹1,84,200.00</span>`; plain text: `{{ rupees(minor) }}` (Jinja global): Indian grouping, `−₹500.00`, `–` for None.
- `{{ iso_date | dmy }}` → `19 Dec 2026`; `| dmy(short=True)` → `19 Dec` this year; `{{ ts | dmy_time }}` → `19 Dec, 4:05 pm` (shop time).
- Input values stay plain: `value="{{ format_minor(minor) }}"` (`1842.50`), `inputmode="decimal"`, label "Amount (₹)".

### List rows (phone-style lists: drafts, suppliers)
```html
<div class="list">
  <a class="list-row" href="…">
    <span class="list-main"><span class="list-title">Supplier</span><span class="list-meta">INV-12 · 19 Dec</span></span>
    <span class="list-end">{{ money(m) }}{{ status_chip("overdue") }}</span>
  </a>
</div>
```

### Data table (table on PC, short rows on phone and tablet)
```html
<div class="table-wrap">
  <table class="table cards-on-phone">
    <thead><tr><th>Supplier</th><th class="num">Total</th></tr></thead>
    <tbody><tr class="is-selected-row">
      <td class="cell-main"><a href="…">Supplier</a><span class="ph-sub">ZT-1 · 5 Dec</span></td>
      <td class="pc-only">5 Dec</td>
      <td class="num ph-amt">{{ money(m) }}<span class="ph-only">{{ chip }}</span></td>
      <td class="row-end"><details class="menu row-menu">…actions…</details></td>
    </tr></tbody>
  </table>
</div>
```
Below 1024px a row is one line: `.cell-main` (name + grey `.ph-sub`), `.ph-amt` (amount + chip), `.row-end` (button or `.row-menu`, a "⋯" menu that is plain buttons on the PC).
Hide the rest with `.pc-only`; a `td` that stays flows below as "label value" and needs `data-label`. Whole row is the link
(put the link in `.cell-main`; no "View" buttons). Totals go above the list as stat tiles; on phones `.list-totals` puts them below it.

### Tabs (sub-pages of one menu item)
`<nav class="tabs" aria-label="…"><a class="tab" href="…" aria-current="page">To check <span class="nav-count">3</span></a>…</nav>`
Scrolls sideways on phones. `.nav-count` is the amber count bubble (also used on the Bills menu item).

### Segmented control
```html
<div class="seg" role="group" aria-label="Mode">
  <button type="submit" class="seg-btn" name="x" value="a" aria-pressed="true">A</button>
  <label class="seg-btn"><input type="radio" name="mode" value="b" checked> B</label>   <!-- radio form works too -->
</div>
```

### Period picker
`{% from "_period.html" import period_picker with context %}{{ period_picker(preset, date_from, date_to) }}` inside a GET form.
Renders `.period-picker` > `.seg` of preset buttons (`name="period"`, active has `aria-pressed="true"`) + `.date-range` From/To.

### Forms
```html
<div class="form-grid">                       <!-- auto-fill, min 220px; .span-all for a full-width field -->
  <label class="field">
    <span>Amount (₹)</span>
    <input type="text" inputmode="decimal" name="amount_rupees">
    <span class="field-hint">Plain number, e.g. 1842.50</span>
  </label>
  <label class="field is-invalid"><span>Bill no.</span><input …><span class="field-error">Already entered</span></label>
  <label class="check"><input type="checkbox" name="x"> Remember</label>
</div>
<div class="form-actions is-sticky"><button class="btn btn-primary">Save</button><a class="btn btn-secondary" href="…">Cancel</a></div>
```
All inputs/selects/textareas get the look without a class (44px tall). `.form-actions.is-sticky` stays above the tab bar on phones.

### Buttons
`.btn` + one of `.btn-primary` (one per screen), `.btn-secondary`, `.btn-ghost` (low emphasis, in menus/rows), `.btn-danger` (void/discard confirm only).
Sizes: default 44px, `.btn-sm` 36px (40px on touch), `.btn-lg` 52px; `.btn-block` full width; `.btn-icon` square (add a visually-hidden label).

### Badges / status chips
`{{ status_chip("part_paid") }}` or `{{ bill_chip(bill, settlement) }}` (draft → To check, void → Void or Discarded, else the settlement status).
Markup `.badge.badge-ok|warn|bad|info|muted`; labels in locale group `status`. Never print `status | replace('_',' ')`.

| Key | Label | Class |
|---|---|---|
| `paid`, `confirmed` | Paid, Confirmed | `badge-ok` |
| `unpaid`, `part_paid` | Unpaid, Part paid | `badge-warn` |
| `overdue` | Overdue | `badge-bad` |
| `draft`, `void`, `discarded` | To check, Void, Discarded | `badge-muted` |

### Alerts / banners
```html
<div class="alert alert-warn"><strong class="alert-title">Title</strong>One sentence.<div class="alert-actions"><a class="btn btn-secondary btn-sm">Fix</a></div></div>
```
`.alert-info` (teal), `.alert-ok`, `.alert-warn`, `.alert-error`. One alert at the top for page errors; field errors go in `.field-error`.

### Empty state
`{{ empty_state(t("drafts.empty"), text, action_url="/bills/new", action_label=t("nav.add_bill"), icon_name="bills") }}` → `.empty` > icon, `.empty-title`, `.empty-text`, one button.

### Export menu
`{{ export_menu(pdf_url=…, csv_url=…, print=True) }}` → `details.menu` with `.menu-panel` > `.menu-item`s (PDF new tab, CSV download, Print via `data-print`). One per list, in the page header.

### Menu (generic)
`<details class="menu"><summary class="btn btn-secondary">…</summary><div class="menu-panel"><a class="menu-item">…</a><div class="menu-sep"></div>…</div></details>`
Opens right-aligned (`.menu-start` for left). app.js closes it on outside click, item click and Escape.

### Confirm dialog (void, discard, reopen, owner actions)
```html
{{ confirm_button(t("payments.void_btn"), "/payments/" ~ p.id ~ "/void", t("payments.void_title"), t("payments.void_text"),
                  reason=True, fields={"expected_version": p.version}, trigger_class="btn btn-ghost btn-sm") }}
```
Renders a trigger button (`data-dialog-open`) and a native `<dialog class="dialog">` with a POST form: hidden `fields`,
`.dialog-title`, `.dialog-text`, a required `reason` textarea when `reason=True`, Cancel (`data-dialog-close`) and the
action button (`btn-danger`, or `btn-primary` with `danger=False`). Replaces inline reason boxes in table rows.
**Never inside another `<form>`** (nested forms break). Backdrop click and Escape close it.
For a plain yes/no on an existing form or submit button: `data-confirm="Discard this draft?" data-confirm-ok="Discard"` (uses `#confirm-dialog`).
Other dialogs: `<dialog class="dialog" id="x">` + any button with `data-dialog-open="x"`.

### Toast
`{% block toasts %}{{ toast(banner) }}{% endblock %}` (tone `"warn"`/`"error"`; errors stay until closed). From JS: `PB.toast("Saved")`.
Short past-tense outcome ("Backup done."). Bottom centre, above the tab bar.

### Loading
`.skeleton` (shimmer block, give it a height), `.spinner` (inline, `currentColor`), `.is-busy` (set by the one-press submit code on buttons of a form being sent).

### Utilities
`.muted`, `.money`, `.num` (tabular), `.stack` (column gap 12), `.cluster` (wrapping row gap 8; `.cluster-between`), `.text-ok/.text-due/.text-bad`,
`.visually-hidden`, `.no-print`, `.default-submit` (hidden first submit so Enter = Apply), `.divider`.

## 5. Page layouts

- **List page** (Bills, Suppliers, Payments, Bank passbook): `page_header` (title, count/period line, Export menu) →
  `.tabs` if the menu item has sub-pages → filter form (search + 1-2 filters + period picker; rest in a "More filters" `details.menu` or row) →
  totals as `.grid.grid-stats` tiles → `.table.cards-on-phone` (or `.list`) → `empty_state` when no rows.
- **Detail page** (supplier ledger, confirmed bill): `page_header` with the primary action → `.detail` grid:
  main column (`.section`s, tables) + 340px side column on PC (balances, facts, owner actions as `confirm_button`s); stacked on phone, side column first.
- **Form page** (pay, credit note, bank entry, settings): `<div class="form-page">` (max 720px) → `page_header` → `.card` with
  `.form-grid` fields → `.form-actions.is-sticky`. Errors: one `.alert-error` on top + `.field-error` per field.
- **Review page** (check a bill): `.split` → `.split-media` (bill photo, sticky on PC) + form column; on phone the photo comes first.
  Primary "Confirm" in a sticky `.form-actions`.

## 6. Where page styles live

Shared parts: tokens, sections 1-19 of `app.css`, the `// == shared ==` part of `app.js`, `base.html`, `_ui.html`,
`_period.html`, locale groups `app nav ui status period start errors`. Put something there only when two areas need it.
Page-area styles and scripts sit between these markers, with the area's class prefix:

| Package | CSS markers / class prefix | JS markers |
|---|---|---|
| P1 bill check | `/* == P1 bills-check (.bc-) == */` … `/* == end P1 == */`, `.bc-` | `// == P1 bills-check ==` … `// == end P1 ==` |
| P2 bill lists | `/* == P2 bills-lists (.bl-) == */`, `.bl-` | `// == P2 bills-lists ==` |
| P3 suppliers + payments | `/* == P3 money (.sp-) == */`, `.sp-` | `// == P3 money ==` |
| P4 bank + settings + people | `/* == P4 bank-people (.bk-) == */`, `.bk-` | `// == P4 bank-people ==` |

Each JS section is its own IIFE; begin new code with a guard for your page (`if (!document.getElementById("…")) return;`).
The P1 upload queue runs on every page on purpose (it sends photos queued while offline).
Phone extras in shared CSS: stat figures shrink and wrap under 600px; the raised Add bill hides on pages with `.form-actions.is-sticky`.
