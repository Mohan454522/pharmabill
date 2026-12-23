# STATUS (short: what is now and next; history is in CHANGELOG.md and git)

**Version:** 0.1.0-beta.28 (2026-12-23). Alembic head `20261223_0014` (0001-0008 squashed into one baseline with the 0008 id).
Last pushed: `0b42116` (the GitHub repo is public since 2026-12-22, the owner's choice).

## Now
- beta.28 ready: short list rows on phone and tablet, top bar and menu move together, fluid sizes; a medicine name corrected on a bill leaves the list.
- beta.27: menus per staff member (bank off until ticked), read-only database page, Medicines in the main menu with closed rows in two halves, HSN code out of the names, short Settings.
- Owner: close and start `Start-PharmaBill.bat` once (migrates the live database to 0014 and cleans the names), then set the owner PIN and tick the menus.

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
