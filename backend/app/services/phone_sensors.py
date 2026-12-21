"""Live phone heading reader for Android IP Webcam `/sensors.json`."""

from __future__ import annotations

import logging
import math
import time
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from app import config

logger = logging.getLogger("catamaran.sensors")


def wrap_pi(angle_rad: float) -> float:
    """Wrap angle in radians into [-pi, +pi]."""
    return (angle_rad + math.pi) % (2.0 * math.pi) - math.pi


def shortest_angle_diff(target_rad: float, current_rad: float) -> float:
    """Return shortest signed angular difference target - current in [-pi, +pi]."""
    return wrap_pi(target_rad - current_rad)


def derive_sensors_url(camera_url: str, override: str = config.SENSORS_URL_OVERRIDE) -> str | None:
    """Derive IP Webcam `/sensors.json` URL from `CAMERA_URL` unless overridden."""
    if override.strip():
        return override.strip()
    if not camera_url or "<phone-ip>" in camera_url or "<esp32-ip>" in camera_url:
        return None
    parts = urlsplit(camera_url.strip())
    if not parts.scheme or not parts.netloc:
        return None
    path_lower = parts.path.lower()
    if path_lower.endswith("/shot.jpg"):
        new_path = parts.path[: -len("/shot.jpg")] + "/sensors.json"
        return urlunsplit((parts.scheme, parts.netloc, new_path, "", ""))
    if path_lower.endswith("/video"):
        new_path = parts.path[: -len("/video")] + "/sensors.json"
        return urlunsplit((parts.scheme, parts.netloc, new_path, "", ""))
    return None


def _latest_sensor_values(sensors_json: dict[str, Any], key: str) -> list[float] | None:
    entry = sensors_json.get(key)
    if not isinstance(entry, dict):
        return None
    samples = entry.get("data")
    if not isinstance(samples, list) or not samples:
        return None
    latest = samples[-1]
    if not isinstance(latest, (list, tuple)) or len(latest) < 2:
        return None
    vals = latest[1]
    if not isinstance(vals, (list, tuple)) or not vals:
        return None
    try:
        return [float(v) for v in vals]
    except (TypeError, ValueError):
        return None


def extract_yaw_from_rot_vector(values: list[float]) -> float | None:
    """Extract clockwise camera azimuth (rad) from Android rotation vector quaternion."""
    if len(values) < 3:
        return None
    qx, qy, qz = values[0], values[1], values[2]
    if len(values) >= 4:
        qw = values[3]
    else:
        qw_sq = 1.0 - (qx * qx + qy * qy + qz * qz)
        qw = math.sqrt(max(0.0, qw_sq))

    norm = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
    if norm < 1e-6:
        return None
    qx, qy, qz, qw = qx / norm, qy / norm, qz / norm, qw / norm

    zx = 2.0 * (qx * qz + qw * qy)
    zy = 2.0 * (qy * qz - qw * qx)
    cam_fwd_x = -zx
    cam_fwd_y = -zy

    if math.hypot(cam_fwd_x, cam_fwd_y) >= 0.15:
        return wrap_pi(math.atan2(cam_fwd_x, cam_fwd_y))

    siny_cosp = 2.0 * (qw * qz + qx * qy)
    cosy_cosp = 1.0 - 2.0 * (qy * qy + qz * qz)
    ccw_yaw = math.atan2(siny_cosp, cosy_cosp)
    return wrap_pi(-ccw_yaw)


def extract_yaw_from_orientation(values: list[float]) -> float | None:
    """Extract clockwise azimuth (rad) from Android `orientation` [azimuth_deg, pitch, roll]."""
    if not values:
        return None
    azimuth_deg = values[0]
    if not math.isfinite(azimuth_deg):
        return None
    return wrap_pi(math.radians(azimuth_deg))


def extract_yaw_from_mag_accel(mag: list[float], accel: list[float]) -> float | None:
    """Compute tilt-compensated clockwise compass heading (rad) from mag + accel."""
    if len(mag) < 3 or len(accel) < 3:
        return None
    ax, ay, az = accel[0], accel[1], accel[2]
    mx, my, mz = mag[0], mag[1], mag[2]

    a_norm = math.sqrt(ax * ax + ay * ay + az * az)
    m_norm = math.sqrt(mx * mx + my * my + mz * mz)
    if a_norm < 1e-4 or m_norm < 1e-4:
        return None

    ax, ay, az = ax / a_norm, ay / a_norm, az / a_norm

    hx = my * az - mz * ay
    hy = mz * ax - mx * az
    hz = mx * ay - my * ax
    h_norm = math.sqrt(hx * hx + hy * hy + hz * hz)
    if h_norm < 1e-5:
        return None
    hx, hy, hz = hx / h_norm, hy / h_norm, hz / h_norm

    nx = ay * hz - az * hy
    ny = az * hx - ax * hz
    return wrap_pi(math.atan2(hy, ny))


