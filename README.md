# Autonomous Aquatic Waste Collector

A simulation-driven, PVC-catamaran aquatic waste collection system developed as a cornerstone project for the **Electronic Devices** subject at the **University of Information Technology (UIT), Myanmar**.

It combines a unified **FastAPI** backend (hybrid edge-plus-cloud vision, decoupled 20 Hz damped-PD autonomy, water quality grading, SQLite WAL persistence, and optional Telegram reporting) with a real-time **React + TypeScript + Three.js Digital Twin** (`AquaTwin`).

### Key Capabilities
- **Hybrid Edge + Cloud Vision:** Local ONNX Runtime single-class `"trash"` YOLO (`trash_detection.onnx`, letterboxed `640×640`, 3-frame debounce) paired with optional async single-pass `clef-2` VLM verification via Ollama Cloud (`/v1/systemone`) to classify 8 debris categories, basket fit (`25 cm` intake), glare rejection, and water surface condition.
- **Decoupled 20 Hz Autonomy & Control:** Slow vision loop locks projected `(world_x, world_z)` targets inside the `±9.9 m × ±4.15 m` canal geofence; a separate 20 Hz (`50 ms`) control loop runs damped PD steering (`Kp=1.15`, `Kd=0.35`, `5°` deadband, `60°/45°` pivot hysteresis, `2.8 /s` PWM slew limiting), automated rake control (`0° / 45°`), and 6-slot auto Return-to-Home (RTH).
- **Water Quality Grading Engine:** Combines **TDS Meter v1.0** (`tds_ppm` or temperature-compensated `tds_raw_voltage`), **DS18B20** water temperature (`temperature_c`), optional pH/turbidity probes, `clef-2` visual surface condition, and trash count into unified `A`–`F` bilingual grades (real hardware telemetry prioritized over `--mock` fallback).
- **3D Digital Twin & Telemetry HUD (`digital-twin-sim/`):** Three.js + PBR `.glb` assets, differential-drive kinematics with TT-motor deadzone (`|pwm| < 0.14`), live phone-synced 3D camera FOV cone + minimap wedge, latency strip, and real-time water quality badge.
- **Production-Oriented IoT Backend (`backend/app/`):** SQLite WAL (`aquatic_waste.db`) via non-blocking `asyncio.to_thread` (`run_db`), event-only JPEG snapshot archiving, constant-time `x-device-token` auth, and 15 s lease/heartbeat/ack mission commands.

---

## Quick Start (Two Zero-Friction Paths)

### Path A — Set Up With an AI Agent (Recommended)
Clone the repository and paste this single prompt into any AI coding agent (Claude Code, Antigravity, Cursor, Codex, etc.):

```text
Read and execute AGENT_SETUP.md to set up and verify this project locally.
```

### Path B — Manual 1-Command Setup

**Windows (PowerShell):**
```powershell
.\scripts\setup.ps1
.\scripts\start_dev.ps1 --mock
```

**Linux / macOS:**
```bash
bash scripts/setup.sh
bash scripts/start_dev.sh --mock
```

To connect a phone IP camera, cloud `clef-2` VLM, Telegram alerts, or physical ESP32 hardware, configure `backend/.env` using [`USER_MANUAL.md`](USER_MANUAL.md), then launch with `--live`:
- Windows: `.\scripts\start_dev.ps1 --live`
- Linux/macOS: `bash scripts/start_dev.sh --live`

**Local URLs:**
- **Digital Twin HUD:** `http://localhost:5173`
- **FastAPI Swagger UI:** `http://localhost:8000/docs`
- **Debug Viewer:** `http://localhost:8000/debug`

---

## System Architecture

