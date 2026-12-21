r"""Strictly offline verification suite for the unified FastAPI REST + WebSocket server.

Usage:
    python backend/tests/test_server_offline.py
"""

from __future__ import annotations

import asyncio
import base64
import json
import math
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest

import cv2
import httpx
import numpy as np
import requests
import uvicorn
import websockets

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import config
from app.main import create_app, main
from app.services.hooks import TelegramHook, VLMHook
from app.services.phone_sensors import (
    PhoneOrientationReader,
    derive_sensors_url,
    extract_yaw_from_rot_vector,
    parse_sensors_json,
    shortest_angle_diff,
)
from app.services.pipeline import (
    BoatPose,
    DebounceFilter,
    TrackState,
    compute_differential_pwm,
    extract_base64_crop,
    project_to_water_plane,
)
from app.services.vlm_clef2 import (
    TRASH_CATEGORIES,
    Clef2Verifier,
    build_systemone_payload,
    parse_systemone_response,
    prepare_red_box_base64,
)
from app.services.water_quality import WATER_SURFACE_CONDITIONS
from app.services.yolo_onnx import Detection
from app.websocket.digital_twin import VisionPipelineService, build_drifting_mock_frame


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class TestPipelineUnits(unittest.TestCase):
    def test_debounce_filter_three_frames(self) -> None:
        filt = DebounceFilter(debounce_frames=3, max_misses=2)
        det = Detection(x1=200, y1=200, x2=300, y2=260, confidence=0.85)

        self.assertEqual(filt.update([det]), [])
        self.assertEqual(filt.active_tracks[0].streak, 1)
        self.assertEqual(filt.update([det]), [])
        self.assertEqual(filt.active_tracks[0].streak, 2)

        confirmed = filt.update([det])
        self.assertEqual(len(confirmed), 1)
        self.assertTrue(confirmed[0].confirmed)
        self.assertTrue(confirmed[0].just_confirmed)
        tid = confirmed[0].track_id

        confirmed = filt.update([det])
        self.assertEqual(len(confirmed), 1)
        self.assertEqual(confirmed[0].track_id, tid)
        self.assertFalse(confirmed[0].just_confirmed)

        self.assertEqual(len(filt.update([])), 1)
        self.assertEqual(len(filt.update([])), 1)
        self.assertEqual(len(filt.update([])), 0)

    def test_water_plane_projection(self) -> None:
        pose_north = BoatPose(x=0.0, z=0.0, yaw_rad=0.0, camera_pan_deg=0.0)

        center = project_to_water_plane((290, 260, 350, 360), 640, 480, boat_pose=pose_north)
        self.assertEqual(center["water_pos"]["y"], 0.0)
        self.assertEqual(center["local_pos"]["y"], 0.0)
        self.assertAlmostEqual(center["local_pos"]["x"], 0.0, places=2)
        self.assertLess(center["local_pos"]["z"], 0.0)

        right = project_to_water_plane((480, 260, 560, 360), 640, 480, boat_pose=pose_north)
        left = project_to_water_plane((80, 260, 160, 360), 640, 480, boat_pose=pose_north)
        self.assertGreater(right["local_pos"]["x"], 0.0)
        self.assertLess(left["local_pos"]["x"], 0.0)

        pose_east = BoatPose(x=0.0, z=0.0, yaw_rad=-math.pi / 2.0, camera_pan_deg=0.0)
        east = project_to_water_plane((290, 260, 350, 360), 640, 480, boat_pose=pose_east)
        self.assertGreater(east["water_pos"]["x"], 0.0)
        self.assertAlmostEqual(east["water_pos"]["z"], 0.0, places=2)

        horizon = project_to_water_plane((300, 0, 340, 10), 640, 480, boat_pose=pose_north)
        self.assertTrue(math.isfinite(horizon["water_pos"]["x"]))
        self.assertTrue(math.isfinite(horizon["water_pos"]["z"]))
        self.assertEqual(horizon["water_pos"]["y"], 0.0)
        self.assertLessEqual(horizon["distance_m"], config.PROJECTION_MAX_RANGE_M + 1e-3)

    def test_base64_crop_extraction(self) -> None:
        frame = build_drifting_mock_frame(1)
        data_url, raw_bytes = extract_base64_crop(frame, (210, 210, 342, 258))
        self.assertTrue(data_url.startswith("data:image/jpeg;base64,"))
        b64_part = data_url.split(",", 1)[1]
        self.assertEqual(base64.b64decode(b64_part), raw_bytes)

        decoded = cv2.imdecode(np.frombuffer(raw_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
        self.assertIsNotNone(decoded)
        self.assertLessEqual(max(decoded.shape[:2]), config.CROP_MAX_DIM_PX)

    def test_differential_pwm_steering(self) -> None:
        idle = compute_differential_pwm(None, None, 640)
        self.assertEqual(idle["state"], "searching")
        self.assertEqual(idle["pwm_left"], 0.0)
        self.assertEqual(idle["pwm_right"], 0.0)

        t_center = TrackState("trash-1", Detection(290, 260, 350, 320, 0.9), streak=3, confirmed=True)
        straight = compute_differential_pwm(t_center, 2.5, 640)
        self.assertEqual(straight["state"], "tracking")
        self.assertEqual(straight["turn"], 0.0)
        self.assertEqual(straight["pwm_left"], straight["pwm_right"])
        self.assertGreater(straight["pwm_left"], 0.0)

        t_right = TrackState("trash-2", Detection(470, 260, 560, 320, 0.9), streak=3, confirmed=True)
        steer_r = compute_differential_pwm(t_right, 2.5, 640)
        self.assertLess(steer_r["turn"], 0.0)
        self.assertGreater(steer_r["pwm_left"], steer_r["pwm_right"])

        t_left = TrackState("trash-3", Detection(80, 260, 170, 320, 0.9), streak=3, confirmed=True)
        steer_l = compute_differential_pwm(t_left, 2.5, 640)
        self.assertGreater(steer_l["turn"], 0.0)
        self.assertGreater(steer_l["pwm_right"], steer_l["pwm_left"])

    def test_hooks_disabled_and_parser(self) -> None:
        tg = TelegramHook(enabled=False, bot_token="", chat_id="")
        vlm = VLMHook(enabled=False, api_url="", api_key="")
        self.assertFalse(tg.enabled)
        self.assertFalse(vlm.enabled)
        self.assertFalse(tg.notify_confirmed("trash-1", 0.9, {"x": 0.0, "y": 0.0, "z": -1.0}, b"123"))
        self.assertFalse(vlm.verify_async("trash-1", "data:image/jpeg;base64,AA==", lambda *_: None))
        self.assertEqual(VLMHook._parse_decision('{"decision":"ignore","reason":"reflection"}'), ("ignore", "reflection"))
        self.assertEqual(VLMHook._parse_decision('{"decision":"collect","reason":"plastic bottle"}'), ("collect", "plastic bottle"))
        tg.close()
        vlm.close()

    def test_clef2_red_box_and_payload_schema(self) -> None:
        frame = build_drifting_mock_frame(1)
        raw_b64 = prepare_red_box_base64(frame, (210, 210, 342, 258))
        self.assertFalse(raw_b64.startswith("data:"))
        decoded_bytes = base64.b64decode(raw_b64)
        self.assertLess(len(decoded_bytes), 4 * 1024 * 1024)
        img = cv2.imdecode(np.frombuffer(decoded_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual(img.shape, (480, 640, 3))
        top_pixel = img[210, 275]
        self.assertGreater(int(top_pixel[2]), 180)
        self.assertLess(int(top_pixel[0]), 80)

        payload = build_systemone_payload(raw_b64, model="clef-2")
        self.assertEqual(payload["model"], "clef-2")
        self.assertEqual(payload["images"], [raw_b64])
        self.assertEqual(
            set(payload["questions"].keys()),
            {"is_real_trash", "fits_basket", "trash_category", "water_surface_condition"},
        )
        self.assertEqual(payload["questions"]["is_real_trash"]["type"], "noul")
        self.assertEqual(payload["questions"]["fits_basket"]["type"], "noul")
        self.assertEqual(payload["questions"]["trash_category"]["type"], "choice")
        self.assertEqual(payload["questions"]["water_surface_condition"]["type"], "choice")
        self.assertEqual(set(payload["questions"]["trash_category"]["criteria"].keys()), set(TRASH_CATEGORIES))
        self.assertEqual(
            set(payload["questions"]["water_surface_condition"]["criteria"].keys()),
            set(WATER_SURFACE_CONDITIONS),
        )

    def test_clef2_response_parsing(self) -> None:
        good = parse_systemone_response(
            "trash-1",
            {
                "answers": {
                    "is_real_trash": {"type": "noul", "noul": 0.95},
                    "fits_basket": {"type": "noul", "noul": 0.89},
                    "trash_category": {
                        "type": "choice",
                        "choice": "plastic_bottle",
                        "confidence": 0.91,
                        "probabilities": {"plastic_bottle": 0.91, "can": 0.05},
                    },
                    "water_surface_condition": {
                        "type": "choice",
                        "choice": "algae_bloom",
                        "confidence": 0.84,
                    },
                }
            },
        )
        self.assertEqual(good.decision, "collect")
        self.assertEqual(good.category, "plastic_bottle")
        self.assertEqual(good.water_surface_condition, "algae_bloom")
        self.assertAlmostEqual(good.water_surface_confidence, 0.84, places=2)

        glare = parse_systemone_response(
            "trash-2",
            {"answers": {"is_real_trash": {"noul": 0.12}, "fits_basket": {"noul": 0.9}, "trash_category": {"choice": "can"}}},
        )
        self.assertEqual(glare.decision, "ignore")
        self.assertFalse(glare.is_real_trash)
        self.assertEqual(glare.water_surface_condition, "unknown")

        huge = parse_systemone_response(
            "trash-3",
            {"answers": {"is_real_trash": {"noul": 0.95}, "fits_basket": {"noul": 0.1}, "trash_category": {"choice": "generic_debris"}}},
        )
        self.assertEqual(huge.decision, "ignore")
        self.assertFalse(huge.fits_basket)

        unknown = parse_systemone_response(
            "trash-4",
            {
                "answers": {
                    "is_real_trash": {"noul": 0.9},
                    "fits_basket": {"noul": 0.9},
                    "trash_category": {"choice": "tire"},
                    "water_surface_condition": {"choice": "lava"},
                }
            },
        )
        self.assertEqual(unknown.category, "generic_debris")
        self.assertEqual(unknown.water_surface_condition, "unknown")

    def test_clef2_verifier_offline_mock_transport(self) -> None:
        unconfigured = Clef2Verifier(api_key="your_ollama_api_key_here", use_vlm=True)
        self.assertFalse(unconfigured.enabled)
        fb = asyncio.run(unconfigured.verify_frame("t-0", build_drifting_mock_frame(1), (10, 10, 80, 80)))
        self.assertEqual(fb.category, "generic_debris")
        self.assertEqual(fb.source, "fallback")

        captured: dict = {}

        def _handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["auth"] = request.headers.get("Authorization")
            captured["body"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                json={
                    "model": "clef-2",
                    "answers": {
                        "is_real_trash": {"type": "noul", "noul": 0.93},
                        "fits_basket": {"type": "noul", "noul": 0.88},
                        "trash_category": {"type": "choice", "choice": "chips_bag", "confidence": 0.82},
                        "water_surface_condition": {"type": "choice", "choice": "murky", "confidence": 0.77},
                    },
                },
            )

        async def _run() -> None:
            async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as mock_client:
                verifier = Clef2Verifier(
                    api_key="sk-test-offline",
                    base_url="https://ollama.com",
                    use_vlm=True,
                    client=mock_client,
                )
                res = await verifier.verify_frame("t-1", build_drifting_mock_frame(1), (210, 210, 342, 258))
                self.assertIsNotNone(res)
                self.assertEqual(res.decision, "collect")
                self.assertEqual(res.category, "chips_bag")
                self.assertEqual(res.water_surface_condition, "murky")
                self.assertEqual(res.source, "clef-2")

        asyncio.run(_run())
        self.assertEqual(captured["url"], "https://ollama.com/v1/systemone")
        self.assertEqual(captured["auth"], "Bearer sk-test-offline")
        self.assertFalse(captured["body"]["images"][0].startswith("data:"))

    def test_phone_sensors_parsing_and_math(self) -> None:
        self.assertEqual(
            derive_sensors_url("http://192.168.100.20:8080/shot.jpg", override=""),
            "http://192.168.100.20:8080/sensors.json",
        )
        self.assertIsNone(derive_sensors_url("http://192.168.100.50/capture", override=""))
        self.assertIsNone(derive_sensors_url("http://<phone-ip>:8080/shot.jpg", override=""))

        q_north = [math.sin(math.pi / 4.0), 0.0, 0.0, math.cos(math.pi / 4.0)]
        self.assertAlmostEqual(extract_yaw_from_rot_vector(q_north), 0.0, places=3)
        self.assertAlmostEqual(extract_yaw_from_rot_vector(q_north[:3]), 0.0, places=3)

        cz, sz = math.cos(-math.pi / 4.0), math.sin(-math.pi / 4.0)
        cx, sx = math.cos(math.pi / 4.0), math.sin(math.pi / 4.0)
        q_east = [cz * sx, sz * sx, sz * cx, cz * cx]
        self.assertAlmostEqual(extract_yaw_from_rot_vector(q_east), math.pi / 2.0, places=3)

        parsed_rv = parse_sensors_json(
            {
                "rot_vector": {"data": [[1.0, q_east]]},
                "orientation": {"data": [[1.0, [180.0, 0.0, 0.0]]]},
            }
        )
        self.assertEqual(parsed_rv[1], "rot_vector")
        self.assertAlmostEqual(parsed_rv[0], math.pi / 2.0, places=3)

        parsed_ori = parse_sensors_json({"orientation": {"data": [[1.0, [120.0, 0.0, 0.0]]]}})
        self.assertEqual(parsed_ori[1], "orientation")
        self.assertAlmostEqual(math.degrees(parsed_ori[0]), 120.0, places=1)

        parsed_mag = parse_sensors_json(
            {
                "mag": {"data": [[1.0, [0.0, 40.0, -20.0]]]},
                "accel": {"data": [[1.0, [0.0, 0.0, 9.81]]]},
            }
        )
        self.assertIsNotNone(parsed_mag)
        self.assertEqual(parsed_mag[1], "mag+accel")

        self.assertAlmostEqual(
            math.degrees(shortest_angle_diff(math.radians(10.0), math.radians(350.0))),
            20.0,
            places=2,
        )
        reader = PhoneOrientationReader(sensors_url=None, smooth_alpha=1.0, invert_yaw=False)
        reader.ingest_yaw_rad(0.0, "orientation")
        delta = reader.ingest_yaw_rad(math.radians(90.0), "orientation")
        self.assertAlmostEqual(math.degrees(delta), -90.0, places=2)
        reader.set_invert_yaw(True)
        self.assertAlmostEqual(math.degrees(reader.phone_delta_yaw_rad), 90.0, places=2)
        reader.set_invert_yaw(False)
        self.assertTrue(reader.calibrate_zero())
        self.assertAlmostEqual(math.degrees(reader.phone_delta_yaw_rad), 0.0, places=2)

    def test_phone_sensors_mock_poll_180_flip_and_pivot_pwm(self) -> None:
        def _handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"orientation": {"data": [[1.0, [180.0, 0.0, 0.0]]]}})

        async def _poll() -> bool:
            async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as mock_client:
                reader = PhoneOrientationReader(
                    sensors_url="http://mock.local/sensors.json",
                    smooth_alpha=1.0,
                    client=mock_client,
                )
                reader.ingest_yaw_rad(0.0, "orientation")
                ok = await reader.poll_once()
                self.assertTrue(ok)
                self.assertAlmostEqual(abs(math.degrees(reader.phone_delta_yaw_rad)), 180.0, places=1)
                return ok

        self.assertTrue(asyncio.run(_poll()))

        boat = BoatPose(x=0.0, z=0.0, yaw_rad=0.0)
        proj_behind = project_to_water_plane(
            (290, 260, 350, 360),
            640,
            480,
            boat_pose=boat,
            cam_world_yaw_rad=math.pi,
        )
        self.assertAlmostEqual(proj_behind["water_pos"]["x"], 0.0, places=2)
        self.assertGreater(proj_behind["water_pos"]["z"], 0.0)

        track = TrackState("trash-back", Detection(290, 260, 350, 360, 0.9), streak=3, confirmed=True)
        steer = compute_differential_pwm(
            track,
            proj_behind["distance_m"],
            640,
            target_world_pos=proj_behind["water_pos"],
            boat_pose=boat,
        )
        self.assertEqual(steer["state"], "pivoting")
        self.assertEqual(steer["throttle"], 0.0)
        self.assertLess(steer["left_pwm"] * steer["right_pwm"], 0.0)


class TestServerEndToEndMock(unittest.TestCase):
    def test_placeholder_guard_exits_cleanly(self) -> None:
        rc = main(["--url", "http://<phone-ip>:8080/shot.jpg"])
        self.assertEqual(rc, 2)

    def test_rest_and_websocket_mock_pipeline(self) -> None:
        port = _pick_free_port()
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_db = Path(tmpdir) / "test.db"
            tmp_img = Path(tmpdir) / "images"
            service = VisionPipelineService(
                mock_mode=True,
                debounce_frames=3,
                target_interval_sec=0.05,
                save_snapshots=True,
                db_path=tmp_db,
                image_dir=tmp_img,
                clef2_verifier=Clef2Verifier(use_vlm=False),
                telegram_hook=TelegramHook(enabled=False, db_path=tmp_db),
            )
            app = create_app(
                service=service,
                start_loop=True,
                db_path=tmp_db,
                image_dir=tmp_img,
            )

            cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
            server = uvicorn.Server(cfg)
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()

            http = requests.Session()
            http.trust_env = False

            try:
                base_url = f"http://127.0.0.1:{port}"
                for _ in range(50):
                    try:
                        resp = http.get(f"{base_url}/health", timeout=0.5)
                        if resp.status_code == 200:
                            break
                    except requests.RequestException:
                        pass
                    time.sleep(0.1)
                else:
                    self.fail("Server did not start on loopback port.")

                health = http.get(f"{base_url}/health", timeout=2.0).json()
                self.assertEqual(health["status"], "ok")
                self.assertEqual(health["mode"], "mock")
                self.assertIsNone(health["camera_error"])

                api_health = http.get(f"{base_url}/api/v1/health", timeout=2.0).json()
                self.assertEqual(api_health["status"], "online")

                status = http.get(f"{base_url}/status", timeout=2.0).json()
                self.assertEqual(status["debounce_frames"], 3)
                self.assertFalse(status["hooks"]["telegram"]["enabled"])

                debug_resp = http.get(f"{base_url}/debug", timeout=2.0)
                self.assertEqual(debug_resp.status_code, 200)
                self.assertIn("text/html", debug_resp.headers.get("content-type", ""))
                self.assertIn("Step 3 Debug Viewer", debug_resp.text)

                async def _exercise_ws() -> tuple[dict, list[dict], dict, dict]:
                    ws_url = f"ws://127.0.0.1:{port}/ws"
                    frames: list[dict] = []
                    async with websockets.connect(ws_url, open_timeout=5.0, proxy=None) as ws:
                        hello = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
                        self.assertEqual(hello["type"], "hello")
                        self.assertEqual(hello["mode"], "mock")

                        await ws.send(json.dumps({"type": "ping"}))
                        await ws.send(
                            json.dumps({"type": "set_boat_pose", "x": 1.0, "z": -2.0, "yaw_rad": 0.0, "camera_pan_deg": 0.0})
                        )
                        await ws.send(json.dumps({"type": "reset_debounce"}))

                        pong = None
                        ack_pose = None
                        deadline = time.monotonic() + 12.0
                        seen_confirmed = False
                        while time.monotonic() < deadline and (not seen_confirmed or len(frames) < 4):
                            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
                            mtype = msg.get("type")
                            if mtype == "pong":
                                pong = msg
                            elif mtype == "ack" and msg.get("cmd") == "set_boat_pose":
                                ack_pose = msg
                            elif mtype == "detection_frame" and ack_pose is not None:
                                frames.append(msg)
                                if msg["confirmed_count"] > 0:
                                    seen_confirmed = True
                        return hello, frames, pong, ack_pose

                hello, frames, pong, ack_pose = asyncio.run(_exercise_ws())

                self.assertIsNotNone(pong)
                self.assertIsNotNone(ack_pose)
                self.assertGreaterEqual(len(frames), 3)

                confirmed_frames = [f for f in frames if f["confirmed_count"] > 0]
                self.assertGreaterEqual(len(confirmed_frames), 1, f"No confirmed tracks observed in {len(frames)} frames")

                sample = confirmed_frames[0]
                track = sample["confirmed_tracks"][0]
                self.assertEqual(track["class_name"], "trash")
                self.assertTrue(track["confirmed"])
                self.assertGreaterEqual(track["streak"], 3)
                self.assertEqual(track["water_pos"]["y"], 0.0)
                self.assertTrue(track["crop_b64"].startswith("data:image/jpeg;base64,"))
                self.assertEqual(sample["steering"]["state"], "tracking")
                self.assertIn("telemetry", sample)
                self.assertIn("water_quality", sample)
                self.assertEqual(sample["telemetry"]["source"], "simulated")
                self.assertEqual(sample["boat_pose"]["x"], 1.0)
                self.assertEqual(sample["boat_pose"]["z"], -2.0)

                print(
                    "\n[E2E MERGED MOCK OK] "
                    f"model={hello['model']['model_path']} | "
                    f"frames_seen={len(frames)} | "
                    f"confirmed={sample['confirmed_count']} | "
                    f"latency={sample['latency_ms']} | "
                    f"wq={sample['water_quality']['grade']} ({sample['water_quality']['score']})"
                )
            finally:
                http.close()
                server.should_exit = True
                thread.join(timeout=5.0)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
