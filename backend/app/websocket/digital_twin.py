"""Digital Twin WebSocket server loop, frame sources, and VisionPipelineService.

Preserves 100% compatibility with `digital-twin-sim/src/adapters/LiveCameraAdapter.ts`:
- Server -> Client: `hello`, `detection_frame`, `pong`, `ack`, `error`
- Client -> Server: `ping`, `set_boat_pose`, `set_detect_enabled`, `set_autonomous`,
  `calibrate_camera_zero`, `set_invert_phone_yaw`, `set_manual_camera_yaw`,
  `set_camera_sync_mode`, `set_config`, `reset_debounce`, `notify_collected`
- Additive fields on `detection_frame`: `telemetry` and `water_quality`
"""

from __future__ import annotations

import asyncio
from collections import deque
import logging
import math
from pathlib import Path
import threading
import time
from typing import Any

import cv2
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
import numpy as np
import requests

from app import config
from app.services.autonomy import AutonomyFSM
from app.services.hooks import (
    TelegramHook,
    VLMHook,
    resolve_telemetry_and_water_quality,
)
from app.services.phone_sensors import PhoneOrientationReader, derive_sensors_url, wrap_pi
from app.services.pipeline import (
    BoatPose,
    DebounceFilter,
    FrameBuffer,
    TrackState,
    compute_differential_pwm,
    encode_frame_b64,
    extract_base64_crop,
    save_event_snapshot,
)
from app.services.vlm_clef2 import Clef2Result, Clef2Verifier
from app.services.yolo_onnx import TrashDetectorONNX

logger = logging.getLogger("catamaran.ws")

router = APIRouter(tags=["Digital Twin WebSocket"])


def is_placeholder_url(url: str) -> bool:
    return "<phone-ip>" in url or "<esp32-ip>" in url or not url.strip()


def build_drifting_mock_frame(
    frame_idx: int,
    width: int = config.FRAME_WIDTH,
    height: int = config.FRAME_HEIGHT,
) -> np.ndarray:
    """Create a synthetic 640x480 water frame with gently drifting trash objects."""
    frame = np.zeros((height, width, 3), dtype=np.uint8)

    y = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    frame[:, :, 0] = np.clip(110 + 40 * (1.0 - y), 0, 255).astype(np.uint8)
    frame[:, :, 1] = np.clip(95 + 30 * (1.0 - y), 0, 255).astype(np.uint8)
    frame[:, :, 2] = np.clip(38 + 22 * (1.0 - y), 0, 255).astype(np.uint8)

    for row in range(60, height, 34):
        cv2.line(frame, (0, row), (width, row), (138, 122, 62), 1, cv2.LINE_AA)

    dx = int(round(math.sin(frame_idx * 0.18) * 18.0))
    dy = int(round(math.cos(frame_idx * 0.14) * 6.0))

    bx1, by1 = 210 + dx, 210 + dy
    bx2, by2 = 315 + dx, 258 + dy
    cv2.rectangle(frame, (bx1, by1), (bx2, by2), (220, 232, 238), cv2.FILLED)
    cv2.rectangle(frame, (bx2, by1 + 14), (bx2 + 27, by2 - 14), (40, 130, 235), cv2.FILLED)
    cv2.rectangle(frame, (bx1, by1), (bx2, by2), (150, 175, 185), 2, cv2.LINE_AA)

    wx, wy = 420 - dx // 2, 310 + dy
    pts = np.array(
        [[wx, wy], [wx + 70, wy - 15], [wx + 90, wy + 35], [wx + 15, wy + 50]],
        dtype=np.int32,
    )
    cv2.fillConvexPoly(frame, pts, (80, 195, 245))
    cv2.polylines(frame, [pts], isClosed=True, color=(35, 120, 180), thickness=2, lineType=cv2.LINE_AA)

    cv2.putText(
        frame,
        f"MOCK OFFLINE STREAM #{frame_idx:04d} (640x480)",
        (16, height - 18),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (225, 240, 245),
        1,
        cv2.LINE_AA,
    )
    return frame


class MockFrameSource:
    """Strictly offline synthetic frame source with in-memory JPEG round-trip."""

    mode = "mock"

    def __init__(self) -> None:
        self._idx = 0

    def read_frame(self) -> tuple[np.ndarray, float]:
        self._idx += 1
        frame = build_drifting_mock_frame(self._idx)
        t0 = time.perf_counter()
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 60])
        if not ok:
            raise RuntimeError("Mock JPEG encode failed.")
        decoded = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        cam_ms = (time.perf_counter() - t0) * 1000.0
        if decoded is None:
            raise RuntimeError("Mock JPEG decode failed.")
        return decoded, cam_ms

    def close(self) -> None:
        return None


