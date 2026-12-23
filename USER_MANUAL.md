# USER_MANUAL.md — Configuration & Operating Manual

This guide explains how to configure `backend/.env`, connect a phone camera or physical ESP32 catamaran, and operate the **AquaTwin** 3D Digital Twin HUD.

---

## 1. Quick Overview: Automated vs. Manual Setup

| What | Handled By | Requires Human Action? |
|---|---|---|
| Python virtual environment (`backend/.venv`) & `pip` packages | `AGENT_SETUP.md` / `scripts/setup.*` | No |
| Frontend packages (`digital-twin-sim/node_modules`) | `AGENT_SETUP.md` / `scripts/setup.*` | No |
| Creating `backend/.env` from `backend/.env.example` (if missing) | `AGENT_SETUP.md` / `scripts/setup.*` | No |
| Verifying ONNX model, 13 `.glb` models, HDR texture, & offline tests | `scripts/doctor.py` + test suite | No |
| Camera LAN IP, Cloud VLM API key, Telegram Bot token, Hardware `DEVICE_TOKEN` | **You** (edit `backend/.env`) | **Yes** (only for Tiers 2–4) |

---

## 2. Exact Manual Configuration Table (`backend/.env`)

### Tier 1 — Instant Offline Demo (`--mock`)
*No manual edits needed.* Run `scripts/start_dev.ps1 --mock` (Windows) or `bash scripts/start_dev.sh --mock` (Linux/macOS) immediately after setup.

---

### Tier 2 — Live Phone Camera (Offline YOLO Only, `USE_VLM=false`)

| Field Name | File Path | Required For | Where to Get It / Example Value | Behavior if Left Default |
|---|---|---|---|---|
| `CAMERA_URL` | `backend/.env` | Live phone camera frame pull | Android **IP Webcam** screen IP, e.g. `http://192.168.1.50:8080/shot.jpg` | Startup exits with error in `--live` mode (placeholder detected) |
| `USE_VLM` | `backend/.env` | Offline YOLO-only mode | `false` | Defaults to `true`; if `OLLAMA_API_KEY` is unset, falls back cleanly to `generic_debris` |
| `AUTO_START_AUTONOMOUS` | `backend/.env` | Auto-start FSM navigation | `true` (default) or `false` | Starts autonomous navigation automatically on boot |
| `INVERT_PHONE_YAW` | `backend/.env` (optional) | Fix reversed left/right phone yaw | `true` or `false` (can also toggle live via **`[Flip L/R]`** button) | Defaults to `false` |

---

### Tier 3 — Full Autonomous Cloud AI (`clef-2` VLM + Telegram Reports)

| Field Name | File Path | Required For | Where to Get It / Example Value | Behavior if Left Default |
|---|---|---|---|---|
| `USE_VLM` | `backend/.env` | Enable cloud visual verification | `true` | `true`, but skips cloud calls unless `OLLAMA_API_KEY` is configured |
| `OLLAMA_API_KEY` | `backend/.env` | Authenticate to Ollama Cloud `/v1/systemone` | Your Ollama Cloud account API key | Logs startup warning; every YOLO track falls back to `category='generic_debris'` (`collect`) |
| `OLLAMA_BASE_URL` | `backend/.env` | Ollama Cloud API base URL | `https://ollama.com` | Uses `https://ollama.com` |
| `CLEF_MODEL` | `backend/.env` | Decision VLM model name | `clef-2` | Uses `clef-2` |
| `TELEGRAM_ENABLED` | `backend/.env` | Enable batch photo + Burmese water report | `true` | Defaults to `false` (no Telegram alerts sent) |
| `TELEGRAM_BOT_TOKEN` | `backend/.env` | Telegram Bot API authentication | Create a bot via `@BotFather` on Telegram | Warns and skips reports if placeholder/empty |
| `TELEGRAM_CHAT_ID` | `backend/.env` | Destination chat / group ID | Message your bot, then check `getUpdates` or `@userinfobot` | Warns and skips reports if placeholder/empty |
| `TELEGRAM_BATCH_CLEAR_FRAMES` | `backend/.env` (optional) | Consecutive clear frames before batch report | `3` (default) | Sends report after 3 consecutive clear frames following a collection batch |
| `SIM_BASE_LAT` | `backend/.env` (optional) | Fallback GPS latitude when no real GPS arrives | e.g. `16.8409` (Yangon default) | Uses `16.8409` in `--mock` or before hardware telemetry is posted |
| `SIM_BASE_LON` | `backend/.env` (optional) | Fallback GPS longitude when no real GPS arrives | e.g. `96.1735` (Yangon default) | Uses `96.1735` in `--mock` or before hardware telemetry is posted |

> **VPN & Local Network Note:**
> Using a local phone IP camera (`http://192.168.x.x:8080/shot.jpg`) **and** the cloud Ollama API (`https://ollama.com`) at the same time requires your PC to reach both the LAN and the Internet simultaneously. If you use a VPN, either **disable the VPN** or enable **"Allow LAN / Local Network Access"** (split tunneling) inside your VPN client. Otherwise, the phone camera feed will time out.

