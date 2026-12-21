"""Unified configuration for the Autonomous Aquatic Waste Collector backend.

Combines:
- IoT REST API settings (device token auth, SQLite WAL storage, image limits)
- Real-time Vision / ONNX YOLO settings
- Autonomy FSM & 2D->3D projection parameters
- Clef-2 Decision VLM (Ollama Cloud /v1/systemone) settings
- Phone orientation sync (/sensors.json) settings
- Telegram batch reporting & simulated fallback GPS settings
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Final

from dotenv import load_dotenv

# Paths
APP_DIR: Final[Path] = Path(__file__).resolve().parent
BACKEND_DIR: Final[Path] = APP_DIR.parent
PROJECT_ROOT: Final[Path] = BACKEND_DIR.parent
MODELS_DIR: Final[Path] = BACKEND_DIR / "models"
LEGACY_MODEL_DIR: Final[Path] = PROJECT_ROOT / "trash_detection_model"
STORAGE_DIR: Final[Path] = BACKEND_DIR / "storage"
IMAGE_DIR: Final[Path] = STORAGE_DIR / "images"
DATABASE_PATH: Final[Path] = Path(
    os.getenv("DATABASE_PATH", str(STORAGE_DIR / "aquatic_waste.db"))
)

# Load backend/.env if present (never overrides explicit shell environment variables)
ENV_FILE: Final[Path] = BACKEND_DIR / ".env"
load_dotenv(dotenv_path=ENV_FILE, override=False)

_config_logger = logging.getLogger("catamaran.config")

# --- Hardware IoT REST API & Security ---
DEVICE_TOKEN: Final[str] = os.getenv("DEVICE_TOKEN", "").strip()
REQUIRE_AUTH_FOR_READS: Final[bool] = os.getenv("REQUIRE_AUTH_FOR_READS", "false").lower() in (
    "1",
    "true",
    "yes",
)
COMMAND_LEASE_SECONDS: Final[int] = int(os.getenv("COMMAND_LEASE_SECONDS", "15"))
MAX_IMAGE_SIZE: Final[int] = int(os.getenv("MAX_IMAGE_SIZE", "2000000"))
SAVE_EVENT_SNAPSHOTS: Final[bool] = os.getenv("SAVE_EVENT_SNAPSHOTS", "true").lower() in (
    "1",
    "true",
    "yes",
)

_PLACEHOLDER_DEVICE_TOKENS: Final[frozenset[str]] = frozenset(
    {"", "your_device_token_here", "replace-with-your-own-random-token", "replace_me", "changeme"}
)


def get_device_token() -> str:
    """Return the active DEVICE_TOKEN (supports runtime/test env overrides)."""
    return os.getenv("DEVICE_TOKEN", DEVICE_TOKEN).strip()


def is_device_token_configured(token: str | None = None) -> bool:
    """Return True only when DEVICE_TOKEN is non-empty and not a placeholder."""
    tok = (get_device_token() if token is None else token).strip()
    return bool(tok) and tok.lower() not in _PLACEHOLDER_DEVICE_TOKENS


# --- Single-class detector configuration ---
CLASS_NAMES: Final[tuple[str, ...]] = ("trash",)
CLASS_ID_TRASH: Final[int] = 0

# Camera endpoint
# Phone IP Webcam serves fresh JPEG frames at: http://<phone-ip>:8080/shot.jpg
# Later swap to the ESP32-CAM endpoint:       http://<esp32-ip>/capture
DEFAULT_CAMERA_URL_PLACEHOLDER: Final[str] = "http://<phone-ip>:8080/shot.jpg"
CAMERA_URL: Final[str] = os.getenv("CAMERA_URL", DEFAULT_CAMERA_URL_PLACEHOLDER)

FRAME_WIDTH: Final[int] = 640
FRAME_HEIGHT: Final[int] = 480
REQUEST_TIMEOUT_SEC: Final[float] = float(os.getenv("REQUEST_TIMEOUT_SEC", "2.0"))
RECONNECT_DELAY_SEC: Final[float] = float(os.getenv("RECONNECT_DELAY_SEC", "0.5"))

# ONNX model resolution order:
#   1. Explicit MODEL_PATH environment variable
#   2. backend/models/trash_detection.onnx
#   3. First *.onnx file inside backend/models/
#   4. Workspace model at ../trash_detection_model/trash_detection.onnx
DEFAULT_MODEL_FILENAME: Final[str] = "trash_detection.onnx"


def resolve_model_path(override: str | Path | None = None) -> Path:
    """Return the first existing ONNX model path, or the preferred target path."""
    if override is not None:
        return Path(override).expanduser().resolve()

    env_path = os.getenv("MODEL_PATH")
    if env_path:
        return Path(env_path).expanduser().resolve()

    preferred = MODELS_DIR / DEFAULT_MODEL_FILENAME
    if preferred.is_file():
        return preferred

    if MODELS_DIR.is_dir():
        candidates = sorted(MODELS_DIR.glob("*.onnx"))
        if candidates:
            return candidates[0]

    fallback = LEGACY_MODEL_DIR / DEFAULT_MODEL_FILENAME
    if fallback.is_file():
        return fallback

    return preferred


MODEL_PATH: Final[Path] = resolve_model_path()

# Inference settings
INPUT_SIZE: Final[int] = int(os.getenv("INPUT_SIZE", "640"))
CONF_THRESHOLD: Final[float] = float(os.getenv("CONF_THRESHOLD", "0.35"))
IOU_THRESHOLD: Final[float] = float(os.getenv("IOU_THRESHOLD", "0.45"))
MAX_DETECTIONS: Final[int] = int(os.getenv("MAX_DETECTIONS", "100"))

ONNX_PROVIDERS: Final[tuple[str, ...]] = tuple(
    p.strip()
    for p in os.getenv("ONNX_PROVIDERS", "CPUExecutionProvider").split(",")
    if p.strip()
)

# --- FastAPI Server & WebSocket ---
SERVER_HOST: Final[str] = os.getenv("SERVER_HOST", "0.0.0.0")
SERVER_PORT: Final[int] = int(os.getenv("SERVER_PORT", "8000"))
CORS_ORIGINS: Final[tuple[str, ...]] = tuple(
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173",
    ).split(",")
    if origin.strip()
)

# --- 3-frame debounce filter ---
DEBOUNCE_FRAMES: Final[int] = int(os.getenv("DEBOUNCE_FRAMES", "3"))
TRACK_MAX_MISSES: Final[int] = int(os.getenv("TRACK_MAX_MISSES", "2"))
TRACK_IOU_THRESHOLD: Final[float] = float(os.getenv("TRACK_IOU_THRESHOLD", "0.25"))
TRACK_MAX_CENTER_DIST_PX: Final[float] = float(os.getenv("TRACK_MAX_CENTER_DIST_PX", "140.0"))

# --- 2D -> 3D water plane projection (aligned with digital-twin-sim/src/engine/VisionSim.ts) ---
CAM_VFOV_DEG: Final[float] = float(os.getenv("CAM_VFOV_DEG", "58.0"))
CAM_HEIGHT_M: Final[float] = float(os.getenv("CAM_HEIGHT_M", "0.42"))
CAM_PITCH_RAD: Final[float] = float(os.getenv("CAM_PITCH_RAD", "-0.18"))
CAM_FORWARD_OFFSET_M: Final[float] = float(os.getenv("CAM_FORWARD_OFFSET_M", "0.18"))
PROJECTION_MIN_RANGE_M: Final[float] = float(os.getenv("PROJECTION_MIN_RANGE_M", "0.30"))
PROJECTION_MAX_RANGE_M: Final[float] = float(os.getenv("PROJECTION_MAX_RANGE_M", "6.80"))

# Tunable monocular distance estimation
EST_DIST_MIN_M: Final[float] = float(os.getenv("EST_DIST_MIN_M", "0.8"))
EST_DIST_MAX_M: Final[float] = float(os.getenv("EST_DIST_MAX_M", "2.6"))
EST_DIST_SCALE: Final[float] = float(os.getenv("EST_DIST_SCALE", "1.0"))

# Autonomy FSM timings & thresholds
COLLECT_TRIGGER_DIST_M: Final[float] = float(os.getenv("COLLECT_TRIGGER_DIST_M", "0.35"))
COLLECT_DURATION_SEC: Final[float] = float(os.getenv("COLLECT_DURATION_SEC", "1.15"))
POST_COLLECT_COOLDOWN_SEC: Final[float] = float(os.getenv("POST_COLLECT_COOLDOWN_SEC", "1.0"))

GEOFENCE_HALF_X_M: Final[float] = float(os.getenv("GEOFENCE_HALF_X_M", "10.4"))
GEOFENCE_HALF_Z_M: Final[float] = float(os.getenv("GEOFENCE_HALF_Z_M", "4.55"))

DEFAULT_BOAT_X: Final[float] = float(os.getenv("DEFAULT_BOAT_X", "0.0"))
DEFAULT_BOAT_Z: Final[float] = float(os.getenv("DEFAULT_BOAT_Z", "-3.10"))
DEFAULT_BOAT_YAW_RAD: Final[float] = float(os.getenv("DEFAULT_BOAT_YAW_RAD", "2.2619"))

# Base64 crop extraction
CROP_PADDING_RATIO: Final[float] = float(os.getenv("CROP_PADDING_RATIO", "0.12"))
CROP_MAX_DIM_PX: Final[int] = int(os.getenv("CROP_MAX_DIM_PX", "192"))
CROP_JPEG_QUALITY: Final[int] = int(os.getenv("CROP_JPEG_QUALITY", "75"))
INCLUDE_FRAME_B64: Final[bool] = os.getenv("INCLUDE_FRAME_B64", "false").lower() in (
    "1",
    "true",
    "yes",
)

# Virtual differential PWM steering
STEER_BASE_THROTTLE: Final[float] = float(os.getenv("STEER_BASE_THROTTLE", "0.58"))
STEER_TURN_GAIN: Final[float] = float(os.getenv("STEER_TURN_GAIN", "1.15"))
STEER_DEADBAND: Final[float] = float(os.getenv("STEER_DEADBAND", "0.06"))
STEER_TURN_MIX: Final[float] = float(os.getenv("STEER_TURN_MIX", "0.65"))
STEER_COLLECT_RANGE_M: Final[float] = float(os.getenv("STEER_COLLECT_RANGE_M", "1.18"))

# --- Telegram Bot hook ---
TELEGRAM_ENABLED: Final[bool] = os.getenv("TELEGRAM_ENABLED", "false").lower() in (
    "1",
    "true",
    "yes",
)
TELEGRAM_BOT_TOKEN: Final[str] = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID: Final[str] = os.getenv("TELEGRAM_CHAT_ID", "").strip()
TELEGRAM_COOLDOWN_SEC: Final[float] = float(os.getenv("TELEGRAM_COOLDOWN_SEC", "10.0"))
TELEGRAM_BATCH_CLEAR_FRAMES: Final[int] = int(os.getenv("TELEGRAM_BATCH_CLEAR_FRAMES", "3"))
SIM_BASE_LAT: Final[float] = float(os.getenv("SIM_BASE_LAT", "16.8409"))
SIM_BASE_LON: Final[float] = float(os.getenv("SIM_BASE_LON", "96.1735"))

_PLACEHOLDER_TG_TOKENS: Final[frozenset[str]] = frozenset(
    {"", "your_telegram_bot_token_here", "replace_me", "changeme"}
)
_PLACEHOLDER_TG_CHATS: Final[frozenset[str]] = frozenset(
    {"", "your_telegram_chat_id_here", "replace_me", "changeme"}
)


def is_telegram_configured(bot_token: str | None = None, chat_id: str | None = None) -> bool:
    """Return True only when both TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are real values."""
    tok = (TELEGRAM_BOT_TOKEN if bot_token is None else bot_token).strip()
    cid = (TELEGRAM_CHAT_ID if chat_id is None else chat_id).strip()
    return (
        bool(tok)
        and tok.lower() not in _PLACEHOLDER_TG_TOKENS
        and bool(cid)
        and cid.lower() not in _PLACEHOLDER_TG_CHATS
    )


# --- Optional legacy OpenAI-compatible VLM hook ---
VLM_ENABLED: Final[bool] = os.getenv("VLM_ENABLED", "false").lower() in ("1", "true", "yes")
VLM_API_URL: Final[str] = os.getenv("VLM_API_URL", "")
VLM_API_KEY: Final[str] = os.getenv("VLM_API_KEY", "")
VLM_MODEL: Final[str] = os.getenv("VLM_MODEL", "gpt-4o-mini")
VLM_TIMEOUT_SEC: Final[float] = float(os.getenv("VLM_TIMEOUT_SEC", "8.0"))

# --- Cloudflare clef-2 Decision VLM via Ollama Cloud (/v1/systemone) ---
OLLAMA_API_KEY: Final[str] = os.getenv("OLLAMA_API_KEY", "").strip()
OLLAMA_BASE_URL: Final[str] = (
    os.getenv("OLLAMA_BASE_URL", "https://ollama.com").strip().rstrip("/")
)
CLEF_MODEL: Final[str] = os.getenv("CLEF_MODEL", "clef-2").strip()
USE_VLM: Final[bool] = os.getenv("USE_VLM", "true").lower() in ("1", "true", "yes")
AUTO_START_AUTONOMOUS: Final[bool] = os.getenv("AUTO_START_AUTONOMOUS", "true").lower() in (
    "1",
    "true",
    "yes",
)
CLEF_TIMEOUT_SEC: Final[float] = float(os.getenv("CLEF_TIMEOUT_SEC", "5.0"))
CLEF_REAL_TRASH_THRESHOLD: Final[float] = float(os.getenv("CLEF_REAL_TRASH_THRESHOLD", "0.50"))
CLEF_FITS_BASKET_THRESHOLD: Final[float] = float(os.getenv("CLEF_FITS_BASKET_THRESHOLD", "0.50"))
CLEF_JPEG_QUALITY: Final[int] = int(os.getenv("CLEF_JPEG_QUALITY", "80"))

# --- Phone Orientation Sync (/sensors.json from IP Webcam) ---
SENSORS_URL_OVERRIDE: Final[str] = os.getenv("SENSORS_URL", "").strip()
SENSORS_TIMEOUT_SEC: Final[float] = float(os.getenv("SENSORS_TIMEOUT_SEC", "0.5"))
SENSORS_POLL_INTERVAL_SEC: Final[float] = float(os.getenv("SENSORS_POLL_INTERVAL_SEC", "0.12"))
SENSORS_SMOOTH_ALPHA: Final[float] = float(os.getenv("SENSORS_SMOOTH_ALPHA", "0.35"))
INVERT_PHONE_YAW: Final[bool] = os.getenv("INVERT_PHONE_YAW", "false").lower() in (
    "1",
    "true",
    "yes",
)

_PLACEHOLDER_KEYS: Final[frozenset[str]] = frozenset(
    {"", "your_ollama_api_key_here", "replace_me", "changeme"}
)


def is_ollama_key_configured(api_key: str | None = None) -> bool:
    """Return True only when OLLAMA_API_KEY is non-empty and not a placeholder."""
    key = (OLLAMA_API_KEY if api_key is None else api_key).strip()
    return bool(key) and key.lower() not in _PLACEHOLDER_KEYS


def warn_if_vlm_key_missing() -> None:
    """Emit a clear startup warning if USE_VLM=true without a real API key."""
    if USE_VLM and not is_ollama_key_configured():
        _config_logger.warning(
            "USE_VLM=true but OLLAMA_API_KEY is missing or still a placeholder in %s. "
            "Falling back cleanly to category='generic_debris' (collect) without calling clef-2.",
            ENV_FILE,
        )
