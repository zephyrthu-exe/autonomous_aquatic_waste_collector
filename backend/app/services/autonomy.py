"""Autonomous navigation FSM and tunable monocular distance estimation.

Real-time differential PWM steering runs here and streams over WebSocket;
high-level mission commands (SEARCH, APPROACH, COLLECT, RETURN, STOP) live in
app/api/commands.py.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import time
from typing import Any

from app import config
from app.services.pipeline import BoatPose, TrackState, _clamp, compute_differential_pwm


def estimate_monocular_distance_m(
    bbox_px: tuple[int, int, int, int],
    frame_w: int,
    frame_h: int,
    *,
    dist_min_m: float = config.EST_DIST_MIN_M,
    dist_max_m: float = config.EST_DIST_MAX_M,
    dist_scale: float = config.EST_DIST_SCALE,
) -> float:
    """Estimate nearby trash distance smoothly from bbox bottom edge + area."""
    x1, y1, x2, y2 = bbox_px
    fw = max(float(frame_w), 1.0)
    fh = max(float(frame_h), 1.0)
    bw = max(0.0, float(x2 - x1))
    bh = max(0.0, float(y2 - y1))

    y_bottom_norm = _clamp(float(y2) / fh, 0.0, 1.0)
    area_norm = _clamp((bw * bh) / (fw * fh), 0.0, 1.0)

    y_prox = y_bottom_norm
    area_prox = _clamp(math.sqrt(area_norm) / 0.55, 0.0, 1.0)
    combined_prox = _clamp(max(0.60 * y_prox + 0.40 * area_prox, area_prox * 0.85), 0.0, 1.0)

    span = max(0.0, dist_max_m - dist_min_m)
    raw_dist = (dist_max_m - combined_prox * span) * float(dist_scale)
    return _clamp(raw_dist, dist_min_m, dist_max_m)


def project_target_world_pos(
    bbox_px: tuple[int, int, int, int],
    frame_w: int,
    frame_h: int,
    boat_pose: BoatPose,
    cam_world_yaw_rad: float,
    *,
    vfov_deg: float = config.CAM_VFOV_DEG,
    dist_min_m: float = config.EST_DIST_MIN_M,
    dist_max_m: float = config.EST_DIST_MAX_M,
    dist_scale: float = config.EST_DIST_SCALE,
    clamp_geofence: bool = True,
) -> dict[str, Any]:
    """Project a detection onto (X, 0, Z) using blended monocular distance + camera yaw."""
    x1, _y1, x2, _y2 = bbox_px
    fw = max(float(frame_w), 1.0)
    fh = max(float(frame_h), 1.0)

    distance_m = estimate_monocular_distance_m(
        bbox_px,
        frame_w,
        frame_h,
        dist_min_m=dist_min_m,
        dist_max_m=dist_max_m,
        dist_scale=dist_scale,
    )

    u = (float(x1) + float(x2)) * 0.5
    ndc_x = (u / fw) * 2.0 - 1.0
    tan_half_h = math.tan(math.radians(vfov_deg) * 0.5) * (fw / fh)
    bearing_rad = math.atan(ndc_x * tan_half_h)

    local_forward = distance_m * math.cos(bearing_rad)
    local_right = distance_m * math.sin(bearing_rad)

    fwd_x = -math.sin(cam_world_yaw_rad)
    fwd_z = -math.cos(cam_world_yaw_rad)
    right_x = math.cos(cam_world_yaw_rad)
    right_z = -math.sin(cam_world_yaw_rad)

    world_x = boat_pose.x + fwd_x * local_forward + right_x * local_right
    world_z = boat_pose.z + fwd_z * local_forward + right_z * local_right

    if clamp_geofence:
        world_x = _clamp(world_x, -config.GEOFENCE_HALF_X_M, config.GEOFENCE_HALF_X_M)
        world_z = _clamp(world_z, -config.GEOFENCE_HALF_Z_M, config.GEOFENCE_HALF_Z_M)

    return {
        "water_pos": {"x": round(world_x, 3), "y": 0.0, "z": round(world_z, 3)},
        "local_pos": {"x": round(local_right, 3), "y": 0.0, "z": round(-local_forward, 3)},
        "distance_m": round(distance_m, 3),
        "cam_world_yaw_rad": round(cam_world_yaw_rad, 4),
    }


@dataclass(slots=True)
class LockedTarget:
    """Immutable world-space target locked when entering APPROACHING."""

    track_id: str
    world_x: float
    world_z: float
    category: str
    category_confidence: float
    confidence: float
    streak: int
    crop_b64: str | None
    bbox_px: tuple[int, int, int, int]
    bbox_norm: dict[str, float]
    vlm_decision: str
    vlm_detail: str | None
    vlm_source: str
    is_real_trash: bool | None
    is_real_trash_prob: float | None
    fits_basket: bool | None
    fits_basket_prob: float | None
    water_surface_condition: str

    @property
    def water_pos(self) -> dict[str, float]:
        return {"x": self.world_x, "y": 0.0, "z": self.world_z}


class AutonomyFSM:
    """4-state FSM ensuring locked targets never drift while the boat approaches."""

    def __init__(
        self,
        *,
        collect_trigger_dist_m: float = config.COLLECT_TRIGGER_DIST_M,
        collect_duration_sec: float = config.COLLECT_DURATION_SEC,
        cooldown_sec: float = config.POST_COLLECT_COOLDOWN_SEC,
    ) -> None:
        self.collect_trigger_dist_m = float(collect_trigger_dist_m)
        self.collect_duration_sec = float(collect_duration_sec)
        self.cooldown_sec = float(cooldown_sec)

        self.fsm_state: str = "SCANNING"
        self.locked_target: LockedTarget | None = None
        self._state_entered_ts: float = time.monotonic()

    @property
    def active_target_id(self) -> str | None:
        return self.locked_target.track_id if self.locked_target is not None else None

    @property
    def locked_world_pos(self) -> dict[str, float] | None:
        return self.locked_target.water_pos if self.locked_target is not None else None

    def reset(self) -> None:
        self.fsm_state = "SCANNING"
        self.locked_target = None
        self._state_entered_ts = time.monotonic()

    def notify_collected(self, track_id: str | None = None, now: float | None = None) -> None:
        """Allow the frontend to signal completion of scoop animation early."""
        if track_id is not None and self.active_target_id != track_id:
            return
        if self.fsm_state in ("APPROACHING", "COLLECTING"):
            self.fsm_state = "COOLDOWN"
            self.locked_target = None
            self._state_entered_ts = time.monotonic() if now is None else now

    def step(
        self,
        *,
        boat_pose: BoatPose,
        frame_w: int,
        frame_h: int,
        cam_world_yaw_rad: float,
        confirmed_tracks: list[TrackState],
        detect_enabled: bool = True,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Advance the FSM once and return steering + events + locked snapshot."""
        ts = time.monotonic() if now is None else now
        spawn_event: dict[str, Any] | None = None
        collect_event: dict[str, Any] | None = None

        if self.fsm_state == "COLLECTING":
            if (ts - self._state_entered_ts) >= self.collect_duration_sec:
                self.fsm_state = "COOLDOWN"
                self.locked_target = None
                self._state_entered_ts = ts
        elif self.fsm_state == "COOLDOWN":
            if (ts - self._state_entered_ts) >= self.cooldown_sec:
                self.fsm_state = "SCANNING"
                self._state_entered_ts = ts

        if self.fsm_state == "SCANNING" and detect_enabled:
            approved = [
                t for t in confirmed_tracks if t.confirmed and t.vlm_decision == "collect"
            ]
            if approved:
                best_track: TrackState | None = None
                best_proj: dict[str, Any] | None = None
                best_dist = float("inf")
                for track in approved:
                    bbox_px = (
                        track.detection.x1,
                        track.detection.y1,
                        track.detection.x2,
                        track.detection.y2,
                    )
                    proj = project_target_world_pos(
                        bbox_px,
                        frame_w,
                        frame_h,
                        boat_pose=boat_pose,
                        cam_world_yaw_rad=cam_world_yaw_rad,
                    )
                    if proj["distance_m"] < best_dist:
                        best_dist = proj["distance_m"]
                        best_track = track
                        best_proj = proj

                if best_track is not None and best_proj is not None:
                    d = best_track.detection
                    bbox_px = (d.x1, d.y1, d.x2, d.y2)
                    bbox_norm = {
                        "x": round(d.x1 / max(float(frame_w), 1.0), 4),
                        "y": round(d.y1 / max(float(frame_h), 1.0), 4),
                        "w": round(d.width / max(float(frame_w), 1.0), 4),
                        "h": round(d.height / max(float(frame_h), 1.0), 4),
                    }
                    self.locked_target = LockedTarget(
                        track_id=best_track.track_id,
                        world_x=float(best_proj["water_pos"]["x"]),
                        world_z=float(best_proj["water_pos"]["z"]),
                        category=best_track.category or d.class_name,
                        category_confidence=float(best_track.category_confidence),
                        confidence=float(d.confidence),
                        streak=int(best_track.streak),
                        crop_b64=best_track.crop_b64,
                        bbox_px=bbox_px,
                        bbox_norm=bbox_norm,
                        vlm_decision=best_track.vlm_decision,
                        vlm_detail=best_track.vlm_detail,
                        vlm_source=best_track.vlm_source,
                        is_real_trash=best_track.is_real_trash,
                        is_real_trash_prob=best_track.is_real_trash_prob,
                        fits_basket=best_track.fits_basket,
                        fits_basket_prob=best_track.fits_basket_prob,
                        water_surface_condition=best_track.water_surface_condition,
                    )
                    self.fsm_state = "APPROACHING"
                    self._state_entered_ts = ts
                    spawn_event = {
                        "type": "spawn_trash",
                        "track_id": self.locked_target.track_id,
                        "category": self.locked_target.category,
                        "confidence": round(self.locked_target.confidence, 4),
                        "water_pos": self.locked_target.water_pos,
                        "distance_m": round(best_dist, 3),
                        "crop_b64": self.locked_target.crop_b64,
                    }

        distance_to_target_m: float | None = None
        if self.fsm_state == "APPROACHING" and self.locked_target is not None:
            dx = self.locked_target.world_x - boat_pose.x
            dz = self.locked_target.world_z - boat_pose.z
            distance_to_target_m = round(math.hypot(dx, dz), 4)

            if distance_to_target_m < self.collect_trigger_dist_m:
                self.fsm_state = "COLLECTING"
                self._state_entered_ts = ts
                collect_event = {
                    "type": "collect_target",
                    "track_id": self.locked_target.track_id,
                    "water_pos": self.locked_target.water_pos,
                    "distance_m": distance_to_target_m,
                }
                steering = {
                    "target_track_id": self.locked_target.track_id,
                    "throttle": 0.0,
                    "turn": 0.0,
                    "pwm_left": 0.0,
                    "pwm_right": 0.0,
                    "left_pwm": 0.0,
                    "right_pwm": 0.0,
                    "pwm_left_u8": 0,
                    "pwm_right_u8": 0,
                    "heading_error_deg": 0.0,
                    "state": "collecting",
                }
            else:
                dummy = TrackState(
                    track_id=self.locked_target.track_id,
                    detection=confirmed_tracks[0].detection if confirmed_tracks else None,  # type: ignore[arg-type]
                    confirmed=True,
                )
                steering = compute_differential_pwm(
                    target_track=dummy,
                    target_distance_m=distance_to_target_m,
                    frame_w=frame_w,
                    detect_enabled=detect_enabled,
                    target_world_pos=self.locked_target.water_pos,
                    boat_pose=boat_pose,
                )
        elif self.fsm_state == "COLLECTING" and self.locked_target is not None:
            dx = self.locked_target.world_x - boat_pose.x
            dz = self.locked_target.world_z - boat_pose.z
            distance_to_target_m = round(math.hypot(dx, dz), 4)
            steering = {
                "target_track_id": self.locked_target.track_id,
                "throttle": 0.0,
                "turn": 0.0,
                "pwm_left": 0.0,
                "pwm_right": 0.0,
                "left_pwm": 0.0,
                "right_pwm": 0.0,
                "pwm_left_u8": 0,
                "pwm_right_u8": 0,
                "heading_error_deg": 0.0,
                "state": "collecting",
            }
        else:
            steering = compute_differential_pwm(
                target_track=None,
                target_distance_m=None,
                frame_w=frame_w,
                detect_enabled=detect_enabled,
            )

        return {
            "fsm_state": self.fsm_state,
            "active_target_id": self.active_target_id,
            "locked_world_pos": self.locked_world_pos,
            "distance_to_target_m": distance_to_target_m,
            "steering": steering,
            "spawn_trash": spawn_event,
            "collect_target": collect_event,
        }
