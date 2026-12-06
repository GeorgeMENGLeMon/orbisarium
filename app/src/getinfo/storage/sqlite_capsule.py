from __future__ import annotations

import sqlite3
from pathlib import Path

from getinfo.storage.migration_runner import apply_migrations


SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def init_sqlite(path: str | Path) -> Path:
    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        apply_migrations(conn)
    return db_path


def connect(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn
