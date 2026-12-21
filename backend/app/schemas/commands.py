"""High-level mission command schemas ONLY (low-level PWM streams over WebSocket)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

MissionCommandType = Literal[
    "SEARCH",
    "APPROACH",
    "COLLECT",
    "RETURN",
    "STOP",
]


class CommandCreate(BaseModel):
    device_id: str = Field(
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    command_type: MissionCommandType
    parameters: dict[str, Any] = Field(default_factory=dict)
    ttl_seconds: int = Field(default=30, ge=1, le=300)


class CommandAcknowledgement(BaseModel):
    device_id: str = Field(
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    status: Literal["executed", "failed"]
    result_message: str | None = Field(default=None, max_length=500)


class CommandHeartbeat(BaseModel):
    device_id: str = Field(
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
