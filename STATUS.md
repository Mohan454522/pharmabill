# STATUS (keep this short; update it when work finishes)

**Version:** 0.1.0-beta.7 (2026-12-14). Database at Alembic head `20261214_0007`. Git: branch `main`, private GitHub repo on account Mohan454522.

## Done
- Phase 0, Slices 1A, 1B, 2 (ledger and front page), 2B (bank passbook, proof OCR, reports).
- Slice 2L, first part: OCR reads medicine lines (name, batch, expiry, MRP, rate, qty); staff edit lines on review; Batch Search.
- Clean-up 2026-12-14: one Add Bill form for phone and PC; a photo already in the app is skipped; drafts that match a confirmed bill show "Already entered" (Drafts, Register, Review); Discard draft; Smart batch removed (it was never used).

## Next (in order)
1. Owner tries Add Bill, Drafts and Batch Search on the phone and PC; fix what they find.
2. Slim the menu and the review screen (fewer buttons), after the owner agrees the layout.
3. Rest of 2L: line accuracy report (`FR-OCR-12`) and the per-line "checked" flag (`FR-LINE-01`).
4. Slice 3: backup and restore button, Windows launcher with portable Python.

## Known gaps
- Some bill layouts still give lines without batch or expiry, or a blank MRP where the reading looked wrong; staff fill them in.
- Payment proof OCR test only passes on the Windows PC (OCR output differs on Linux).
- Drafts with no bill date sort by their UTC creation date (only matters between midnight and 5:30 am).
