# STATUS (keep this short; update it when work finishes)

**Version:** 0.1.0-beta.21 (2026-12-19). Database at Alembic head `20261219_0008`. Git: branch `main`, private GitHub repo on account Mohan454522.

## Done
- Phase 0, Slices 1A, 1B, 2 (ledger and front page), 2B (bank passbook, proof OCR, reports).
- Slice 2L, first part: OCR reads medicine lines (name, batch, expiry, MRP, rate, qty); staff edit lines on review; Batch Search.
- Clean-up 2026-12-14: one Add Bill form for phone and PC; a photo already in the app is skipped; drafts that match a confirmed bill show "Already entered" (Drafts, Register, Review); Discard draft; Smart batch removed (it was never used).

- 2026-12-15: OCR MRP/rate column fix (beta.7); one date picker on Register, Reports, Bank (dates = day received by default; GST report = invoice date, confirmed only); automatic daily backup + Backup now; Confirm opens the next draft (beta.9). Full review and 7-step plan: https://claude.ai/artifact/FbpxLPWdY2Xoc78Rm4J7Z9

- 2026-12-15 beta.14: audit "Do this week" fixes (Confirm safe on double tap and old pages, Settings page with shop name / credit days / 4-digit PIN, GSTIN guard on supplier match, 21 credit days default, Next bill skips junk drafts, Register totals confirmed-only, Discarded label). Audit report: https://claude.ai/artifact/3YrittN6JoqF14htmGuvQr
- 2026-12-19 beta.16: audit fixes: Start never kills a program named by a stale PID file; Reopen needs the PIN; a once-confirmed bill cannot be Discarded.
- 2026-12-19 beta.17: Owner and Staff roles (migration 0008); PIN is the owner's; owner switch for staff money entries. Full 4-agent review done; owner chose: one shop PIN, medicines list from bills (no new table), 6-item menu.
- 2026-12-19 beta.20: Stop uses the same PID ownership check as Start; originals served with nosniff, inline only for images/PDF; save-draft 409 keeps typed form and lines; acquire_write_lock checked on a copy of the live DB (holds the write lock until commit; second writer waits) and kept as a test.
- 2026-12-19 beta.21: 5-item menu (Bills tabs, Payments list, /gst, /dues), Reports page removed (exports kept at /reports/export.*), Home month summary, QR in Settings. Snapshot pushed before the full UI revamp the owner asked for.

## Next (in order)
0. (Owner decisions 2026-12-19) Medicines page done (beta.18); Suppliers opens as all-suppliers table (beta.19). Next: rest of the 6-item menu (Home, Bills, Suppliers table, Payments list, Bank, Settings; Reports folded in); then wrong-number fixes and line/payment history from the review.
1. Fast flow (beta.10) and Batch Search choices, suggestions and medicine price list (beta.11) done. Owner tries them.
2. Slim the menu and the review screen (owner said: decide; keep it simple for staff).
3. Rest of 2L: line accuracy report (`FR-OCR-12`) and the per-line "checked" flag (`FR-LINE-01`).
4. Slice 3: backup and restore button, Windows launcher with portable Python.

## Known gaps
- Some bill layouts still give lines without batch or expiry, or a blank MRP where the reading looked wrong; staff fill them in.
- Payment proof OCR test only passes on the Windows PC (OCR output differs on Linux).
