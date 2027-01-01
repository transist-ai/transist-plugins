"""Disposable SQLite state for the device showcase."""

from __future__ import annotations

import os
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

DEVICE_ID = "device-001"
DATABASE = "device.sqlite3"
SCENARIOS = {
    "healthy": ("running", True),
    "failed": ("failed", True),
    "probe-down": ("failed", False),
}
SCHEMA_VERSION = 1
TABLE_SQL = (
    "CREATE TABLE device (device_id TEXT NOT NULL PRIMARY KEY, "
    "service_state TEXT NOT NULL, probe_available INTEGER NOT NULL, "
    "restart_count INTEGER NOT NULL)"
)


def _check_path(path: Path) -> None:
    """Reject parent traversal and symlinks in existing path components."""
    if ".." in path.parts:
        raise ValueError("parent traversal is not allowed")
    path = Path(os.path.abspath(path))
    for component in (path, *path.parents):
        if component.is_symlink():
            raise ValueError(f"symlink is not allowed: {component}")


def _connect(directory: Path, *, writable: bool = False) -> sqlite3.Connection:
    """Open an existing regular database without creating one."""
    directory = Path(directory)
    _check_path(directory)
    if not directory.is_dir():
        raise ValueError("device directory is missing or not a directory")
    database = directory / DATABASE
    _check_path(database)
    try:
        if not stat.S_ISREG(database.stat().st_mode):
            raise ValueError("device database is not a regular file")
    except FileNotFoundError as exc:
        raise ValueError("device database is missing") from exc
    mode = "rw" if writable else "ro"
    connection = sqlite3.connect(
        f"{database.absolute().as_uri()}?mode={mode}", uri=True
    )
    try:
        if writable:
            connection.execute("BEGIN IMMEDIATE")
        _read(connection)
    except Exception:
        connection.close()
        raise
    return connection


def _read(connection: sqlite3.Connection) -> dict:
    """Validate the schema and the single device row."""
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    objects = connection.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY name"
    ).fetchall()
    expected = [
        ("table", "device", "device", TABLE_SQL),
        ("index", "sqlite_autoindex_device_1", "device", None),
    ]
    if version != SCHEMA_VERSION or objects != expected:
        raise ValueError("unknown device schema")
    rows = connection.execute(
        "SELECT device_id, service_state, probe_available, restart_count FROM device"
    ).fetchall()
    if len(rows) != 1:
        raise ValueError("expected one device")
    device_id, service, probe, count = rows[0]
    if (
        device_id != DEVICE_ID
        or service not in ("running", "failed")
        or type(probe) is not int
        or probe not in (0, 1)
        or type(count) is not int
        or count < 0
    ):
        raise ValueError("invalid device state")
    return {
        "device_id": device_id,
        "service_state": service,
        "probe_available": bool(probe),
        "restart_count": count,
    }


def _initialize(database: Path, service: str, probe: bool) -> None:
    """Initialize a new database."""
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        connection.execute(TABLE_SQL)
        connection.execute(
            "INSERT INTO device VALUES (?, ?, ?, ?)",
            (DEVICE_ID, service, int(probe), 0),
        )


def create(directory: Path, scenario: str) -> None:
    """Create a new device directory for a named scenario."""
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario: {scenario}")
    directory = Path(directory)
    _check_path(directory)
    directory.mkdir()
    database = directory / DATABASE
    try:
        _initialize(database, *SCENARIOS[scenario])
    except Exception:
        database.unlink(missing_ok=True)
        directory.rmdir()
        raise


def read_state(directory: Path) -> dict:
    """Read and validate the existing device state without changing it."""
    with closing(_connect(directory)) as connection:
        return _read(connection)


def restore_probe(directory: Path) -> None:
    """Make the probe available without changing other device state."""
    with closing(_connect(directory, writable=True)) as connection, connection:
        connection.execute("UPDATE device SET probe_available = 1")


def restart_service(directory: Path) -> dict[str, bool | int]:
    """Restart a failed service once and return the committed restart count."""
    with closing(_connect(directory, writable=True)) as connection, connection:
        state = _read(connection)
        count = state["restart_count"]
        if state["service_state"] == "running":
            return {"changed": False, "restart_count": count}
        count += 1
        connection.execute(
            "UPDATE device SET service_state = 'running', restart_count = ?", (count,)
        )
        return {"changed": True, "restart_count": count}
