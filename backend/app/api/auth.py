"""Shared device-token authentication dependency for protected REST endpoints."""

from __future__ import annotations

import secrets

from fastapi import Header, HTTPException

from app import config


def verify_device_token(x_device_token: str | None = Header(default=None)) -> str:
    """Validate x-device-token using constant-time comparison.

    Returns HTTP 503 if DEVICE_TOKEN is unset on the server (so offline/mock
    Digital Twin demos can start without crashing at import time).
    """
    expected = config.get_device_token()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="DEVICE_TOKEN is not configured on the server.",
        )
    if not x_device_token or not secrets.compare_digest(x_device_token, expected):
        raise HTTPException(
            status_code=401,
            detail="Invalid device token",
        )
    return x_device_token


def verify_optional_read_token(x_device_token: str | None = Header(default=None)) -> None:
    """Optionally protect read endpoints when REQUIRE_AUTH_FOR_READS=true."""
    if config.REQUIRE_AUTH_FOR_READS:
        verify_device_token(x_device_token)
