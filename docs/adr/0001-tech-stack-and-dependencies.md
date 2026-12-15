# ADR 0001: Core Stack, Python 3.14 Deviation, and Windows Dependencies

- **Date:** 2026-12-01 (updated 2026-12-02)
- **Status:** Accepted

## Context
PharmaBill runs locally on a single Windows shop PC (without Docker, Postgres, or Node at runtime) and serves staff phones over the shop Wi-Fi.

## Deviations & Platform Constraints
1. **Python 3.14.4 Deviation from PRD `D8`:**
   - `PRD.md` Decision `D8` recommends Python 3.12 (avoiding 3.13+ until OCR wheels exist for Windows).
   - The shop/development PC has **Python 3.14.4** installed (`C:\Users\mohan\AppData\Local\Python\bin\python.exe`). All required binary wheels for Windows (`onnxruntime 1.32.0`, `rapidocr 3.10.0`, `pymupdf 1.27.2.3`, `opencv-python-headless 4.11.0.86`, `pillow 13.0.0`, `numpy 2.5.5`) were tested and verified to install and execute offline on Python 3.14.4.
   - Note: `Section 3 wins` rule applies if switching later to a portable Python 3.12 bundle in Slice 3 (`NFR-01`); code remains Python >=3.11 compatible.
2. **Windows Application Control Policy Blocking:**
   - On Windows, installing the newest PyPI releases `opencv-python-headless==5.1.0.95` (`cv2.pyd`) and `pymupdf==2.2` (`_mupdf.pyd`) triggered `ImportError: DLL load failed ... An Application Control policy has blocked this file`.
   - Resolution: `pyproject.toml` pins **`opencv-python-headless==4.11.0.86`** and **`pymupdf==1.27.2.3`**, both of which pass Windows Application Control cleanly without bypassing or weakening host security policies.
3. **PowerShell Execution Policy:**
   - Windows default ExecutionPolicy blocks unsigned `.ps1` scripts; [Start-PharmaBill.bat](../../Start-PharmaBill.bat) is used instead of a `.ps1` script, for direct Command Prompt / double-click usage.

## Decisions & Dependency Reasons
- **FastAPI + Uvicorn:** Lightweight async/sync ASGI web server serving HTML and JSON endpoints cleanly over LAN.
- **SQLAlchemy 2.x + Alembic + SQLite (WAL mode):** Single-file transactional database with schema migrations from empty.
- **Pydantic + pydantic-settings:** Strict request/config validation.
- **Jinja2 + python-multipart:** Server-rendered mobile-first HTML templates and file uploads without a Node build step.
- **python-ulid:** Globally unique, time-sortable 26-char IDs (`D9`).
- **qrcode[pil] + Pillow:** Generates the LAN URL QR code for the Start page and assists safe image loading/EXIF handling.
- **opencv-python-headless==4.11.0.86 + numpy:** Fast offline image preprocessing (orientation check, grayscale/contrast/deskew) without GUI dependencies.
- **pymupdf==1.27.2.3:** Embedded text extraction from digital PDFs and PNG preview rendering for phone viewers.
- **rapidocr + onnxruntime:** Local, offline OCR engine (`D18`), primary engine without requiring system `tesseract.exe`.
- **pyyaml:** Supplier layout rule files as human-editable YAML (`D6` / Rule 6).
- **pytest + httpx (dev):** Unit, integration, and ASGI client tests.