```mermaid
flowchart LR
    subgraph L1["1. Input and Hardware Layer"]
        MOCK["Offline mock Generator<br/>640x480 synthetic frames"]
        PHONE["Android IP Webcam<br/>/shot.jpg and /sensors.json"]
        ESP_CAM["ESP32-CAM<br/>/capture JPEG"]
        ESP_MCU["ESP32 MCU<br/>TDS v1.0, DS18B20, GPS<br/>Compass, Paddles, Rake"]
    end

    subgraph L2["2. Perception and Cloud Decision Layer"]
        FBUF["Single-Slot RAM FrameBuffer<br/>Zero continuous disk writes"]
        YOLO["ONNX Runtime YOLO<br/>trash_detection.onnx 640x640<br/>3-frame DebounceFilter"]
        VLM["Optional Async clef-2 VLM<br/>Ollama Cloud /v1/systemone<br/>is_real_trash, fits_basket<br/>8 categories, surface condition"]
    end

    subgraph L3["3. Decoupled Autonomy and Control Layer"]
        LOCK["Target Projection and Lock<br/>2D to 3D world_x, world_z<br/>9.9m x 4.15m geofence"]
        FSM["AutonomyFSM and 20 Hz PD Loop<br/>50ms, Kp=1.15, Kd=0.35, 5 deg deadband<br/>60/45 deg pivot, 2.8/s slew<br/>Rake 0/45 deg, 6-slot RTH"]
    end

    subgraph L4["4. Persistence, Water Quality and IoT API"]
        API["FastAPI REST API<br/>/api/v1/telemetry, /images<br/>/commands, x-device-token"]
        WQ["Water Quality Engine<br/>TDS, DS18B20, VLM surface<br/>Trash count to Grade A-F"]
        DB["SQLite WAL aquatic_waste.db<br/>asyncio.to_thread run_db<br/>Event-only JPEGs"]
        TG["Async Telegram Bot Hook<br/>Batch photo and Burmese report"]
    end

    subgraph L5["5. 3D Digital Twin and Telemetry HUD"]
        WS["WebSocket Hub /ws<br/>detection_frame and steering_update"]
        UDP["Optional Non-Blocking UDP<br/>ESP32_UDP_HOST:4210"]
        SIM["React, TypeScript, Three.js<br/>SimWorld, BoatController<br/>WebSocketAdapter, glb PBR"]
    end

    MOCK --> FBUF
    PHONE -->|"HTTP Pull"| FBUF
    ESP_CAM -->|"HTTP Pull"| FBUF
    PHONE -.->|"/sensors.json"| LOCK
    FBUF --> YOLO
    YOLO -->|"Confirmed Track"| VLM
    YOLO -->|"2D BBox"| LOCK
    VLM -.->|"vlm_decision, category"| LOCK
    VLM -.->|"water_surface_condition"| WQ
    LOCK --> FSM
    FSM --> WS
    FSM -.->|"PWM JSON"| UDP
    UDP -.-> ESP_MCU

    ESP_MCU -->|"POST /api/v1/telemetry"| API
    ESP_MCU -->|"POST /api/v1/images"| API
    API -->|"Mission Orders 15s Lease"| ESP_MCU
    ESP_MCU -->|"Heartbeat and Ack"| API
    API --> WQ
    WQ --> DB
    API --> DB
    YOLO -.->|"Event Snapshot"| DB
    WQ --> TG
    WS -->|"Frames and Steering"| SIM
    SIM -->|"Pose and Control"| WS
```

### Architecture Layer Breakdown

1. **Input & Hardware Layer**
   - **Offline `--mock` Mode:** Generates drifting synthetic `640×480` water frames in memory (`MockFrameSource`) with simulated spatial TDS/temperature/pH values.
   - **Phone HIL (`IP Webcam`):** Pulls JPEG frames from `/shot.jpg` and optional phone orientation from `/sensors.json` (`rot_vector` / `game_rot_vector` / `orientation` / `mag+accel` via `backend/app/services/phone_sensors.py`).
   - **Physical Catamaran (`ESP32-CAM` + `ESP32 MCU`):** Pulls camera snapshots from `/capture`; receives sensor telemetry (TDS Meter v1.0, DS18B20, optional pH/turbidity, GPS, heading, battery) over authenticated REST.

