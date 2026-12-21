"""Unified SQLite schema, safe column migrations, and CRUD helpers."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from app.database.connection import get_connection


def _existing_columns(connection: Any, table_name: str) -> set[str]:
    return {
        row["name"]
        for row in connection.execute(f"PRAGMA table_info({table_name})").fetchall()
    }


def _add_column_if_missing(
    connection: Any,
    table_name: str,
    columns: set[str],
    column_name: str,
    column_def: str,
) -> None:
    if column_name not in columns:
        connection.execute(
            f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_def}"
        )
        columns.add(column_name)


def initialize_database(db_path: str | Path | None = None) -> None:
    """Create tables, apply safe migrations, and ensure WAL mode is active."""
    connection = get_connection(db_path)
    try:
        # 1. IMAGES TABLE (event snapshots + explicit hardware uploads)
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS images (
                image_id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL,
                client_image_id TEXT,
                filename TEXT NOT NULL UNIQUE,
                event_type TEXT NOT NULL DEFAULT 'upload',
                track_id TEXT,
                size_bytes INTEGER NOT NULL,
                received_at TEXT NOT NULL
            )
            """
        )
        img_cols = _existing_columns(connection, "images")
        _add_column_if_missing(connection, "images", img_cols, "event_type", "TEXT NOT NULL DEFAULT 'upload'")
        _add_column_if_missing(connection, "images", img_cols, "track_id", "TEXT")
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_images_device_time
            ON images(device_id, received_at)
            """
        )

        # 2. TELEMETRY TABLE (TDS Meter v1.0 + DS18B20 + visual water quality)
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS telemetry (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                timestamp TEXT NOT NULL,
                latitude REAL,
                longitude REAL,
                heading_deg REAL,
                temperature_c REAL,
                tds_ppm REAL,
                ph REAL,
                turbidity_ntu REAL,
                battery_percentage REAL,
                water_surface_condition TEXT,
                trash_count INTEGER,
                water_quality_score REAL,
                water_quality_grade TEXT,
                water_quality_rating TEXT,
                water_quality_summary TEXT,
                received_at TEXT NOT NULL
            )
            """
        )
        tel_cols = _existing_columns(connection, "telemetry")
        _add_column_if_missing(connection, "telemetry", tel_cols, "tds_ppm", "REAL")
        _add_column_if_missing(connection, "telemetry", tel_cols, "water_surface_condition", "TEXT")
        _add_column_if_missing(connection, "telemetry", tel_cols, "trash_count", "INTEGER")
        _add_column_if_missing(connection, "telemetry", tel_cols, "water_quality_score", "REAL")
        _add_column_if_missing(connection, "telemetry", tel_cols, "water_quality_grade", "TEXT")
        _add_column_if_missing(connection, "telemetry", tel_cols, "water_quality_rating", "TEXT")
        _add_column_if_missing(connection, "telemetry", tel_cols, "water_quality_summary", "TEXT")
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_telemetry_device_time
            ON telemetry(device_id, timestamp)
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_telemetry_received_at
            ON telemetry(received_at DESC)
            """
        )

        # 3. COMMANDS TABLE (high-level mission orders with lease/heartbeat/ack)
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS commands (
                command_id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL,
                command_type TEXT NOT NULL,
                parameters_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                claimed_at TEXT,
                acknowledged_at TEXT,
                result_message TEXT,
                attempts INTEGER NOT NULL DEFAULT 0,
                claim_token TEXT,
                lease_expires_at TEXT
            )
            """
        )
        cmd_cols = _existing_columns(connection, "commands")
        _add_column_if_missing(connection, "commands", cmd_cols, "claim_token", "TEXT")
        _add_column_if_missing(connection, "commands", cmd_cols, "lease_expires_at", "TEXT")
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_commands_device_status
            ON commands(device_id, status, created_at)
            """
        )

        connection.commit()
    finally:
        connection.close()


# ===================================
# IMAGES
# ===================================

def save_image_record(
    image_id: str,
    device_id: str,
    client_image_id: str | None,
    filename: str,
    size_bytes: int,
    received_at: str,
    event_type: str = "upload",
    track_id: str | None = None,
    db_path: str | Path | None = None,
) -> None:
    connection = get_connection(db_path)
    try:
        connection.execute(
            """
            INSERT INTO images (
                image_id, device_id, client_image_id, filename,
                event_type, track_id, size_bytes, received_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                image_id,
                device_id,
                client_image_id,
                filename,
                event_type,
                track_id,
                size_bytes,
                received_at,
            ),
        )
        connection.commit()
    finally:
        connection.close()


