# PharmaBill: what it is and why

A local app for one Indian retail pharmacy. It runs on the shop's Windows PC; staff use it from phones
over the shop Wi-Fi. It replaced two paper notebooks: every bill by date, and each supplier's bills
with what is paid and pending. A photo of a bill becomes a draft, a person checks it and confirms, and
suppliers, payments, bank passbook, GST register and reports all come from that one entry.

About 10 suppliers, 10 to 20 or more bills a week, 3 people entering, bills in English.

## How it behaves
- OCR only fills drafts. It never confirms, and never overwrites a field a person has edited.
- Confirm needs supplier, bill number, bill date and total. Medicine lines never block it.
- Several photos make one draft each, unless the person combines them into one bill.
- The same bill (supplier + number + date) is blocked at Confirm unless marked as a different bill, with a reason.
- A repeated tap or network retry returns the record already made (`request_id`). If two people edit the
  same record, the second is told who saved first (`version`).
- Supplier balance = opening balance + bills - payments - credit notes, and always agrees with the
  per-bill pending amounts. A negative opening balance is advance credit.
- Voiding or shrinking a paid bill moves the money that no longer fits to the supplier's account.
- Owner and Staff roles. The PIN guards owner actions; staff pick their name and see the menus the owner ticked for them.
- OCR runs on the PC, offline. The app is on the shop Wi-Fi only, never on the internet.

## Technical choices worth knowing
- Windows Application Control on this PC blocks some packages: keep `opencv-python-headless==4.11.0.86`
  and use `pypdfium2` for PDFs (`pymupdf` is blocked).
- Page rotation is found by reading text at each angle. Judging by text-box shape is twice as fast but
  cannot tell 90 from 270 or 0 from 180 degrees (accuracy fell from 100% to 66-76%). Photo EXIF rotation is unreliable.
- Phones reach the app over plain HTTP, so there is no install-as-app, live camera preview or WhatsApp share.

## Ideas for later
- Supplier price comparison (the data set has MRP and rate history, without suppliers). Watch for: rate before discounts and free items,
  different pack sizes, rate per box or per strip, GST included or not, misread rates, bills entered late.
- Stock and expiry alerts, customer billing, GSTR-2B check, Tally/CA export, HTTPS on the shop network.
