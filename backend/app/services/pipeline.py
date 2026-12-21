"""Vision-to-robotics pipeline primitives + latest-frame RAM buffer + event snapshots.

Pure, unit-testable components reused by the Digital Twin WebSocket hub:
- FrameBuffer: thread-safe latest-frame RAM buffer (zero continuous disk writes)
- save_event_snapshot: writes event-only JPEGs to storage/images + SQLite metadata
- DebounceFilter: 3-frame confirmation tracker with stable track IDs
- project_to_water_plane: 2D bounding-box bottom-center -> 3D (X, 0, Z)
- extract_base64_crop: padded JPEG data URL crop for Three.js billboards / VLM
- compute_differential_pwm: virtual left/right PWM aligned with BoatController.ts
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
import math
from pathlib import Path
import threading
import time
from typing import Any, Sequence
from uuid import uuid4

import cv2
import numpy as np

from app import config
from app.database.models import save_image_record
from app.services.yolo_onnx import Detection

logger = logging.getLogger("catamaran.pipeline")


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _wrap_pi(angle_rad: float) -> float:
    return (angle_rad + math.pi) % (2.0 * math.pi) - math.pi


def _bbox_iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)
    iw = max(0, ix2 - ix1)
    ih = max(0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(1, (ax2 - ax1) * (ay2 - ay1))
    area_b = max(1, (bx2 - bx1) * (by2 - by1))
    return inter / float(area_a + area_b - inter)


def _bbox_center(bbox: tuple[int, int, int, int]) -> tuple[float, float]:
    return ((bbox[0] + bbox[2]) * 0.5, (bbox[1] + bbox[3]) * 0.5)


class FrameBuffer:
    """Thread-safe latest-frame RAM buffer avoiding continuous disk writes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._frame: np.ndarray | None = None
        self._ts: float = 0.0
        self._seq: int = 0

    def update(self, frame_bgr: np.ndarray) -> int:
        with self._lock:
            self._frame = frame_bgr.copy()
            self._ts = time.time()
            self._seq += 1
            return self._seq

    def get_latest(self) -> tuple[np.ndarray | None, float, int]:
        with self._lock:
            if self._frame is None:
                return None, 0.0, self._seq
            return self._frame.copy(), self._ts, self._seq


