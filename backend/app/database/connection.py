"""SQLite connection management with WAL mode and non-blocking async helpers."""

from __future__ import annotations

import asyncio
from pathlib import Path
import sqlite3
from typing import Any, Callable, TypeVar

from app import config

T = TypeVar("T")

DATABASE_DIR: Path = config.STORAGE_DIR
DATABASE_PATH: Path = config.DATABASE_PATH


def get_database_path(db_path: str | Path | None = None) -> Path:
    """Resolve the active SQLite file path and ensure its parent directory exists."""
    path = Path(db_path) if db_path is not None else config.DATABASE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def get_connection(db_path: str | Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection configured for concurrent WAL access."""
    resolved = get_database_path(db_path)
    connection = sqlite3.connect(
        str(resolved),
        timeout=10.0,
        check_same_thread=False,
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL;")
    connection.execute("PRAGMA synchronous=NORMAL;")
    connection.execute("PRAGMA busy_timeout=10000;")
    connection.execute("PRAGMA foreign_keys=ON;")
    return connection


async def run_db(fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Execute a synchronous SQLite helper off the asyncio event loop."""
    return await asyncio.to_thread(fn, *args, **kwargs)
