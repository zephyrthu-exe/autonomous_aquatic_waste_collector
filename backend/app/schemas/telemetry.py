"""Telemetry schemas updated for TDS Meter v1.0, DS18B20, and visual water quality."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

WaterSurfaceCondition = Literal[
    "clear",
    "murky",
    "algae_bloom",
    "oil_sheen",
    "foam",
    "debris_heavy",
    "unknown",
]


class GPSData(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class SensorData(BaseModel):
    """Hardware water sensor readings (TDS Meter v1.0 + DS18B20 + optional probes)."""

    temperature_c: float | None = Field(default=None, ge=-10, le=85)
    tds_ppm: float | None = Field(default=None, ge=0, le=5000)
    ph: float | None = Field(default=None, ge=0, le=14)
    turbidity_ntu: float | None = Field(default=None, ge=0)


class TelemetryCreate(BaseModel):
    device_id: str = Field(
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    sequence: int = Field(ge=0)
    timestamp: datetime
    gps: GPSData
    heading_deg: float | None = Field(default=None, ge=0, lt=360)
    sensors: SensorData = Field(default_factory=SensorData)
    battery_percentage: float | None = Field(default=None, ge=0, le=100)
    water_surface_condition: WaterSurfaceCondition | None = None
    trash_count: int | None = Field(default=None, ge=0, le=500)
