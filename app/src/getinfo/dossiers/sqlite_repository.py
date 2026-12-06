from __future__ import annotations

import sqlite3

from getinfo.dossiers.repository import SQLDossierRepository


class SQLiteDossierRepository(SQLDossierRepository):
    def __init__(self, connection: sqlite3.Connection) -> None:
        connection.execute("PRAGMA foreign_keys = ON")
        super().__init__(connection, dialect="sqlite")