def get_recent_images(
    limit: int = 10,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    connection = get_connection(db_path)
    try:
        cursor = connection.execute(
            """
            SELECT *
            FROM images
            ORDER BY received_at DESC
            LIMIT ?
            """,
            (limit,),
        )
        return [dict(record) for record in cursor.fetchall()]
    finally:
        connection.close()


# ===================================
# TELEMETRY
# ===================================

def save_telemetry_record(
    *,
    device_id: str,
    sequence: int,
    timestamp: str,
    latitude: float | None,
    longitude: float | None,
    heading_deg: float | None,
    temperature_c: float | None,
    tds_ppm: float | None = None,
    ph: float | None = None,
    turbidity_ntu: float | None = None,
    battery_percentage: float | None = None,
    water_surface_condition: str | None = None,
    trash_count: int | None = None,
    water_quality_score: float | None = None,
    water_quality_grade: str | None = None,
    water_quality_rating: str | None = None,
    water_quality_summary: str | None = None,
    received_at: str,
    db_path: str | Path | None = None,
) -> int:
    connection = get_connection(db_path)
    try:
        cursor = connection.execute(
            """
            INSERT INTO telemetry (
                device_id, sequence, timestamp, latitude, longitude, heading_deg,
                temperature_c, tds_ppm, ph, turbidity_ntu, battery_percentage,
                water_surface_condition, trash_count,
                water_quality_score, water_quality_grade, water_quality_rating,
                water_quality_summary, received_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                device_id,
                sequence,
                timestamp,
                latitude,
                longitude,
                heading_deg,
                temperature_c,
                tds_ppm,
                ph,
                turbidity_ntu,
                battery_percentage,
                water_surface_condition,
                trash_count,
                water_quality_score,
                water_quality_grade,
                water_quality_rating,
                water_quality_summary,
                received_at,
            ),
        )
        connection.commit()
        return int(cursor.lastrowid or 0)
    finally:
        connection.close()


def get_recent_telemetry(
    limit: int = 10,
    device_id: str | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    connection = get_connection(db_path)
    try:
        if device_id:
            cursor = connection.execute(
                """
                SELECT *
                FROM telemetry
                WHERE device_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (device_id, limit),
            )
        else:
            cursor = connection.execute(
                """
                SELECT *
                FROM telemetry
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            )
        return [dict(record) for record in cursor.fetchall()]
    finally:
        connection.close()


def get_latest_telemetry(
    device_id: str | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    rows = get_recent_telemetry(limit=1, device_id=device_id, db_path=db_path)
    return rows[0] if rows else None


# ===================================
# COMMANDS
# ===================================

def create_command_record(
    command_id: str,
    device_id: str,
    command_type: str,
    parameters_json: str,
    created_at: str,
    expires_at: str,
    db_path: str | Path | None = None,
) -> None:
    connection = get_connection(db_path)
    try:
        connection.execute(
            """
            INSERT INTO commands (
                command_id, device_id, command_type, parameters_json,
                status, created_at, expires_at
            )
            VALUES (?, ?, ?, ?, 'pending', ?, ?)
            """,
            (
                command_id,
                device_id,
                command_type,
                parameters_json,
                created_at,
                expires_at,
            ),
        )
        connection.commit()
    finally:
        connection.close()


def get_next_command(
    device_id: str,
    now: str,
    lease_seconds: int,
    claim_token: str,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    connection = get_connection(db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")

        connection.execute(
            """
            UPDATE commands
            SET
                status = 'expired',
                claim_token = NULL,
                lease_expires_at = NULL
            WHERE device_id = ?
              AND status IN ('pending', 'claimed')
              AND expires_at <= ?
            """,
            (device_id, now),
        )

        cursor = connection.execute(
            """
            SELECT *
            FROM commands
            WHERE device_id = ?
              AND expires_at > ?
              AND (
                  status = 'pending'
                  OR (
                      status = 'claimed'
                      AND (lease_expires_at IS NULL OR lease_expires_at <= ?)
                  )
              )
            ORDER BY created_at ASC
            LIMIT 1
            """,
            (device_id, now, now),
        )
        record = cursor.fetchone()
        if record is None:
            connection.commit()
            return None

        command = dict(record)
        current_time = datetime.fromisoformat(now)
        command_expiration = datetime.fromisoformat(command["expires_at"])
        lease_expiration = min(
            current_time + timedelta(seconds=lease_seconds),
            command_expiration,
        ).isoformat()

        connection.execute(
            """
            UPDATE commands
            SET
                status = 'claimed',
                claimed_at = ?,
                claim_token = ?,
                lease_expires_at = ?,
                attempts = attempts + 1
            WHERE command_id = ?
            """,
            (now, claim_token, lease_expiration, command["command_id"]),
        )
        connection.commit()

        command["status"] = "claimed"
        command["claimed_at"] = now
        command["claim_token"] = claim_token
        command["lease_expires_at"] = lease_expiration
        command["attempts"] += 1
        return command
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def renew_command_lease(
    command_id: str,
    device_id: str,
    claim_token: str,
    now: str,
    new_lease_expires_at: str,
    db_path: str | Path | None = None,
) -> bool:
    connection = get_connection(db_path)
    try:
        cursor = connection.execute(
            """
            UPDATE commands
            SET lease_expires_at =
                CASE
                    WHEN expires_at < ? THEN expires_at
                    ELSE ?
                END
            WHERE command_id = ?
              AND device_id = ?
              AND status = 'claimed'
              AND claim_token = ?
              AND lease_expires_at > ?
              AND expires_at > ?
            """,
            (
                new_lease_expires_at,
                new_lease_expires_at,
                command_id,
                device_id,
                claim_token,
                now,
                now,
            ),
        )
        connection.commit()
        return cursor.rowcount > 0
    finally:
        connection.close()


def acknowledge_command(
    command_id: str,
    device_id: str,
    claim_token: str,
    status: str,
    result_message: str | None,
    acknowledged_at: str,
    db_path: str | Path | None = None,
) -> bool:
    connection = get_connection(db_path)
    try:
        cursor = connection.execute(
            """
            UPDATE commands
            SET
                status = ?,
                acknowledged_at = ?,
                result_message = ?,
                claim_token = NULL,
                lease_expires_at = NULL
            WHERE command_id = ?
              AND device_id = ?
              AND status = 'claimed'
              AND claim_token = ?
              AND lease_expires_at > ?
              AND expires_at > ?
            """,
            (
                status,
                acknowledged_at,
                result_message,
                command_id,
                device_id,
                claim_token,
                acknowledged_at,
                acknowledged_at,
            ),
        )
        connection.commit()
        return cursor.rowcount > 0
    finally:
        connection.close()


def get_recent_commands(
    limit: int = 10,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    connection = get_connection(db_path)
    try:
        cursor = connection.execute(
            """
            SELECT
                command_id, device_id, command_type, parameters_json,
                status, created_at, expires_at, claimed_at, lease_expires_at,
                acknowledged_at, result_message, attempts
            FROM commands
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        )
        return [dict(record) for record in cursor.fetchall()]
    finally:
        connection.close()
