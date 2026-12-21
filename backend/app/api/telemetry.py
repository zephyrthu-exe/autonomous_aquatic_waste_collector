"""Hardware telemetry endpoints combining TDS Meter v1.0, DS18B20, and VLM grading."""

from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.api.auth import verify_device_token, verify_optional_read_token
from app.database.connection import run_db
from app.database.models import (
    get_latest_telemetry,
    get_recent_telemetry,
    save_telemetry_record,
)
from app.schemas.telemetry import TelemetryCreate
from app.services.water_quality import assess_water_quality

router = APIRouter(tags=["Telemetry"])


def _live_vision_context(request: Request) -> tuple[str | None, int]:
    """Read latest VLM water surface condition and visible trash count if vision service is active."""
    svc = getattr(request.app.state, "service", None)
    if svc is None:
        return None, 0
    surface = getattr(svc, "latest_surface_condition", None)
    trash_count = int(getattr(svc, "latest_raw_trash_count", 0) or 0)
    return surface, trash_count


@router.post("/api/v1/telemetry")
async def receive_telemetry(
    data: TelemetryCreate,
    request: Request,
    _token: str = Depends(verify_device_token),
) -> dict[str, Any]:
    received_at = datetime.now(timezone.utc).isoformat()
    db_path = getattr(request.app.state, "db_path", None)

    live_surface, live_trash = _live_vision_context(request)
    surface_condition = data.water_surface_condition or live_surface
    trash_count = data.trash_count if data.trash_count is not None else live_trash

    assessment = assess_water_quality(
        tds_ppm=data.sensors.tds_ppm,
        temperature_c=data.sensors.temperature_c,
        ph=data.sensors.ph,
        turbidity_ntu=data.sensors.turbidity_ntu,
        water_surface_condition=surface_condition,
        trash_count=trash_count,
        data_source="hardware",
    )

    try:
        record_id = await run_db(
            save_telemetry_record,
            device_id=data.device_id,
            sequence=data.sequence,
            timestamp=data.timestamp.isoformat(),
            latitude=data.gps.latitude,
            longitude=data.gps.longitude,
            heading_deg=data.heading_deg,
            temperature_c=data.sensors.temperature_c,
            tds_ppm=data.sensors.tds_ppm,
            ph=data.sensors.ph,
            turbidity_ntu=data.sensors.turbidity_ntu,
            battery_percentage=data.battery_percentage,
            water_surface_condition=assessment.water_surface_condition,
            trash_count=assessment.trash_count,
            water_quality_score=round(assessment.score, 1),
            water_quality_grade=assessment.grade,
            water_quality_rating=assessment.rating,
            water_quality_summary=assessment.summary,
            received_at=received_at,
            db_path=db_path,
        )
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=500,
            detail="Could not save telemetry data",
        ) from exc

    return {
        "status": "received",
        "id": record_id,
        "device_id": data.device_id,
        "sequence": data.sequence,
        "received_at": received_at,
        "water_quality": assessment.to_dict(),
    }


@router.get("/api/v1/telemetry")
async def list_telemetry(
    request: Request,
    limit: int = Query(default=10, ge=1, le=100),
    device_id: str | None = Query(default=None),
    _auth: None = Depends(verify_optional_read_token),
) -> dict[str, Any]:
    db_path = getattr(request.app.state, "db_path", None)
    records = await run_db(get_recent_telemetry, limit=limit, device_id=device_id, db_path=db_path)
    return {
        "total": len(records),
        "items": records,
    }


@router.get("/api/v1/telemetry/latest")
async def latest_telemetry(
    request: Request,
    device_id: str | None = Query(default=None),
    _auth: None = Depends(verify_optional_read_token),
) -> dict[str, Any]:
    db_path = getattr(request.app.state, "db_path", None)
    record = await run_db(get_latest_telemetry, device_id=device_id, db_path=db_path)
    return {
        "item": record,
    }
