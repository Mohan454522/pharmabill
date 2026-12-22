# STATUS (short: what is now and next; history is in CHANGELOG.md and git)

**Version:** 0.1.0-beta.25 (2026-12-22). Alembic head `20261219_0009` (0001-0008 squashed into one baseline with the 0008 id).
Last pushed: `abcaa47` (the GitHub repo is private). Everything after it is local until the owner pushes.

## Now
- beta.25 ready: freeze fixed, wrong Paid status and due dates fixed, defaults in Settings, Medicines and Batch search joined, live search on every list, phone filters behind one button.
- Owner: open the Control Panel and press 1 (migrates the live database to 0009: due dates on old bills), then try it on phone and PC.

## Next
- Staff: rename and remove.
- Join "All suppliers" and "Dues by age" (the same list twice).
- Medicine name list the owner can edit, used to correct names read from photos.
- Fresh start for the shop: keep suppliers, medicines and settings; put test bills and money away.
- Home with two lists: Bills to check, Pay this week.
- Faster bill reading: finding which way up the photo is takes about 60% of the time.
- Supplier balances in one grouped query (Home runs about 450 queries); Medicines should load purchases on tap.
- Supplier opening-balance date rule (no live data affected yet).
- Line accuracy report, per-line "checked" flag.
- Restore from backup; Windows launcher with portable Python.

## Known gaps
- Git history before beta.24 still holds the old bank details (also in pushed commit `86c0526`); only a history rewrite and force-push would remove them.
- Some bill layouts give lines without batch or expiry; staff fill them in.
- The cheque date finder is tuned on one bank's cheque; other banks may leave the date blank (never wrong).
- A supplier's balance takes about 13 queries; Home, Suppliers, Pay and Dues slow down as suppliers grow.
