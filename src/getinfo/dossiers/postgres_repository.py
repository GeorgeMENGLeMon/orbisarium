from __future__ import annotations

from typing import Any

from getinfo.dossiers.repository import SQLDossierRepository


class PostgresDossierRepository(SQLDossierRepository):
    def __init__(self, connection: Any) -> None:
        super().__init__(connection, dialect="postgres")