def save_event_snapshot(
    jpeg_bytes: bytes,
    *,
    device_id: str = "boat-01",
    event_type: str = "confirmed_trash",
    track_id: str | None = None,
    image_dir: Path | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    """Persist a single event-driven JPEG snapshot to storage/images and SQLite."""
    if not jpeg_bytes:
        return None
    target_dir = image_dir or config.IMAGE_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    image_id = uuid4().hex
    safe_device = "".join(ch for ch in device_id if ch.isalnum() or ch in ("-", "_"))[:40] or "boat-01"
    filename = f"{safe_device}_{event_type}_{image_id}.jpg"
    image_path = target_dir / filename
    received_at = datetime.now(timezone.utc).isoformat()

    try:
        image_path.write_bytes(jpeg_bytes)
    except OSError as exc:
        logger.warning("Failed to write event snapshot %s: %s", filename, exc)
        return None

    try:
        save_image_record(
            image_id=image_id,
            device_id=safe_device,
            client_image_id=track_id,
            filename=filename,
            size_bytes=len(jpeg_bytes),
            received_at=received_at,
            event_type=event_type,
            track_id=track_id,
            db_path=db_path,
        )
    except Exception as exc:
        logger.warning("Failed to save event snapshot metadata for %s: %s", filename, exc)
        try:
            image_path.unlink(missing_ok=True)
        except OSError:
            pass
        return None

    return {
        "image_id": image_id,
        "device_id": safe_device,
        "event_type": event_type,
        "track_id": track_id,
        "filename": filename,
        "size_bytes": len(jpeg_bytes),
        "received_at": received_at,
    }


@dataclass(slots=True)
class BoatPose:
    """Boat pose in the Three.js world coordinate system (+Y up, bow faces -Z)."""

    x: float = config.DEFAULT_BOAT_X
    z: float = config.DEFAULT_BOAT_Z
    yaw_rad: float = config.DEFAULT_BOAT_YAW_RAD
    camera_pan_deg: float = 0.0


@dataclass(slots=True)
class TrackState:
    """Persistent tracked detection managed by DebounceFilter."""

    track_id: str
    detection: Detection
    streak: int = 1
    misses: int = 0
    confirmed: bool = False
    just_confirmed: bool = False
    vlm_decision: str = "pending"
    vlm_detail: str | None = None
    vlm_requested: bool = False
    vlm_source: str = "none"
    category: str = "generic_debris"
    category_confidence: float = 0.0
    is_real_trash: bool | None = None
    is_real_trash_prob: float | None = None
    fits_basket: bool | None = None
    fits_basket_prob: float | None = None
    water_surface_condition: str = "unknown"
    water_surface_confidence: float = 0.0
    telegram_sent: bool = False
    snapshot_saved: bool = False
    crop_b64: str | None = None
    _crop_bytes: bytes | None = field(default=None, repr=False)

    @property
    def bbox_px(self) -> tuple[int, int, int, int]:
        d = self.detection
        return (d.x1, d.y1, d.x2, d.y2)


class DebounceFilter:
    """Multi-frame debounce filter requiring N consecutive hits before confirmation."""

    def __init__(
        self,
        debounce_frames: int = config.DEBOUNCE_FRAMES,
        max_misses: int = config.TRACK_MAX_MISSES,
        iou_threshold: float = config.TRACK_IOU_THRESHOLD,
        max_center_dist_px: float = config.TRACK_MAX_CENTER_DIST_PX,
    ) -> None:
        self.debounce_frames = max(1, int(debounce_frames))
        self.max_misses = max(0, int(max_misses))
        self.iou_threshold = float(iou_threshold)
        self.max_center_dist_px = float(max_center_dist_px)
        self._next_id = 1
        self._tracks: dict[str, TrackState] = {}

    def reset(self) -> None:
        self._tracks.clear()
        self._next_id = 1

    @property
    def active_tracks(self) -> list[TrackState]:
        return list(self._tracks.values())

    def update(self, detections: Sequence[Detection]) -> list[TrackState]:
        """Match detections to existing tracks and return currently confirmed tracks."""
        for track in self._tracks.values():
            track.just_confirmed = False

        unmatched_tracks = set(self._tracks.keys())
        unmatched_dets = set(range(len(detections)))

        candidates: list[tuple[float, str, int]] = []
        for tid in unmatched_tracks:
            t_box = self._tracks[tid].bbox_px
            tcx, tcy = _bbox_center(t_box)
            for idx in unmatched_dets:
                d = detections[idx]
                d_box = (d.x1, d.y1, d.x2, d.y2)
                iou = _bbox_iou(t_box, d_box)
                dcx, dcy = _bbox_center(d_box)
                dist = math.hypot(tcx - dcx, tcy - dcy)
                if iou >= self.iou_threshold or dist <= self.max_center_dist_px:
                    score = iou * 2.0 + max(0.0, 1.0 - dist / max(self.max_center_dist_px, 1.0))
                    candidates.append((score, tid, idx))

        candidates.sort(key=lambda item: item[0], reverse=True)
        for _score, tid, idx in candidates:
            if tid not in unmatched_tracks or idx not in unmatched_dets:
                continue
            unmatched_tracks.remove(tid)
            unmatched_dets.remove(idx)

            track = self._tracks[tid]
            track.detection = detections[idx]
            track.misses = 0
            track.streak += 1
            if not track.confirmed and track.streak >= self.debounce_frames:
                track.confirmed = True
                track.just_confirmed = True

        for tid in list(unmatched_tracks):
            track = self._tracks[tid]
            track.misses += 1
            if not track.confirmed or track.misses > self.max_misses:
                del self._tracks[tid]

        for idx in sorted(unmatched_dets):
            tid = f"trash-{self._next_id:04d}"
            self._next_id += 1
            is_confirmed = self.debounce_frames == 1
            self._tracks[tid] = TrackState(
                track_id=tid,
                detection=detections[idx],
                streak=1,
                misses=0,
                confirmed=is_confirmed,
                just_confirmed=is_confirmed,
            )

        confirmed = [t for t in self._tracks.values() if t.confirmed]
        confirmed.sort(key=lambda t: t.detection.confidence, reverse=True)
        return confirmed


def project_to_water_plane(
    bbox_px: tuple[int, int, int, int],
    frame_w: int,
    frame_h: int,
    boat_pose: BoatPose | None = None,
    cam_world_yaw_rad: float | None = None,
    vfov_deg: float = config.CAM_VFOV_DEG,
    cam_height_m: float = config.CAM_HEIGHT_M,
    cam_pitch_rad: float = config.CAM_PITCH_RAD,
    cam_forward_offset_m: float = config.CAM_FORWARD_OFFSET_M,
    min_range_m: float = config.PROJECTION_MIN_RANGE_M,
    max_range_m: float = config.PROJECTION_MAX_RANGE_M,
    clamp_geofence: bool = True,
) -> dict[str, Any]:
    """Project a detection's bottom-center pixel onto the water plane Y = 0."""
    x1, _y1, x2, y2 = bbox_px
    u = (x1 + x2) * 0.5
    v = float(y2)

    aspect = frame_w / max(float(frame_h), 1.0)
    tan_half_v = math.tan(math.radians(vfov_deg) * 0.5)
    tan_half_h = tan_half_v * aspect

    ndc_x = (u / max(float(frame_w), 1.0)) * 2.0 - 1.0
    ndc_y = 1.0 - (v / max(float(frame_h), 1.0)) * 2.0

    rx = ndc_x * tan_half_h
    ry = ndc_y * tan_half_v
    rz = -1.0

    cos_p = math.cos(cam_pitch_rad)
    sin_p = math.sin(cam_pitch_rad)
    ray_x = rx
    ray_y = ry * cos_p - rz * sin_p
    ray_z = ry * sin_p + rz * cos_p

    if ray_y < -1e-3:
        t = -cam_height_m / ray_y
        local_x = ray_x * t
        local_z = -cam_forward_offset_m + ray_z * t
        dist = math.hypot(local_x, local_z)
        if dist < min_range_m or dist > max_range_m:
            scale = _clamp(dist, min_range_m, max_range_m) / max(dist, 1e-6)
            local_x *= scale
            local_z *= scale
            dist = math.hypot(local_x, local_z)
    else:
        horiz_len = max(math.hypot(ray_x, ray_z), 1e-6)
        local_x = (ray_x / horiz_len) * max_range_m
        local_z = (ray_z / horiz_len) * max_range_m
        dist = max_range_m

    pose = boat_pose or BoatPose()
    cam_world_yaw = (
        float(cam_world_yaw_rad)
        if cam_world_yaw_rad is not None
        else (pose.yaw_rad + math.radians(pose.camera_pan_deg))
    )
    fwd_x = -math.sin(cam_world_yaw)
    fwd_z = -math.cos(cam_world_yaw)
    right_x = math.cos(cam_world_yaw)
    right_z = -math.sin(cam_world_yaw)

    forward_dist = -local_z
    world_x = pose.x + fwd_x * forward_dist + right_x * local_x
    world_z = pose.z + fwd_z * forward_dist + right_z * local_x

    if clamp_geofence:
        world_x = _clamp(world_x, -config.GEOFENCE_HALF_X_M, config.GEOFENCE_HALF_X_M)
        world_z = _clamp(world_z, -config.GEOFENCE_HALF_Z_M, config.GEOFENCE_HALF_Z_M)

    return {
        "water_pos": {"x": round(world_x, 3), "y": 0.0, "z": round(world_z, 3)},
        "local_pos": {"x": round(local_x, 3), "y": 0.0, "z": round(local_z, 3)},
        "distance_m": round(dist, 3),
        "cam_world_yaw_rad": round(cam_world_yaw, 4),
    }


def extract_base64_crop(
    frame_bgr: np.ndarray,
    bbox_px: tuple[int, int, int, int],
    padding_ratio: float = config.CROP_PADDING_RATIO,
    max_dim_px: int = config.CROP_MAX_DIM_PX,
    jpeg_quality: int = config.CROP_JPEG_QUALITY,
) -> tuple[str, bytes]:
    """Extract a padded JPEG crop and return (data_url, raw_jpeg_bytes)."""
    h, w = frame_bgr.shape[:2]
    x1, y1, x2, y2 = bbox_px
    bw = max(1, x2 - x1)
    bh = max(1, y2 - y1)
    pad_x = int(round(bw * padding_ratio))
    pad_y = int(round(bh * padding_ratio))

    cx1 = max(0, x1 - pad_x)
    cy1 = max(0, y1 - pad_y)
    cx2 = min(w, x2 + pad_x)
    cy2 = min(h, y2 + pad_y)

    if cx2 <= cx1 or cy2 <= cy1:
        cx1, cy1, cx2, cy2 = 0, 0, w, h

    crop = frame_bgr[cy1:cy2, cx1:cx2]
    ch, cw = crop.shape[:2]
    longest = max(ch, cw)
    if longest > max_dim_px > 0:
        scale = max_dim_px / float(longest)
        crop = cv2.resize(
            crop,
            (max(1, int(round(cw * scale))), max(1, int(round(ch * scale)))),
            interpolation=cv2.INTER_AREA,
        )

    ok, encoded = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, int(jpeg_quality)])
    if not ok:
        raise RuntimeError("Failed to JPEG-encode detection crop.")

    raw_bytes = encoded.tobytes()
    b64 = base64.b64encode(raw_bytes).decode("ascii")
    return f"data:image/jpeg;base64,{b64}", raw_bytes


