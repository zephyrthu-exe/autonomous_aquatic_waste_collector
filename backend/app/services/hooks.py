"""Telegram Bot and optional VLM hooks backed by real SQLite telemetry + --mock fallback."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import logging
import math
from pathlib import Path
import time
from typing import Any, Callable

import requests

from app import config
from app.database.models import get_latest_telemetry
from app.services.water_quality import assess_water_quality, simulate_water_quality

logger = logging.getLogger("catamaran.hooks")


def simulate_lat_lon(
    boat_x: float,
    boat_z: float,
    base_lat: float = config.SIM_BASE_LAT,
    base_lon: float = config.SIM_BASE_LON,
) -> tuple[float, float]:
    """Map Three.js canal coordinates (+X East, -Z North) to simulated GPS (lat, lon)."""
    meters_per_deg_lat = 111_320.0
    cos_lat = max(0.01, math.cos(math.radians(base_lat)))
    meters_per_deg_lon = meters_per_deg_lat * cos_lat
    lat = base_lat + (-float(boat_z)) / meters_per_deg_lat
    lon = base_lon + float(boat_x) / meters_per_deg_lon
    return (lat, lon)


def resolve_telemetry_and_water_quality(
    *,
    boat_x: float,
    boat_z: float,
    mock_mode: bool = False,
    water_surface_condition: str | None = None,
    trash_count: int = 0,
    time_sec: float | None = None,
    db_path: str | Path | None = None,
    base_lat: float = config.SIM_BASE_LAT,
    base_lon: float = config.SIM_BASE_LON,
) -> tuple[float, float, dict[str, Any], dict[str, Any] | None]:
    """Return (lat, lon, water_quality_dict, raw_db_row_or_None).

    Prefers real hardware telemetry from SQLite when available (and not in mock_mode),
    falling back seamlessly to simulated canal coordinates and sensor fields.
    """
    row: dict[str, Any] | None = None
    if not mock_mode:
        try:
            row = get_latest_telemetry(db_path=db_path)
        except Exception as exc:
            logger.debug("Could not read latest telemetry from SQLite: %s", exc)
            row = None

    if row is not None and row.get("latitude") is not None and row.get("longitude") is not None:
        lat = float(row["latitude"])
        lon = float(row["longitude"])
        effective_surface = water_surface_condition or row.get("water_surface_condition")
        effective_trash = trash_count if trash_count > 0 else int(row.get("trash_count") or 0)
        wq = assess_water_quality(
            tds_ppm=row.get("tds_ppm"),
            temperature_c=row.get("temperature_c"),
            ph=row.get("ph"),
            turbidity_ntu=row.get("turbidity_ntu"),
            water_surface_condition=effective_surface,
            trash_count=effective_trash,
            data_source="hardware",
        ).to_dict()
        return lat, lon, wq, row

    lat, lon = simulate_lat_lon(boat_x, boat_z, base_lat=base_lat, base_lon=base_lon)
    wq = simulate_water_quality(
        boat_x,
        boat_z,
        time_sec=time_sec,
        water_surface_condition=water_surface_condition,
        trash_count=trash_count,
    )
    return lat, lon, wq, None


def format_burmese_report(lat: float, lon: float, water_quality: dict[str, Any]) -> str:
    """Format the Telegram batch report in the project's Burmese template."""
    return (
        f"တည်နေရာ - {lat:.6f}, {lon:.6f}\n\n"
        f"ရေ၏ အရည်အသွေး - {water_quality['summary']}"
    )


