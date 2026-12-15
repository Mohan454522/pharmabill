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
   Start-PharmaBill test
   ```

## 2. Start / Stop
1. **Double-click `Start-PharmaBill.bat`** (the PharmaBill Control Panel) in the `pharmabill` folder and press **1** (or Enter). It applies database updates, starts PharmaBill in the background and opens the browser. You can close the window; PharmaBill keeps running.
2. **After every update, do the same: press 1.** If an older version is still running, it is stopped and the new one started. The version badge at the top of every page shows which version is live.
3. The menu also has **2 Stop**, **3 Status and Wi-Fi address**, **4 Open in browser** and **5 Run tests**.
4. On the shop PC browser, open **`http://localhost:8090`**.
5. On first launch, enter your **Shop Name** and **Your Name**. Then verify the **Start** page shows **`http://<PC-LAN-IP>:8090`**, **App Version**, **Server Started**, and its QR code.

## 3. Windows Firewall (Private Shop Wi-Fi Only)
1. Confirm the shop PC's Wi-Fi profile is set to **Private** (Windows Settings -> Network & internet -> Wi-Fi -> Shop network -> Network profile type = **Private**).
2. When **Windows Defender Firewall** prompts the first time PharmaBill starts:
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
- To restore: stop the app (menu option 2), copy the chosen `pharmabill-YYYYMMDD-HHMMSS.db` over `data\pharmabill.db` (delete `pharmabill.db-wal` and `-shm` first), and start it again.

---

## Phone First-Test & Trial Reminder
- Photograph one real bill, upload one WhatsApp PDF, and test one two-page bill from your phone.
- Add a browser shortcut to the phone home screen (`http://<PC-LAN-IP>:8090`).
- When collecting ~25 more real bills for evaluation, run `.venv\Scripts\python.exe -m app.ocr.eval --folder <folder>` once (keep `sample/` and real bills out of Git).
