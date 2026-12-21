r"""Comprehensive offline tests for the merged backend/ architecture.

Covers:
1. SQLite WAL mode + safe column migrations from legacy MTK schema
2. Combined water quality grading engine (TDS + DS18B20 + VLM surface + trash)
3. REST auth enforcement (503 when unset, 401 when invalid, 200 when valid)
4. Telemetry API (TDS Meter v1.0 + DS18B20 + visual water quality persistence)
5. Event snapshot image upload API (validation, JPEG magic check, single DB query)
6. High-level mission commands ONLY (rejects low-level PWM, full lease/heartbeat/ack lifecycle)
7. Real SQLite telemetry feeding hooks.resolve_telemetry_and_water_quality (with --mock fallback)
8. FastAPI TestClient WebSocket compatibility with LiveCameraAdapter.ts
"""

from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import numpy as np

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api import images as images_api
from app.database.connection import get_connection
from app.database.models import initialize_database, save_telemetry_record
from app.main import create_app
from app.services.hooks import resolve_telemetry_and_water_quality
from app.services.pipeline import FrameBuffer, save_event_snapshot
from app.services.vlm_clef2 import Clef2Verifier
from app.services.water_quality import assess_water_quality
from app.services.yolo_onnx import Detection
from app.websocket.digital_twin import VisionPipelineService, build_drifting_mock_frame


class _FakeDetector:
    """Fast deterministic detector stub for TestClient WebSocket tests."""

    model_path = Path("fake_model.onnx")

    def __init__(self) -> None:
        self.conf_threshold = 0.35
        self.iou_threshold = 0.45

    def describe(self) -> dict:
        return {"model_path": str(self.model_path), "providers": ["FakeCPU"]}

    def predict(self, frame_bgr: np.ndarray) -> tuple[list[Detection], float]:
        return [Detection(x1=220, y1=220, x2=320, y2=280, confidence=0.92)], 1.2


