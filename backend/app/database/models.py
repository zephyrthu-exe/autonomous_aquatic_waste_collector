
from app.database.connection import get_connection

from datetime import datetime, timedelta


# ===================================
# 1. INITIALIZE DATABASE
# ===================================

def initialize_database():

    connection = get_connection()

    try:

        # IMAGE TABLE
        connection.execute("""
            CREATE TABLE IF NOT EXISTS images (

                image_id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL,
                client_image_id TEXT,
                filename TEXT NOT NULL UNIQUE,
                size_bytes INTEGER NOT NULL,
                received_at TEXT NOT NULL
            )
        """)

        connection.execute("""
            CREATE INDEX IF NOT EXISTS
            idx_images_device_time
            ON images(device_id, received_at)
        """)

        # TELEMETRY TABLE
        connection.execute("""
            CREATE TABLE IF NOT EXISTS telemetry (

                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                timestamp TEXT NOT NULL,
                latitude REAL,
                longitude REAL,
                heading_deg REAL,
                temperature_c REAL,
                ph REAL,
                turbidity_ntu REAL,
                battery_percentage REAL,
                received_at TEXT NOT NULL
            )
        """)

        connection.execute("""
            CREATE INDEX IF NOT EXISTS
            idx_telemetry_device_time
            ON telemetry(device_id, timestamp)
        """)

        # COMMAND TABLE
        connection.execute("""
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
        """)

        # -----------------------------------
        # DATABASE MIGRATION
        # -----------------------------------

        # Check existing command table columns
        columns = {

            row["name"]

            for row in connection.execute(
                "PRAGMA table_info(commands)"
            ).fetchall()

        }

        # Add claim_token to older databases
        if "claim_token" not in columns:

            connection.execute("""
                ALTER TABLE commands
                ADD COLUMN claim_token TEXT
            """)

        # Add lease_expires_at to older databases
        if "lease_expires_at" not in columns:

            connection.execute("""
                ALTER TABLE commands
                ADD COLUMN lease_expires_at TEXT
            """)

        connection.execute("""
            CREATE INDEX IF NOT EXISTS
            idx_commands_device_status
            ON commands(device_id, status, created_at)
        """)

        connection.commit()

    finally:

        connection.close()


# ===================================
# 2. SAVE IMAGE METADATA
# ===================================

def save_image_record(

    image_id,
    device_id,
    client_image_id,
    filename,
    size_bytes,
    received_at

):

    connection = get_connection()

    try:

        connection.execute("""

            INSERT INTO images (

                image_id,
                device_id,
                client_image_id,
                filename,
                size_bytes,
                received_at

            )

            VALUES (?, ?, ?, ?, ?, ?)

        """, (

            image_id,
            device_id,
            client_image_id,
            filename,
            size_bytes,
            received_at

        ))

        connection.commit()

    finally:

        connection.close()


# ===================================
# 3. GET IMAGE RECORDS
# ===================================

def get_recent_images(limit=10):

    connection = get_connection()

    try:

        cursor = connection.execute("""

            SELECT *

            FROM images

            ORDER BY received_at DESC

            LIMIT ?

        """, (limit,))

        records = cursor.fetchall()

        return [dict(record) for record in records]

    finally:

        connection.close()


# ===================================
# 4. SAVE TELEMETRY
# ===================================

def save_telemetry_record(

    device_id,
    sequence,
    timestamp,
    latitude,
    longitude,
    heading_deg,
    temperature_c,
    ph,
    turbidity_ntu,
    battery_percentage,
    received_at

):

    connection = get_connection()

    try:

        connection.execute("""

            INSERT INTO telemetry (

                device_id,
                sequence,
                timestamp,
                latitude,
                longitude,
                heading_deg,
                temperature_c,
                ph,
                turbidity_ntu,
                battery_percentage,
                received_at

            )

            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)

        """, (

            device_id,
            sequence,
            timestamp,
            latitude,
            longitude,
            heading_deg,
            temperature_c,
            ph,
            turbidity_ntu,
            battery_percentage,
            received_at

        ))

        connection.commit()

    finally:

        connection.close()


# ===================================
# 5. GET TELEMETRY RECORDS
# ===================================

def get_recent_telemetry(limit=10):

    connection = get_connection()

    try:

        cursor = connection.execute("""

            SELECT *

            FROM telemetry

            ORDER BY received_at DESC

            LIMIT ?

        """, (limit,))

        records = cursor.fetchall()

        return [dict(record) for record in records]

    finally:

        connection.close()