---

### Tier 4 — Physical Catamaran Hardware (ESP32 + Sensors)

| Field Name | File Path | Required For | Where to Get It / Example Value | Behavior if Left Default |
|---|---|---|---|---|
| `DEVICE_TOKEN` | `backend/.env` | Auth header `x-device-token` on protected REST routes | Choose a strong random string (shared between backend & ESP32 firmware) | Returns HTTP `503` on write/command endpoints in `--live` mode (in `--mock` or `APP_ENV=dev`, falls back to `dev-local-token` with a warning) |
| `REQUIRE_AUTH_FOR_READS` | `backend/.env` (optional) | Require `x-device-token` on `GET /api/v1/telemetry` and `GET /api/v1/images` | `false` (default) or `true` | Read endpoints stay open for local HUD / inspection |
| `COMMAND_LEASE_SECONDS` | `backend/.env` (optional) | Mission command lease timeout without heartbeat | `15` (default) | Claimed commands expire after 15 s if no heartbeat arrives |
| `SAVE_EVENT_SNAPSHOTS` | `backend/.env` (optional) | Save event-only JPEGs (`confirmed_trash`, `batch_report`) | `true` (default) or `false` | Saves event JPEGs to `backend/storage/images/` and indexes them in SQLite |
| `CAMERA_URL` | `backend/.env` | ESP32-CAM snapshot endpoint | `http://<esp32-cam-ip>/capture` | Exits with error in `--live` mode if still placeholder |
| `ESP32_UDP_HOST` | `backend/.env` (optional) | Direct non-blocking 20 Hz UDP PWM steering stream | e.g. `192.168.1.75` (leave blank to disable) | Disabled (steering streams over WebSocket `/ws` only) |
| `ESP32_UDP_PORT` | `backend/.env` (optional) | Destination UDP port on ESP32 | `4210` (default) | Uses `4210` when `ESP32_UDP_HOST` is set |
| `APP_ENV` | `backend/.env` (optional) | Allow dev fallback token when `DEVICE_TOKEN` is unset | Leave blank or `production` for real boats; `dev` for local API testing | Treated as non-dev unless `--mock` or `SERVER_MOCK=true` |

#### Sensor & Telemetry Payload Reference (`POST /api/v1/telemetry`)
Required headers:
- `Content-Type: application/json`
- `x-device-token: <your DEVICE_TOKEN>`

Supported water sensors in `sensors`:
- **TDS Meter v1.0:** send **either** `tds_ppm` (0–5000 ppm) **or** `tds_raw_voltage` (0–5.0 V). If only `tds_raw_voltage` is provided, the backend automatically converts it using the standard DFRobot/Gravity TDS v1.0 cubic curve with 2%/°C temperature compensation referenced to `25.0 °C` using `temperature_c` from the **DS18B20** (falling back to `25.0 °C` if omitted).
- **DS18B20:** send `temperature_c` (-10 to 85 °C).
- Optional probes (auto-renormalized into the water quality score when present): `ph` (0–14) and `turbidity_ntu` (>= 0).

Example JSON body:
```json
{
  "device_id": "boat-01",
  "sequence": 42,
  "timestamp": "2026-12-23T05:30:00Z",
  "gps": { "latitude": 16.8409, "longitude": 96.1735 },
  "heading_deg": 125.0,
  "sensors": {
    "tds_raw_voltage": 0.92,
    "temperature_c": 27.4
  },
  "battery_percentage": 84.0
}
```
*(You can pass `"tds_ppm": 215.0` directly instead of `"tds_raw_voltage"` if your ESP32 already converts voltage to ppm.)*

---

## 3. Phone IP Webcam Setup Guide (Step-by-Step)

Install **IP Webcam** (by Thyoni Tech) on an Android phone connected to the same Wi-Fi network (or hotspot) as your PC:

1. **Video Preferences:**
   - **Video resolution:** `640×480`
   - **Photo / Stream quality:** `55–65%`
   - **Orientation:** `Landscape`
2. **Data Logging (Required for live 3D camera direction sync):**
   - Open **Data logging** and **enable** it.
   - Check:
     - **Rotation vector**
     - **Orientation**
     - **Accelerometer**
     - **Magnetometer**
3. **Start Server:** Scroll down and tap **Start server**. Note the IP address displayed on screen (e.g., `http://192.168.1.50:8080`).
4. **Verify in a Browser Before Launching `--live`:**
   - Snapshot feed: `http://<phone-ip>:8080/shot.jpg` (should show a clear landscape photo)
   - Sensor feed: `http://<phone-ip>:8080/sensors.json` (should return non-empty JSON containing `rot_vector`, `orientation`, `accel`, and/or `mag` data arrays)
5. Put `CAMERA_URL=http://<phone-ip>:8080/shot.jpg` in `backend/.env`. (The backend automatically derives `/sensors.json` from `CAMERA_URL`.)

---

## 4. Operating the Digital Twin HUD

