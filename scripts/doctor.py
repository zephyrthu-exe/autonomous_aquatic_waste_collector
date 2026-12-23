#!/usr/bin/env python3
"""Offline environment & asset health checker for autonomous_aquatic_waste_collector.

Pure Python standard library — runs cleanly before or after venv activation.
NEVER prints, logs, or echoes secret values from backend/.env; only inspects
key names and placeholder/toggle status.
"""

from __future__ import annotations

from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
ENV_FILE = BACKEND_DIR / ".env"
ENV_EXAMPLE = BACKEND_DIR / ".env.example"
SIM_DIR = ROOT / "digital-twin-sim"
ONNX_MODEL = ROOT / "trash_detection_model" / "trash_detection.onnx"
MODELS_DIR = SIM_DIR / "public" / "models"
HDR_TEXTURE = SIM_DIR / "public" / "textures" / "lakeside_dawn_2k.hdr"

REQUIRED_GLB_FILES: Tuple[str, ...] = (
    "boat.glb",
    "plastic_bottle.glb",
    "plastic_bag.glb",
    "leaf.glb",
    "cup_container.glb",
    "can.glb",
    "styrofoam_chunk.glb",
    "snack_wrapper.glb",
    "generic_debris.glb",
    "home_marker.glb",
    "shore_bank.glb",
    "branch.glb",
    "obstacle_piling.glb",
)

CORE_IMPORTS: Tuple[str, ...] = (
    "onnxruntime",
    "fastapi",
    "uvicorn",
    "httpx",
    "cv2",
    "websockets",
    "pydantic",
    "dotenv",
)

PLACEHOLDER_VALUES = {
    "",
    "your_device_token_here",
    "replace-with-your-own-random-token",
    "replace_me",
    "changeme",
    "your_ollama_api_key_here",
    "your_telegram_bot_token_here",
    "your_telegram_chat_id_here",
    "http://<phone-ip>:8080/shot.jpg",
    "http://<esp32-ip>/capture",
}


def find_venv_python() -> Path | None:
    candidates = (
        BACKEND_DIR / ".venv" / "Scripts" / "python.exe",
        BACKEND_DIR / ".venv" / "bin" / "python",
        BACKEND_DIR / ".venv" / "bin" / "python3",
    )
    for path in candidates:
        if path.is_file():
            return path
    return None


def fmt_size(num_bytes: int) -> str:
    if num_bytes >= 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.2f} MB"
    if num_bytes >= 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes} B"


