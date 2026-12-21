r"""Strictly offline regression tests for target lock, distance estimation, and Telegram format.

Usage:
    python backend/tests/test_autonomy_offline.py
"""

from __future__ import annotations

import math
from pathlib import Path
import sys
import unittest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import config
from app.services.autonomy import (
    AutonomyFSM,
    estimate_monocular_distance_m,
    project_target_world_pos,
)
from app.services.hooks import TelegramHook, format_burmese_report, simulate_lat_lon
from app.services.pipeline import BoatPose, TrackState
from app.services.water_quality import simulate_water_quality
from app.services.yolo_onnx import Detection


class TestBug1AndBug2Regressions(unittest.TestCase):
    def test_stationary_camera_target_stays_locked_while_boat_approaches(self) -> None:
        fsm = AutonomyFSM(
            collect_trigger_dist_m=0.35,
            collect_duration_sec=1.0,
            cooldown_sec=0.8,
        )
        stationary_det = Detection(x1=270, y1=240, x2=370, y2=340, confidence=0.91)
        track = TrackState(
            track_id="trash-0001",
            detection=stationary_det,
            streak=3,
            confirmed=True,
            vlm_decision="collect",
            category="plastic_bottle",
        )

        boat = BoatPose(x=0.0, z=0.0, yaw_rad=0.0)
        t = 100.0

        out0 = fsm.step(
            boat_pose=boat,
            frame_w=640,
            frame_h=480,
            cam_world_yaw_rad=0.0,
            confirmed_tracks=[track],
            now=t,
        )
        self.assertEqual(out0["fsm_state"], "APPROACHING")
        self.assertIsNotNone(out0["spawn_trash"])
        self.assertEqual(out0["active_target_id"], "trash-0001")

        locked_x = out0["locked_world_pos"]["x"]
        locked_z = out0["locked_world_pos"]["z"]
        self.assertLess(locked_z, 0.0)
        self.assertGreaterEqual(abs(locked_z), config.EST_DIST_MIN_M - 1e-3)
        self.assertLessEqual(abs(locked_z), config.EST_DIST_MAX_M + 1e-3)

        prev_dist = out0["distance_to_target_m"]
        saw_collecting = False

        for _ in range(1, 30):
            t += 0.1
            boat.z -= 0.12
            out = fsm.step(
                boat_pose=boat,
                frame_w=640,
                frame_h=480,
                cam_world_yaw_rad=0.0,
                confirmed_tracks=[track],
                now=t,
            )

            if out["fsm_state"] in ("APPROACHING", "COLLECTING"):
                self.assertEqual(out["locked_world_pos"]["x"] - locked_x, 0.0)
                self.assertEqual(out["locked_world_pos"]["z"] - locked_z, 0.0)
                self.assertIsNone(out["spawn_trash"])

            if out["fsm_state"] == "APPROACHING":
                self.assertLess(out["distance_to_target_m"], prev_dist)
                prev_dist = out["distance_to_target_m"]
            elif out["fsm_state"] == "COLLECTING":
                saw_collecting = True
                self.assertLess(out["distance_to_target_m"], 0.35)
                self.assertIsNotNone(out["collect_target"])
                self.assertEqual(out["steering"]["left_pwm"], 0.0)
                self.assertEqual(out["steering"]["right_pwm"], 0.0)
                break

        self.assertTrue(saw_collecting, "Boat never reached COLLECTING (< 0.35 m) on locked target!")

        out_cd = fsm.step(
            boat_pose=boat,
            frame_w=640,
            frame_h=480,
            cam_world_yaw_rad=0.0,
            confirmed_tracks=[],
            now=t + 1.05,
        )
        self.assertEqual(out_cd["fsm_state"], "COOLDOWN")
        self.assertIsNone(out_cd["active_target_id"])

        out_scan = fsm.step(
            boat_pose=boat,
            frame_w=640,
            frame_h=480,
            cam_world_yaw_rad=0.0,
            confirmed_tracks=[],
            now=t + 2.0,
        )
        self.assertEqual(out_scan["fsm_state"], "SCANNING")

    def test_monocular_distance_estimation_bounds_and_area_blend(self) -> None:
        d_far = estimate_monocular_distance_m((310, 10, 330, 30), 640, 480)
        self.assertGreaterEqual(d_far, config.EST_DIST_MIN_M)
        self.assertLessEqual(d_far, config.EST_DIST_MAX_M)

        d_close = estimate_monocular_distance_m((120, 180, 520, 475), 640, 480)
        self.assertGreaterEqual(d_close, config.EST_DIST_MIN_M)
        self.assertAlmostEqual(d_close, config.EST_DIST_MIN_M, delta=0.05)

        d_exact_bottom = estimate_monocular_distance_m((120, 180, 520, 480), 640, 480)
        self.assertAlmostEqual(d_exact_bottom, config.EST_DIST_MIN_M, places=4)

        d_small_mid = estimate_monocular_distance_m((310, 240, 330, 260), 640, 480)
        d_large_mid = estimate_monocular_distance_m((150, 100, 490, 260), 640, 480)
        self.assertLess(d_large_mid, d_small_mid)

        d_scaled = estimate_monocular_distance_m(
            (280, 180, 360, 260), 640, 480, dist_min_m=0.8, dist_max_m=2.6, dist_scale=0.7
        )
        d_base = estimate_monocular_distance_m(
            (280, 180, 360, 260), 640, 480, dist_min_m=0.8, dist_max_m=2.6, dist_scale=1.0
        )
        self.assertLess(d_scaled, d_base)
        self.assertGreaterEqual(d_scaled, 0.8)

        proj = project_target_world_pos(
            (260, 200, 380, 320),
            640,
            480,
            BoatPose(x=0.0, z=0.0, yaw_rad=0.0),
            cam_world_yaw_rad=math.pi,
        )
        self.assertGreater(proj["water_pos"]["z"], 0.0)
        self.assertGreaterEqual(proj["distance_m"], config.EST_DIST_MIN_M)
        self.assertLessEqual(proj["distance_m"], config.EST_DIST_MAX_M)

    def test_telegram_burmese_batch_report_format(self) -> None:
        lat, lon = simulate_lat_lon(boat_x=10.0, boat_z=-20.0, base_lat=16.8409, base_lon=96.1735)
        self.assertGreater(lat, 16.8409)
        self.assertGreater(lon, 96.1735)

        wq = simulate_water_quality(boat_x=0.0, boat_z=0.0, time_sec=10.0)
        self.assertIn("tds_ppm", wq)
        self.assertIn("temp_c", wq)
        self.assertIn("ph", wq)
        self.assertIn("grade", wq)
        self.assertIn("score", wq)

        caption = format_burmese_report(lat, lon, wq)
        self.assertTrue(caption.startswith("တည်နေရာ - "))
        self.assertIn("\n\nရေ၏ အရည်အသွေး - ", caption)

        tg = TelegramHook(
            enabled=True,
            bot_token="your_telegram_bot_token_here",
            chat_id="your_telegram_chat_id_here",
        )
        self.assertFalse(tg.enabled)
        info = tg.send_direction_report(
            boat_x=0.0,
            boat_z=0.0,
            before_jpeg_bytes=b"\xff\xd8\xff\xd9",
            collected_count=2,
            mock_mode=True,
            time_sec=10.0,
        )
        self.assertFalse(info["sent"])
        self.assertTrue(info["has_photo"])
        self.assertEqual(info["collected_count"], 2)
        tg.close()


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
