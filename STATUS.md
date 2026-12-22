# STATUS (short: what is now and next; history is in CHANGELOG.md and git)

**Version:** 0.1.0-beta.26 (2026-12-22). Alembic head `20261222_0013` (0001-0008 squashed into one baseline with the 0008 id).
Last pushed: `abcaa47` (the GitHub repo is private). Everything after it is local until the owner pushes.

## Now
- beta.26 ready: medicine list with MRP history (asks before an MRP changes, corrects photo names), the medicine price data set file, Start fresh with choices, one Suppliers page.
- Owner: open the Control Panel and press 1 (migrates the live database to 0013 and fills the medicine list from the confirmed bills), then try it on phone and PC.

## Next
- Before publishing the data set: clean names; maybe own columns for pack and human/animal.
- Staff: rename and remove.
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
- A supplier's balance takes about 13 queries; Home, Suppliers and Pay slow down as suppliers grow.
