#!/usr/bin/env bash
# Start the unified backend and Digital Twin frontend together.
# Usage:
#   ./scripts/start_dev.sh          (defaults to --mock)
#   ./scripts/start_dev.sh --mock   (strictly offline synthetic camera)
#   ./scripts/start_dev.sh --live   (uses CAMERA_URL from backend/.env)

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
SIM_DIR="$ROOT_DIR/digital-twin-sim"
VENV_PYTHON="$BACKEND_DIR/.venv/bin/python"

MODE="--mock"
if [ "${1:-}" = "--live" ]; then
  MODE="--live"
elif [ "${1:-}" = "--mock" ] || [ -z "${1:-}" ]; then
  MODE="--mock"
else
  echo "Usage: $0 [--mock | --live]" >&2
  exit 2
fi

if [ ! -x "$VENV_PYTHON" ]; then
  echo "ERROR: backend/.venv not found. Run ./scripts/setup.sh first." >&2
  exit 1
fi

BACKEND_ARGS=(-m app.main --include-frame)
if [ "$MODE" = "--mock" ]; then
  BACKEND_ARGS=( -m app.main --mock --include-frame )
fi

echo "=================================================="
echo "Autonomous Aquatic Waste Collector ($MODE)"
echo "  Digital Twin : http://localhost:5173"
echo "  API Docs     : http://localhost:8000/docs"
echo "  Debug Feed   : http://localhost:8000/debug"
echo "Press Ctrl+C to stop both processes."
echo "=================================================="

BACKEND_PID=""
FRONTEND_PID=""

cleanup() {
  if [ -n "$FRONTEND_PID" ] && kill -0 "$FRONTEND_PID" 2>/dev/null; then
    kill "$FRONTEND_PID" 2>/dev/null || true
  fi
  if [ -n "$BACKEND_PID" ] && kill -0 "$BACKEND_PID" 2>/dev/null; then
    kill "$BACKEND_PID" 2>/dev/null || true
  fi
}
trap cleanup INT TERM EXIT

(cd "$BACKEND_DIR" && "$VENV_PYTHON" "${BACKEND_ARGS[@]}") &
BACKEND_PID=$!

(cd "$SIM_DIR" && npm run dev) &
FRONTEND_PID=$!

wait "$BACKEND_PID" "$FRONTEND_PID"
