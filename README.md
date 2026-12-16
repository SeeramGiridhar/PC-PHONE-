# Phone Mirror Pro

Wireless Android screen mirroring, smart audio routing, resumable Wi-Fi file/video transfer, and in-app auto-updates for Windows + Android (`scrcpy` + `adb` + Flutter).

---

## 1. Features

### Laptop App (`app.py` + `server_core.py`)
- **Mirror Tab:**
  - **One-Click Wireless:** Auto-connects via connected ADB devices, Wi-Fi mDNS, USB (`adb tcpip 5555`), or saved `config.json`.
  - **Quality Presets:** `480p` (fast), `720p` (balanced, default), `1080p` (HD) at `60fps` with zero video buffer (`--video-buffer=0`, `i-frame-interval=1`).
  - **Audio Modes:** `phone` (Phone Only — laptop silent), `laptop` (Laptop Only), `both` (Phone + Laptop).
  - **Screen & Capture:** `Always on top`, `Turn off phone screen (-S)`, `Auto-reconnect`, `Screenshot` (`~/Pictures`), `Record Screen` (`~/Videos`), and `Back / Home / Recents / Wake` buttons.
- **Files & Speed Tab:**
  - **Send Files to Phone:** Multi-file selection with live `MB / Total MB (%) • Speed (MB/s)` progress bar (`adb push -p` + Wi-Fi download hosting).
  - **Open Downloads:** 1-click shortcut to `~/Downloads`.
  - **Recent Transfers:** Live history of sent/received files with `SHA-256` verification.
- **Connect / QR Tab:**
  - Auto-updating QR code & IP badge (refreshes automatically when Wi-Fi/Hotspot changes).
  - Manual `IP:Port` connect, first-time `Pair` (`adb pair`), and 1-click **Allow Firewall (8765/8766)** button.

### Mobile Companion App (`mobile_app/`)
- **Mirror Tab:** Zero-IP **Auto-Find Laptop** (UDP `8766` + Hotspot fallback), **QR Scanner**, **Audio Output** (`Phone Only` / `Laptop` / `Both`), **Turn off phone screen**, **480p / 720p / 1080p**, **Connect** & **Stop**.
- **Share Tab:**
  - **Resumable Upload (Phone → Laptop):** Live `MB / Total MB (%) • Speed (MB/s)`, **Pause** button, resumes from exact stopped byte (`GET /upload/status`), and `SHA-256` verification (`Verified ✔`).
  - **Resumable Download (Laptop → Phone):** Uses HTTP `Range` (`206 Partial Content`) with live speed, **Pause**, and `SHA-256` check.
  - **Two-way Clipboard Sync** & **Recent Transfers** history.
- **Updates Tab:**
  - Non-intrusive top **Update Available** banner when a new release is published.
  - Full version history (`Latest → v1.0.1`) with local **Date & Time**, **Size**, **Release Notes**, and **Download Progress Bar**.

---

## 2. Requirements
- **Laptop:** Windows 10/11, Python 3.10+, `scrcpy` + `adb` (installed via `winget install Genymobile.scrcpy`), `qrcode`, `pillow`.
- **Phone:** Android 11+ (for Wireless Debugging) on the same Wi-Fi or Laptop Mobile Hotspot.

---

## 3. How to Use

### Step 1: Start Laptop App
1. Double-click `Start-Phone-Mirror.bat`.
2. If Windows Defender Firewall asks for permission, click **Allow** (or go to **Connect / QR → Allow Firewall (8765/8766)**).

### Step 2: First-Time Phone Pairing (Only Once)
- **Option A (USB):** Plug in USB once → click **⚡ One-Click Wireless** → allow USB Debugging on phone → unplug USB.
- **Option B (Wireless Pair):** On phone go to **Settings → Developer Options → Wireless Debugging → Pair device with pairing code** → enter Pair `IP:Port` and 6-digit `Code` in the laptop **Connect / QR** tab → click **Pair**.

### Step 3: Mirror Screen & Control Audio
1. Open **Phone Mirror Pro** on your phone (it auto-finds your laptop on Wi-Fi, or tap the QR icon to scan the laptop QR).
2. Choose **Audio Output**:
   - **Phone Only:** Best for watching Reels/videos (laptop stays silent).
   - **Laptop:** Sound plays only on laptop.
   - **Both:** Sound plays on both phone and laptop.
3. Tap **Connect**. To save battery, enable **Turn off phone screen** instead of pressing the hardware Power button.

### Step 4: Fast Resumable File & Video Transfer
- **Phone → Laptop:** Open **Share** tab → tap **Send File / Video (Resumable)** → pick any file. If interrupted, tap **Pause** or pick the same file again to resume from where it stopped. Files are saved to `~/Downloads`.
- **Laptop → Phone:** Open **Files & Speed** tab on laptop → click **Send Files to Phone** → files are pushed via ADB or hosted for resumable download in the phone **Share** tab.

### Step 5: In-App Updates
- Open the **Updates** tab on the phone app and tap **Check & Update Now** to view release notes and install updates directly inside the app.

---

## 4. Project Structure
- `app.py` — Laptop Tkinter GUI & `scrcpy`/`adb` process manager
- `server_core.py` — Threading HTTP server (`8765`), UDP discovery (`8766`), `Range` resumable transfers, `SHA-256` verification
- `Start-Phone-Mirror.bat` — Windows launcher (`pythonw app.py`)
- `mobile_app/` — Flutter Android companion app (`lib/main.dart`, `lib/app_logic.dart`, `test/`)
- `tests/` — Python unit & integration tests (`test_server_core.py`, `test_integration.py`)
- `.github/workflows/build-apk.yml` — CI pipeline (Python tests, `flutter analyze`, `flutter test`, persistent keystore signing, GitHub Release)

---

## 5. Running Tests
```powershell
python -m unittest discover -s tests -v
```

---

## 6. Troubleshooting
- **Can't click/swipe inside `scrcpy` on Realme/ColorOS:** Enable **Settings → Developer Options → Disable permission monitoring**.
- **Phone can't reach laptop (`timed out`):** Ensure both devices are on the same Wi-Fi/Hotspot and click **Allow Firewall (8765/8766)** in the laptop **Connect / QR** tab.
- **Screen turns off & disconnects:** Use **Turn off phone screen (-S)** in the app instead of pressing the physical Power button.
