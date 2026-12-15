# Shop PC One-Page Setup Checklist (Slice 1A Trial)

Follow these steps once on the shop Windows PC before running the 1-week trial alongside the paper notebooks.

---

## 1. Python & Pinned Packages
1. Ensure **Python 3.12** (or **3.14.4**, verified on this PC) is installed without requiring admin rights.
2. In the `pharmabill` folder, create and install the virtual environment with the pinned dependencies from `pyproject.toml` (including Windows Application Control-safe pins `opencv-python-headless==4.11.0.86` and `pypdfium2==5.15.2`):
   ```cmd
   python -m venv .venv
   .venv\Scripts\python.exe -m pip install --upgrade pip
   .venv\Scripts\python.exe -m pip install -e ".[dev]"
   ```
   *(Skip this step if `.venv\` is already present and working on the shop PC.)*
3. Warm up RapidOCR models once while internet is connected so offline OCR (`NFR-02`) works later without internet:
   ```cmd
   run.bat test
   ```

## 2. Database Migration & Start / Stop Server
**Easiest option:** Double-click **`Start-PharmaBill.bat`** in the `pharmabill` folder to open the one-key menu (**1: Start**, **2: Stop**, **3: Restart**, **4: Status**, **5: Open Browser**, **6: Migrate**, **7: Run Tests**).

Or from Command Prompt:
1. Run migrations once (safe to re-run — `run.bat start` also applies migrations automatically):
   ```cmd
   run.bat migrate
   ```
2. Start or stop PharmaBill cleanly in the background:
   ```cmd
   run.bat start
   run.bat stop
   run.bat status
   ```
   *(If port `8090` is already in use, use another port such as `run.bat start 8091`. Or use `run.bat run` if you prefer a foreground window where `Ctrl+C` stops the server.)*
3. **Restart the server after every update:** Run **`run.bat restart`** (or press **`[3]`** in `Start-PharmaBill.bat`), then refresh your browser. Check **App Version** and **Server Started** on the Start page to confirm the new version is live.
4. On the shop PC browser, open **`http://localhost:8090`**.
5. On first launch, enter your **Shop Name** and **Your Name**. Then verify the **Start** page shows **`http://<PC-LAN-IP>:8090`**, **App Version**, **Server Started**, and its QR code.

## 3. Windows Firewall (Private Shop Wi-Fi Only)
1. Confirm the shop PC's Wi-Fi profile is set to **Private** (Windows Settings -> Network & internet -> Wi-Fi -> Shop network -> Network profile type = **Private**).
2. When **Windows Defender Firewall** prompts on first run of `run.bat run`:
   - Check **Private networks** (leave Public unchecked).
   - Click **Allow access**.
3. Test from your phone on the **same shop Wi-Fi**: scan the Start page QR code (or type `http://<PC-LAN-IP>:8090`). The "Who is using this device?" screen must load cleanly.

## 4. Fixed Address in the Router (No Port Forwarding)
1. Log in to the shop Wi-Fi router admin page -> **DHCP Reservation / Address Reservation**.
2. Bind the shop PC's Wi-Fi MAC address to its current LAN IP (for example, `192.168.1.7`) so the address does not change after a router or PC reboot.
3. Confirm **no port forwarding** or DMZ rule points to the shop PC (PharmaBill must stay LAN-only).

## 5. Disable Sleep While Plugged In
1. Open **Windows Settings -> System -> Power & sleep** (or **Power & battery**).
2. Under **When plugged in**:
   - **Screen** may turn off (optional, e.g., 15 minutes).
   - **Sleep**: set to **Never** so staff phones do not lose connection during the day.

## 6. Backups (automatic)
- The app copies the database into `data\backups\` every day while it runs (and at start-up if the last copy is over a day old). The newest 14 copies are kept. The home page shows the last copy and has a **Backup now** button.
- These copies are on the same disk. To survive a disk failure, add a second place in `.env`, for example a Google Drive or OneDrive folder or a USB drive:
  `PHARMABILL_BACKUP_COPY_DIR=G:\My Drive\PharmaBill-backup`
  Each daily copy then also goes there, and bill photos not yet copied are added.
- To restore: stop the app (`run.bat stop`), copy the chosen `pharmabill-YYYYMMDD-HHMMSS.db` over `data\pharmabill.db` (delete `pharmabill.db-wal` and `-shm` first), and start it again.

---

## Phone First-Test & Trial Reminder
- Photograph one real bill, upload one WhatsApp PDF, and test one two-page bill from your phone.
- Add a browser shortcut to the phone home screen (`http://<PC-LAN-IP>:8090`).
- When collecting ~25 more real bills for evaluation, run `run.bat eval-ocr <folder>` once (keep `sample/` and real bills out of Git).
