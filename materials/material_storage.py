"""SQLite adapter for the catalogue examples. The host application supplies account identities."""
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB = Path(os.getenv("LUIS_MATERIAL_DB", "materials.sqlite3"))
SCHEMA = "CREATE TABLE IF NOT EXISTS accounts(id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE)"


class Fault(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message
        super().__init__(code)


def conn():
    connection = sqlite3.connect(DB, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


def stamp(epoch=None):
    value = datetime.now(timezone.utc) if epoch is None else datetime.fromtimestamp(epoch, timezone.utc)
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")
