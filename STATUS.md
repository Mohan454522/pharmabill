# STATUS (short: what is now and next; history is in CHANGELOG.md and git)

**Version:** 0.1.0-beta.24 (2026-12-22). Alembic head `20261219_0009` (0001-0008 squashed into one baseline with the 0008 id).
Last pushed: `86c0526` (pre-revamp snapshot). Everything after it is local until the owner pushes.

## Now
- beta.24 ready: ledger number fixes, cheque OCR, feature-package layout (`docs/architecture.md`), Export all data.
- Owner: open the Control Panel and press 1 (migrates the live database to 0009: due dates on old bills), then try it on phone and PC.

## Next
- Staff: rename and remove.
- Denser phone filters on All bills and Payments.
- Supplier opening-balance date rule (no live data affected yet).
- Line accuracy report (`FR-OCR-12`), per-line "checked" flag (`FR-LINE-01`).
- Restore from backup; Windows launcher with portable Python.

## Known gaps
- Git history before beta.24 still holds the old bank details (also in pushed commit `86c0526`); only a history rewrite and force-push would remove them.
- Some bill layouts give lines without batch or expiry; staff fill them in.
- The cheque date finder is tuned on one bank's cheque; other banks may leave the date blank (never wrong).
- A supplier's balance takes about 10 queries; Home, Suppliers, Pay and Dues slow down as suppliers grow.
- `sample/expected.csv` is named `x_expected.csv`, so `-m app.ocr.eval --folder sample` needs it renamed back.
