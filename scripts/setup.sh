#!/usr/bin/env bash
# Idempotent one-command setup for Linux / macOS
# Usage: ./scripts/setup.sh

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
SIM_DIR="$ROOT_DIR/digital-twin-sim"
VENV_DIR="$BACKEND_DIR/.venv"

echo "=== Autonomous Aquatic Waste Collector Setup (Linux/macOS) ==="

# 1. Check prerequisites
if command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN="python3"
elif command -v python >/dev/null 2>&1; then
  PYTHON_BIN="python"
else
  echo "ERROR: Python >= 3.10 is required but not found on PATH." >&2
  exit 1
fi

"$PYTHON_BIN" - <<'PY'
import sys
if sys.version_info < (3, 10):
    raise SystemExit(f"ERROR: Python >= 3.10 required, found {sys.version.split()[0]}")
print(f"[OK] Python {sys.version.split()[0]}")
PY

if ! command -v node >/dev/null 2>&1; then
  echo "ERROR: Node.js >= 18 is required but not found on PATH." >&2
  exit 1
fi
NODE_MAJOR="$(node -p "process.versions.node.split('.')[0]")"
if [ "$NODE_MAJOR" -lt 18 ]; then
  echo "ERROR: Node.js >= 18 required, found $(node -v)." >&2
  exit 1
fi
echo "[OK] Node $(node -v) / npm $(npm -v)"

# 2. Create backend/.venv if missing and install dependencies
if [ ! -x "$VENV_DIR/bin/python" ]; then
  echo "--- Creating backend/.venv ---"
  "$PYTHON_BIN" -m venv "$VENV_DIR"
else
  echo "[OK] backend/.venv already exists"
fi

echo "--- Installing Python dependencies ---"
"$VENV_DIR/bin/python" -m pip install --upgrade pip
"$VENV_DIR/bin/python" -m pip install -r "$BACKEND_DIR/requirements.txt"

# 3. Install frontend dependencies
echo "--- Installing frontend npm dependencies ---"
cd "$SIM_DIR"
if [ -f "package-lock.json" ]; then
  npm ci || npm install
else
  npm install
fi

# 4. Scaffold backend/.env without overwriting existing file
cd "$ROOT_DIR"
if [ ! -f "$BACKEND_DIR/.env" ]; then
  cp "$BACKEND_DIR/.env.example" "$BACKEND_DIR/.env"
  echo "[OK] Created backend/.env from backend/.env.example"
else
  echo "[OK] backend/.env already exists (not overwritten)"
fi

# 5. Run doctor check
echo "--- Running scripts/doctor.py ---"
"$VENV_DIR/bin/python" "$ROOT_DIR/scripts/doctor.py"

# 6. Offline verification suite
echo "--- Running backend offline tests ---"
cd "$BACKEND_DIR"
"$VENV_DIR/bin/python" -m unittest tests/test_autonomy_offline.py tests/test_merged_backend.py tests/test_server_offline.py -v

echo "--- Running frontend typecheck & build ---"
cd "$SIM_DIR"
npx tsc --noEmit
npm run build

echo ""
echo "=== Setup complete! ==="
echo "Offline demo: ./scripts/start_dev.sh --mock"
echo "Live camera:  ./scripts/start_dev.sh --live"
echo "Manual setup: see USER_MANUAL.md"