2. **Perception & Cloud Decision Layer (`backend/app/services/`)**
   - **`FrameBuffer` (`pipeline.py`):** Thread-safe single-slot RAM buffer holding only the latest frame (no continuous disk writes).
   - **Local ONNX YOLO (`yolo_onnx.py`):** Pure ONNX Runtime detector loading `trash_detection_model/trash_detection.onnx` with letterboxed `640×640` input, single class `"trash"`, `CONF_THRESHOLD=0.35`, `IOU_THRESHOLD=0.45`, and 3-frame `DebounceFilter`.
   - **Optional `clef-2` VLM (`vlm_clef2.py`):** Non-blocking async client posting the full frame with a single thin red bounding box (no text label) as raw base64 JPEG to Ollama Cloud `/v1/systemone`. Evaluates `is_real_trash`, `fits_basket` (25 cm intake), `trash_category` (`plastic_bottle`, `plastic_bag`, `leaf`, `cup_container`, `can`, `styrofoam`, `chips_bag`, `generic_debris`), and `water_surface_condition`. Falls back cleanly to `generic_debris` (`collect`) when `USE_VLM=false` or `OLLAMA_API_KEY` is absent.

3. **Decoupled Autonomy & Control Layer (`backend/app/services/autonomy.py`)**
   - **Target Lock (Slow Vision Loop):** Projects confirmed 2D bounding boxes onto `(world_x, 0, world_z)` using blended monocular distance + camera yaw and locks them inside the aligned `±9.9 m × ±4.15 m` canal geofence (`GEOFENCE_HALF_X_M`, `GEOFENCE_HALF_Z_M`), preventing desk-test target drift.
   - **20 Hz Control Loop (`CONTROL_LOOP_INTERVAL_SEC = 0.05`):** Runs strictly on locked targets without waiting for YOLO or VLM. Uses damped PD steering (`STEER_KP=1.15`, `STEER_KD=0.35`), `5°` heading deadband, `60°` enter / `45°` exit pivot hysteresis, and `2.8 /s` PWM slew-rate limiting.
   - **FSM Lifecycle:** `SCANNING` (while async track-level `vlm_decision` verifies `pending → collect / ignore`) → `APPROACHING` (opens rake to `45°` within `1.25 m`) → `COLLECTING` (`1.15 s`) → `COOLDOWN` (`1.0 s`) → `RTH` (at 6-slot full basket or manual request) → `UNLOADING` (`1.15 s` at `(0.0, -3.60)`).

4. **Persistence, Water Quality & IoT API Layer (`backend/app/`)**
   - **SQLite WAL (`database/connection.py`, `database/models.py`):** Stores `telemetry`, `images`, and `commands` in `backend/storage/aquatic_waste.db` using `asyncio.to_thread` (`run_db`) so DB I/O never blocks the asyncio event loop.
   - **Water Quality Engine (`services/water_quality.py`):** Auto-converts raw TDS Meter v1.0 voltage (`tds_raw_voltage`) using the DFRobot/Gravity cubic curve with 2%/°C temperature compensation referenced to `25.0 °C` (from DS18B20 `temperature_c`). Combines TDS (40%), temperature (15%), VLM surface state (20%), trash count (15%), optional pH (5%), and optional turbidity (5%) into weighted `A`–`F` scores, prioritizing real hardware telemetry over `--mock` fallback.
   - **Event-Only Snapshots & Telegram (`services/hooks.py`):** Archives JPEGs only on discrete events (`confirmed_trash`, `batch_report`, or explicit uploads) under `backend/storage/images/`. Async Telegram Bot sends pre-collection photos with GPS + Burmese water-quality summary after `TELEGRAM_BATCH_CLEAR_FRAMES=3` clear frames.

