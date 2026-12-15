# Timeline (one line per change; add at the end, never read at start-up)

Format: `YYYY-MM-DD HH:MM IST | version | what changed | tests`. Older detailed log: git history (removed from the folder 2026-12-15).

2026-12-09 23:00 IST | 0.1.0-beta.5 | Register "confirmed today" fix, payment void, medicine lines by column, Batch Search, docs slimmed | 64 passed
2026-12-14 21:40 IST | 0.1.0-beta.5 | Project put under git (data, photos, .env excluded) | -
2026-12-14 23:30 IST | 0.1.0-beta.6 | "Already entered" tag on Drafts and Register, Discard draft, same photo blocked at upload, one Add Bill form and one register layout for phone and PC, Smart batch and unused upload screen removed (migration 0007), OCR can no longer change a confirmed bill, duplicate override no longer carries to a new bill number, shop time fixed to IST, blank credit days no longer errors, dead code and 26 unused styles removed | 65 passed
2026-12-14 22:25 IST | 0.1.0-beta.7 | OCR medicine lines: MRP/rate no longer taken from UPC, packed-month or expiry columns, dates never read as prices, misread MRP below rate left blank; stored bills re-read once (staff edits kept) | 67 passed
2026-12-15 13:20 IST | 0.1.0-beta.8 | Register date filter means "added on" by default (Today showed nothing for bills with older invoice dates), Added on + Bill date columns; removed docs/history, scenarios.md, Makefile, run.ps1 | 67 passed
2026-12-15 13:40 IST | 0.1.0-beta.9 | One date picker on Register/Reports/Bank (highlight, Enter = Apply, Month no longer overrides, dates = day received), GST report confirmed-only, Dues as of today, daily automatic backup + Backup now, Confirm opens next draft, fast menu count, run.bat cd to own folder | 71 passed
2026-12-15 13:50 IST | 0.1.0-beta.10 | Add bill: Take photo / Choose files, "Stay here for the next photo" switch (per device) with background upload + counter; bad file fails alone; same photo twice = one draft; Discard goes to next draft; typed lines kept on errors; live Drafts list with Start checking | 73 passed
2026-12-15 13:58 IST | 0.1.0-beta.11 | Batch Search: Both / Medicine name / Batch no. choice, suggestions as you type, medicine price list (last MRP, rate, suppliers, MRP changed flag); name search matches words in any order; old search_batches removed | 74 passed
2026-12-15 14:15 IST | 0.1.0-beta.12 | Batch Search: Both = plain lines list as before, price list only under Medicine name; one-letter search works (word start); "found in Both" button; suggestion pick only on exact match; plain placeholders | 74 passed
2026-12-15 14:21 IST | 0.1.0-beta.13 | Batch Search: result rows refresh on every letter and on Both/Medicine/Batch change; suggestion pop-up and /batch-search/suggest removed | 74 passed
