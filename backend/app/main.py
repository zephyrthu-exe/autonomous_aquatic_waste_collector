"""Unified FastAPI application combining IoT REST APIs, Digital Twin WebSocket, and AI Vision.

Run offline mock mode:
    python -m app.main --mock

Run with uvicorn:
    SERVER_MOCK=1 python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path
import time
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
import uvicorn

from app import config
from app.api.commands import router as commands_router
from app.api.images import router as images_router
from app.api.telemetry import router as telemetry_router
from app.database.models import initialize_database
from app.websocket.digital_twin import (
    VisionPipelineService,
    is_placeholder_url,
    router as ws_router,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("catamaran.main")


def create_app(
    service: VisionPipelineService | None = None,
    *,
    start_loop: bool = True,
    db_path: str | Path | None = None,
    image_dir: Path | None = None,
) -> FastAPI:
    """Create the unified FastAPI application."""

    resolved_db_path = Path(db_path) if db_path is not None else config.DATABASE_PATH
    resolved_image_dir = Path(image_dir) if image_dir is not None else config.IMAGE_DIR

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        initialize_database(app.state.db_path)
        logger.info("SQLite WAL database initialized at %s", app.state.db_path)

        if app.state.service is None and start_loop:
            mock_env = os.getenv("SERVER_MOCK", "false").lower() in ("1", "true", "yes")
            app.state.service = VisionPipelineService(
                mock_mode=mock_env,
                db_path=app.state.db_path,
                image_dir=app.state.image_dir,
            )

        svc: VisionPipelineService | None = app.state.service
        stop_event = asyncio.Event()
        worker_task: asyncio.Task[None] | None = None
        sensor_task: asyncio.Task[None] | None = None

        async def _capture_loop() -> None:
            assert svc is not None
            logger.info(
                "Vision loop started (mode=%s, debounce=%d, autonomous=%s, clef2=%s)",
                svc.mode,
                svc.debounce.debounce_frames,
                svc.autonomous_enabled,
                svc.clef2.enabled,
            )
            while not stop_event.is_set():
                t0 = time.perf_counter()
                payload = await asyncio.to_thread(svc.step_from_source)
                svc.maybe_schedule_clef2()
                await svc.manager.broadcast_json(payload)

                if payload.get("camera_error") and not svc.mock_mode:
                    sleep_sec = config.RECONNECT_DELAY_SEC
                else:
                    elapsed = time.perf_counter() - t0
                    sleep_sec = max(0.005, svc.target_interval_sec - elapsed)

                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=sleep_sec)
                except asyncio.TimeoutError:
                    pass
            logger.info("Vision loop stopped.")

        async def _sensor_loop() -> None:
            assert svc is not None
            if not svc.orientation.sensors_url:
                return
            logger.info("Phone orientation poller started: %s", svc.orientation.sensors_url)
            while not stop_event.is_set():
                await svc.orientation.poll_once()
                try:
                    await asyncio.wait_for(
                        stop_event.wait(), timeout=config.SENSORS_POLL_INTERVAL_SEC
                    )
                except asyncio.TimeoutError:
                    pass
            logger.info("Phone orientation poller stopped.")

        if start_loop and svc is not None:
            worker_task = asyncio.create_task(_capture_loop())
            if svc.orientation.sensors_url:
                sensor_task = asyncio.create_task(_sensor_loop())

        try:
            yield
        finally:
            stop_event.set()
            if sensor_task is not None:
                try:
                    await asyncio.wait_for(sensor_task, timeout=2.0)
                except asyncio.TimeoutError:
                    sensor_task.cancel()
            if worker_task is not None:
                try:
                    await asyncio.wait_for(worker_task, timeout=3.0)
                except asyncio.TimeoutError:
                    worker_task.cancel()
            if svc is not None:
                if svc._clef2_task is not None and not svc._clef2_task.done():
                    svc._clef2_task.cancel()
                await svc.orientation.aclose()
                await svc.clef2.aclose()
                svc.close()

    app = FastAPI(
        title="Autonomous Aquatic Waste Collector — Unified Backend",
        version="2.0.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(config.CORS_ORIGINS),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.service = service
    app.state.db_path = resolved_db_path
    app.state.image_dir = resolved_image_dir

    app.include_router(images_router)
    app.include_router(telemetry_router)
    app.include_router(commands_router)
    app.include_router(ws_router)

    def _require_service() -> VisionPipelineService:
        if app.state.service is None:
            mock_env = os.getenv("SERVER_MOCK", "false").lower() in ("1", "true", "yes")
            app.state.service = VisionPipelineService(
                mock_mode=mock_env,
                db_path=app.state.db_path,
                image_dir=app.state.image_dir,
            )
        return app.state.service

    @app.get("/")
    async def root() -> dict[str, Any]:
        return {
            "service": "autonomous-trash-catamaran-backend",
            "version": "2.0.0",
            "status": "running",
            "endpoints": {
                "websocket": "/ws",
                "debug_viewer": "/debug",
                "health": "/health",
                "api_health": "/api/v1/health",
                "status": "/status",
                "telemetry": "/api/v1/telemetry",
                "telemetry_latest": "/api/v1/telemetry/latest",
                "images": "/api/v1/images",
                "commands": "/api/v1/commands",
                "reset_debounce": "POST /reset_debounce",
            },
        }

    @app.get("/api/v1/health")
    async def api_health_check() -> dict[str, Any]:
        return {"status": "online"}

    @app.get("/debug", response_model=None)
    async def debug_viewer() -> FileResponse | HTMLResponse:
        debug_path = config.BACKEND_DIR / "debug.html"
        if debug_path.is_file():
            return FileResponse(debug_path, media_type="text/html")
        return HTMLResponse("<h1>debug.html not found</h1>", status_code=404)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        svc = _require_service()
        return {
            "status": "ok",
            "mode": svc.mode,
            "model_path": str(svc.detector.model_path) if svc.detector is not None else None,
            "connected_clients": svc.manager.count,
            "frame_seq": svc.seq,
            "camera_error": svc.camera_error,
        }

    @app.get("/status")
    async def status() -> dict[str, Any]:
        svc = _require_service()
        return svc.get_status()

    @app.post("/reset_debounce")
    async def reset_debounce() -> dict[str, Any]:
        svc = _require_service()
        svc.reset_debounce()
        return {"status": "ok", "message": "Debounce filter reset."}

    @app.post("/api/calibrate-camera")
    async def calibrate_camera() -> dict[str, Any]:
        svc = _require_service()
        return svc.calibrate_camera_zero()

    @app.post("/api/invert-phone-yaw")
    async def invert_phone_yaw(body: dict[str, Any] | None = None) -> dict[str, Any]:
        svc = _require_service()
        invert = bool((body or {}).get("invert", not svc.orientation.invert_yaw))
        return {"status": "ok", "camera_orientation": svc.set_invert_phone_yaw(invert)}

    @app.post("/api/test-telegram")
    async def test_telegram() -> dict[str, Any]:
        svc = _require_service()
        return svc.send_test_telegram()

    return app


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Unified FastAPI REST + WebSocket backend for Autonomous Aquatic Waste Collector."
    )
    parser.add_argument("--host", default=config.SERVER_HOST, help="Bind host (default: 0.0.0.0).")
    parser.add_argument("--port", type=int, default=config.SERVER_PORT, help="Bind port (default: 8000).")
    parser.add_argument("--url", default=config.CAMERA_URL, help="Camera JPEG snapshot URL (/shot.jpg or /capture).")
    parser.add_argument("--model", default=None, help="Path to single-class 'trash' .onnx model.")
    parser.add_argument("--conf", type=float, default=config.CONF_THRESHOLD, help="Confidence threshold.")
    parser.add_argument("--iou", type=float, default=config.IOU_THRESHOLD, help="NMS IoU threshold.")
    parser.add_argument("--debounce", type=int, default=config.DEBOUNCE_FRAMES, help="Frames required to confirm trash.")
    parser.add_argument("--timeout", type=float, default=config.REQUEST_TIMEOUT_SEC, help="HTTP timeout in seconds.")
    parser.add_argument("--include-frame", action="store_true", help="Include full JPEG frame base64 in WS payloads.")
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Run strictly offline with synthetic drifting 640x480 frames (never connects to LAN).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.mock and is_placeholder_url(args.url):
        print(
            f"ERROR: CAMERA_URL is still a placeholder ({args.url}).\n"
            "Run strictly offline with:\n"
            "    python -m app.main --mock\n"
            "Or pass your phone's IP Webcam URL explicitly:\n"
            "    python -m app.main --url http://192.168.1.50:8080/shot.jpg"
        )
        return 2

    service = VisionPipelineService(
        mock_mode=args.mock,
        camera_url=args.url,
        model_path=args.model,
        conf_threshold=args.conf,
        iou_threshold=args.iou,
        debounce_frames=args.debounce,
        include_frame_b64=args.include_frame or config.INCLUDE_FRAME_B64,
        request_timeout=args.timeout,
    )
    fastapi_app = create_app(service=service, start_loop=True)
    uvicorn.run(fastapi_app, host=args.host, port=args.port, log_level="info")
    return 0


app: FastAPI = create_app(service=None, start_loop=True)


if __name__ == "__main__":
    raise SystemExit(main())