5. **3D Digital Twin & Telemetry HUD (`digital-twin-sim/src/`)**
   - Built with **React 19**, **TypeScript**, **Three.js 0.180**, **Zustand**, **Tailwind CSS v4**, and **Vite 6**.
   - `SimWorld.ts`, `BoatController.ts`, and `WebSocketAdapter.ts` mirror exact differential-drive kinematics with TT-motor deadzone (`|pwm| < 0.14`), 6 discrete basket slots, baked-PBR `.glb` assets, `lakeside_dawn_2k.hdr` lighting, live phone-synced 3D camera FOV cone + minimap wedge, and HUD chips (`FSM State`, `L/R PWM`, `Rake°`, `Cam/YOLO/VLM ms`, `WQ` grade).

### Protocol & Control-Channel Architecture

| Responsibility | Protocol / Channel | Endpoint / Target | Persistence |
|---|---|---|---|
| **Camera Frames** | HTTP Pull (JPEG) | `/shot.jpg` (IP Webcam) or `/capture` (ESP32-CAM) | RAM-only single-slot `FrameBuffer` |
| **Phone Orientation** | HTTP Pull (JSON) | `/sensors.json` (auto-derived from `CAMERA_URL`) | In-memory only |
| **Real-Time Steering** (`pwm_left`, `pwm_right`, `rake_deg`) | In-memory 20 Hz WebSocket + optional non-blocking UDP | `/ws` + optional `ESP32_UDP_HOST:4210` | **Never** persisted to SQLite |
| **High-Level Mission Orders** (`SEARCH`, `APPROACH`, `COLLECT`, `RETURN`, `STOP`) | Authenticated HTTP REST (`x-device-token`) | `/api/v1/commands`, `/next/{device_id}`, `/{id}/heartbeat`, `/{id}/ack` | SQLite WAL (15 s lease/heartbeat/ack) |
| **Telemetry & Event Snapshots** | Authenticated HTTP REST (`x-device-token` on writes; optional on reads) | `POST/GET /api/v1/telemetry`, `GET /api/v1/telemetry/latest`, `POST/GET /api/v1/images` | SQLite WAL + `backend/storage/images/` |
| **Decision VLM & Alerts** | Async HTTPS | Ollama Cloud `/v1/systemone`, Telegram Bot API | Event snapshot metadata only |

---

## Supported Operating Modes

| Mode | Command | What Runs | Required `backend/.env` Config |
|---|---|---|---|
| **Mode 1: Pure Offline `--mock` Demo** | `scripts/start_dev.* --mock` | Synthetic `640×480` frames, local ONNX YOLO, 20 Hz FSM, simulated TDS/Temp/GPS, full 3D Digital Twin | **None** |
| **Mode 2: Live Phone HIL (YOLO-only)** | `scripts/start_dev.* --live` | Phone `/shot.jpg` + `/sensors.json`, local ONNX YOLO, 3D FOV cone sync, 20 Hz FSM | `CAMERA_URL`, `USE_VLM=false` |
| **Mode 3: Live Phone HIL + Cloud `clef-2` VLM** | `scripts/start_dev.* --live` | Everything in Mode 2 + async `clef-2` classification, glare filtering, surface grading, optional Telegram reports | `CAMERA_URL`, `USE_VLM=true`, `OLLAMA_API_KEY` (+ optional `TELEGRAM_*`) |
| **Mode 4: Physical Catamaran Hardware** | `scripts/start_dev.* --live` | ESP32-CAM `/capture`, TDS v1.0 + DS18B20 telemetry, mission command queue, optional UDP 20 Hz PWM | `DEVICE_TOKEN`, `CAMERA_URL`, optional `ESP32_UDP_HOST` / `ESP32_UDP_PORT` (+ VLM/Telegram) |

---

## Repository Structure

