from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, Any

from getinfo.sources.models import CoverageReport, Source, SourceCandidate

if TYPE_CHECKING:
    from getinfo.sources.registry import SourceUniverseService


class SourceManager:
    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        governed_universe: "SourceUniverseService | None" = None,
    ) -> None:
        self.conn = conn
        self.conn.row_factory = sqlite3.Row
        self.governed_universe = governed_universe

    def list_enabled_sources(
        self,
        *,
        status: tuple[str, ...] = ("active", "probation"),
    ) -> list[dict[str, Any]]:
        placeholders = ",".join("?" for _ in status)
        rows = self.conn.execute(
            f"SELECT * FROM sources WHERE status IN ({placeholders}) ORDER BY tier, id",
            status,
        ).fetchall()
        return [dict(row) for row in rows]

    def get_sources_for_branch(self, branch: str) -> list[dict[str, Any]]:
        rows = self.list_enabled_sources()
        return [row for row in rows if branch in row.get("raw_json", "")]

    def get_person_channels(self, person_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM person_channels WHERE parent_person_id = ? ORDER BY platform, id",
            (person_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def promote_source(self, source_id: str, note: str) -> None:
        if not note.strip():
            raise ValueError("promotion note is required")
        self.conn.execute("UPDATE sources SET status = 'active' WHERE id = ?", (source_id,))
        self.conn.commit()

    def admit_candidate(self, candidate: SourceCandidate) -> Source:
        if self.governed_universe is None:
            raise RuntimeError("governed source universe is not configured")
        return self.governed_universe.admit(candidate)

    def evaluate_candidate(self, candidate: SourceCandidate):
        if self.governed_universe is None:
            raise RuntimeError("governed source universe is not configured")
        return self.governed_universe.evaluate(candidate)

    def list_governed_sources(
        self,
        *,
        status: tuple[str, ...] = (
            "high_trust_active",
            "specialist_active",
        ),
    ) -> list[Source]:
        if self.governed_universe is None:
            return []
        allowed = set(status)
        return [
            source
            for source in self.governed_universe.registry.list_sources()
            if source.lifecycle_status in allowed
        ]

    def governed_coverage(self) -> CoverageReport:
        if self.governed_universe is None:
            raise RuntimeError("governed source universe is not configured")
        return self.governed_universe.coverage()