class TestMergedBackend(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmpdir.name)
        self.db_path = self.tmp_path / "aquatic_waste.db"
        self.image_dir = self.tmp_path / "images"
        self.token = "test-device-token-12345"

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def _make_client(self, *, service: VisionPipelineService | None = None) -> TestClient:
        app = create_app(
            service=service,
            start_loop=False,
            db_path=self.db_path,
            image_dir=self.image_dir,
        )
        return TestClient(app)

    def test_wal_mode_and_legacy_mtk_schema_migration(self) -> None:
        # Simulate an older MTK-style database missing new columns
        conn = sqlite3.connect(str(self.db_path))
        conn.execute(
            """
            CREATE TABLE images (
                image_id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL,
                client_image_id TEXT,
                filename TEXT NOT NULL UNIQUE,
                size_bytes INTEGER NOT NULL,
                received_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE telemetry (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                timestamp TEXT NOT NULL,
                latitude REAL,
                longitude REAL,
                heading_deg REAL,
                temperature_c REAL,
                ph REAL,
                turbidity_ntu REAL,
                battery_percentage REAL,
                received_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE commands (
                command_id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL,
                command_type TEXT NOT NULL,
                parameters_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                claimed_at TEXT,
                acknowledged_at TEXT,
                result_message TEXT,
                attempts INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.commit()
        conn.close()

        # Run unified initializer (must migrate safely without data loss)
        initialize_database(self.db_path)

        wal_conn = get_connection(self.db_path)
        try:
            mode = wal_conn.execute("PRAGMA journal_mode;").fetchone()[0]
            self.assertEqual(mode.lower(), "wal")

            tel_cols = {r["name"] for r in wal_conn.execute("PRAGMA table_info(telemetry)").fetchall()}
            for col in (
                "tds_ppm",
                "water_surface_condition",
                "trash_count",
                "water_quality_score",
                "water_quality_grade",
                "water_quality_rating",
                "water_quality_summary",
            ):
                self.assertIn(col, tel_cols)

            img_cols = {r["name"] for r in wal_conn.execute("PRAGMA table_info(images)").fetchall()}
            self.assertIn("event_type", img_cols)
            self.assertIn("track_id", img_cols)

            cmd_cols = {r["name"] for r in wal_conn.execute("PRAGMA table_info(commands)").fetchall()}
            self.assertIn("claim_token", cmd_cols)
            self.assertIn("lease_expires_at", cmd_cols)
        finally:
            wal_conn.close()

    def test_water_quality_engine_grading(self) -> None:
        clean = assess_water_quality(
            tds_ppm=130.0,
            temperature_c=25.0,
            water_surface_condition="clear",
            trash_count=0,
            data_source="hardware",
        )
        self.assertEqual(clean.grade, "A")
        self.assertGreaterEqual(clean.score, 90.0)
        self.assertEqual(clean.source, "hardware+vlm")

        polluted = assess_water_quality(
            tds_ppm=620.0,
            temperature_c=35.5,
            water_surface_condition="oil_sheen",
            trash_count=8,
            data_source="hardware",
        )
        self.assertIn(polluted.grade, ("D", "F"))
        self.assertLess(polluted.score, 35.0)
        self.assertIn("oil_sheen", polluted.summary)

    def test_rest_auth_503_401_and_telemetry_flow(self) -> None:
        payload = {
            "device_id": "boat-01",
            "sequence": 1,
            "timestamp": "2026-12-21T09:30:00+06:30",
            "gps": {"latitude": 16.8661, "longitude": 96.1951},
            "heading_deg": 90.0,
            "sensors": {"temperature_c": 26.2, "tds_ppm": 210.0},
            "battery_percentage": 88.5,
            "water_surface_condition": "clear",
            "trash_count": 1,
        }

        with self._make_client() as client:
            # 503 when DEVICE_TOKEN is unset
            with patch.dict(os.environ, {"DEVICE_TOKEN": ""}, clear=False):
                r503 = client.post("/api/v1/telemetry", json=payload)
                self.assertEqual(r503.status_code, 503)

            # 401 when token is wrong
            with patch.dict(os.environ, {"DEVICE_TOKEN": self.token}, clear=False):
                r401 = client.post(
                    "/api/v1/telemetry",
                    json=payload,
                    headers={"x-device-token": "wrong-token"},
                )
                self.assertEqual(r401.status_code, 401)

                # 200 when valid
                r200 = client.post(
                    "/api/v1/telemetry",
                    json=payload,
                    headers={"x-device-token": self.token},
                )
                self.assertEqual(r200.status_code, 200)
                body = r200.json()
                self.assertEqual(body["status"], "received")
                self.assertIn("water_quality", body)
                self.assertEqual(body["water_quality"]["tds_ppm"], 210.0)
                self.assertEqual(body["water_quality"]["water_surface_condition"], "clear")

                latest = client.get("/api/v1/telemetry/latest").json()
                self.assertIsNotNone(latest["item"])
                self.assertEqual(latest["item"]["tds_ppm"], 210.0)
                self.assertEqual(latest["item"]["temperature_c"], 26.2)

                hist = client.get("/api/v1/telemetry?limit=5").json()
                self.assertEqual(hist["total"], 1)

    def test_images_event_snapshot_and_single_db_query(self) -> None:
        fake_jpeg = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\xff\xd9"
        with self._make_client() as client, patch.dict(os.environ, {"DEVICE_TOKEN": self.token}, clear=False):
            # Reject non-JPEG
            bad_ct = client.post(
                "/api/v1/images/boat-01",
                content=fake_jpeg,
                headers={"x-device-token": self.token, "content-type": "image/png"},
            )
            self.assertEqual(bad_ct.status_code, 415)

            # Accept valid JPEG event snapshot
            ok = client.post(
                "/api/v1/images/boat-01",
                content=fake_jpeg,
                headers={
                    "x-device-token": self.token,
                    "content-type": "image/jpeg",
                    "x-event-type": "confirmed_trash",
                    "x-track-id": "trash-0001",
                },
            )
            self.assertEqual(ok.status_code, 200)
            res = ok.json()
            self.assertEqual(res["event_type"], "confirmed_trash")
            self.assertEqual(res["track_id"], "trash-0001")
            self.assertTrue((self.image_dir / res["filename"]).is_file())

            # Verify list_images only queries SQLite ONCE
            call_count = 0
            orig_get = images_api.get_recent_images

            def _counting_get(*args, **kwargs):
                nonlocal call_count
                call_count += 1
                return orig_get(*args, **kwargs)

            with patch.object(images_api, "get_recent_images", side_effect=_counting_get):
                listed = client.get("/api/v1/images?limit=10").json()
                self.assertEqual(listed["total"], 1)
                self.assertEqual(call_count, 1)

        # RAM FrameBuffer + direct event snapshot helper
        fb = FrameBuffer()
        frame = build_drifting_mock_frame(1)
        seq = fb.update(frame)
        self.assertEqual(seq, 1)
        latest, ts, got_seq = fb.get_latest()
        self.assertIsNotNone(latest)
        self.assertGreater(ts, 0.0)
        self.assertEqual(got_seq, 1)

        snap = save_event_snapshot(
            fake_jpeg,
            device_id="boat-01",
            event_type="batch_report",
            image_dir=self.image_dir,
            db_path=self.db_path,
        )
        self.assertIsNotNone(snap)
        self.assertTrue((self.image_dir / snap["filename"]).is_file())

    def test_commands_mission_only_and_full_lifecycle(self) -> None:
        with self._make_client() as client, patch.dict(os.environ, {"DEVICE_TOKEN": self.token}, clear=False):
            headers = {"x-device-token": self.token}

            # Reject low-level PWM command types
            bad = client.post(
                "/api/v1/commands",
                json={"device_id": "boat-01", "command_type": "SET_PWM", "parameters": {"left": 120}},
                headers=headers,
            )
            self.assertEqual(bad.status_code, 422)

            # Create valid high-level mission command
            created = client.post(
                "/api/v1/commands",
                json={"device_id": "boat-01", "command_type": "SEARCH", "ttl_seconds": 60},
                headers=headers,
            )
            self.assertEqual(created.status_code, 200)
            cmd_id = created.json()["command_id"]

            # Claim next command
            claimed = client.get("/api/v1/commands/next/boat-01", headers=headers).json()["command"]
            self.assertIsNotNone(claimed)
            self.assertEqual(claimed["command_id"], cmd_id)
            claim_token = claimed["claim_token"]

            # Heartbeat with valid claim token
            hb = client.post(
                f"/api/v1/commands/{cmd_id}/heartbeat",
                json={"device_id": "boat-01"},
                headers={**headers, "x-claim-token": claim_token},
            )
            self.assertEqual(hb.status_code, 200)
            self.assertTrue(hb.json()["lease_extended"])

            # Wrong claim token must fail with 409
            bad_ack = client.post(
                f"/api/v1/commands/{cmd_id}/ack",
                json={"device_id": "boat-01", "status": "executed"},
                headers={**headers, "x-claim-token": "invalid-token"},
            )
            self.assertEqual(bad_ack.status_code, 409)

            # Valid ack completes command
            ack = client.post(
                f"/api/v1/commands/{cmd_id}/ack",
                json={"device_id": "boat-01", "status": "executed", "result_message": "Done"},
                headers={**headers, "x-claim-token": claim_token},
            )
            self.assertEqual(ack.status_code, 200)
            self.assertEqual(ack.json()["execution_status"], "executed")

    def test_real_sqlite_telemetry_and_mock_fallback(self) -> None:
        initialize_database(self.db_path)
        save_telemetry_record(
            device_id="boat-01",
            sequence=1,
            timestamp="2026-12-21T09:00:00+00:00",
            latitude=16.9001,
            longitude=96.2002,
            heading_deg=45.0,
            temperature_c=27.5,
            tds_ppm=310.0,
            received_at="2026-12-21T09:00:01+00:00",
            db_path=self.db_path,
        )

        # Live mode uses real SQLite row
        lat, lon, wq, row = resolve_telemetry_and_water_quality(
            boat_x=0.0,
            boat_z=0.0,
            mock_mode=False,
            water_surface_condition="murky",
            trash_count=2,
            db_path=self.db_path,
        )
        self.assertIsNotNone(row)
        self.assertAlmostEqual(lat, 16.9001, places=4)
        self.assertAlmostEqual(lon, 96.2002, places=4)
        self.assertEqual(wq["tds_ppm"], 310.0)
        self.assertEqual(wq["water_surface_condition"], "murky")
        self.assertEqual(wq["source"], "hardware+vlm")

        # Mock mode falls back cleanly to simulation
        lat_m, lon_m, wq_m, row_m = resolve_telemetry_and_water_quality(
            boat_x=0.0,
            boat_z=0.0,
            mock_mode=True,
            db_path=self.db_path,
        )
        self.assertIsNone(row_m)
        self.assertAlmostEqual(lat_m, 16.8409, places=4)
        self.assertAlmostEqual(lon_m, 96.1735, places=4)
        self.assertEqual(wq_m["source"], "simulated")

    def test_testclient_websocket_contract(self) -> None:
        service = VisionPipelineService(
            mock_mode=True,
            debounce_frames=3,
            save_snapshots=True,
            db_path=self.db_path,
            image_dir=self.image_dir,
            detector=_FakeDetector(),
            clef2_verifier=Clef2Verifier(use_vlm=False),
        )
        with self._make_client(service=service) as client:
            # Step 3 frames so the fake detector confirms a track and writes an event snapshot
            frame = build_drifting_mock_frame(1)
            for _ in range(3):
                payload = service.process_single_frame(frame, cam_ms=1.0)
            self.assertEqual(payload["confirmed_count"], 1)
            self.assertIn("telemetry", payload)
            self.assertIn("water_quality", payload)

            # Confirm snapshot was saved in SQLite
            images = client.get("/api/v1/images?limit=10").json()
            self.assertEqual(images["total"], 1)
            self.assertEqual(images["items"][0]["event_type"], "confirmed_trash")

            # Verify full WS handshake and LiveCameraAdapter control commands
            with client.websocket_connect("/ws") as ws:
                hello = ws.receive_json()
                self.assertEqual(hello["type"], "hello")
                latest_frame = ws.receive_json()
                self.assertEqual(latest_frame["type"], "detection_frame")
                self.assertIn("steering", latest_frame)
                self.assertIn("water_quality", latest_frame)

                ws.send_json({"type": "ping"})
                self.assertEqual(ws.receive_json()["type"], "pong")

                ws.send_json({"type": "set_boat_pose", "x": 2.0, "z": -1.5, "yaw_rad": 0.1, "camera_pan_deg": 0.0})
                self.assertEqual(ws.receive_json(), {"type": "ack", "cmd": "set_boat_pose"})

                ws.send_json({"type": "notify_collected", "track_id": "trash-0001"})
                ack_col = ws.receive_json()
                self.assertEqual(ack_col["cmd"], "notify_collected")
                self.assertEqual(ack_col["track_id"], "trash-0001")

                ws.send_json({"type": "reset_debounce"})
                self.assertEqual(ws.receive_json()["cmd"], "reset_debounce")


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
