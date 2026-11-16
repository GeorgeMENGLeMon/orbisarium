from __future__ import annotations

import copy
import json
from contextlib import contextmanager, nullcontext
from typing import Any

from getinfo.dossiers.models import DossierStatus, ResearchDossier
from getinfo.dossiers.sqlite_repository import SQLiteDossierRepository


class Journal:
    """Bounded append-only adapter over existing Dossier events, not a new ontology."""

    def __init__(self, connection, dataset: str, clock, *, read_only=False):
        if dataset not in {"grounded", "synthetic"}:
            raise ValueError("explicit dataset class required")
        self.connection = connection
        self.repository = SQLiteDossierRepository(connection)
        self.dataset, self.clock = dataset, clock
        self.read_only = read_only
        self.id = "read_slice_journal_" + dataset
        with nullcontext() if read_only else self.atomic():
            other = self.repository.get_by_slug("read_slice_journal_" + ("grounded" if dataset == "synthetic" else "synthetic"))
            if other:
                raise ValueError("grounded and synthetic require a separate database")
            existing = self.repository.get_by_slug(self.id)
            if existing:
                if existing.raw.get("datasetClass") != dataset:
                    raise ValueError("journal dataset mismatch")
            elif not read_only:
                now = clock()
                self.repository.create(ResearchDossier(
                    self.id, self.id, "Local read-slice journal: " + dataset,
                    "Infrastructure journal only; not a research-thread ownership relation",
                    DossierStatus.CANDIDATE, "prototype", "p2", "private", None, 1, now, now,
                    {"datasetClass": dataset, "purpose": "read_adapter_journal"},
                ))

    @contextmanager
    def atomic(self):
        self.connection.execute("SAVEPOINT read_slice")
        try:
            yield
            self.connection.execute("RELEASE SAVEPOINT read_slice")
        except Exception:
            self.connection.execute("ROLLBACK TO SAVEPOINT read_slice")
            self.connection.execute("RELEASE SAVEPOINT read_slice")
            raise

    def records(self, kind: str) -> list[dict[str, Any]]:
        rows = self.connection.execute(
            "SELECT payload_json FROM dossier_events WHERE dossier_id=? AND event_type=? ORDER BY sequence_no",
            (self.id, "read_slice." + kind),
        )
        return [json.loads(row[0])["record"] for row in rows]

    def get(self, kind: str, key: str):
        row = self.connection.execute(
            "SELECT payload_json FROM dossier_events WHERE dossier_id=? AND event_type=? "
            "AND json_extract(payload_json,'$.key')=? ORDER BY sequence_no LIMIT 1",
            (self.id, "read_slice." + kind, key),
        ).fetchone()
        return json.loads(row[0])["record"] if row else None

    def append(self, kind: str, key: str, value: dict):
        if self.read_only:
            raise PermissionError("read-only journal")
        with self.atomic():
            old = self.get(kind, key)
            if old is not None:
                if old != value:
                    raise ValueError("immutable record conflict: " + key)
                return old
            origin = value.get("origin")
            if origin is not None and (origin == "synthetic_contract_case") != (self.dataset == "synthetic"):
                raise ValueError("record dataset mismatch")
            self.repository.append_event(
                self.id, event_type="read_slice." + kind, actor_type="system",
                actor_id="local_read_slice", payload={"datasetClass": self.dataset,
                                                      "key": key, "record": value},
            )
        return copy.deepcopy(value)