def parse_sensors_json(data: dict[str, Any]) -> tuple[float, str] | None:
    """Parse IP Webcam `/sensors.json` and return (azimuth_rad, sensor_key) or None."""
    if not isinstance(data, dict):
        return None

    for key in ("rot_vector", "game_rot_vector"):
        vals = _latest_sensor_values(data, key)
        if vals is not None:
            yaw = extract_yaw_from_rot_vector(vals)
            if yaw is not None:
                return yaw, key

    vals = _latest_sensor_values(data, "orientation")
    if vals is not None:
        yaw = extract_yaw_from_orientation(vals)
        if yaw is not None:
            return yaw, "orientation"

    mag = _latest_sensor_values(data, "mag")
    accel = _latest_sensor_values(data, "accel")
    if mag is not None and accel is not None:
        yaw = extract_yaw_from_mag_accel(mag, accel)
        if yaw is not None:
            return yaw, "mag+accel"

    return None


class PhoneOrientationReader:
    """Non-blocking IP Webcam `/sensors.json` poller with unwrap smoothing & zeroing."""

    def __init__(
        self,
        sensors_url: str | None = None,
        *,
        timeout_sec: float = config.SENSORS_TIMEOUT_SEC,
        smooth_alpha: float = config.SENSORS_SMOOTH_ALPHA,
        invert_yaw: bool = config.INVERT_PHONE_YAW,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.sensors_url = sensors_url
        self.timeout_sec = float(timeout_sec)
        self.smooth_alpha = max(0.05, min(1.0, float(smooth_alpha)))
        self.invert_yaw = bool(invert_yaw)

        self._client = client
        self._owns_client = client is None

        self.active = False
        self.sensor_key: str | None = None
        self.current_yaw_rad: float | None = None
        self.zero_yaw_rad: float | None = None
        self.last_update_ts: float = 0.0
        self.last_error: str | None = None

    def ingest_yaw_rad(self, raw_yaw_rad: float, sensor_key: str) -> float:
        raw_wrapped = wrap_pi(raw_yaw_rad)
        if self.current_yaw_rad is None:
            self.current_yaw_rad = raw_wrapped
        else:
            diff = shortest_angle_diff(raw_wrapped, self.current_yaw_rad)
            self.current_yaw_rad = wrap_pi(self.current_yaw_rad + self.smooth_alpha * diff)

        if self.zero_yaw_rad is None:
            self.zero_yaw_rad = self.current_yaw_rad
            logger.info(
                "Captured initial phone zero heading: %.1f° (sensor=%s)",
                math.degrees(self.zero_yaw_rad),
                sensor_key,
            )

        self.sensor_key = sensor_key
        self.active = True
        self.last_update_ts = time.time()
        self.last_error = None
        return self.phone_delta_yaw_rad

    @property
    def phone_delta_yaw_rad(self) -> float:
        if self.current_yaw_rad is None or self.zero_yaw_rad is None:
            return 0.0
        delta = wrap_pi(-(self.current_yaw_rad - self.zero_yaw_rad))
        return wrap_pi(-delta) if self.invert_yaw else delta

    def calibrate_zero(self) -> bool:
        if self.current_yaw_rad is None:
            return False
        self.zero_yaw_rad = self.current_yaw_rad
        logger.info("Re-calibrated phone zero heading to %.1f°", math.degrees(self.zero_yaw_rad))
        return True

    def set_invert_yaw(self, invert: bool) -> None:
        self.invert_yaw = bool(invert)

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(self.timeout_sec))
        return self._client

    async def poll_once(self) -> bool:
        if not self.sensors_url:
            return False
        try:
            client = await self._ensure_client()
            resp = await client.get(
                self.sensors_url,
                headers={"Cache-Control": "no-cache"},
                timeout=self.timeout_sec,
            )
            resp.raise_for_status()
            parsed = parse_sensors_json(resp.json())
            if parsed is None:
                self.active = False
                self.last_error = "No orientation sensor data in /sensors.json (enable Data Logging in IP Webcam)"
                return False
            raw_yaw, sensor_key = parsed
            self.ingest_yaw_rad(raw_yaw, sensor_key)
            return True
        except Exception as exc:
            self.active = False
            self.last_error = str(exc)
            return False

    def status(self) -> dict[str, Any]:
        return {
            "sensors_url": self.sensors_url,
            "sensors_active": self.active,
            "sensor_key": self.sensor_key,
            "phone_yaw_deg": None if self.current_yaw_rad is None else round(math.degrees(self.current_yaw_rad), 1),
            "zero_yaw_deg": None if self.zero_yaw_rad is None else round(math.degrees(self.zero_yaw_rad), 1),
            "phone_delta_yaw_deg": round(math.degrees(self.phone_delta_yaw_rad), 1),
            "invert_phone_yaw": self.invert_yaw,
            "sensors_error": self.last_error,
        }

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None
