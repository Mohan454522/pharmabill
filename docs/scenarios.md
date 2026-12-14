# PharmaBill Real-World Capture & Multi-Bill Grouping Scenarios

This reference documents every multi-bill, multi-page, duplicate, and extra-page pattern handled by Slice 1C (**Smart batch**) and verified in `tests/golden/scenarios/` and `tests/unit/test_pages_and_grouping.py`.

## Capture & Ordering Design

- **Capture timestamp ordering (`D27` / `FR-CAP-15`)**: When multiple files are selected on phone or PC, JavaScript reads `File.lastModified` for every file into `last_modified_json`. `create_smart_batch` sorts files chronologically before falling back to selection order.
- **Safety guarantee (`D26`)**: Smart batch **suggests, never silently commits**. Nothing creates Draft rows until the staff confirms **Create bills** on Group Review. Ambiguous or unreadable pages always render as `Not sure` (`pre_selected=False`).
- **Page-subtotal protection (`FR-OCR-14` / `FR-OCR-15`)**: `parser.py` explicitly excludes `Page Total`, `Carried Forward`, `C/F`, `B/F`, and `Sub Total` from grand-total candidates, and picks the final non-annexure summary page when `len(pages) > 1`. Existing 6 golden bills and 22 real `sample/` bills stay at `100.0%`.

## Scenario Matrix (`S1`–`S15`)

| ID | Real-World Scenario | Signals Used by `app/ocr/pages.py` | Expected Behaviour |
|---|---|---|---|
| **S1** | Stack of unrelated 1-page bills photographed in a single batch | Each page has distinct GSTIN / bill number + final grand total | Split into 1 bill per page (`Sure` / `Likely`) |
| **S2** | Multi-page bill (`Page 1 of 2` header + `Page 2 of 2` summary, matching real `sample/134340+134347` & `134401+134409`) | Matching bill number, matching GSTIN, `Page x of y`, continuous `S.No.`, final grand total on last page | Merge into one multi-page bill (`Sure`), extract header from page 1 and total from final page |
| **S3** | Multi-page bill where page 1 omits bill number or only prints `Page Total` / `C/F` | Continuation marker `Contd.` / `C/F` + `B/F` / `Page Total`, no final total on page 1 | Merge `Page 1 -> Page 2`, never mistake `C/F` subtotal for bill total |
| **S4** | 3–5 page long wholesale invoice | Consistent GSTIN / `Page x of N` sequence or serial range `1..30` without intermediate totals | Group all pages of the bill cleanly in page order |
| **S5** | Same supplier, 2 separate bills in one batch (`INV-101` and `INV-102`) | Different bill numbers AND page 1 already has its own final grand total | Never merge separate bills; warn staff on consecutive bill numbers to double check |
| **S6** | Multi-page bill captured in reverse order (`Page 2` before `Page 1`) | Page marker (`2/2` before `1/2`), `header_page` vs `final_page` | Reorder pages `[Page 1, Page 2]` automatically inside the suggested group |
| **S7** | Scrambled / interleaved photos from different bills (without clear link) | Different suppliers / mismatched `B/F` / different bill numbers | Split cleanly or mark unclear joins `Not sure` (never confidently merge wrong bills) |
| **S8** | Exact duplicate photo uploaded twice (exact SHA-256 or identical text fingerprint) | High normalized text similarity / SHA-256 duplicate within batch | Second photo pulled out to **Duplicate review** (`Keep both` / `Attach as copy` / `Ignore`) |
| **S9** | `Original for Buyer` + `Duplicate for Transporter` / office copy | Printed copy stamp (`Original`, `Duplicate`, `Triplicate`) with same GSTIN + bill no + total | Grouped to Duplicate review pointing to primary group, fixed in `<= 2` taps |
| **S10** | Blank, blurry, cropped, or partial low-confidence shot | `ocr_confidence < 0.45`, missing both bill number and total | Marked `Not sure` (`pre_selected=False`), warning raised, never auto-merged |
| **S11** | Non-bill wholesale papers (payment receipt, cheque slip, delivery challan) | Title / keyword classifier (`doc_type`: `payment_receipt`, `delivery_challan`) | Placed in **Non-bill / Extra Pages** card (`Attach to bill` / `Treat as separate bill` / `Ignore`) |
| **S12** | Credit Note / Sales Return mixed into bill stack | Title classifier (`doc_type='credit_note'`) | Flagged distinctly in Non-bill / Credit Note review (`Treat as separate bill` / `Attach` / `Ignore`) |
| **S13** | Multi-page PDF containing 2–3 separate feeder-scanned bills | Per-page classification on PDF pages -> independent clusters per bill | Auto-split on Group Review; on `Create bills`, `pypdfium2` splits single-page derived PDFs (`is_original=False`) preserving original PDF untouched |
| **S14** | Batch/expiry summary sheet or terms page behind an invoice | Annexure classifier (`is_annexure=True`) | Attached as `extra_page_ids` (stays on bill with `page_role='extra'`, skipped by header/total parser) |
| **S15** | Unknown layout / hand-written slip or brand-new format with ambiguous cues | Weak header/total cues, fails confident linking checks | Always labeled `Not sure` (`pre_selected=False`) so human ticks before creating Drafts |

## Real Multi-Page Ground Truth (`sample/`)

- `IMG_20261203_134340.jpg` + `IMG_20261203_134347.jpg`: **SRI GANAPATHI PHARRMA** · Bill `CB-26-189543` (`2026-11-26`) · Total `1855.00` (Page 1 has header/items; Page 2 has final tax summary & Net Amt).
- `IMG_20261203_134401.jpg` + `IMG_20261203_134409.jpg`: **SRI GANAPATHI PHARRMA** · Bill `CB-26-186413` (`2026-11-25`) · Total `3742.00`.

## Grouping Correction Log (`FR-CAP-20`)

Every confirmed Smart batch records a `GroupingLog` row (`suggested_groups_count`, `final_groups_count`, `edits_count`, `edit_types_json`, `zero_edit`) viewable anytime on **`/batches/report`**.
