"""Event snapshot image upload & history endpoints (fixes duplicate DB query)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
import sqlite3
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from app import config
from app.api.auth import verify_device_token, verify_optional_read_token
from app.database.connection import run_db
from app.database.models import get_recent_images, save_image_record

router = APIRouter(tags=["Images"])


@router.post("/api/v1/images/{device_id}")
async def receive_image(
    device_id: str,
    request: Request,
    _token: str = Depends(verify_device_token),
    x_image_id: str | None = Header(default=None),
    x_event_type: str | None = Header(default="upload"),
    x_track_id: str | None = Header(default=None),
) -> dict[str, Any]:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", device_id):
        raise HTTPException(status_code=400, detail="Invalid device ID")

    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "image/jpeg":
        raise HTTPException(status_code=415, detail="JPEG images only")

    image_data = await request.body()
    if len(image_data) > config.MAX_IMAGE_SIZE:
        raise HTTPException(status_code=413, detail="Image exceeds 2 MB limit")
    if len(image_data) < 4:
        raise HTTPException(status_code=400, detail="Image is empty or too small")
    if not image_data.startswith(b"\xff\xd8"):
        raise HTTPException(status_code=400, detail="Invalid JPEG image")

    safe_event = re.sub(r"[^A-Za-z0-9_-]", "", (x_event_type or "upload"))[:32] or "upload"
    image_id = uuid4().hex
    filename = f"{device_id}_{safe_event}_{image_id}.jpg"
    image_dir: Path = getattr(request.app.state, "image_dir", None) or config.IMAGE_DIR
    image_dir.mkdir(parents=True, exist_ok=True)
    image_path = image_dir / filename
    received_at = datetime.now(timezone.utc).isoformat()
    db_path = getattr(request.app.state, "db_path", None)

    try:
        image_path.write_bytes(image_data)
    except OSError as exc:
        raise HTTPException(status_code=500, detail="Could not save image") from exc

    try:
        await run_db(
            save_image_record,
            image_id=image_id,
            device_id=device_id,
            client_image_id=x_image_id,
            filename=filename,
            size_bytes=len(image_data),
            received_at=received_at,
            event_type=safe_event,
            track_id=x_track_id,
            db_path=db_path,
        )
    except sqlite3.Error as exc:
        try:
            image_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise HTTPException(status_code=500, detail="Could not save image metadata") from exc

    return {
        "status": "received",
        "device_id": device_id,
        "image_id": image_id,
        "client_image_id": x_image_id,
        "event_type": safe_event,
        "track_id": x_track_id,
        "filename": filename,
        "size_bytes": len(image_data),
        "received_at": received_at,
    }


@router.get("/api/v1/images")
async def list_images(
    request: Request,
    limit: int = Query(default=10, ge=1, le=100),
    _auth: None = Depends(verify_optional_read_token),
) -> dict[str, Any]:
    db_path = getattr(request.app.state, "db_path", None)
    items = await run_db(get_recent_images, limit=limit, db_path=db_path)
    return {
        "total": len(items),
        "items": items,
    }