class TelegramHook:
    """Optional Telegram Bot photo report hook for cleared direction batches."""

    def __init__(
        self,
        enabled: bool = config.TELEGRAM_ENABLED,
        bot_token: str = config.TELEGRAM_BOT_TOKEN,
        chat_id: str = config.TELEGRAM_CHAT_ID,
        cooldown_sec: float = config.TELEGRAM_COOLDOWN_SEC,
        base_lat: float = config.SIM_BASE_LAT,
        base_lon: float = config.SIM_BASE_LON,
        db_path: str | Path | None = None,
        executor: ThreadPoolExecutor | None = None,
    ) -> None:
        self.bot_token = bot_token.strip()
        self.chat_id = chat_id.strip()
        self.cooldown_sec = max(0.0, float(cooldown_sec))
        self.base_lat = float(base_lat)
        self.base_lon = float(base_lon)
        self.db_path = db_path
        self.configured = config.is_telegram_configured(self.bot_token, self.chat_id)
        self.enabled = bool(enabled and self.configured)
        if enabled and not self.configured:
            logger.warning(
                "TelegramHook: TELEGRAM_ENABLED=true but TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID "
                "are missing or placeholders in backend/.env. Telegram reports skipped."
            )
        self._last_sent_ts = 0.0
        self._reports_sent = 0
        self._last_report_ts: float | None = None
        self._last_error: str | None = None
        self._executor = executor or ThreadPoolExecutor(max_workers=1, thread_name_prefix="tg-hook")
        self._owns_executor = executor is None

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "configured": self.configured,
            "cooldown_sec": self.cooldown_sec,
            "reports_sent": self._reports_sent,
            "last_report_ts": self._last_report_ts,
            "last_error": self._last_error,
        }

    def send_direction_report(
        self,
        *,
        boat_x: float,
        boat_z: float,
        before_jpeg_bytes: bytes | None,
        collected_count: int,
        water_surface_condition: str | None = None,
        mock_mode: bool = False,
        time_sec: float | None = None,
        on_delivery: Callable[[dict[str, Any]], None] | None = None,
        wait: bool = False,
    ) -> dict[str, Any]:
        """Send before-collection photo + Burmese report using real SQLite telemetry when present."""
        lat, lon, wq, raw_row = resolve_telemetry_and_water_quality(
            boat_x=boat_x,
            boat_z=boat_z,
            mock_mode=mock_mode,
            water_surface_condition=water_surface_condition,
            trash_count=collected_count,
            time_sec=time_sec,
            db_path=self.db_path,
            base_lat=self.base_lat,
            base_lon=self.base_lon,
        )
        caption = format_burmese_report(lat, lon, wq)
        report_info: dict[str, Any] = {
            "lat": round(lat, 6),
            "lon": round(lon, 6),
            "telemetry_source": "hardware" if raw_row is not None else "simulated",
            "water_quality": wq,
            "caption": caption,
            "collected_count": int(collected_count),
            "has_photo": bool(before_jpeg_bytes),
            "queued": False,
            "sent": False,
            "error": None,
        }

        if not self.enabled:
            report_info["error"] = "Telegram disabled or missing TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID"
            return report_info
        if not before_jpeg_bytes:
            report_info["error"] = "No before-collection frame captured"
            return report_info

        now = time.monotonic()
        if not wait and (now - self._last_sent_ts) < self.cooldown_sec:
            report_info["error"] = "Cooldown active"
            return report_info
        self._last_sent_ts = now
        report_info["queued"] = True

        meta = {
            "lat": report_info["lat"],
            "lon": report_info["lon"],
            "collected_count": report_info["collected_count"],
        }

        if wait:
            delivery = self._send_photo_safe(caption, before_jpeg_bytes, "before_collection.jpg", meta=meta)
            report_info["sent"] = bool(delivery["ok"])
            report_info["error"] = delivery.get("error")
            report_info["status_code"] = delivery.get("status_code")
            if on_delivery is not None:
                on_delivery(delivery)
            return report_info

        def _worker() -> None:
            delivery = self._send_photo_safe(caption, before_jpeg_bytes, "before_collection.jpg", meta=meta)
            if on_delivery is not None:
                on_delivery(delivery)

        self._executor.submit(_worker)
        return report_info

    def notify_confirmed(
        self,
        track_id: str,
        confidence: float,
        water_pos: dict[str, float],
        jpeg_bytes: bytes | None,
    ) -> bool:
        """Legacy per-track alert helper."""
        if not self.enabled or not jpeg_bytes:
            return False

        now = time.monotonic()
        if (now - self._last_sent_ts) < self.cooldown_sec:
            return False
        self._last_sent_ts = now

        caption = (
            f"Confirmed trash: {track_id}\n"
            f"Confidence: {confidence:.2f}\n"
            f"Water pos (X, 0, Z): ({water_pos['x']:.2f}, 0.00, {water_pos['z']:.2f})"
        )
        self._executor.submit(self._send_photo_safe, caption, jpeg_bytes, "trash_crop.jpg")
        return True

    def _redact(self, text: str) -> str:
        return text.replace(self.bot_token, "***") if self.bot_token else text

    def _send_photo_safe(
        self,
        caption: str,
        jpeg_bytes: bytes,
        filename: str = "before_collection.jpg",
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"https://api.telegram.org/bot{self.bot_token}/sendPhoto"
        result: dict[str, Any] = {
            "type": "telegram_delivery",
            "ok": False,
            "status_code": None,
            "error": None,
            **(meta or {}),
        }
        try:
            resp = requests.post(
                url,
                data={"chat_id": self.chat_id, "caption": caption},
                files={"photo": (filename, jpeg_bytes, "image/jpeg")},
                timeout=15.0,
            )
            result["status_code"] = resp.status_code
            if not resp.ok:
                detail = resp.text[:300]
                try:
                    body = resp.json()
                    if isinstance(body, dict) and body.get("description"):
                        detail = str(body["description"])
                except Exception:
                    pass
                err = self._redact(f"HTTP {resp.status_code}: {detail}")
                self._last_error = err
                result["error"] = err
                logger.warning("Telegram sendPhoto failed: %s", err)
                return result

            body = resp.json()
            if isinstance(body, dict) and not body.get("ok", True):
                err = self._redact(str(body.get("description", "Telegram API returned ok=false")))
                self._last_error = err
                result["error"] = err
                logger.warning("Telegram sendPhoto rejected: %s", err)
                return result

            self._reports_sent += 1
            self._last_report_ts = round(time.time(), 3)
            self._last_error = None
            result["ok"] = True
            logger.info("Sent Telegram direction report (%s bytes, %s)", len(jpeg_bytes), filename)
            return result
        except Exception as exc:  # pragma: no cover - network path
            err = self._redact(str(exc))
            self._last_error = err
            result["error"] = err
            logger.warning("Telegram alert failed: %s", err)
            return result

    def close(self) -> None:
        if self._owns_executor:
            self._executor.shutdown(wait=False)


class VLMHook:
    """Optional OpenAI-compatible Vision LLM verification hook."""

    def __init__(
        self,
        enabled: bool = config.VLM_ENABLED,
        api_url: str = config.VLM_API_URL,
        api_key: str = config.VLM_API_KEY,
        model: str = config.VLM_MODEL,
        timeout_sec: float = config.VLM_TIMEOUT_SEC,
        executor: ThreadPoolExecutor | None = None,
    ) -> None:
        self.api_url = api_url.strip()
        self.api_key = api_key.strip()
        self.model = model.strip()
        self.timeout_sec = float(timeout_sec)
        self.enabled = bool(enabled and self.api_url and self.api_key)
        self._executor = executor or ThreadPoolExecutor(max_workers=1, thread_name_prefix="vlm-hook")
        self._owns_executor = executor is None

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "configured": bool(self.api_url and self.api_key),
            "model": self.model,
        }

    def verify_async(
        self,
        track_id: str,
        crop_b64: str,
        on_result: Callable[[str, str, str], None],
    ) -> bool:
        if not self.enabled or not crop_b64:
            return False
        self._executor.submit(self._call_vlm_safe, track_id, crop_b64, on_result)
        return True

    def _call_vlm_safe(
        self,
        track_id: str,
        crop_b64: str,
        on_result: Callable[[str, str, str], None],
    ) -> None:
        payload = {
            "model": self.model,
            "temperature": 0.0,
            "max_tokens": 80,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You verify aquatic surface trash crops for an autonomous catamaran. "
                        'Reply strictly as JSON: {"decision":"collect"|"ignore","reason":"short phrase"}.'
                    ),
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Is this floating aquatic trash that should be collected?"},
                        {"type": "image_url", "image_url": {"url": crop_b64}},
                    ],
                },
            ],
        }
        try:
            resp = requests.post(
                self.api_url,
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                json=payload,
                timeout=self.timeout_sec,
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"].strip()
            decision, reason = self._parse_decision(content)
            on_result(track_id, decision, reason)
        except Exception as exc:  # pragma: no cover - network path
            logger.warning("VLM verification failed for %s: %s", track_id, exc)
            on_result(track_id, "collect", f"vlm_error: {exc}")

    @staticmethod
    def _parse_decision(content: str) -> tuple[str, str]:
        try:
            parsed = json.loads(content)
            raw = str(parsed.get("decision", "collect")).lower()
            decision = "ignore" if raw == "ignore" else "collect"
            reason = str(parsed.get("reason", ""))[:120]
            return decision, reason
        except Exception:
            decision = "ignore" if "ignore" in content.lower() else "collect"
            return decision, content[:120]

    def close(self) -> None:
        if self._owns_executor:
            self._executor.shutdown(wait=False)