def parse_version_major(cmd: List[str]) -> Tuple[bool, str, int]:
    exe = shutil.which(cmd[0])
    if not exe:
        return False, "not found", 0
    try:
        proc = subprocess.run(
            [exe, *cmd[1:]],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        raw = (proc.stdout or proc.stderr).strip().splitlines()
        text = raw[0].strip() if raw else "unknown"
        match = re.search(r"(\d+)\.(\d+)", text)
        major = int(match.group(1)) if match else 0
        return proc.returncode == 0, text, major
    except Exception as exc:
        return False, str(exc), 0


def check_imports(python_exe: Path) -> Tuple[List[str], List[str]]:
    code = (
        "import importlib, json; "
        f"mods={list(CORE_IMPORTS)!r}; "
        "missing=[]; "
        "\nfor m in mods:\n"
        "  try:\n"
        "    importlib.import_module(m)\n"
        "  except Exception:\n"
        "    missing.append(m)\n"
        "print(json.dumps(missing))"
    )
    try:
        proc = subprocess.run(
            [str(python_exe), "-c", code],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if proc.returncode != 0:
            return [], list(CORE_IMPORTS)
        import json

        missing = json.loads(proc.stdout.strip().splitlines()[-1])
        ok = [m for m in CORE_IMPORTS if m not in missing]
        return ok, missing
    except Exception:
        return [], list(CORE_IMPORTS)


def classify_env_file(env_path: Path) -> Dict[str, str]:
    """Read backend/.env strictly in memory and classify ONLY status (never return values)."""
    statuses: Dict[str, str] = {}
    if not env_path.is_file():
        return statuses

    raw_text = env_path.read_text(encoding="utf-8", errors="replace")
    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        val_lower = val.lower()

        if key in ("USE_VLM", "TELEGRAM_ENABLED", "AUTO_START_AUTONOMOUS", "REQUIRE_AUTH_FOR_READS", "SAVE_EVENT_SNAPSHOTS"):
            if val_lower in ("1", "true", "yes"):
                statuses[key] = "TRUE"
            elif val_lower in ("0", "false", "no"):
                statuses[key] = "FALSE"
            else:
                statuses[key] = "SET"
        elif key == "CAMERA_URL":
            if not val or "<phone-ip>" in val_lower or "<esp32-ip>" in val_lower or val_lower in PLACEHOLDER_VALUES:
                statuses[key] = "PLACEHOLDER"
            else:
                statuses[key] = "CONFIGURED"
        elif key == "ESP32_UDP_HOST":
            statuses[key] = "CONFIGURED" if val and val_lower not in PLACEHOLDER_VALUES else "EMPTY"
        elif val_lower in PLACEHOLDER_VALUES:
            statuses[key] = "PLACEHOLDER"
        else:
            statuses[key] = "CONFIGURED"
    return statuses


def status_of(statuses: Dict[str, str], key: str, *, default_missing: str = "MISSING") -> str:
    return statuses.get(key, default_missing)


def print_row(label: str, status: str, note: str) -> None:
    print(f"  {label:<38} {status:<13} {note}")


def main() -> int:
    critical_failures: List[str] = []

    print("=" * 78)
    print("Autonomous Aquatic Waste Collector - Offline Environment Doctor")
    print("=" * 78)

    # 1. Runtime Tools
    print("\n[1] Runtime Prerequisites")
    py_ok = sys.version_info >= (3, 10)
    print_row(
        "Python (>= 3.10)",
        "OK" if py_ok else "FAIL",
        f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
    )
    if not py_ok:
        critical_failures.append("Python >= 3.10 is required")

    node_ok, node_ver, node_major = parse_version_major(["node", "--version"])
    node_valid = node_ok and node_major >= 18
    print_row("Node.js (>= 18)", "OK" if node_valid else "FAIL", node_ver)
    if not node_valid:
        critical_failures.append("Node.js >= 18 is required")

    npm_ok, npm_ver, _ = parse_version_major(["npm.cmd" if shutil.which("npm.cmd") else "npm", "--version"])
    print_row("npm", "OK" if npm_ok else "FAIL", npm_ver)
    if not npm_ok:
        critical_failures.append("npm is required")

    # 2. Backend venv & packages
    print("\n[2] Backend Virtual Environment & Core Imports")
    venv_py = find_venv_python()
    if venv_py is None:
        print_row("backend/.venv", "FAIL", "Missing - run scripts/setup.sh or scripts/setup.ps1")
        critical_failures.append("backend/.venv is missing")
    else:
        print_row("backend/.venv", "OK", str(venv_py.relative_to(ROOT)))
        ok_mods, missing_mods = check_imports(venv_py)
        if not missing_mods:
            print_row("Core Python packages", "OK", f"{len(ok_mods)}/{len(CORE_IMPORTS)} importable")
        else:
            print_row("Core Python packages", "FAIL", f"Missing: {', '.join(missing_mods)}")
            critical_failures.append(f"Missing Python packages in backend/.venv: {', '.join(missing_mods)}")

    # 3. Frontend dependencies
    print("\n[3] Frontend Dependencies (digital-twin-sim)")
    lockfile = SIM_DIR / "package-lock.json"
    node_modules = SIM_DIR / "node_modules"
    print_row(
        "package-lock.json",
        "OK" if lockfile.is_file() else "WARN",
        fmt_size(lockfile.stat().st_size) if lockfile.is_file() else "missing",
    )
    if node_modules.is_dir():
        print_row("node_modules/", "OK", "installed")
    else:
        print_row("node_modules/", "FAIL", "missing - run npm ci in digital-twin-sim/")
        critical_failures.append("digital-twin-sim/node_modules is missing")

    # 4. Runtime AI & 3D Assets
    print("\n[4] Runtime Assets (ONNX Model, .glb Models, HDR Environment)")
    if ONNX_MODEL.is_file():
        print_row("trash_detection.onnx", "OK", fmt_size(ONNX_MODEL.stat().st_size))
    else:
        print_row("trash_detection.onnx", "FAIL", f"missing at {ONNX_MODEL.relative_to(ROOT)}")
        critical_failures.append("trash_detection_model/trash_detection.onnx is missing")

    missing_glbs: List[str] = []
    total_glb_bytes = 0
    for name in REQUIRED_GLB_FILES:
        path = MODELS_DIR / name
        if path.is_file():
            total_glb_bytes += path.stat().st_size
        else:
            missing_glbs.append(name)

    if not missing_glbs:
        print_row(
            f"3D .glb assets ({len(REQUIRED_GLB_FILES)}/{len(REQUIRED_GLB_FILES)})",
            "OK",
            f"total {fmt_size(total_glb_bytes)}",
        )
    else:
        print_row(
            f"3D .glb assets ({len(REQUIRED_GLB_FILES) - len(missing_glbs)}/{len(REQUIRED_GLB_FILES)})",
            "FAIL",
            f"missing: {', '.join(missing_glbs)}",
        )
        critical_failures.append(f"Missing .glb models: {', '.join(missing_glbs)}")

    if HDR_TEXTURE.is_file():
        print_row("lakeside_dawn_2k.hdr", "OK", fmt_size(HDR_TEXTURE.stat().st_size))
    else:
        print_row("lakeside_dawn_2k.hdr", "FAIL", f"missing at {HDR_TEXTURE.relative_to(ROOT)}")
        critical_failures.append("digital-twin-sim/public/textures/lakeside_dawn_2k.hdr is missing")

    # 5. backend/.env Key Status (NEVER prints values!)
    print("\n[5] backend/.env Mode Readiness (key presence only - no secrets shown)")
    if not ENV_FILE.is_file():
        print_row("backend/.env", "MISSING", "copy backend/.env.example to backend/.env")
        if ENV_EXAMPLE.is_file():
            print_row("backend/.env.example", "OK", "template available")
        statuses: Dict[str, str] = {}
    else:
        print_row("backend/.env", "OK", "present (values hidden)")
        statuses = classify_env_file(ENV_FILE)

    # Mode 1: Offline Mock Demo
    print_row("Mode: Offline Mock (--mock)", "CONFIGURED", "no .env edits required")

    # Mode 2: Live Camera (YOLO only)
    cam_st = status_of(statuses, "CAMERA_URL")
    if cam_st == "CONFIGURED":
        print_row("Mode: Live Camera (YOLO only)", "CONFIGURED", "CAMERA_URL set")
    elif cam_st == "PLACEHOLDER":
        print_row("Mode: Live Camera (YOLO only)", "PLACEHOLDER", "edit CAMERA_URL in backend/.env")
    else:
        print_row("Mode: Live Camera (YOLO only)", "MISSING", "CAMERA_URL missing from backend/.env")

    # Mode 3: Cloud VLM (clef-2)
    use_vlm = status_of(statuses, "USE_VLM", default_missing="MISSING")
    ollama_key = status_of(statuses, "OLLAMA_API_KEY")
    if use_vlm == "FALSE":
        print_row("Mode: Cloud VLM (clef-2)", "OPTIONAL/OFF", "USE_VLM=false (YOLO-only fallback)")
    elif ollama_key == "CONFIGURED":
        print_row("Mode: Cloud VLM (clef-2)", "CONFIGURED", "OLLAMA_API_KEY set, USE_VLM enabled")
    elif ollama_key == "PLACEHOLDER":
        print_row("Mode: Cloud VLM (clef-2)", "PLACEHOLDER", "set OLLAMA_API_KEY or set USE_VLM=false")
    else:
        print_row("Mode: Cloud VLM (clef-2)", "MISSING", "OLLAMA_API_KEY missing (falls back cleanly)")

    # Mode 4: Telegram Alerts
    tg_en = status_of(statuses, "TELEGRAM_ENABLED", default_missing="MISSING")
    tg_tok = status_of(statuses, "TELEGRAM_BOT_TOKEN")
    tg_chat = status_of(statuses, "TELEGRAM_CHAT_ID")
    if tg_en in ("FALSE", "MISSING"):
        print_row("Mode: Telegram Alerts", "OPTIONAL/OFF", "TELEGRAM_ENABLED=false")
    elif tg_tok == "CONFIGURED" and tg_chat == "CONFIGURED":
        print_row("Mode: Telegram Alerts", "CONFIGURED", "bot token & chat ID set")
    elif "PLACEHOLDER" in (tg_tok, tg_chat):
        print_row("Mode: Telegram Alerts", "PLACEHOLDER", "set TELEGRAM_BOT_TOKEN & TELEGRAM_CHAT_ID")
    else:
        print_row("Mode: Telegram Alerts", "MISSING", "missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID")

    # Mode 5: Real Boat Hardware (REST DEVICE_TOKEN + UDP PWM)
    dev_tok = status_of(statuses, "DEVICE_TOKEN")
    udp_host = status_of(statuses, "ESP32_UDP_HOST", default_missing="EMPTY")
    if dev_tok == "CONFIGURED":
        udp_note = "UDP PWM configured" if udp_host == "CONFIGURED" else "UDP PWM optional/off"
        print_row("Mode: Real Boat Hardware", "CONFIGURED", f"DEVICE_TOKEN set ({udp_note})")
    elif dev_tok == "PLACEHOLDER":
        print_row("Mode: Real Boat Hardware", "PLACEHOLDER", "set DEVICE_TOKEN (required for ESP32 REST)")
    else:
        print_row("Mode: Real Boat Hardware", "MISSING", "DEVICE_TOKEN missing (503 in live mode)")

    # Key-level summary for optional/remaining fields
    print("\n[6] Individual backend/.env Key Status")
    tracked_keys = (
        "DEVICE_TOKEN",
        "REQUIRE_AUTH_FOR_READS",
        "COMMAND_LEASE_SECONDS",
        "SAVE_EVENT_SNAPSHOTS",
        "CAMERA_URL",
        "AUTO_START_AUTONOMOUS",
        "SERVER_HOST",
        "SERVER_PORT",
        "CORS_ORIGINS",
        "USE_VLM",
        "OLLAMA_API_KEY",
        "OLLAMA_BASE_URL",
        "CLEF_MODEL",
        "TELEGRAM_ENABLED",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
        "TELEGRAM_BATCH_CLEAR_FRAMES",
        "SIM_BASE_LAT",
        "SIM_BASE_LON",
        "ESP32_UDP_HOST",
        "ESP32_UDP_PORT",
        "APP_ENV",
    )
    for k in tracked_keys:
        st = statuses.get(k, "OPTIONAL/OFF" if k in ("ESP32_UDP_HOST", "APP_ENV") else "MISSING")
        note = "not set (uses code default)" if st in ("MISSING", "EMPTY") else ""
        if st == "OPTIONAL/OFF":
            note = "unset (optional)"
        print_row(k, st, note)

    print("\n" + "=" * 78)
    if critical_failures:
        print("RESULT: FAIL - Core offline environment is incomplete:")
        for item in critical_failures:
            print(f"  - {item}")
        print("=" * 78)
        return 1

    print("RESULT: PASS - Core offline environment is healthy and ready to run.")
    print("Next step: see USER_MANUAL.md to configure optional live/cloud/hardware keys.")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
