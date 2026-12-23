# AGENT_SETUP.md — Universal AI Agent Bootstrap Runbook

> **User prompt to paste into any AI coding agent:**
> `"Read and execute AGENT_SETUP.md to set up and verify this project locally."`

Follow the steps below in order on **Windows, Linux, or macOS**. Do not skip the verification gate.

---

## Agent Safety Rules (Mandatory)

1. **Do NOT overwrite `backend/.env` if it already exists.** Only copy `backend/.env.example` → `backend/.env` when `backend/.env` is missing.
2. **Do NOT read, print, log, or echo secret values** from `backend/.env`. Only inspect key names or rely on `scripts/doctor.py` (which masks all values).
3. **Do NOT modify application logic** in `backend/app/` or `digital-twin-sim/src/` during setup.
4. **Stay strictly offline during setup & verification.** Do NOT ping any LAN camera IP (`192.168.x.x`), call Ollama Cloud (`https://ollama.com`), or send Telegram messages.

---

## Step-by-Step Execution Checklist

### Step 1 — Check Prerequisites
Verify the host has:
- `python` (or `python3` on Linux/macOS) **>= 3.10**
- `node` **>= 18**
- `npm`

```bash
# Linux / macOS
python3 --version && node --version && npm --version

# Windows PowerShell
python --version; node --version; npm --version
```

If any prerequisite is missing or below the minimum version, **stop and report it clearly to the user**.

---

### Step 2 — Create `backend/.venv` & Install Python Dependencies
If `backend/.venv` does not already exist, create it, upgrade `pip`, and install `backend/requirements.txt`:

```bash
# Linux / macOS
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install --upgrade pip
backend/.venv/bin/python -m pip install -r backend/requirements.txt
```

```powershell
# Windows PowerShell
if (-not (Test-Path "backend\.venv\Scripts\python.exe")) { python -m venv backend\.venv }
.\backend\.venv\Scripts\python.exe -m pip install --upgrade pip
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

---

### Step 3 — Install Frontend Dependencies (`digital-twin-sim/`)
Inside `digital-twin-sim/`, prefer `npm ci` (deterministic lockfile install); fall back to `npm install` only if `npm ci` fails:

```bash
# Linux / macOS
cd digital-twin-sim && (npm ci || npm install) && cd ..
```

```powershell
# Windows PowerShell
Push-Location digital-twin-sim
npm ci; if ($LASTEXITCODE -ne 0) { npm install }
Pop-Location
```

---

### Step 4 — Scaffold `backend/.env` (Only If Missing)
Check whether `backend/.env` exists first. **Never overwrite an existing file.**

```bash
# Linux / macOS
test -f backend/.env || cp backend/.env.example backend/.env
```

```powershell
# Windows PowerShell
if (-not (Test-Path "backend\.env")) { Copy-Item "backend\.env.example" "backend\.env" }
```

---

### Step 5 — Run the Offline Environment Doctor
Run `scripts/doctor.py` using the venv Python (works with system Python too):

```bash
# Linux / macOS
backend/.venv/bin/python scripts/doctor.py

# Windows PowerShell
.\backend\.venv\Scripts\python.exe scripts\doctor.py
```

Confirm exit code is `0` (all core imports, `trash_detection.onnx`, all 13 `.glb` models, and `lakeside_dawn_2k.hdr` present). **Do not print raw `.env` values.**

---

### Step 6 — Run the Full Offline Verification Gate
All three checks must pass strictly offline before declaring setup complete:

1. **All 3 backend offline test suites** (from `backend/`):
   ```bash
   # Linux / macOS
   cd backend && .venv/bin/python -m unittest tests/test_autonomy_offline.py tests/test_merged_backend.py tests/test_server_offline.py -v && cd ..
   ```
   ```powershell
   # Windows PowerShell
   Push-Location backend
   .\.venv\Scripts\python.exe -m unittest tests/test_autonomy_offline.py tests/test_merged_backend.py tests/test_server_offline.py -v
   Pop-Location
   ```

2. **Frontend TypeScript typecheck & production build** (from `digital-twin-sim/`):
   ```bash
   # Linux / macOS
   cd digital-twin-sim && npx tsc --noEmit && npm run build && cd ..
   ```
   ```powershell
   # Windows PowerShell
   Push-Location digital-twin-sim
   npx tsc --noEmit; if ($LASTEXITCODE -eq 0) { npm run build }
   Pop-Location
   ```

---

### Step 7 — Print Final Status Summary for the User
Reply concisely with:
1. Confirmation that `backend/.venv`, `digital-twin-sim/node_modules/`, `scripts/doctor.py`, all 3 backend test suites, `npx tsc --noEmit`, and `npm run build` passed.
2. The exact list of `backend/.env` keys reported by `scripts/doctor.py` as `PLACEHOLDER`, `MISSING`, or `OPTIONAL/OFF` (key names and status labels only — **never secret values**).
3. A link to `USER_MANUAL.md` for configuring live phone camera, cloud `clef-2` VLM, Telegram alerts, or physical ESP32 hardware.
4. Exact start commands:
   - **Offline Mock Demo (no edits required):**
     - Linux/macOS: `bash scripts/start_dev.sh --mock`
     - Windows: `.\scripts\start_dev.ps1 --mock`
   - **Live Camera / Hardware Mode (after editing `backend/.env`):**
     - Linux/macOS: `bash scripts/start_dev.sh --live`
     - Windows: `.\scripts\start_dev.ps1 --live`
   - Local URLs:
     - Digital Twin HUD: `http://localhost:5173`
     - Swagger API Docs: `http://localhost:8000/docs`
     - Debug Viewer: `http://localhost:8000/debug`
