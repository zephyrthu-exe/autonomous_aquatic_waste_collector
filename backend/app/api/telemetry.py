
from fastapi import (
    APIRouter,
    Header,
    HTTPException,
    Query
)

from datetime import datetime, timezone
import os
import secrets
import sqlite3

from app.schemas.telemetry import TelemetryCreate

from app.database.models import (
    save_telemetry_record,
    get_recent_telemetry
)


# ===================================
# 1. ROUTER CONFIGURATION
# ===================================

router = APIRouter(
    tags=["Telemetry"]
)


# ===================================
# 2. DEVICE AUTHENTICATION
# ===================================

DEVICE_TOKEN = os.getenv("DEVICE_TOKEN", "").strip()

if not DEVICE_TOKEN:
    raise RuntimeError(
        "DEVICE_TOKEN environment variable is required. "
        "Set it before starting the server."
    )


# ===================================
# 3. RECEIVE TELEMETRY
# ===================================

@router.post("/api/v1/telemetry")
def receive_telemetry(

    data: TelemetryCreate,

    x_device_token: str = Header(...)

):

    # Authenticate device
    if not secrets.compare_digest(
        x_device_token,
        DEVICE_TOKEN
    ):

        raise HTTPException(
            status_code=401,
            detail="Invalid device token"
        )

    # Generate server received time
    received_at = datetime.now(
        timezone.utc
    ).isoformat()

    # Save telemetry into database
    try:

        save_telemetry_record(

            device_id=data.device_id,

            sequence=data.sequence,

            timestamp=data.timestamp.isoformat(),

            latitude=data.gps.latitude,

            longitude=data.gps.longitude,

            heading_deg=data.heading_deg,

            temperature_c=data.sensors.temperature_c,

            ph=data.sensors.ph,

            turbidity_ntu=data.sensors.turbidity_ntu,

            battery_percentage=data.battery_percentage,

            received_at=received_at

        )

    except sqlite3.Error:

        raise HTTPException(
            status_code=500,
            detail="Could not save telemetry data"
        )

    # Return acknowledgement
    return {

        "status": "received",

        "device_id": data.device_id,

        "sequence": data.sequence,

        "received_at": received_at

    }


# ===================================
# 4. GET TELEMETRY HISTORY
# ===================================

@router.get("/api/v1/telemetry")
def list_telemetry(

    limit: int = Query(
        default=10,
        ge=1,
        le=100
    )

):

    records = get_recent_telemetry(limit)

    return {

        "total": len(records),

        "items": records

    }