```text
autonomous_aquatic_waste_collector/
├── AGENT_SETUP.md                  # Universal AI coding agent bootstrap runbook
├── USER_MANUAL.md                  # Tiered .env guide, IP Webcam setup, HUD & troubleshooting
├── README.md                       # Project overview, Quick Start & System Architecture
├── lakeside_dawn_2k.hdr            # Source HDR environment map (tracked copy also in public/textures/)
├── 3D_Models/                      # Original exported Blender .glb assets
├── trash_detection_model/
│   ├── trash_detection.onnx        # Active single-class "trash" YOLO model (ONNX Runtime)
│   ├── trash_detection.pt          # Source PyTorch checkpoint
│   ├── results.csv                 # Training metrics
│   └── test_eval_plots/            # Evaluation figures
├── scripts/
│   ├── doctor.py                   # Pure-stdlib offline environment & asset checker (masks secrets)
│   ├── setup.sh / setup.ps1        # Idempotent one-command setup scripts
│   └── start_dev.sh / start_dev.ps1# Launchers for --mock and --live modes
├── backend/
│   ├── .env.example                # Safe template documenting all active backend env vars
│   ├── requirements.txt            # Pinned Python 3.10–3.14 dependencies
│   ├── debug.html                  # Browser debug stream viewer (/debug)
│   ├── app/
│   │   ├── config.py               # Unified configuration & .env loader
│   │   ├── main.py                 # FastAPI app, lifespan loops & CLI entrypoint
│   │   ├── api/                    # REST routers: auth.py, telemetry.py, images.py, commands.py
│   │   ├── database/               # connection.py (WAL + run_db), models.py (schema & CRUD)
│   │   ├── schemas/                # Pydantic schemas: telemetry.py, commands.py
│   │   ├── services/               # yolo_onnx, vlm_clef2, pipeline, autonomy, water_quality, phone_sensors, hooks
│   │   └── websocket/              # digital_twin.py (/ws hub & VisionPipelineService)
│   └── tests/                      # Strictly offline unittest suites
│       ├── test_autonomy_offline.py
│       ├── test_merged_backend.py
│       └── test_server_offline.py
└── digital-twin-sim/
    ├── package.json                # React 19 / Three.js / Vite / TypeScript config
    ├── package-lock.json           # Deterministic npm lockfile
    ├── public/
    │   ├── models/*.glb            # All 13 runtime 3D assets (boat, debris, shore, piling, home)
    │   └── textures/lakeside_dawn_2k.hdr
    └── src/
        ├── adapters/               # SimulationAdapter.ts, WebSocketAdapter.ts
        ├── components/             # ActionBar, EspCamWindow, MinimapHUD, ProgressLogBox, TopCompassBar, LoadingScreen
        ├── engine/                 # SimWorld, BoatController, AssetLoader, LitterSpawner, SkyDome, VisionSim
        ├── state/                  # useSimStore.ts (Zustand store)
        ├── App.tsx                 # HUD layout & AquaTwin status/WQ chips
        └── types.ts                # Shared types & WORLD_CONFIG
```

---

## Documentation & Offline Verification

- **Agent Bootstrap:** [`AGENT_SETUP.md`](AGENT_SETUP.md)
- **Human Manual & `.env` Table:** [`USER_MANUAL.md`](USER_MANUAL.md)
- **Interactive API Docs:** `http://localhost:8000/docs` (when backend is running)
- **Debug Stream Viewer:** `http://localhost:8000/debug` (when backend is running)

Run the full offline verification suite anytime:

```bash
# 1. Environment & asset doctor (safe — never prints .env values)
backend/.venv/bin/python scripts/doctor.py      # Linux/macOS
.\backend\.venv\Scripts\python.exe scripts\doctor.py  # Windows

# 2. Backend offline unittest suites (run from backend/)
python -m unittest tests/test_autonomy_offline.py tests/test_merged_backend.py tests/test_server_offline.py -v

# 3. Frontend typecheck & production build (run from digital-twin-sim/)
npx tsc --noEmit && npm run build
```

---

## License
See [`LICENSE`](LICENSE) for details.
