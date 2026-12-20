
from typing import Literal, Any

from pydantic import BaseModel, Field


# ===================================
# 1. COMMAND CREATION SCHEMA
# ===================================

class CommandCreate(BaseModel):

    device_id: str = Field(
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_-]+$"
    )

    command_type: Literal[
        "SEARCH",
        "APPROACH",
        "COLLECT",
        "RETURN",
        "STOP"
    ]

    parameters: dict[str, Any] = Field(
        default_factory=dict
    )

    ttl_seconds: int = Field(
        default=30,
        ge=1,
        le=300
    )


# ===================================
# 2. COMMAND ACKNOWLEDGEMENT SCHEMA
# ===================================

class CommandAcknowledgement(BaseModel):

    device_id: str = Field(
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_-]+$"
    )

    status: Literal[
        "executed",
        "failed"
    ]

    result_message: str | None = Field(
        default=None,
        max_length=500
    )


# ===================================
# 3. COMMAND HEARTBEAT SCHEMA
# ===================================

class CommandHeartbeat(BaseModel):

    device_id: str = Field(
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_-]+$"
    )
