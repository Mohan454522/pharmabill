# ADR 0002: Reject Fast Box-Aspect-Only Rotation Check

- **Date:** 2026-12-02
- **Status:** Rejected (Experiment Reverted)

## Context
During the Slice 1A trial, `detect_upright_rotation` in `app/ocr/preprocess.py` took ~3.5–6.1 seconds per image on `820px` thumbnail probes before running the full `1650px` RapidOCR pass (`~11.4s` avg on `sample/`). To test whether replacing the slow `820px` text probes with the fast detection-only (`det_820`) box-aspect check (`0°` vs `90°`) could double OCR speed without breaking accuracy, we ran an isolated experiment gated strictly on keeping **100% accuracy** on both `tests/golden/` and `sample/` (including sideways and `180°` rotated bills), with no parser or upload changes.

## Experiment Results (Before vs After)

| Dataset | Before (Full Probes) | After (Box-Aspect Only) | Outcome |
|---|---:|---:|---|
| `tests/golden/` (6 bills) | **100.0%** (`42/42`), `6/6` math OK, **5005 ms** avg | **76.2%** (`32/42`), `4/6` math OK, **2780 ms** avg (`-44.5%`) | **Failed gate** |
| `sample/` (5 bills) | **100.0%** (`35/35`), `5/5` math OK, **11413 ms** avg | **65.7%** (`23/35`), `3/5` math OK, **5943 ms** avg (`-47.9%`) | **Failed gate** |

### Failing Files (After Replacing Probes)
- `tests/golden/golden_02_rot90cw.png` (needed `270°`, received `90°`): missed `bill_no`, `bill_date`, `taxable`, `tax`, `total` (`math_ok=False`).
- `tests/golden/golden_04_rot180_faded.png` (needed `180°`, received `0°`): missed `bill_no`, `bill_date`, `taxable`, `tax`, `total` (`math_ok=False`).
- `sample/IMG_20261123_155143.jpg` (needed `270°`, received `90°`): missed `supplier`, `bill_no`, `bill_date`, `taxable`, `tax`, `total` (`math_ok=False`).
- `sample/IMG_20261123_155335.jpg` (needed `270°`, received `90°`): missed `supplier`, `bill_no`, `bill_date`, `taxable`, `tax`, `total` (`math_ok=False`).

## Decision & Reason
- **Rejected and reverted `app/ocr/preprocess.py`** back to the full orientation-probing pipeline.
- **Reason:** A pure box-aspect ratio separates horizontal text lines from vertical text lines, so **it cannot distinguish `90°` from `270°` or `0°` from `180°`**. When a bill is upside-down (`180°`) or rotated `270°` sideways, vertical coordinates (`header` vs `footer`) and table headers remain inverted relative to parser expectations even when text recognition runs. Relying on EXIF metadata is also unsafe because all 5 real photos in `sample/` carry `EXIF Orientation = 1` despite 4 of 5 being rotated `90°` or `270°`.
- Post-revert verification restored `sample/` to **100.0% (`35/35`)**, `5/5` math OK (`11312 ms` avg), and `pytest -v` passed **24/24** (`35.11s`).
- A two-candidate probe could be tried later only if the trial shows staff waiting, under the same 100% gates.