### Starting the System
- **Offline Mock Demo:**
  - Windows: `.\scripts\start_dev.ps1 --mock`
  - Linux/macOS: `bash scripts/start_dev.sh --mock`
- **Live Camera / Hardware:**
  - Windows: `.\scripts\start_dev.ps1 --live`
  - Linux/macOS: `bash scripts/start_dev.sh --live`

Open:
- **3D Digital Twin:** `http://localhost:5173`
- **Swagger API Docs:** `http://localhost:8000/docs`
- **Debug Viewer:** `http://localhost:8000/debug`

### Key Controls Inside `EspCamWindow`
- **`[Zero / Align Fwd]`**: Sets the phone's current physical heading as straight ahead relative to the simulated boat's bow. Press once while pointing the phone forward.
- **`[Flip L/R]`**: Inverts left/right camera yaw tracking if rotating the phone left turns the 3D FOV cone right (and vice versa).
- **Manual Aim Slider (`-180°` to `+180°`)**: Appears automatically when phone `/sensors.json` is inactive (e.g. during `--mock` or when Data Logging is off), letting you rotate the camera FOV cone manually.
- **Pan Slider (`-55°` to `+55°`, or `Q`/`E` keys)**: Rotates the virtual servo-mounted camera pan rig.

### Reading the HUD Indicators
- **`FSM State`** (in both the top-left `AquaTwin` chip and bottom-left of `EspCamWindow`): shows `SCANNING`, `APPROACHING`, `COLLECTING`, `COOLDOWN`, `RTH`, or `UNLOADING`.
- **`L:% R:%`** (top-left `AquaTwin` chip): real-time normalized left/right differential paddle PWM (`-100%` to `+100%`).
- **`Rake:°`** (top-left `AquaTwin` chip): automated intake rake angle (`0°` closed/stowed, `45°` open when within `1.25 m` of target).
- **`Cam / YOLO / VLM / Σ ms`** (strip directly under the video viewport in `EspCamWindow`): per-stage latency in milliseconds (`Σ` is total cycle time).
- **`WQ <Grade>`** (pill below `AquaTwin` chip): unified water quality letter grade (`A`–`F`, score `0–100`), TDS (`ppm`), water temperature (`°C`), optional `clef-2` surface state (e.g. `clear`, `murky`, `oil_sheen`), and source tag (`[hw]` when backed by real ESP32 telemetry in SQLite, `[sim]` when using `--mock` fallback).

> **Note on Stationary Desk Testing:**
> When testing with a phone resting on a desk pointing at a real bottle or wrapper, the Digital Twin locks a projected target, drives to it, collects it, and enters a short `COOLDOWN` (`1.0 s`). Because the physical object is still sitting in front of the real camera lens, YOLO will naturally **re-detect the same object** after cooldown expires and run another approach cycle. This is expected behavior in desk Hardware-in-the-Loop (HIL) tests.

### Helpful Keyboard Shortcuts
- `V` — Toggle camera window / detection overlay
- `R` — Trigger Return-to-Home (RTH)
- `L` — Drop simulated litter
- `C` — Toggle Chase / Orbit 3D camera
- `Space` — Collect active candidate manually (when shown)
- `Q` / `E` — Pan camera left / right

---

## 5. Troubleshooting Cheat Sheet

| Symptom | Likely Cause | 1-Line Fix |
|---|---|---|
| `Camera unreachable` or timeout in `--live` | VPN blocking LAN or wrong phone IP | Disable VPN (or enable **Allow LAN / Local Network Access**) and confirm `http://<phone-ip>:8080/shot.jpg` opens in your browser. |
| HUD shows `Manual` instead of `Phone Gyro/Mag` | IP Webcam **Data logging** is turned off | In IP Webcam → **Data logging**, enable logging + check **Rotation vector**, **Orientation**, **Accelerometer**, **Magnetometer**, then refresh `/sensors.json`. |
| HTTP `503 DEVICE_TOKEN is not configured` | Missing or placeholder `DEVICE_TOKEN` in live mode | Set a non-placeholder `DEVICE_TOKEN` in `backend/.env` and restart the backend (or use `--mock` / `APP_ENV=dev` for local dev). |
| Rotating phone left turns 3D cone right | Inverted phone yaw axis | Click **`[Flip L/R]`** inside `EspCamWindow` (or set `INVERT_PHONE_YAW=true` in `backend/.env`). |
| `Errno 10048` / `Address already in use` on port `8000` or `5173` | Previous server process still running | Stop the old terminal/process (or launch backend with `--port 8001` / kill the process listening on `8000` or `5173`). |
| `clef-2` falls back to `generic_debris` | Missing/placeholder `OLLAMA_API_KEY`, `USE_VLM=false`, or no Internet | Add a valid `OLLAMA_API_KEY` in `backend/.env` (or intentionally set `USE_VLM=false` for offline YOLO-only mode). |
| `scripts/doctor.py` reports missing packages | Wrong Python interpreter used | Run `backend/.venv/bin/python scripts/doctor.py` (Linux/macOS) or `.\backend\.venv\Scripts\python.exe scripts\doctor.py` (Windows) after running setup. |
