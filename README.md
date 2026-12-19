# PharmaBill

Purchase bills, supplier dues and the bank passbook for one Indian retail pharmacy.
Runs on the shop PC; staff use it from their phones over the shop Wi-Fi.

## Run it
Double-click `Start-PharmaBill.bat` and press **1** (or Enter). It updates the database, starts the app and opens the browser. If an older version is running it stops that one first.
Other choices in that menu: Stop, Status and Wi-Fi address, Open in browser, Run tests.
Phones: open Settings in the app and scan the QR code.

## Where things are
- `AGENTS.md`: rules for anyone (person or AI) changing the code. Read it first.
- `STATUS.md`: what is being built now and what is next.
- `CHANGELOG.md`: what changed in each version (the app shows the latest under its version badge).
- `docs/`: product rules (`prd-phase1.md`, later ideas `prd-later.md`), design system (`design.md`), screens (`screens.md`), Windows setup, decisions (`adr/`).
- `app/<module>/README.md`: a map of each module. `data/` holds the live database and bill photos (never in git).
