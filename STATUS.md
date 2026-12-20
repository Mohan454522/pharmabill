# STATUS (short: what is now and next; history is in CHANGELOG.md and git)

**Version:** 0.1.0-beta.23 (2026-12-20). Alembic head `20261219_0008`. 112 tests pass.
Pre-revamp snapshot: commit `86c0526` (pushed).

## Now: full UI revamp (owner asked 2026-12-19)
Every screen rebuilt; database, services and bills stay.
Decisions: calm clinical look (white/grey, one teal accent), phone first (bottom tab bar), English only.
Menu: Home, Bills (To check, All bills, Medicines, Batch search, GST register), Suppliers (+ Dues by age), Payments, Bank, + Add bill; Settings for the owner.
1. Done (beta.22): design system and app shell: `docs/design.md`, `_ui.html`, `app.css`, `base.html`, Home.
2. Screen specs: `docs/screens.md` (what each screen shows and does; what to drop).
3. Done (beta.23): all screens rebuilt in 4 parallel packages and merged; old LEGACY CSS deleted. Owner to try it on phone and PC.

## Next
- Ledger number fixes and lost edit history (wrong opening/closing on the all-banks report, one cash-vs-bank rule, one meaning of "Paid", stored due dates, opening-balance date, `to_paise` inputs, line and allocation history, write locks).
- Rest of 2L: line accuracy report (`FR-OCR-12`), per-line "checked" flag (`FR-LINE-01`).
- Slice 3: restore from backup, Windows launcher with portable Python.

## Known gaps
- Some bill layouts give lines without batch or expiry; staff fill them in.
- Payment proof OCR test passes only on the Windows PC.
