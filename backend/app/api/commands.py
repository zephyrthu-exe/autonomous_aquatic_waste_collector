
from fastapi import (
    APIRouter,
    Header,
    HTTPException,
    Query
)

from datetime import datetime, timezone, timedelta
from uuid import uuid4

import json
import os
import secrets
import sqlite3

from app.schemas.commands import (
    CommandCreate,
    CommandAcknowledgement,
    CommandHeartbeat
)

from app.database.models import (
    create_command_record,
    get_next_command,
    renew_command_lease,
    acknowledge_command,
    get_recent_commands
)


# ===================================
# 1. ROUTER CONFIGURATION
# ===================================

router = APIRouter(
    tags=["Commands"]
)


# ===================================
# 2. CONFIGURATION
# ===================================

DEVICE_TOKEN = os.getenv("DEVICE_TOKEN", "").strip()

if not DEVICE_TOKEN:
    raise RuntimeError(
        "DEVICE_TOKEN environment variable is required. "
        "Set it before starting the server."
    )

LEASE_SECONDS = 15


# ===================================
# 3. DEVICE AUTHENTICATION
# ===================================

def verify_device(token):

    if not secrets.compare_digest(
        token,
        DEVICE_TOKEN
    ):

        raise HTTPException(
            status_code=401,
            detail="Invalid device token"
        )


# ===================================
# 4. CREATE COMMAND
# ===================================

@router.post("/api/v1/commands")
def create_command(

    data: CommandCreate,

    x_device_token: str = Header(...)

):

    verify_device(x_device_token)

    now = datetime.now(timezone.utc)

    command_id = uuid4().hex

    created_at = now.isoformat()

    expires_at = (
        now + timedelta(seconds=data.ttl_seconds)
    ).isoformat()

    try:

        create_command_record(

            command_id=command_id,

            device_id=data.device_id,

            command_type=data.command_type,

            parameters_json=json.dumps(
                data.parameters
            ),

            created_at=created_at,

            expires_at=expires_at

        )

    except sqlite3.Error:

        raise HTTPException(
            status_code=500,
            detail="Could not create command"
        )

    return {

        "status": "created",

        "command_id": command_id,

        "device_id": data.device_id,

        "command_type": data.command_type,

        "parameters": data.parameters,

        "created_at": created_at,

        "expires_at": expires_at

    }


# ===================================
# 5. GET NEXT COMMAND
# ===================================

@router.get("/api/v1/commands/next/{device_id}")
def next_command(

    device_id: str,

    x_device_token: str = Header(...)

):

    verify_device(x_device_token)

    now = datetime.now(timezone.utc)

    claim_token = secrets.token_urlsafe(32)

    try:

        command = get_next_command(

            device_id=device_id,

            now=now.isoformat(),

            lease_seconds=LEASE_SECONDS,

            claim_token=claim_token

        )

    except sqlite3.Error:

        raise HTTPException(
            status_code=500,
            detail="Could not retrieve command"
        )

    if command is None:

        return {

            "command": None

        }

    return {

        "command": {

            "command_id": command["command_id"],

            "type": command["command_type"],

            "parameters": json.loads(
                command["parameters_json"]
            ),

            "status": command["status"],

            "expires_at": command["expires_at"],

            "lease_expires_at": command["lease_expires_at"],

            "claim_token": command["claim_token"],

            "attempts": command["attempts"],

            "lease_seconds": LEASE_SECONDS

        }

    }


# ===================================
# 6. COMMAND HEARTBEAT
# ===================================

@router.post(
    "/api/v1/commands/{command_id}/heartbeat"
)
def command_heartbeat(

    command_id: str,

    data: CommandHeartbeat,

    x_device_token: str = Header(...),

    x_claim_token: str = Header(...)

):

    verify_device(x_device_token)

    now = datetime.now(timezone.utc)

    new_lease_expires_at = (

        now + timedelta(seconds=LEASE_SECONDS)

    ).isoformat()

    try:

        success = renew_command_lease(

            command_id=command_id,

            device_id=data.device_id,

            claim_token=x_claim_token,

            now=now.isoformat(),

            new_lease_expires_at=new_lease_expires_at

        )

    except sqlite3.Error:

        raise HTTPException(
            status_code=500,
            detail="Could not renew command lease"
        )

    if not success:

        raise HTTPException(
            status_code=409,
            detail="Command lease cannot be renewed"
        )

    return {

        "status": "heartbeat_received",

        "command_id": command_id,

        "device_id": data.device_id,

        "lease_extended": True,

        "lease_seconds": LEASE_SECONDS,

        "renewed_at": now.isoformat()

    }


# ===================================
# 7. COMMAND ACKNOWLEDGEMENT
# ===================================

@router.post(
    "/api/v1/commands/{command_id}/ack"
)
def acknowledge(

    command_id: str,

    data: CommandAcknowledgement,

    x_device_token: str = Header(...),

    x_claim_token: str = Header(...)

):

    verify_device(x_device_token)

    acknowledged_at = datetime.now(
        timezone.utc
    ).isoformat()

    try:

        success = acknowledge_command(

            command_id=command_id,

            device_id=data.device_id,

            claim_token=x_claim_token,

            status=data.status,

            result_message=data.result_message,

            acknowledged_at=acknowledged_at

        )

    except sqlite3.Error:

        raise HTTPException(
            status_code=500,
            detail="Could not acknowledge command"
        )

    if not success:

        raise HTTPException(
            status_code=409,
            detail=(
                "Command cannot be acknowledged. "
                "The claim may be invalid, expired, "
                "or already completed."
            )
        )

    return {

        "status": "acknowledged",

        "command_id": command_id,

        "device_id": data.device_id,

        "execution_status": data.status,

        "acknowledged_at": acknowledged_at

    }


# ===================================
# 8. GET COMMAND HISTORY
# ===================================

@router.get("/api/v1/commands")
def list_commands(

    limit: int = Query(
        default=10,
        ge=1,
        le=100
    ),

    x_device_token: str = Header(...)

):

    verify_device(x_device_token)

    try:

        records = get_recent_commands(limit)

        items = []

        for record in records:

            record["parameters"] = json.loads(
                record.pop("parameters_json")
            )

            items.append(record)

    except sqlite3.Error:

        raise HTTPException(
            status_code=500,
            detail="Could not retrieve command history"
        )

    except json.JSONDecodeError:

        raise HTTPException(
            status_code=500,
            detail="Invalid command parameters"
        )

    return {

        "total": len(items),

        "items": items

    }
