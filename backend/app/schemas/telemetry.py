
from pydantic import BaseModel, Field
from datetime import datetime


# ===================================
# 1. GPS DATA SCHEMA
# ===================================

class GPSData(BaseModel):

    latitude: float = Field(
        ge=-90,
        le=90
    )

    longitude: float = Field(
        ge=-180,
        le=180
    )


# ===================================
# 2. SENSOR DATA SCHEMA
# ===================================

class SensorData(BaseModel):

    temperature_c: float | None = None

    ph: float | None = Field(
        default=None,
        ge=0,
        le=14
    )

    turbidity_ntu: float | None = Field(
        default=None,
        ge=0
    )


# ===================================
# 3. MAIN TELEMETRY SCHEMA
# ===================================

class TelemetryCreate(BaseModel):

    device_id: str = Field(
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_-]+$"
    )

    sequence: int = Field(
        ge=0
    )

    timestamp: datetime

    gps: GPSData

    heading_deg: float | None = Field(
        default=None,
        ge=0,
        lt=360
    )

    sensors: SensorData = Field(
        default_factory=SensorData
    )

    battery_percentage: float | None = Field(
        default=None,
        ge=0,
        le=100
    )
