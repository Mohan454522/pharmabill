# PharmaBill PRD v1.4: later phases and history

> Split from the old `PRD.md` on 2026-12-09. Do not build anything here without the owner's approval. Phase 1 is in [`prd-phase1.md`](prd-phase1.md).

### 7.7 Medicine database and price timeline (Phase 2; details in Appendix B)

- `FR-PRC-01` [2b] When a bill is confirmed, create one `PriceObservation` per verified line whose pack is known. Lines whose pack is not yet matched wait in the review queue and are observed after matching.
- `FR-PRC-02` [2b] **Change detection:** compare each new observation with the previous observation (by `bill_date`) for the same pack and supplier, separately for rate and for MRP. If it differs, create a `PriceChange` with old value, new value, percentage and the bill date.
- `FR-PRC-03` [2b] **Late entry:** an older bill entered later is inserted at its bill date, and the `PriceChange` records of its neighbours are recomputed.
- `FR-PRC-04` [2b] **Thresholds (`D33`):** changes at or above `price_check_min_bps` are `needs_check` and shown as "Check this rate" with the image of the line. Changes at or above `price_alert_min_bps` are `alert`. Smaller changes are stored but not alerted.
- `FR-PRC-05` [2b] **Review screen:** each line shows a badge such as "Last rate Rs 84.00 on 12 Nov (Supplier A): up 8 percent", or "No earlier price".
- `FR-PRC-06` [2b] **Medicine page:** name, packs, suppliers who supply it, MRP timeline, and a rate timeline per supplier (table and simple line chart), with the cheapest current supplier marked and "printed rate only" noted (`D35`).
- `FR-PRC-07` [2b] **Price changes report:** all changes in a date range, filterable by supplier, direction (up, down), size, and status; sortable by percentage; export to CSV.
- `FR-PRC-08` [2b] **Start page** shows "N price increases this week" with a link to the report.
- `FR-PRC-09` [2b] **Supplier page** shows medicines whose rate changed since the last bill from that supplier.
- `FR-PRC-10` [2b] A person can **confirm, correct or dismiss** a `needs_check` change. Correcting the line updates the observation and the timeline.
- `FR-PRC-11` [2b] **Rebuild:** an admin action rebuilds all observations and changes from confirmed lines and matches, and reports differences. Used after matching improves.
- `FR-PRC-12` [2b] **Export:** the price timeline is included in the open export (`PriceObservation`, `PriceChange`) with the same ID rules.

---

### 12.3 Later phases (do not build now)

| Phase | Name | Content | Starts only after |
|---|---|---|---|
| 2 | Catalog and price intelligence | Product, Variant, Pack, Barcode; kinds `medicine`, `veterinary`, `general` with optional species; catalog grows from confirmed bills (new items flagged for review, merge tool); aliases (global with supplier overrides, plus negative aliases); fuzzy match on brand text only, with strength, form and pack matched exactly; rate history and comparison across suppliers; GSTR-2B JSON check | Phase 1 in daily use |
| 3 | Stock and expiry | Batches, derived stock movements, opening stock import, near-expiry list (30, 60, 90 days), return to supplier linked to credit notes, stock-take. Stock stays approximate until Phase 4 or regular stock-takes | Phase 2 |
| 4 | Customer billing (POS) | Search by brand, salt, barcode; nearest-expiry batch first; loose strips; receipts; daily cash and UPI summary; stock falls automatically | Phase 3 |
| 5 | Supplier-side mode (optional) | Bills issued to others, receivables, schemes and freebies | Decided after Phase 4 |
| 6 | Connectors | Tally XML and CA monthly pack | The CA says which formats are needed |

**Phase 2 is split:** 2a is the catalog and name matching; 2b is price observations, the timeline, alerts and supplier comparison (Appendix B). Quantity, free items, batch, expiry and stock return in Phase 3.

### 12.4 Idea parking lot (not planned; each has a trigger)

| Idea | Trigger |
|---|---|
| Simple shop passcode or login | The owner wants it, or before anything is reachable outside the shop |
| HTTPS on the local network (installable app, live camera, WhatsApp share) | Staff ask for it |
| Remote access through a tunnel and your domain | The developer needs remote support, or the owner wants access from home |
| Cloud-hosted version and a paid plan | After about three months of daily use at the pilot shop and a decision about support and data responsibility |
| Play Store wrapper | After the web app works over HTTPS |
| Cloud vision AI reader as an OCR fallback | Measured local accuracy misses the target and the owner opts in |
| HEIC support (`pillow-heif`) | Staff use iPhones and uploads fail |
| SSE live push | Polling proves too slow |
| Month lock and roles | A login exists |
| Multi-shop | A real second shop |
| Public medicine data pack | Optional, licence-checked, never baked into migrations |

---

## 15. Changes from v1.0 (Antigravity review applied)