class LiveFrameSource:
    """HTTP snapshot frame source for IP Webcam (/shot.jpg) or ESP32-CAM (/capture)."""

    mode = "live"

    def __init__(self, url: str, timeout: float = config.REQUEST_TIMEOUT_SEC) -> None:
        self.url = url
        self.timeout = float(timeout)
        self._session = requests.Session()

    def read_frame(self) -> tuple[np.ndarray, float]:
        t0 = time.perf_counter()
        resp = self._session.get(
            self.url,
            timeout=self.timeout,
            headers={"Cache-Control": "no-cache", "Pragma": "no-cache"},
        )
        resp.raise_for_status()
        buf = np.frombuffer(resp.content, dtype=np.uint8)
        frame = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        cam_ms = (time.perf_counter() - t0) * 1000.0
        if frame is None:
            raise ValueError(f"Failed to decode JPEG from {self.url} ({len(resp.content)} bytes).")
        return frame, cam_ms

    def close(self) -> None:
        self._session.close()


class ConnectionManager:
    """Tracks active WebSocket subscribers and broadcasts JSON payloads."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._clients.add(ws)

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            self._clients.discard(ws)

    @property
    def count(self) -> int:
        return len(self._clients)

    async def broadcast_json(self, payload: dict[str, Any]) -> None:
        async with self._lock:
            targets = list(self._clients)
        stale: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_json(payload)
            except Exception:
                stale.append(ws)
        if stale:
            async with self._lock:
                for ws in stale:
                    self._clients.discard(ws)


class VisionPipelineService:
    """Coordinates ONNX detection, RAM frame buffer, event snapshots, FSM, VLM, and telemetry."""

    def __init__(
        self,
        *,
        mock_mode: bool = False,
        camera_url: str = config.CAMERA_URL,
        model_path: str | Path | None = None,
        conf_threshold: float = config.CONF_THRESHOLD,
        iou_threshold: float = config.IOU_THRESHOLD,
        debounce_frames: int = config.DEBOUNCE_FRAMES,
        include_frame_b64: bool = config.INCLUDE_FRAME_B64,
        request_timeout: float = config.REQUEST_TIMEOUT_SEC,
        target_interval_sec: float = 0.05,
        save_snapshots: bool = config.SAVE_EVENT_SNAPSHOTS,
        db_path: str | Path | None = None,
        image_dir: Path | None = None,
        detector: TrashDetectorONNX | None = None,
        telegram_hook: TelegramHook | None = None,
        vlm_hook: VLMHook | None = None,
        clef2_verifier: Clef2Verifier | None = None,
        autonomous_enabled: bool = config.AUTO_START_AUTONOMOUS,
        orientation_reader: PhoneOrientationReader | None = None,
    ) -> None:
        self.mock_mode = bool(mock_mode)
        self.camera_url = camera_url
        self.include_frame_b64 = bool(include_frame_b64)
        self.request_timeout = float(request_timeout)
        self.target_interval_sec = float(target_interval_sec)
        self.detect_enabled = True
        self.autonomous_enabled = bool(autonomous_enabled)
        self.save_snapshots = bool(save_snapshots)
        self.db_path = db_path
        self.image_dir = image_dir or config.IMAGE_DIR

        self._lock = threading.Lock()
        self.frame_buffer = FrameBuffer()
        self.boat_pose = BoatPose()
        self.initial_boat_heading_rad: float | None = None
        self.manual_camera_yaw_offset_deg: float = 0.0
        self.camera_sync_mode: str = "auto"

        self.latest_surface_condition: str = "unknown"
        self.latest_raw_trash_count: int = 0

        sensors_url = None if self.mock_mode else derive_sensors_url(self.camera_url)
        self.orientation = orientation_reader or PhoneOrientationReader(sensors_url=sensors_url)

        self.debounce = DebounceFilter(debounce_frames=debounce_frames)
        self.autonomy = AutonomyFSM()
        self.telegram_hook = telegram_hook or TelegramHook(db_path=self.db_path)
        self.vlm_hook = vlm_hook or VLMHook()
        self.clef2 = clef2_verifier or Clef2Verifier()
        self._vlm_results: dict[str, tuple[str, str]] = {}
        self._clef2_results: dict[str, Clef2Result] = {}
        self._clef2_queue: deque[tuple[str, np.ndarray, tuple[int, int, int, int]]] = deque(maxlen=8)
        self._clef2_task: asyncio.Task[None] | None = None

        self._batch_before_jpeg: bytes | None = None
        self._batch_max_count: int = 0
        self._batch_yaw_rad: float | None = None
        self._batch_collected_count: int = 0
        self._batch_clear_frames: int = 0
        self._batch_counted_ids: set[str] = set()
        self._last_fsm_state: str = "SCANNING"
        self._last_active_id: str | None = None
        self._last_telegram_report: dict[str, Any] | None = None
        self._telegram_delivery_queue: deque[dict[str, Any]] = deque(maxlen=16)

        if detector is not None:
            self.detector: TrashDetectorONNX | None = detector
        else:
            self.detector = TrashDetectorONNX(
                model_path=model_path,
                conf_threshold=conf_threshold,
                iou_threshold=iou_threshold,
            )

        self.source: MockFrameSource | LiveFrameSource | None = None
        if self.mock_mode:
            self.source = MockFrameSource()
            self.camera_error: str | None = None
        elif is_placeholder_url(self.camera_url):
            self.source = None
            self.camera_error = (
                f"CAMERA_URL is still a placeholder ({self.camera_url}). "
                "Start with --mock for offline mode or --url http://<phone-ip>:8080/shot.jpg."
            )
            logger.warning(self.camera_error)
        else:
            self.source = LiveFrameSource(self.camera_url, timeout=self.request_timeout)
            self.camera_error = None

        self.seq = 0
        self.recent_totals: deque[float] = deque(maxlen=20)
        self.latest_payload: dict[str, Any] | None = None
        self.manager = ConnectionManager()

    @property
    def mode(self) -> str:
        return "mock" if self.mock_mode else "live"

    def set_boat_pose(self, x: float, z: float, yaw_rad: float, camera_pan_deg: float = 0.0) -> None:
        with self._lock:
            self.boat_pose = BoatPose(
                x=float(x),
                z=float(z),
                yaw_rad=float(yaw_rad),
                camera_pan_deg=float(camera_pan_deg),
            )
            if self.initial_boat_heading_rad is None:
                self.initial_boat_heading_rad = float(yaw_rad)

    def _compute_camera_orientation_locked(self) -> tuple[float, dict[str, Any]]:
        use_phone = self.camera_sync_mode == "auto" and self.orientation.active
        base_heading = (
            self.initial_boat_heading_rad
            if self.initial_boat_heading_rad is not None
            else self.boat_pose.yaw_rad
        )
        if use_phone:
            cam_world_yaw = wrap_pi(base_heading + self.orientation.phone_delta_yaw_rad)
            source = "phone_sensors"
        else:
            offset_rad = math.radians(self.manual_camera_yaw_offset_deg)
            cam_world_yaw = wrap_pi(self.boat_pose.yaw_rad + offset_rad)
            source = "manual"

        info = self.orientation.status()
        info.update(
            {
                "source": source,
                "sync_mode": self.camera_sync_mode,
                "cam_world_yaw_rad": round(cam_world_yaw, 4),
                "cam_world_yaw_deg": round(math.degrees(cam_world_yaw), 1),
                "manual_yaw_offset_deg": round(self.manual_camera_yaw_offset_deg, 1),
                "initial_boat_heading_deg": round(math.degrees(base_heading), 1),
            }
        )
        return cam_world_yaw, info

    def calibrate_camera_zero(self) -> dict[str, Any]:
        with self._lock:
            sensor_calibrated = self.orientation.calibrate_zero()
            self.initial_boat_heading_rad = self.boat_pose.yaw_rad
            self.manual_camera_yaw_offset_deg = 0.0
            _, info = self._compute_camera_orientation_locked()
            return {"status": "ok", "sensor_calibrated": sensor_calibrated, "camera_orientation": info}

    def set_invert_phone_yaw(self, invert: bool) -> dict[str, Any]:
        with self._lock:
            self.orientation.set_invert_yaw(invert)
            _, info = self._compute_camera_orientation_locked()
            return info

    def set_manual_camera_yaw(self, offset_deg: float) -> dict[str, Any]:
        with self._lock:
            self.manual_camera_yaw_offset_deg = max(-180.0, min(180.0, float(offset_deg)))
            _, info = self._compute_camera_orientation_locked()
            return info

    def set_camera_sync_mode(self, mode: str) -> dict[str, Any]:
        with self._lock:
            self.camera_sync_mode = "manual" if str(mode).lower() == "manual" else "auto"
            _, info = self._compute_camera_orientation_locked()
            return info

    def reset_debounce(self) -> None:
        with self._lock:
            self.debounce.reset()
            self.autonomy.reset()
            self._vlm_results.clear()
            self._clef2_results.clear()
            self._clef2_queue.clear()
            self._reset_telegram_batch_locked()

    def _reset_telegram_batch_locked(self) -> None:
        self._batch_before_jpeg = None
        self._batch_max_count = 0
        self._batch_yaw_rad = None
        self._batch_collected_count = 0
        self._batch_clear_frames = 0
        self._batch_counted_ids.clear()

    def _record_collected_locked(self, track_id: str | None) -> None:
        key = track_id or f"item-{self._batch_collected_count + 1}"
        if key not in self._batch_counted_ids:
            self._batch_counted_ids.add(key)
            self._batch_collected_count += 1
            self._batch_clear_frames = 0

    def _capture_before_photo(self, frame_bgr: np.ndarray, detections: list[Any]) -> bytes | None:
        canvas = frame_bgr.copy()
        for det in detections:
            cv2.rectangle(canvas, (det.x1, det.y1), (det.x2, det.y2), (0, 210, 255), 2, cv2.LINE_AA)
        ok, buf = cv2.imencode(".jpg", canvas, [cv2.IMWRITE_JPEG_QUALITY, 85])
        return buf.tobytes() if ok else None

    def send_test_telegram(self) -> dict[str, Any]:
        photo = self._batch_before_jpeg
        if photo is None:
            latest, _, _ = self.frame_buffer.get_latest()
            sample = latest if latest is not None else build_drifting_mock_frame(1)
            ok, buf = cv2.imencode(".jpg", sample, [cv2.IMWRITE_JPEG_QUALITY, 85])
            photo = buf.tobytes() if ok else None
        with self._lock:
            pose = BoatPose(x=self.boat_pose.x, z=self.boat_pose.z, yaw_rad=self.boat_pose.yaw_rad)
            surface = self.latest_surface_condition
        info = self.telegram_hook.send_direction_report(
            boat_x=pose.x,
            boat_z=pose.z,
            before_jpeg_bytes=photo,
            collected_count=max(1, self._batch_collected_count),
            water_surface_condition=surface,
            mock_mode=self.mock_mode,
            wait=True,
        )
        return {
            "status": "ok" if info.get("sent") else "error",
            "telegram_enabled": self.telegram_hook.enabled,
            "report": info,
        }

    def _on_telegram_delivery(self, delivery: dict[str, Any]) -> None:
        with self._lock:
            self._telegram_delivery_queue.append(delivery)

    def apply_runtime_config(self, msg: dict[str, Any]) -> None:
        with self._lock:
            if "conf_threshold" in msg and self.detector is not None:
                self.detector.conf_threshold = max(0.05, min(0.95, float(msg["conf_threshold"])))
            if "iou_threshold" in msg and self.detector is not None:
                self.detector.iou_threshold = max(0.05, min(0.95, float(msg["iou_threshold"])))
            if "debounce_frames" in msg:
                self.debounce.debounce_frames = max(1, min(30, int(msg["debounce_frames"])))
            if "include_frame_b64" in msg:
                self.include_frame_b64 = bool(msg["include_frame_b64"])
            if "autonomous_enabled" in msg:
                self.autonomous_enabled = bool(msg["autonomous_enabled"])

    def _on_vlm_result(self, track_id: str, decision: str, detail: str) -> None:
        with self._lock:
            self._vlm_results[track_id] = (decision, detail)

    def _apply_clef2_result(self, result: Clef2Result) -> None:
        with self._lock:
            self._clef2_results[result.track_id] = result
            if result.water_surface_condition and result.water_surface_condition != "unknown":
                self.latest_surface_condition = result.water_surface_condition

    def _flush_vlm_results_locked(self, tracks: list[TrackState]) -> None:
        if self._vlm_results:
            for track in tracks:
                if track.track_id in self._vlm_results:
                    decision, detail = self._vlm_results.pop(track.track_id)
                    track.vlm_decision = decision
                    track.vlm_detail = detail

        if self._clef2_results:
            for track in tracks:
                if track.track_id in self._clef2_results:
                    res = self._clef2_results.pop(track.track_id)
                    track.vlm_decision = res.decision
                    track.vlm_detail = res.reason
                    track.vlm_source = res.source
                    track.category = res.category
                    track.category_confidence = res.category_confidence
                    track.is_real_trash = res.is_real_trash
                    track.is_real_trash_prob = res.is_real_trash_prob
                    track.fits_basket = res.fits_basket
                    track.fits_basket_prob = res.fits_basket_prob
                    track.water_surface_condition = res.water_surface_condition
                    track.water_surface_confidence = res.water_surface_confidence

    def maybe_schedule_clef2(self) -> None:
        if self.clef2.is_busy:
            return
        if self._clef2_task is not None and not self._clef2_task.done():
            return

        with self._lock:
            if not self._clef2_queue:
                return
            track_id, frame_copy, bbox_px = self._clef2_queue.popleft()

        async def _run_verify() -> None:
            result = await self.clef2.verify_frame(track_id, frame_copy, bbox_px)
            if result is not None:
                self._apply_clef2_result(result)
            else:
                with self._lock:
                    self._clef2_queue.appendleft((track_id, frame_copy, bbox_px))

        self._clef2_task = asyncio.create_task(_run_verify())

    def process_single_frame(self, frame_bgr: np.ndarray, cam_ms: float) -> dict[str, Any]:
        """Run one detect -> RAM buffer -> debounce -> event snapshot -> FSM -> telemetry step."""
        t_start = time.perf_counter()
        frame_h, frame_w = frame_bgr.shape[:2]

        # Store latest frame in RAM (never continuous disk writes)
        self.frame_buffer.update(frame_bgr)

        with self._lock:
            detect_enabled = self.detect_enabled
            pose = BoatPose(
                x=self.boat_pose.x,
                z=self.boat_pose.z,
                yaw_rad=self.boat_pose.yaw_rad,
                camera_pan_deg=self.boat_pose.camera_pan_deg,
            )
            include_frame = self.include_frame_b64
            cam_world_yaw_rad, cam_orient = self._compute_camera_orientation_locked()

        if detect_enabled and self.detector is not None:
            detections, yolo_ms = self.detector.predict(frame_bgr)
        else:
            detections, yolo_ms = [], 0.0

        with self._lock:
            self.latest_raw_trash_count = len(detections)
            if detect_enabled:
                confirmed_tracks = self.debounce.update(detections)
                self._flush_vlm_results_locked(confirmed_tracks)
            else:
                confirmed_tracks = []

        if detections:
            should_snapshot = False
            with self._lock:
                self._batch_clear_frames = 0
                if self._batch_collected_count == 0:
                    yaw_changed = (
                        self._batch_yaw_rad is not None
                        and abs(wrap_pi(cam_world_yaw_rad - self._batch_yaw_rad)) > math.radians(35.0)
                    )
                    if self._batch_before_jpeg is None or len(detections) > self._batch_max_count or yaw_changed:
                        should_snapshot = True
            if should_snapshot:
                snap = self._capture_before_photo(frame_bgr, detections)
                if snap is not None:
                    with self._lock:
                        self._batch_before_jpeg = snap
                        self._batch_max_count = len(detections)
                        self._batch_yaw_rad = cam_world_yaw_rad

        for track in confirmed_tracks:
            det = track.detection
            bbox_px = (det.x1, det.y1, det.x2, det.y2)

            if track.just_confirmed or track.crop_b64 is None:
                crop_b64, raw_bytes = extract_base64_crop(frame_bgr, bbox_px)
                track.crop_b64 = crop_b64
                track._crop_bytes = raw_bytes

            # Event-only snapshot persistence on newly confirmed track
            if self.save_snapshots and track.just_confirmed and not track.snapshot_saved:
                track.snapshot_saved = True
                snap_bytes = self._capture_before_photo(frame_bgr, [det])
                if snap_bytes:
                    save_event_snapshot(
                        snap_bytes,
                        device_id="boat-01",
                        event_type="confirmed_trash",
                        track_id=track.track_id,
                        image_dir=self.image_dir,
                        db_path=self.db_path,
                    )

            if not track.vlm_requested:
                track.vlm_requested = True
                if self.clef2.enabled:
                    track.vlm_decision = "scanning"
                    with self._lock:
                        self._clef2_queue.append((track.track_id, frame_bgr.copy(), bbox_px))
                elif self.vlm_hook.enabled and track.crop_b64:
                    track.vlm_decision = "scanning"
                    self.vlm_hook.verify_async(track.track_id, track.crop_b64, self._on_vlm_result)
                else:
                    fallback = self.clef2.fallback_result(
                        track.track_id,
                        reason="vlm_disabled" if not self.clef2.use_vlm else "missing_ollama_api_key",
                    )
                    track.vlm_decision = fallback.decision
                    track.vlm_detail = fallback.reason
                    track.vlm_source = fallback.source
                    track.category = fallback.category
                    track.category_confidence = fallback.category_confidence
                    track.is_real_trash = fallback.is_real_trash
                    track.is_real_trash_prob = fallback.is_real_trash_prob
                    track.fits_basket = fallback.fits_basket
                    track.fits_basket_prob = fallback.fits_basket_prob
                    track.water_surface_condition = fallback.water_surface_condition

        telegram_report_event: dict[str, Any] | None = None
        with self._lock:
            prev_state = self._last_fsm_state
            prev_active_id = self._last_active_id
            fsm_out = self.autonomy.step(
                boat_pose=pose,
                frame_w=frame_w,
                frame_h=frame_h,
                cam_world_yaw_rad=cam_world_yaw_rad,
                confirmed_tracks=confirmed_tracks,
                detect_enabled=detect_enabled,
            )
            cur_state = fsm_out["fsm_state"]
            if prev_state == "COLLECTING" and cur_state == "COOLDOWN":
                self._record_collected_locked(prev_active_id)
            self._last_fsm_state = cur_state
            self._last_active_id = fsm_out["active_target_id"]
            locked = self.autonomy.locked_target

            if cur_state == "SCANNING" and self._batch_collected_count > 0 and not detections:
                self._batch_clear_frames += 1
                if self._batch_clear_frames >= config.TELEGRAM_BATCH_CLEAR_FRAMES:
                    before_bytes = self._batch_before_jpeg
                    collected_n = self._batch_collected_count
                    surface_snap = self.latest_surface_condition
                    self._reset_telegram_batch_locked()
                    if self.save_snapshots and before_bytes:
                        save_event_snapshot(
                            before_bytes,
                            device_id="boat-01",
                            event_type="batch_report",
                            image_dir=self.image_dir,
                            db_path=self.db_path,
                        )
                    telegram_report_event = self.telegram_hook.send_direction_report(
                        boat_x=pose.x,
                        boat_z=pose.z,
                        before_jpeg_bytes=before_bytes,
                        collected_count=collected_n,
                        water_surface_condition=surface_snap,
                        mock_mode=self.mock_mode,
                        on_delivery=self._on_telegram_delivery,
                    )
                    self._last_telegram_report = telegram_report_event

            pending_deliveries: list[dict[str, Any]] = []
            while self._telegram_delivery_queue:
                pending_deliveries.append(self._telegram_delivery_queue.popleft())

            surface_now = self.latest_surface_condition

        # Resolve latest real SQLite telemetry (or --mock fallback) + combined water quality
        lat, lon, wq_dict, raw_db_row = resolve_telemetry_and_water_quality(
            boat_x=pose.x,
            boat_z=pose.z,
            mock_mode=self.mock_mode,
            water_surface_condition=surface_now,
            trash_count=len(detections),
            db_path=self.db_path,
        )

        # Forward actual VLM/track values on locked target (fixes hardcoded fields)
        serialized_tracks: list[dict[str, Any]] = []
        if locked is not None and fsm_out["fsm_state"] in ("APPROACHING", "COLLECTING"):
            serialized_tracks.append(
                {
                    "track_id": locked.track_id,
                    "class_id": 0,
                    "class_name": "trash",
                    "label": locked.category or "generic_debris",
                    "category": locked.category,
                    "category_confidence": round(float(locked.category_confidence), 4),
                    "is_real_trash": locked.is_real_trash,
                    "is_real_trash_prob": (
                        None if locked.is_real_trash_prob is None else round(float(locked.is_real_trash_prob), 4)
                    ),
                    "fits_basket": locked.fits_basket,
                    "fits_basket_prob": (
                        None if locked.fits_basket_prob is None else round(float(locked.fits_basket_prob), 4)
                    ),
                    "water_surface_condition": locked.water_surface_condition,
                    "vlm_source": locked.vlm_source,
                    "confidence": round(float(locked.confidence), 4),
                    "streak": max(3, int(locked.streak)),
                    "misses": 0,
                    "confirmed": True,
                    "just_confirmed": bool(fsm_out["spawn_trash"]),
                    "position_locked": True,
                    "bbox_px": list(locked.bbox_px),
                    "bbox_norm": locked.bbox_norm,
                    "water_pos": locked.water_pos,
                    "local_pos": {"x": 0.0, "y": 0.0, "z": 0.0},
                    "distance_m": fsm_out["distance_to_target_m"] or 0.0,
                    "crop_b64": locked.crop_b64,
                    "vlm_decision": locked.vlm_decision,
                    "vlm_detail": locked.vlm_detail,
                }
            )

        preview_detections: list[dict[str, Any]] = []
        for d in detections:
            preview_detections.append(
                {
                    **d.to_dict(),
                    "bbox_norm": {
                        "x": round(d.x1 / max(float(frame_w), 1.0), 4),
                        "y": round(d.y1 / max(float(frame_h), 1.0), 4),
                        "w": round(d.width / max(float(frame_w), 1.0), 4),
                        "h": round(d.height / max(float(frame_h), 1.0), 4),
                    },
                }
            )

        steering = fsm_out["steering"]
        frame_b64 = encode_frame_b64(frame_bgr) if include_frame else None
        total_ms = cam_ms + (time.perf_counter() - t_start) * 1000.0
        self.recent_totals.append(total_ms)
        avg_total = sum(self.recent_totals) / len(self.recent_totals)
        fps = 1000.0 / avg_total if avg_total > 0 else 0.0
        self.seq += 1

        payload: dict[str, Any] = {
            "type": "detection_frame",
            "seq": self.seq,
            "ts": round(time.time(), 3),
            "mode": self.mode,
            "frame_size": [frame_w, frame_h],
            "debounce_frames": self.debounce.debounce_frames,
            "latency_ms": {
                "cam": round(cam_ms, 2),
                "yolo": round(yolo_ms, 2),
                "total": round(total_ms, 2),
                "fps": round(fps, 2),
            },
            "fsm_state": fsm_out["fsm_state"],
            "active_target_id": fsm_out["active_target_id"],
            "locked_world_pos": fsm_out["locked_world_pos"],
            "distance_to_target_m": fsm_out["distance_to_target_m"],
            "spawn_trash": fsm_out["spawn_trash"],
            "collect_target": fsm_out["collect_target"],
            "telegram_report": telegram_report_event,
            "telegram_deliveries": pending_deliveries,
            "raw_count": len(detections),
            "raw_detections": preview_detections,
            "confirmed_count": len(serialized_tracks),
            "confirmed_tracks": serialized_tracks,
            "steering": steering,
            "autonomous_enabled": self.autonomous_enabled,
            "clef2": self.clef2.status(),
            "camera_orientation": cam_orient,
            "boat_pose": {
                "x": round(pose.x, 3),
                "z": round(pose.z, 3),
                "yaw_rad": round(pose.yaw_rad, 4),
                "camera_pan_deg": round(pose.camera_pan_deg, 2),
            },
            "telemetry": {
                "source": "hardware" if raw_db_row is not None else "simulated",
                "latitude": round(lat, 6),
                "longitude": round(lon, 6),
                "tds_ppm": wq_dict.get("tds_ppm"),
                "temperature_c": wq_dict.get("temperature_c"),
                "ph": wq_dict.get("ph"),
                "turbidity_ntu": wq_dict.get("turbidity_ntu"),
                "battery_percentage": None if raw_db_row is None else raw_db_row.get("battery_percentage"),
            },
            "water_quality": wq_dict,
            "frame_b64": frame_b64,
            "camera_error": None,
        }
        self.latest_payload = payload
        return payload

    def step_from_source(self) -> dict[str, Any]:
        if self.source is None:
            self.seq += 1
            payload = {
                "type": "detection_frame",
                "seq": self.seq,
                "ts": round(time.time(), 3),
                "mode": self.mode,
                "frame_size": [config.FRAME_WIDTH, config.FRAME_HEIGHT],
                "debounce_frames": self.debounce.debounce_frames,
                "latency_ms": {"cam": 0.0, "yolo": 0.0, "total": 0.0, "fps": 0.0},
                "raw_count": 0,
                "raw_detections": [],
                "confirmed_count": 0,
                "confirmed_tracks": [],
                "steering": compute_differential_pwm(None, None, config.FRAME_WIDTH, detect_enabled=False),
                "frame_b64": None,
                "camera_error": self.camera_error or "Camera source is not configured.",
            }
            self.latest_payload = payload
            return payload

        try:
            frame_bgr, cam_ms = self.source.read_frame()
            self.camera_error = None
            return self.process_single_frame(frame_bgr, cam_ms)
        except Exception as exc:
            self.camera_error = str(exc)
            self.seq += 1
            payload = {
                "type": "detection_frame",
                "seq": self.seq,
                "ts": round(time.time(), 3),
                "mode": self.mode,
                "frame_size": [config.FRAME_WIDTH, config.FRAME_HEIGHT],
                "debounce_frames": self.debounce.debounce_frames,
                "latency_ms": {"cam": 0.0, "yolo": 0.0, "total": 0.0, "fps": 0.0},
                "raw_count": 0,
                "raw_detections": [],
                "confirmed_count": 0,
                "confirmed_tracks": [],
                "steering": compute_differential_pwm(
                    None, None, config.FRAME_WIDTH, detect_enabled=self.detect_enabled
                ),
                "frame_b64": None,
                "camera_error": self.camera_error,
            }
            self.latest_payload = payload
            return payload

    def get_hello(self) -> dict[str, Any]:
        return {
            "type": "hello",
            "server": "autonomous-trash-catamaran-backend",
            "version": "2.0.0",
            "mode": self.mode,
            "debounce_frames": self.debounce.debounce_frames,
            "detect_enabled": self.detect_enabled,
            "autonomous_enabled": self.autonomous_enabled,
            "include_frame_b64": self.include_frame_b64,
            "model": self.detector.describe() if self.detector is not None else None,
            "hooks": {
                "clef2": self.clef2.status(),
                "telegram": self.telegram_hook.status(),
                "vlm": self.vlm_hook.status(),
            },
            "camera_orientation": self._compute_camera_orientation_locked()[1],
            "camera_error": self.camera_error,
        }

    def get_status(self) -> dict[str, Any]:
        latest = self.latest_payload or {}
        return {
            "status": "ok",
            "mode": self.mode,
            "camera_url": None if self.mock_mode else self.camera_url,
            "detect_enabled": self.detect_enabled,
            "autonomous_enabled": self.autonomous_enabled,
            "debounce_frames": self.debounce.debounce_frames,
            "connected_clients": self.manager.count,
            "frame_seq": self.seq,
            "confirmed_count": latest.get("confirmed_count", 0),
            "latency_ms": latest.get("latency_ms"),
            "steering": latest.get("steering"),
            "water_quality": latest.get("water_quality"),
            "telemetry": latest.get("telemetry"),
            "camera_orientation": self._compute_camera_orientation_locked()[1],
            "camera_error": self.camera_error,
            "hooks": {
                "clef2": self.clef2.status(),
                "telegram": self.telegram_hook.status(),
                "vlm": self.vlm_hook.status(),
            },
        }

    def close(self) -> None:
        if self.source is not None:
            self.source.close()
        self.telegram_hook.close()
        self.vlm_hook.close()


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    svc: VisionPipelineService | None = getattr(ws.app.state, "service", None)
    if svc is None:
        mock_env = __import__("os").getenv("SERVER_MOCK", "false").lower() in ("1", "true", "yes")
        svc = VisionPipelineService(
            mock_mode=mock_env,
            db_path=getattr(ws.app.state, "db_path", None),
            image_dir=getattr(ws.app.state, "image_dir", None),
        )
        ws.app.state.service = svc

    await svc.manager.connect(ws)
    try:
        await ws.send_json(svc.get_hello())
        if svc.latest_payload is not None:
            await ws.send_json(svc.latest_payload)

        while True:
            msg = await ws.receive_json()
            if not isinstance(msg, dict):
                continue
            msg_type = str(msg.get("type", "")).lower()

            if msg_type == "ping":
                await ws.send_json({"type": "pong", "ts": round(time.time(), 3)})
            elif msg_type == "set_boat_pose":
                svc.set_boat_pose(
                    x=float(msg.get("x", svc.boat_pose.x)),
                    z=float(msg.get("z", svc.boat_pose.z)),
                    yaw_rad=float(msg.get("yaw_rad", svc.boat_pose.yaw_rad)),
                    camera_pan_deg=float(msg.get("camera_pan_deg", svc.boat_pose.camera_pan_deg)),
                )
                await ws.send_json({"type": "ack", "cmd": "set_boat_pose"})
            elif msg_type == "set_detect_enabled":
                svc.detect_enabled = bool(msg.get("enabled", True))
                if not svc.detect_enabled:
                    svc.reset_debounce()
                await ws.send_json({"type": "ack", "cmd": "set_detect_enabled", "enabled": svc.detect_enabled})
            elif msg_type == "set_autonomous":
                svc.autonomous_enabled = bool(msg.get("enabled", True))
                await ws.send_json({"type": "ack", "cmd": "set_autonomous", "enabled": svc.autonomous_enabled})
            elif msg_type == "calibrate_camera_zero":
                res = svc.calibrate_camera_zero()
                await ws.send_json({"type": "ack", "cmd": "calibrate_camera_zero", **res})
            elif msg_type == "set_invert_phone_yaw":
                info = svc.set_invert_phone_yaw(bool(msg.get("invert", False)))
                await ws.send_json({"type": "ack", "cmd": "set_invert_phone_yaw", "camera_orientation": info})
            elif msg_type == "set_manual_camera_yaw":
                info = svc.set_manual_camera_yaw(float(msg.get("offset_deg", 0.0)))
                await ws.send_json({"type": "ack", "cmd": "set_manual_camera_yaw", "camera_orientation": info})
            elif msg_type == "set_camera_sync_mode":
                info = svc.set_camera_sync_mode(str(msg.get("mode", "auto")))
                await ws.send_json({"type": "ack", "cmd": "set_camera_sync_mode", "camera_orientation": info})
            elif msg_type == "set_config":
                svc.apply_runtime_config(msg)
                await ws.send_json({"type": "ack", "cmd": "set_config"})
            elif msg_type == "reset_debounce":
                svc.reset_debounce()
                await ws.send_json({"type": "ack", "cmd": "reset_debounce"})
            elif msg_type == "notify_collected":
                tid = msg.get("track_id")
                with svc._lock:
                    svc._record_collected_locked(None if tid is None else str(tid))
                    svc.autonomy.notify_collected(None if tid is None else str(tid))
                await ws.send_json({"type": "ack", "cmd": "notify_collected", "track_id": tid})
            else:
                await ws.send_json({"type": "error", "detail": f"Unknown message type: {msg_type!r}"})
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.debug("WebSocket closed with error: %s", exc)
    finally:
        await svc.manager.disconnect(ws)