# ===================================
# 6. CREATE COMMAND
# ===================================

def create_command_record(

    command_id,
    device_id,
    command_type,
    parameters_json,
    created_at,
    expires_at

):

    connection = get_connection()

    try:

        connection.execute("""

            INSERT INTO commands (

                command_id,
                device_id,
                command_type,
                parameters_json,
                status,
                created_at,
                expires_at

            )

            VALUES (?, ?, ?, ?, 'pending', ?, ?)

        """, (

            command_id,
            device_id,
            command_type,
            parameters_json,
            created_at,
            expires_at

        ))

        connection.commit()

    finally:

        connection.close()


# ===================================
# 7. GET AND CLAIM NEXT COMMAND
# ===================================

def get_next_command(

    device_id,
    now,
    lease_seconds,
    claim_token

):

    connection = get_connection()

    try:

        # Prevent concurrent command claiming
        connection.execute("BEGIN IMMEDIATE")

        # Expire outdated commands
        connection.execute("""

            UPDATE commands

            SET

                status = 'expired',

                claim_token = NULL,

                lease_expires_at = NULL

            WHERE device_id = ?

            AND status IN ('pending', 'claimed')

            AND expires_at <= ?

        """, (device_id, now))

        # Find the next available command
        cursor = connection.execute("""

            SELECT *

            FROM commands

            WHERE device_id = ?

            AND expires_at > ?

            AND (

                status = 'pending'

                OR (

                    status = 'claimed'

                    AND (

                        lease_expires_at IS NULL

                        OR lease_expires_at <= ?

                    )

                )

            )

            ORDER BY created_at ASC

            LIMIT 1

        """, (

            device_id,
            now,
            now

        ))

        record = cursor.fetchone()

        if record is None:

            connection.commit()

            return None

        command = dict(record)

        # Calculate lease expiration
        current_time = datetime.fromisoformat(now)

        command_expiration = datetime.fromisoformat(
            command["expires_at"]
        )

        lease_expiration = min(

            current_time + timedelta(seconds=lease_seconds),

            command_expiration

        ).isoformat()

        # Assign new claim token and lease
        connection.execute("""

            UPDATE commands

            SET

                status = 'claimed',

                claimed_at = ?,

                claim_token = ?,

                lease_expires_at = ?,

                attempts = attempts + 1

            WHERE command_id = ?

        """, (

            now,
            claim_token,
            lease_expiration,
            command["command_id"]

        ))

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


# ===================================
# 8. RENEW COMMAND LEASE
# ===================================

def renew_command_lease(

    command_id,
    device_id,
    claim_token,
    now,
    new_lease_expires_at

):

    connection = get_connection()

    try:

        cursor = connection.execute("""

            UPDATE commands

            SET lease_expires_at =

                CASE

                    WHEN expires_at < ?

                    THEN expires_at

                    ELSE ?

                END

            WHERE command_id = ?

            AND device_id = ?

            AND status = 'claimed'

            AND claim_token = ?

            AND lease_expires_at > ?

            AND expires_at > ?

        """, (

            new_lease_expires_at,
            new_lease_expires_at,
            command_id,
            device_id,
            claim_token,
            now,
            now

        ))

        connection.commit()

        return cursor.rowcount > 0

    finally:

        connection.close()


# ===================================
# 9. ACKNOWLEDGE COMMAND
# ===================================

def acknowledge_command(

    command_id,
    device_id,
    claim_token,
    status,
    result_message,
    acknowledged_at

):

    connection = get_connection()

    try:

        cursor = connection.execute("""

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

        """, (

            status,
            acknowledged_at,
            result_message,
            command_id,
            device_id,
            claim_token,
            acknowledged_at,
            acknowledged_at

        ))

        connection.commit()

        return cursor.rowcount > 0

    finally:

        connection.close()


# ===================================
# 10. GET COMMAND HISTORY
# ===================================

def get_recent_commands(limit=10):

    connection = get_connection()

    try:

        cursor = connection.execute("""

            SELECT

                command_id,
                device_id,
                command_type,
                parameters_json,
                status,
                created_at,
                expires_at,
                claimed_at,
                lease_expires_at,
                acknowledged_at,
                result_message,
                attempts

            FROM commands

            ORDER BY created_at DESC

            LIMIT ?

        """, (limit,))

        records = cursor.fetchall()

        return [dict(record) for record in records]

    finally:

        connection.close()
