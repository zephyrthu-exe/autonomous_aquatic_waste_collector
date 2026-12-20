
from fastapi import (
    APIRouter,
    Request,
    Header,
    HTTPException,
    Query
)

from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone
import os
import re
import secrets
import sqlite3

from app.database.models import (
    save_image_record,
    get_recent_images
)


router = APIRouter(
    tags=["Images"]
)


# -----------------------------------
# STORAGE CONFIGURATION
# -----------------------------------

BASE_DIR = Path(__file__).resolve().parents[2]

IMAGE_DIR = BASE_DIR / "storage" / "images"

IMAGE_DIR.mkdir(parents=True, exist_ok=True)

DEVICE_TOKEN = os.getenv("DEVICE_TOKEN", "").strip()

if not DEVICE_TOKEN:
    raise RuntimeError(
        "DEVICE_TOKEN environment variable is required. "
        "Set it before starting the server."
    )

MAX_IMAGE_SIZE = 2_000_000


# -----------------------------------
# IMAGE UPLOAD
# -----------------------------------

@router.post("/api/v1/images/{device_id}")
async def receive_image(

    device_id: str,

    request: Request,

    x_device_token: str = Header(...),

    x_image_id: str | None = Header(default=None)

):

    # Validate device ID
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", device_id):

        raise HTTPException(
            status_code=400,
            detail="Invalid device ID"
        )

    # Authenticate device
    if not secrets.compare_digest(
        x_device_token,
        DEVICE_TOKEN
    ):

        raise HTTPException(
            status_code=401,
            detail="Invalid device token"
        )

    # Validate content type
    content_type = request.headers.get(
        "content-type", ""
    ).split(";")[0].strip().lower()

    if content_type != "image/jpeg":

        raise HTTPException(
            status_code=415,
            detail="JPEG images only"
        )

    # Receive image data
    image_data = await request.body()

    if len(image_data) > MAX_IMAGE_SIZE:

        raise HTTPException(
            status_code=413,
            detail="Image exceeds 2 MB limit"
        )

    if len(image_data) < 4:

        raise HTTPException(
            status_code=400,
            detail="Image is empty or too small"
        )

    # Validate JPEG signature
    if not image_data.startswith(b"\xff\xd8"):

        raise HTTPException(
            status_code=400,
            detail="Invalid JPEG image"
        )

    # Generate unique image ID
    image_id = uuid4().hex

    filename = f"{device_id}_{image_id}.jpg"

    image_path = IMAGE_DIR / filename

    received_at = datetime.now(
        timezone.utc
    ).isoformat()

    # Save physical image
    try:

        image_path.write_bytes(image_data)

    except OSError:

        raise HTTPException(
            status_code=500,
            detail="Could not save image"
        )

    # Save image metadata into SQLite
    try:

        save_image_record(

            image_id=image_id,

            device_id=device_id,

            client_image_id=x_image_id,

            filename=filename,

            size_bytes=len(image_data),

            received_at=received_at

        )

    except sqlite3.Error:

        # Remove image if database insertion fails
        try:
            image_path.unlink(missing_ok=True)
        except OSError:
            pass

        raise HTTPException(
            status_code=500,
            detail="Could not save image metadata"
        )

    return {

        "status": "received",

        "device_id": device_id,

        "image_id": image_id,

        "client_image_id": x_image_id,

        "filename": filename,

        "size_bytes": len(image_data),

        "received_at": received_at

    }


# -----------------------------------
# GET IMAGE HISTORY
# -----------------------------------

@router.get("/api/v1/images")
def list_images(

    limit: int = Query(
        default=10,
        ge=1,
        le=100
    )

):

    return {

        "total": len(get_recent_images(limit)),

        "items": get_recent_images(limit)

    }
