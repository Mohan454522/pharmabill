# STATUS (keep this short; update it when work finishes)

**Version:** 0.1.0-beta.5 (2026-12-09). Database at Alembic head `20261209_0006`.

## Done
- Phase 0, Slices 1A, 1B, 1C (Smart batch), 2 (ledger and front page), 2B (bank passbook, proof OCR, reports).
- Slice 2L, first part (2026-12-09, owner approved): OCR reads medicine lines (name, batch, expiry, MRP, rate, qty) by column; staff edit lines on the review screen and their edits are never overwritten; **Batch Search** page finds a batch or medicine and opens the bill; stored bills get their lines re-read once at start-up.
- Fixes 2026-12-09: payments can be voided (with reason); Home "confirmed today" link and register now agree; Home paid/pending totals equal the supplier pages; bill numbers match across punctuation; reopened bills keep a revision; concurrent payments are serialised.

## Next (in order)
1. Owner tries Batch Search and line editing on real bills; fix what they find.
2. Rest of 2L: line accuracy report (`FR-OCR-12`, `expected_lines.csv`) and the per-line "checked" flag (`FR-LINE-01`).
3. Slice 3: backup and restore button, open export, Windows launcher with portable Python.
4. Put the folder under git so every change can be undone.

## Known gaps
- Some bill layouts still give lines without batch or expiry; staff can fill them in.
- Payment proof OCR test only passes on the Windows PC (OCR output differs on Linux).
