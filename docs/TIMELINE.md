# Timeline (one line per change; add at the end, never read at start-up)

Format: `YYYY-MM-DD HH:MM IST | version | what changed | tests`. Older detailed log: `docs/history/TIMELINE.md`.

2026-12-09 23:00 IST | 0.1.0-beta.5 | Register "confirmed today" fix, payment void, medicine lines by column, Batch Search, docs slimmed | 64 passed
2026-12-14 21:40 IST | 0.1.0-beta.5 | Project put under git (data, photos, .env excluded) | -
2026-12-14 23:30 IST | 0.1.0-beta.6 | "Already entered" tag on Drafts and Register, Discard draft, same photo blocked at upload, one Add Bill form and one register layout for phone and PC, Smart batch and unused upload screen removed (migration 0007), OCR can no longer change a confirmed bill, duplicate override no longer carries to a new bill number, shop time fixed to IST, blank credit days no longer errors, dead code and 26 unused styles removed | 65 passed
2026-12-14 22:25 IST | 0.1.0-beta.7 | OCR medicine lines: MRP/rate no longer taken from UPC, packed-month or expiry columns, dates never read as prices, misread MRP below rate left blank; stored bills re-read once (staff edits kept) | 67 passed