def encode_frame_b64(frame_bgr: np.ndarray, jpeg_quality: int = 65) -> str:
    """Encode an entire BGR frame as a JPEG base64 data URL."""
    ok, encoded = cv2.imencode(".jpg", frame_bgr, [cv2.IMWRITE_JPEG_QUALITY, int(jpeg_quality)])
    if not ok:
        raise RuntimeError("Failed to JPEG-encode frame.")
    return f"data:image/jpeg;base64,{base64.b64encode(encoded.tobytes()).decode('ascii')}"


def compute_differential_pwm(
    target_track: TrackState | None,
    target_distance_m: float | None,
    frame_w: int,
    detect_enabled: bool = True,
    target_world_pos: dict[str, float] | None = None,
    boat_pose: BoatPose | None = None,
    base_throttle: float = config.STEER_BASE_THROTTLE,
    turn_gain: float = config.STEER_TURN_GAIN,
    deadband: float = config.STEER_DEADBAND,
    turn_mix: float = config.STEER_TURN_MIX,
    collect_range_m: float = config.STEER_COLLECT_RANGE_M,
) -> dict[str, Any]:
    """Compute virtual differential paddle PWM matching BoatController.ts mixing."""
    if not detect_enabled:
        return {
            "target_track_id": None,
            "throttle": 0.0,
            "turn": 0.0,
            "pwm_left": 0.0,
            "pwm_right": 0.0,
            "left_pwm": 0.0,
            "right_pwm": 0.0,
            "pwm_left_u8": 0,
            "pwm_right_u8": 0,
            "state": "disabled",
        }

    if target_track is None:
        return {
            "target_track_id": None,
            "throttle": 0.0,
            "turn": 0.0,
            "pwm_left": 0.0,
            "pwm_right": 0.0,
            "left_pwm": 0.0,
            "right_pwm": 0.0,
            "pwm_left_u8": 0,
            "pwm_right_u8": 0,
            "state": "searching",
        }

    if target_world_pos is not None and boat_pose is not None:
        dx = float(target_world_pos["x"]) - boat_pose.x
        dz = float(target_world_pos["z"]) - boat_pose.z
        world_dist = math.hypot(dx, dz)

        desired_yaw = math.atan2(-dx, -dz)
        yaw_err = _wrap_pi(desired_yaw - boat_pose.yaw_rad)
        if abs(yaw_err) < deadband * 0.6:
            yaw_err = 0.0

        turn = _clamp(yaw_err * 1.45, -1.0, 1.0)
        align_factor = max(0.0, math.cos(yaw_err))
        if abs(yaw_err) > math.radians(75.0):
            align_factor = 0.0
        dist_factor = 1.0
        if collect_range_m > 0:
            dist_factor = _clamp(world_dist / max(collect_range_m * 1.4, 0.5), 0.32, 1.0)

        throttle = _clamp(base_throttle * align_factor * dist_factor, 0.0, 1.0)
        steer_state = "pivoting" if abs(yaw_err) > math.radians(75.0) else "tracking"
        heading_err_deg = round(math.degrees(yaw_err), 1)
    else:
        cx, _cy = target_track.detection.center
        err_x = (cx / max(float(frame_w), 1.0)) * 2.0 - 1.0
        if abs(err_x) < deadband:
            err_x = 0.0

        turn = _clamp(-err_x * turn_gain, -1.0, 1.0)
        align_factor = max(0.28, 1.0 - abs(err_x) * 0.65)
        dist_factor = 1.0
        if target_distance_m is not None and collect_range_m > 0:
            dist_factor = _clamp(target_distance_m / max(collect_range_m * 1.4, 0.5), 0.30, 1.0)

        throttle = _clamp(base_throttle * align_factor * dist_factor, 0.0, 1.0)
        steer_state = "tracking"
        heading_err_deg = None

    raw_l = throttle - turn * turn_mix
    raw_r = throttle + turn * turn_mix
    max_mag = max(1.0, abs(raw_l), abs(raw_r))
    pwm_l = _clamp(raw_l / max_mag, -1.0, 1.0)
    pwm_r = _clamp(raw_r / max_mag, -1.0, 1.0)

    return {
        "target_track_id": target_track.track_id,
        "throttle": round(throttle, 3),
        "turn": round(turn, 3),
        "pwm_left": round(pwm_l, 3),
        "pwm_right": round(pwm_r, 3),
        "left_pwm": round(pwm_l, 3),
        "right_pwm": round(pwm_r, 3),
        "pwm_left_u8": int(round(max(0.0, pwm_l) * 255.0)),
        "pwm_right_u8": int(round(max(0.0, pwm_r) * 255.0)),
        "heading_error_deg": heading_err_deg,
        "state": steer_state,
    }