- **Contradictions fixed:** fresh folder location stated (rule 5); polling in all slices instead of SSE (`D15`); currency kept in Settings and the manifest (`D16`); Slice 1 versus Slice 2 boundaries clarified (paid and pending appear in Slice 2; minimal Supplier in Slice 1A); HEIC dropped (`D17`); public data pack wording aligned; `expiry_raw` added.
- **Gaps filled:** duplicate-override fields and partial unique index; draft nullability and manual bills with no documents; multi-page OCR aggregation and Re-run OCR; PDF preview PNGs; optional Tesseract (`D18`); void and edit with payments (`D22`); negative opening balance (`D23`); first-run staff bootstrap; incremental bill-file backup; exact export entity list; non-destructive polling.
- **Risky items deferred:** tap-to-scroll image region moved to Slice 4; read-only bill view with an Edit button.
- **Changed from the review:** the review's currency column was replaced by a Settings value; Slice 1 was split into 1A and 1B and the OCR evaluation moved to the front, so real-bill accuracy is known before screens are polished; SSE was dropped instead of upgraded in Slice 4.
- **Adopted from the review:** the folder structure (section 11) and the Slice 1 task list (now inside the 1A and 1B rows of 12.2).

### Changes from v1.1 to v1.4 (patches merged)

- **v1.2:** line items limited to name, MRP and rate (`D24`); new slice order with 1C (Smart batch) and 2L (simple lines) and the date and company filters moved into Slice 2 (`D25`); suggest-never-merge rule (`D26`); page order rule (`D27`); holdout and training process (`D28`); billed totals on the Start page earlier (`D29`); `FR-OCR-05` updated, `FR-OCR-11`/`12`, `FR-CAP-10`–`16`, `FR-VIEW-07`–`09`, evaluation rules (`5.5`), acceptance items (`10`–`13`), open questions (`Q9`–`Q13`).
- **v1.3:** multi-page and multi-bill scenarios S1 to S15, page roles, new grouping algorithm replacing the first `FR-CAP-12`, subtotal versus grand total handling (`FR-OCR-13`–`15`), duplicate copies, non-bill pages, correction log (`FR-CAP-17`–`21`, `GroupingLog`, Appendix A), acceptance items (`14`–`17`), open questions (`Q14`–`Q18`).
- **v1.4:** medicine database and dated price timeline with alerts and supplier comparison (`D30` to `D35`, `FR-LINE-01`, `FR-PRC-01`–`12`, `PriceObservation`, `PriceChange`, Appendix B), bill inventory (`Appendix C`), acceptance items (`18`–`21`), open questions (`Q19`–`Q23`).

---

## Appendix B: Medicine database and price timeline (Phase 2)

### B.1 What the owner needs

**Needed now (three fields):**
1. **Medicine name** as printed by the supplier.
2. **MRP** (maximum retail price printed on the pack).
3. **Rate** (the printed price the supplier charges the shop, per unit).

**Not now (seen later):** quantity, free items, expiry, batch, HSN, GST percent, discount. Their raw text stays stored with each line, so they can be shown later without re-photographing (`D24`).

**What the owner wants from these three fields:**
- A **medicine database** that fills itself from confirmed bills (`FR-CAT-07` to `FR-CAT-11` in v1.1).
- **Automatic price tracking:** if a supplier changes a medicine's price (for example raises it), the new price is recorded automatically and a **dated timeline** of every change is kept, so the owner can see when a price went up and by how much.
- **Comparison across suppliers:** which supplier is cheapest for the same medicine right now.

### B.2 Dependencies and slices

Price history needs to know that two printed names are the **same medicine**. So it depends on the catalog and name matching.

| Slice | Content |
|---|---|
| **2L: Simple lines** (v1.2) | Show name, MRP, rate; a `verified` flag on each line; hidden self-check. **From this slice on, keep storing every line from confirmed bills** (no history is lost; it can be rebuilt later). |
| **Phase 2a: Catalog and matching** | Product, Variant, Pack, aliases, fuzzy match on brand text only (strength and pack exact), review queue, merge tool, kinds `medicine`, `veterinary`, `general` (v1.1 section 7.1 and 12.3). |
| **Phase 2b: Prices** | `PriceObservation`, `PriceChange`, alerts, medicine page with timeline, supplier comparison, "Price changes" report (`FR-PRC-*`). |

`PriceObservation` is **derived** from confirmed, verified `BillLine` rows plus their catalog matches. It can be rebuilt at any time, which is why lines must be stored from Slice 2L onward even before matching exists.

### B.3 Pitfalls the design must cope with

1. **Printed rate is not the real cost.** Discounts, free items ("10+1") and schemes change what the shop truly pays, and they are hidden in Phase 1 (`D35`).
2. **Same medicine, different pack or unit.** Rate per strip versus per box, and 10s versus 15s. Pack text must be kept and matched exactly (`D34`).
3. **GST inclusive or exclusive.** Rates are usually printed before GST. Store as printed and never mix.
4. **OCR misreads** create false hikes. Verification (`D32`) and the 30 percent check (`D33`) exist for this.
5. **Supplier name variants** for the same medicine need aliases (Phase 2a) before comparison means anything.
6. **Late-entered bills** (`FR-PRC-03`).

### B.4 Tests

- Synthetic price sequences: up, down, unchanged, same price from two suppliers.
- A 40 percent spike caused by a misread digit becomes `needs_check`, not an alert.
- A late-entered older bill reorders the timeline and recomputes neighbours.
- 10s and 15s packs of one brand do not produce a price change.
- Rebuild from lines gives the same observations as incremental creation.
- Cross-supplier comparison picks the right cheapest supplier and shows "printed rate".

---
