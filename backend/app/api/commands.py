"""High-level mission command queue API (SEARCH, APPROACH, COLLECT, RETURN, STOP)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import secrets
import sqlite3
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from app import config
from app.api.auth import verify_device_token
from app.database.connection import run_db
from app.database.models import (
    acknowledge_command,
    create_command_record,
    get_next_command,
    get_recent_commands,
    renew_command_lease,
)
from app.schemas.commands import (
    CommandAcknowledgement,
    CommandCreate,
    CommandHeartbeat,
)

router = APIRouter(tags=["Commands"])


@router.post("/api/v1/commands")
async def create_command(
    data: CommandCreate,
    request: Request,
    _token: str = Depends(verify_device_token),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    command_id = uuid4().hex
    created_at = now.isoformat()
    expires_at = (now + timedelta(seconds=data.ttl_seconds)).isoformat()
    db_path = getattr(request.app.state, "db_path", None)

    try:
        await run_db(
            create_command_record,
            command_id=command_id,
            device_id=data.device_id,
            command_type=data.command_type,
            parameters_json=json.dumps(data.parameters),
            created_at=created_at,
            expires_at=expires_at,
            db_path=db_path,
        )
    except sqlite3.Error as exc:
        raise HTTPException(status_code=500, detail="Could not create command") from exc

    return {
        "status": "created",
        "command_id": command_id,
        "device_id": data.device_id,
        "command_type": data.command_type,
        "parameters": data.parameters,
        "created_at": created_at,
        "expires_at": expires_at,
    }


@router.get("/api/v1/commands/next/{device_id}")
async def next_command(
    device_id: str,
    request: Request,
    _token: str = Depends(verify_device_token),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    claim_token = secrets.token_urlsafe(32)
    lease_seconds = config.COMMAND_LEASE_SECONDS
    db_path = getattr(request.app.state, "db_path", None)

    try:
        command = await run_db(
            get_next_command,
            device_id=device_id,
            now=now.isoformat(),
            lease_seconds=lease_seconds,
            claim_token=claim_token,
            db_path=db_path,
        )
    except sqlite3.Error as exc:
        raise HTTPException(status_code=500, detail="Could not retrieve command") from exc

    if command is None:
        return {"command": None}

    return {
        "command": {
            "command_id": command["command_id"],
            "type": command["command_type"],
            "parameters": json.loads(command["parameters_json"]),
            "status": command["status"],
            "expires_at": command["expires_at"],
            "lease_expires_at": command["lease_expires_at"],
            "claim_token": command["claim_token"],
            "attempts": command["attempts"],
            "lease_seconds": lease_seconds,
        }
    }


@router.post("/api/v1/commands/{command_id}/heartbeat")
async def command_heartbeat(
    command_id: str,
    data: CommandHeartbeat,
    request: Request,
    _token: str = Depends(verify_device_token),
    x_claim_token: str = Header(...),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    lease_seconds = config.COMMAND_LEASE_SECONDS
    new_lease_expires_at = (now + timedelta(seconds=lease_seconds)).isoformat()
    db_path = getattr(request.app.state, "db_path", None)

    try:
        success = await run_db(
            renew_command_lease,
            command_id=command_id,
            device_id=data.device_id,
            claim_token=x_claim_token,
            now=now.isoformat(),
            new_lease_expires_at=new_lease_expires_at,
            db_path=db_path,
        )
    except sqlite3.Error as exc:
        raise HTTPException(status_code=500, detail="Could not renew command lease") from exc

    if not success:
        raise HTTPException(status_code=409, detail="Command lease cannot be renewed")

    return {
        "status": "heartbeat_received",
        "command_id": command_id,
        "device_id": data.device_id,
        "lease_extended": True,
        "lease_seconds": lease_seconds,
        "renewed_at": now.isoformat(),
    }


@router.post("/api/v1/commands/{command_id}/ack")
async def acknowledge(
    command_id: str,
    data: CommandAcknowledgement,
    request: Request,
    _token: str = Depends(verify_device_token),
    x_claim_token: str = Header(...),
) -> dict[str, Any]:
    acknowledged_at = datetime.now(timezone.utc).isoformat()
    db_path = getattr(request.app.state, "db_path", None)

    try:
        success = await run_db(
            acknowledge_command,
            command_id=command_id,
            device_id=data.device_id,
            claim_token=x_claim_token,
            status=data.status,
            result_message=data.result_message,
            acknowledged_at=acknowledged_at,
            db_path=db_path,
        )
    except sqlite3.Error as exc:
        raise HTTPException(status_code=500, detail="Could not acknowledge command") from exc

    if not success:
        raise HTTPException(
            status_code=409,
            detail=(
                "Command cannot be acknowledged. "
                "The claim may be invalid, expired, or already completed."
            ),
        )

    return {
        "status": "acknowledged",
        "command_id": command_id,
        "device_id": data.device_id,
        "execution_status": data.status,
        "acknowledged_at": acknowledged_at,
    }


@router.get("/api/v1/commands")
async def list_commands(
    request: Request,
    limit: int = Query(default=10, ge=1, le=100),
    _token: str = Depends(verify_device_token),
) -> dict[str, Any]:
    db_path = getattr(request.app.state, "db_path", None)
    try:
        records = await run_db(get_recent_commands, limit=limit, db_path=db_path)
        items = []
        for record in records:
            record["parameters"] = json.loads(record.pop("parameters_json"))
            items.append(record)
    except sqlite3.Error as exc:
        raise HTTPException(status_code=500, detail="Could not retrieve command history") from exc
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=500, detail="Invalid command parameters") from exc

    return {
        "total": len(items),
        "items": items,
    }
