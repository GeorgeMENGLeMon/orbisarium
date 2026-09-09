from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import asdict
from typing import Any, Iterator, Protocol, Sequence

from getinfo.dossiers.models import (
    DossierAction,
    DossierClaim,
    DossierEvent,
    DossierEvidence,
    DossierForecast,
    DossierHypothesis,
    DossierQuestion,
    DossierSnapshot,
    DossierStatus,
    ResearchDossier,
)
from getinfo.dossiers.source_identity import (
    CanonicalSourceIdentity,
    load_canonical_source_identity,
)
from getinfo.utils import utc_now


class DossierRepositoryError(RuntimeError):
    pass


class DossierNotFound(DossierRepositoryError):
    pass


class ConcurrentDossierUpdate(DossierRepositoryError):
    pass


class DossierSnapshotConflict(DossierRepositoryError):
    pass


class DossierRepository(Protocol):
    @staticmethod
    def legacy_dossier_id(legacy_type: str, legacy_id: str) -> str: ...

    def create(self, dossier: ResearchDossier) -> ResearchDossier: ...

    def get(self, dossier_id: str) -> ResearchDossier: ...

    def get_by_slug(self, slug: str) -> ResearchDossier | None: ...

    def get_by_legacy_ref(
        self,
        legacy_type: str,
        legacy_id: str,
    ) -> ResearchDossier | None: ...

    def update(
        self,
        dossier: ResearchDossier,
        *,
        expected_version: int,
    ) -> ResearchDossier: ...

    def append_event(
        self,
        dossier_id: str,
        *,
        event_type: str,
        actor_type: str,
        actor_id: str | None,
        payload: dict[str, Any],
    ) -> DossierEvent: ...

    def list_events(self, dossier_id: str) -> list[DossierEvent]: ...

    def get_evidence_by_key(
        self,
        dossier_id: str,
        evidence_id: str,
        relation_type: str,
    ) -> DossierEvidence | None: ...

    def add_evidence(self, evidence: DossierEvidence) -> DossierEvidence: ...

    def add_evidence_batch(self, evidence: Sequence[DossierEvidence]) -> int: ...

    def add_question(self, question: DossierQuestion) -> DossierQuestion: ...

    def add_claim(self, claim: DossierClaim) -> DossierClaim: ...

    def add_hypothesis(
        self,
        hypothesis: DossierHypothesis,
    ) -> DossierHypothesis: ...

    def add_forecast(self, forecast: DossierForecast) -> DossierForecast: ...

    def add_action(self, action: DossierAction) -> DossierAction: ...

    def list_evidence(self, dossier_id: str) -> list[DossierEvidence]: ...

    def list_questions(self, dossier_id: str) -> list[DossierQuestion]: ...

    def list_claims(self, dossier_id: str) -> list[DossierClaim]: ...

    def list_hypotheses(self, dossier_id: str) -> list[DossierHypothesis]: ...

    def list_forecasts(self, dossier_id: str) -> list[DossierForecast]: ...

    def list_actions(self, dossier_id: str) -> list[DossierAction]: ...

    def count_dossiers(self) -> int: ...

    def count_evidence(self, dossier_id: str) -> int: ...

    def count_hypotheses(self, dossier_id: str) -> int: ...

    def count_forecasts(self, dossier_id: str) -> int: ...

    def count_actions(self, dossier_id: str) -> int: ...

    def count_outputs(self, dossier_id: str) -> int: ...

    def migration_inventory(self) -> dict[str, int]: ...

    def migration_state_sha256(self) -> str: ...

    def store_snapshot(self, snapshot: DossierSnapshot) -> DossierSnapshot: ...

    def latest_snapshot(self, dossier_id: str) -> DossierSnapshot | None: ...

    def freeze_evidence_for_snapshot(
        self,
        evidence: Sequence[DossierEvidence],
    ) -> list[dict[str, Any]]: ...

    def canonical_source_identity_for_document(
        self,
        document_id: str,
        *,
        executor: Any | None = None,
    ) -> CanonicalSourceIdentity | None: ...


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _loads(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    try:
        return json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return default


def _row_dict(cursor: Any, row: Sequence[Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [str(item[0]) for item in cursor.description or ()]
    return dict(zip(columns, row, strict=False))


class SQLDossierRepository:
    """Small DB-API repository shared by SQLite and psycopg adapters."""

    def __init__(self, connection: Any, *, dialect: str) -> None:
        self.connection = connection
        self.dialect = dialect

    @staticmethod
    def legacy_dossier_id(legacy_type: str, legacy_id: str) -> str:
        digest = hashlib.sha256(
            f"{legacy_type}\0{legacy_id}".encode("utf-8")
        ).hexdigest()[:32]
        return f"dossier_legacy_{digest}"

    def _sql(self, statement: str) -> str:
        return statement if self.dialect == "sqlite" else statement.replace("?", "%s")

    @contextmanager
    def _transaction(self) -> Iterator[Any]:
        if self.dialect == "sqlite":
            started = not self.connection.in_transaction
            if started:
                self.connection.execute("BEGIN IMMEDIATE")
            try:
                yield self.connection
                if started:
                    self.connection.commit()
            except Exception:
                if started and self.connection.in_transaction:
                    self.connection.rollback()
                raise
            return
        with self.connection.transaction():
            with self.connection.cursor() as cursor:
                yield cursor

    def _read_one(
        self,
        statement: str,
        params: Sequence[Any] = (),
    ) -> dict[str, Any] | None:
        if self.dialect == "sqlite":
            cursor = self.connection.execute(self._sql(statement), tuple(params))
            return _row_dict(cursor, cursor.fetchone())
        with self._transaction() as cursor:
            cursor.execute(self._sql(statement), tuple(params))
            return _row_dict(cursor, cursor.fetchone())

    def _read_all(
        self,
        statement: str,
        params: Sequence[Any] = (),
    ) -> list[dict[str, Any]]:
        if self.dialect == "sqlite":
            cursor = self.connection.execute(self._sql(statement), tuple(params))
            return [
                row
                for raw in cursor.fetchall()
                if (row := _row_dict(cursor, raw)) is not None
            ]
        with self._transaction() as cursor:
            cursor.execute(self._sql(statement), tuple(params))
            return [
                row
                for raw in cursor.fetchall()
                if (row := _row_dict(cursor, raw)) is not None
            ]

    @staticmethod
    def _source_family(raw: dict[str, Any]) -> str:
        candidates: list[Any] = [raw.get("source_family"), raw.get("family_id")]
        for key in ("provenance", "source_universe", "candidate_raw", "_import_metadata"):
            nested = raw.get(key)
            if isinstance(nested, dict):
                candidates.extend((nested.get("source_family"), nested.get("family_id")))
        return next(
            (str(value).strip() for value in candidates if str(value or "").strip()),
            "",
        )

    def freeze_evidence_for_snapshot(
        self,
        evidence: Sequence[DossierEvidence],
    ) -> list[dict[str, Any]]:
        """Freeze source metrics and hashes without copying source text into a snapshot."""

        frozen: list[dict[str, Any]] = []
        for item in evidence:
            row = asdict(item)
            document_id = str(item.source_document_id or "")
            if not document_id:
                frozen.append(row)
                continue
            document = self._read_one(
                """
                SELECT id, source_url, source_type, privacy_scope, raw_json
                FROM source_documents
                WHERE id=?
                """,
                (document_id,),
            )
            if document is None:
                frozen.append(row)
                continue
            params: list[Any] = [document_id]
            chunk_filter = ""
            if item.document_chunk_id:
                chunk_filter = " AND id=?"
                params.append(item.document_chunk_id)
            chunks = self._read_all(
                f"""
                SELECT id, chunk_index, text
                FROM document_chunks
                WHERE document_id=?{chunk_filter}
                ORDER BY chunk_index ASC, id ASC
                """,
                params,
            )
            chunk_fingerprints = [
                {
                    "id": str(chunk.get("id") or ""),
                    "sha256": hashlib.sha256(
                        str(chunk.get("text") or "").encode("utf-8")
                    ).hexdigest(),
                }
                for chunk in chunks
            ]
            document_raw = _loads(document.get("raw_json"), {})
            item_raw = dict(row.get("raw") or {})
            item_raw["snapshot_source"] = {
                "document_id": document_id,
                "document_chunk_id": str(item.document_chunk_id or ""),
                "source_url": str(document.get("source_url") or ""),
                "source_type": str(document.get("source_type") or ""),
                "privacy_scope": str(document.get("privacy_scope") or ""),
                "source_family": self._source_family(document_raw),
                "full_text_char_count": sum(
                    len(str(chunk.get("text") or "").strip()) for chunk in chunks
                ),
                "chunk_count": len(chunks),
                "chunk_fingerprints": chunk_fingerprints,
                "content_sha256": hashlib.sha256(
                    _json(chunk_fingerprints).encode("utf-8")
                ).hexdigest(),
            }
            canonical_identity = self.canonical_source_identity_for_document(
                document_id
            )
            if canonical_identity is not None:
                item_raw["snapshot_source"]["canonical_identity"] = (
                    canonical_identity.as_snapshot_dict()
                )
            row["raw"] = item_raw
            frozen.append(row)
        return frozen

    def canonical_source_identity_for_document(
        self,
        document_id: str,
        *,
        executor: Any | None = None,
    ) -> CanonicalSourceIdentity | None:
        if executor is None:
            reader: Any = self
        else:
            repository = self

            class ExecutorReader:
                def _read_one(
                    self,
                    statement: str,
                    params: tuple[Any, ...] = (),
                ) -> dict[str, Any] | None:
                    cursor = executor.execute(
                        repository._sql(statement),
                        tuple(params),
                    )
                    return _row_dict(cursor, cursor.fetchone())

            reader = ExecutorReader()
        return load_canonical_source_identity(reader, document_id=document_id)

    @staticmethod
    def _dossier(row: dict[str, Any]) -> ResearchDossier:
        return ResearchDossier(
            id=str(row["id"]),
            slug=str(row["slug"]),
            title=str(row["title"]),
            thesis=str(row["thesis"]),
            status=DossierStatus(str(row["status"])),
            maturity=str(row["maturity"]),
            priority=str(row["priority"]),
            privacy_scope=str(row["privacy_scope"]),
            primary_topic_id=(
                str(row["primary_topic_id"])
                if row.get("primary_topic_id") is not None
                else None
            ),
            version=int(row["version"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            raw=_loads(row.get("raw_json"), {}),
        )

    @staticmethod
    def _evidence(row: dict[str, Any]) -> DossierEvidence:
        return DossierEvidence(
            id=str(row["id"]),
            dossier_id=str(row["dossier_id"]),
            evidence_id=str(row["evidence_id"]),
            evidence_type=str(row["evidence_type"]),
            ref_type=str(row["ref_type"]),
            ref_id=str(row["ref_id"]),
            source_document_id=(
                str(row["source_document_id"])
                if row.get("source_document_id") is not None
                else None
            ),
            document_chunk_id=(
                str(row["document_chunk_id"])
                if row.get("document_chunk_id") is not None
                else None
            ),
            relation_type=str(row["relation_type"]),
            claim_type=str(row["claim_type"]),
            confidence=float(row["confidence"]),
            privacy_scope=str(row["privacy_scope"]),
            position=int(row["position"]),
            added_at=str(row["added_at"]),
            raw=_loads(row.get("raw_json"), {}),
        )

    @staticmethod
    def _question(row: dict[str, Any]) -> DossierQuestion:
        return DossierQuestion(
            id=str(row["id"]),
            dossier_id=str(row["dossier_id"]),
            parent_question_id=(
                str(row["parent_question_id"])
                if row.get("parent_question_id") is not None
                else None
            ),
            question_text=str(row["question_text"]),
            status=str(row["status"]),
            priority=str(row["priority"]),
            depth=int(row["depth"]),
            answer_summary=(
                str(row["answer_summary"])
                if row.get("answer_summary") is not None
                else None
            ),
            evidence_ids=tuple(_loads(row.get("evidence_ids_json"), [])),
            version=int(row["version"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            raw=_loads(row.get("raw_json"), {}),
        )

    @staticmethod
    def _claim(row: dict[str, Any]) -> DossierClaim:
        return DossierClaim(
            id=str(row["id"]),
            dossier_id=str(row["dossier_id"]),
            question_id=(
                str(row["question_id"])
                if row.get("question_id") is not None
                else None
            ),
            statement=str(row["statement"]),
            claim_type=str(row["claim_type"]),
            status=str(row["status"]),
            confidence=float(row["confidence"]),
            evidence_ids=tuple(_loads(row.get("evidence_ids_json"), [])),
            contradiction_ids=tuple(
                _loads(row.get("contradiction_ids_json"), [])
            ),
            version=int(row["version"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            raw=_loads(row.get("raw_json"), {}),
        )

    @staticmethod
    def _hypothesis(row: dict[str, Any]) -> DossierHypothesis:
        return DossierHypothesis(
            id=str(row["id"]),
            dossier_id=str(row["dossier_id"]),
            question_id=(
                str(row["question_id"])
                if row.get("question_id") is not None
                else None
            ),
            title=str(row["title"]),
            statement=str(row["statement"]),
            status=str(row["status"]),
            confidence=float(row["confidence"]),
            falsification_criteria=str(row["falsification_criteria"]),
            evidence_ids=tuple(_loads(row.get("evidence_ids_json"), [])),
            version=int(row["version"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            raw=_loads(row.get("raw_json"), {}),
        )

    @staticmethod
    def _forecast(row: dict[str, Any]) -> DossierForecast:
        return DossierForecast(
            id=str(row["id"]),
            dossier_id=str(row["dossier_id"]),
            hypothesis_id=(
                str(row["hypothesis_id"])
                if row.get("hypothesis_id") is not None
                else None
            ),
            title=str(row["title"]),
            forecast_text=str(row["forecast_text"]),
            horizon=str(row["horizon"]),
            status=str(row["status"]),
            confidence=float(row["confidence"]),
            trigger_conditions=tuple(
                _loads(row.get("trigger_conditions_json"), [])
            ),
            disconfirming_conditions=tuple(
                _loads(row.get("disconfirming_conditions_json"), [])
            ),
            evidence_ids=tuple(_loads(row.get("evidence_ids_json"), [])),
            version=int(row["version"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            raw=_loads(row.get("raw_json"), {}),
        )

    @staticmethod
    def _action(row: dict[str, Any]) -> DossierAction:
        return DossierAction(
            id=str(row["id"]),
            dossier_id=str(row["dossier_id"]),
            action_type=str(row["action_type"]),
            status=str(row["status"]),
            priority=str(row["priority"]),
            objective=str(row["objective"]),
            target_ref_type=(
                str(row["target_ref_type"])
                if row.get("target_ref_type") is not None
                else None
            ),
            target_ref_id=(
                str(row["target_ref_id"])
                if row.get("target_ref_id") is not None
                else None
            ),
            assigned_agent_id=(
                str(row["assigned_agent_id"])
                if row.get("assigned_agent_id") is not None
                else None
            ),
            privacy_scope=str(row["privacy_scope"]),
            success_criteria=tuple(
                _loads(row.get("success_criteria_json"), [])
            ),
            due_at=str(row["due_at"]) if row.get("due_at") is not None else None,
            version=int(row["version"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            raw=_loads(row.get("raw_json"), {}),
        )

    @staticmethod
    def _event(row: dict[str, Any]) -> DossierEvent:
        return DossierEvent(
            id=str(row["id"]),
            dossier_id=str(row["dossier_id"]),
            sequence_no=int(row["sequence_no"]),
            event_type=str(row["event_type"]),
            actor_type=str(row["actor_type"]),
            actor_id=str(row["actor_id"]) if row.get("actor_id") is not None else None,
            payload=_loads(row.get("payload_json"), {}),
            created_at=str(row["created_at"]),
        )

    @staticmethod
    def _snapshot(row: dict[str, Any]) -> DossierSnapshot:
        return DossierSnapshot(
            id=str(row["id"]),
            dossier_id=str(row["dossier_id"]),
            dossier_version=int(row["dossier_version"]),
            event_sequence_no=int(row["event_sequence_no"]),
            snapshot=_loads(row.get("snapshot_json"), {}),
            content_sha256=str(row["content_sha256"]),
            created_at=str(row["created_at"]),
        )

    def _require_dossier(self, executor: Any, dossier_id: str, *, lock: bool) -> None:
        suffix = " FOR UPDATE" if lock and self.dialect == "postgres" else ""
        cursor = executor.execute(
            self._sql(f"SELECT id FROM research_dossiers WHERE id = ?{suffix}"),
            (dossier_id,),
        )
        if cursor.fetchone() is None:
            raise DossierNotFound(dossier_id)

    def _touch(self, executor: Any, dossier_id: str, timestamp: str) -> None:
        executor.execute(
            self._sql(
                """
                UPDATE research_dossiers
                SET version = version + 1, updated_at = ?
                WHERE id = ?
                """
            ),
            (timestamp, dossier_id),
        )

    def create(self, dossier: ResearchDossier) -> ResearchDossier:
        with self._transaction() as executor:
            executor.execute(
                self._sql(
                    """
                    INSERT INTO research_dossiers
                      (id, slug, title, thesis, status, maturity, priority, privacy_scope,
                       primary_topic_id, version, created_at, updated_at, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """
                ),
                (
                    dossier.id,
                    dossier.slug,
                    dossier.title,
                    dossier.thesis,
                    dossier.status.value,
                    dossier.maturity,
                    dossier.priority,
                    dossier.privacy_scope,
                    dossier.primary_topic_id,
                    dossier.version,
                    dossier.created_at,
                    dossier.updated_at,
                    _json(dossier.raw),
                ),
            )
        return self.get(dossier.id)

    def get(self, dossier_id: str) -> ResearchDossier:
        row = self._read_one(
            "SELECT * FROM research_dossiers WHERE id = ?",
            (dossier_id,),
        )
        if row is None:
            raise DossierNotFound(dossier_id)
        return self._dossier(row)

    def get_by_slug(self, slug: str) -> ResearchDossier | None:
        row = self._read_one(
            "SELECT * FROM research_dossiers WHERE slug = ?",
            (slug,),
        )
        return self._dossier(row) if row is not None else None

    def get_by_legacy_ref(
        self,
        legacy_type: str,
        legacy_id: str,
    ) -> ResearchDossier | None:
        row = self._read_one(
            "SELECT * FROM research_dossiers WHERE id = ?",
            (self.legacy_dossier_id(legacy_type, legacy_id),),
        )
        return self._dossier(row) if row is not None else None

    def update(
        self,
        dossier: ResearchDossier,
        *,
        expected_version: int,
    ) -> ResearchDossier:
        with self._transaction() as executor:
            lock_suffix = " FOR UPDATE" if self.dialect == "postgres" else ""
            version_cursor = executor.execute(
                self._sql(
                    f"SELECT version FROM research_dossiers WHERE id = ?{lock_suffix}"
                ),
                (dossier.id,),
            )
            version_row = version_cursor.fetchone()
            if version_row is None:
                raise DossierNotFound(dossier.id)
            current_version = int(version_row[0])
            if current_version != expected_version:
                raise ConcurrentDossierUpdate(
                    f"dossier {dossier.id} has version {current_version}, "
                    f"not {expected_version}"
                )
            if dossier.version != expected_version + 1:
                raise ValueError(
                    "updated dossier version must equal expected_version + 1"
                )
            cursor = executor.execute(
                self._sql(
                    """
                    UPDATE research_dossiers
                    SET slug = ?, title = ?, thesis = ?, status = ?, maturity = ?,
                        priority = ?, privacy_scope = ?, primary_topic_id = ?,
                        version = ?, updated_at = ?, raw_json = ?
                    WHERE id = ? AND version = ?
                    """
                ),
                (
                    dossier.slug,
                    dossier.title,
                    dossier.thesis,
                    dossier.status.value,
                    dossier.maturity,
                    dossier.priority,
                    dossier.privacy_scope,
                    dossier.primary_topic_id,
                    dossier.version,
                    dossier.updated_at,
                    _json(dossier.raw),
                    dossier.id,
                    expected_version,
                ),
            )
            if int(cursor.rowcount or 0) != 1:
                raise ConcurrentDossierUpdate(
                    f"dossier {dossier.id} no longer has version {expected_version}"
                )
        return self.get(dossier.id)

    def append_event(
        self,
        dossier_id: str,
        *,
        event_type: str,
        actor_type: str,
        actor_id: str | None,
        payload: dict[str, Any],
    ) -> DossierEvent:
        created_at = utc_now()
        event_id = f"dossier_event_{uuid.uuid4().hex}"
        with self._transaction() as executor:
            self._require_dossier(executor, dossier_id, lock=True)
            cursor = executor.execute(
                self._sql(
                    "SELECT COALESCE(MAX(sequence_no), 0) FROM dossier_events WHERE dossier_id = ?"
                ),
                (dossier_id,),
            )
            sequence_no = int(cursor.fetchone()[0]) + 1
            executor.execute(
                self._sql(
                    """
                    INSERT INTO dossier_events
                      (id, dossier_id, sequence_no, event_type, actor_type, actor_id,
                       payload_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """
                ),
                (
                    event_id,
                    dossier_id,
                    sequence_no,
                    event_type,
                    actor_type,
                    actor_id,
                    _json(payload),
                    created_at,
                ),
            )
        return DossierEvent(
            id=event_id,
            dossier_id=dossier_id,
            sequence_no=sequence_no,
            event_type=event_type,
            actor_type=actor_type,
            actor_id=actor_id,
            payload=payload,
            created_at=created_at,
        )

    def list_events(self, dossier_id: str) -> list[DossierEvent]:
        return [
            self._event(row)
            for row in self._read_all(
                "SELECT * FROM dossier_events WHERE dossier_id = ? ORDER BY sequence_no",
                (dossier_id,),
            )
        ]

    def get_evidence_by_key(
        self,
        dossier_id: str,
        evidence_id: str,
        relation_type: str,
    ) -> DossierEvidence | None:
        row = self._read_one(
            """
            SELECT * FROM dossier_evidence
            WHERE dossier_id = ? AND evidence_id = ? AND relation_type = ?
            """,
            (dossier_id, evidence_id, relation_type),
        )
        return self._evidence(row) if row is not None else None

    def add_evidence(self, evidence: DossierEvidence) -> DossierEvidence:
        with self._transaction() as executor:
            self._require_dossier(executor, evidence.dossier_id, lock=True)
            cursor = executor.execute(
                self._sql(
                    """
                    INSERT INTO dossier_evidence
                      (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
                       source_document_id, document_chunk_id, relation_type, claim_type,
                       confidence, privacy_scope, position, added_at, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(dossier_id, evidence_id, relation_type) DO NOTHING
                    """
                ),
                (
                    evidence.id,
                    evidence.dossier_id,
                    evidence.evidence_id,
                    evidence.evidence_type,
                    evidence.ref_type,
                    evidence.ref_id,
                    evidence.source_document_id,
                    evidence.document_chunk_id,
                    evidence.relation_type,
                    evidence.claim_type,
                    evidence.confidence,
                    evidence.privacy_scope,
                    evidence.position,
                    evidence.added_at,
                    _json(evidence.raw),
                ),
            )
            if int(cursor.rowcount or 0) == 1:
                self._touch(executor, evidence.dossier_id, evidence.added_at)
        stored = self.get_evidence_by_key(
            evidence.dossier_id,
            evidence.evidence_id,
            evidence.relation_type,
        )
        if stored is None:
            raise DossierRepositoryError("evidence insert did not produce a row")
        return stored

    def add_evidence_batch(self, evidence: Sequence[DossierEvidence]) -> int:
        items = list(evidence)
        if not items:
            return 0
        dossier_ids = {item.dossier_id for item in items}
        if len(dossier_ids) != 1:
            raise ValueError("batch evidence must belong to one dossier")
        dossier_id = items[0].dossier_id
        with self._transaction() as executor:
            self._require_dossier(executor, dossier_id, lock=True)
            cursor = executor.execute(
                self._sql("SELECT COUNT(*) FROM dossier_evidence WHERE dossier_id = ?"),
                (dossier_id,),
            )
            before_count = int(cursor.fetchone()[0])
            executor.executemany(
                self._sql(
                    """
                    INSERT INTO dossier_evidence
                      (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
                       source_document_id, document_chunk_id, relation_type, claim_type,
                       confidence, privacy_scope, position, added_at, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(dossier_id, evidence_id, relation_type) DO NOTHING
                    """
                ),
                [
                    (
                        item.id,
                        item.dossier_id,
                        item.evidence_id,
                        item.evidence_type,
                        item.ref_type,
                        item.ref_id,
                        item.source_document_id,
                        item.document_chunk_id,
                        item.relation_type,
                        item.claim_type,
                        item.confidence,
                        item.privacy_scope,
                        item.position,
                        item.added_at,
                        _json(item.raw),
                    )
                    for item in items
                ],
            )
            cursor = executor.execute(
                self._sql("SELECT COUNT(*) FROM dossier_evidence WHERE dossier_id = ?"),
                (dossier_id,),
            )
            inserted_count = int(cursor.fetchone()[0]) - before_count
            if inserted_count:
                self._touch(
                    executor,
                    dossier_id,
                    max(item.added_at for item in items),
                )
        return inserted_count

    def add_question(self, question: DossierQuestion) -> DossierQuestion:
        with self._transaction() as executor:
            self._require_dossier(executor, question.dossier_id, lock=True)
            executor.execute(
                self._sql(
                    """
                    INSERT INTO dossier_questions
                      (id, dossier_id, parent_question_id, question_text, status, priority,
                       depth, answer_summary, evidence_ids_json, version, created_at,
                       updated_at, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """
                ),
                (
                    question.id,
                    question.dossier_id,
                    question.parent_question_id,
                    question.question_text,
                    question.status,
                    question.priority,
                    question.depth,
                    question.answer_summary,
                    _json(question.evidence_ids),
                    question.version,
                    question.created_at,
                    question.updated_at,
                    _json(question.raw),
                ),
            )
            self._touch(executor, question.dossier_id, question.updated_at)
        return next(
            item
            for item in self.list_questions(question.dossier_id)
            if item.id == question.id
        )

    def add_claim(self, claim: DossierClaim) -> DossierClaim:
        with self._transaction() as executor:
            self._require_dossier(executor, claim.dossier_id, lock=True)
            executor.execute(
                self._sql(
                    """
                    INSERT INTO dossier_claims
                      (id, dossier_id, question_id, statement, claim_type, status,
                       confidence, evidence_ids_json, contradiction_ids_json, version,
                       created_at, updated_at, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """
                ),
                (
                    claim.id,
                    claim.dossier_id,
                    claim.question_id,
                    claim.statement,
                    claim.claim_type,
                    claim.status,
                    claim.confidence,
                    _json(claim.evidence_ids),
                    _json(claim.contradiction_ids),
                    claim.version,
                    claim.created_at,
                    claim.updated_at,
                    _json(claim.raw),
                ),
            )
            self._touch(executor, claim.dossier_id, claim.updated_at)
        return next(
            item for item in self.list_claims(claim.dossier_id) if item.id == claim.id
        )

    def add_hypothesis(
        self,
        hypothesis: DossierHypothesis,
    ) -> DossierHypothesis:
        with self._transaction() as executor:
            self._require_dossier(executor, hypothesis.dossier_id, lock=True)
            cursor = executor.execute(
                self._sql(
                    """
                    INSERT INTO dossier_hypotheses
                      (id, dossier_id, question_id, title, statement, status, confidence,
                       falsification_criteria, evidence_ids_json, version, created_at,
                       updated_at, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO NOTHING
                    """
                ),
                (
                    hypothesis.id,
                    hypothesis.dossier_id,
                    hypothesis.question_id,
                    hypothesis.title,
                    hypothesis.statement,
                    hypothesis.status,
                    hypothesis.confidence,
                    hypothesis.falsification_criteria,
                    _json(hypothesis.evidence_ids),
                    hypothesis.version,
                    hypothesis.created_at,
                    hypothesis.updated_at,
                    _json(hypothesis.raw),
                ),
            )
            if int(cursor.rowcount or 0) == 1:
                self._touch(executor, hypothesis.dossier_id, hypothesis.updated_at)
        return next(
            item
            for item in self.list_hypotheses(hypothesis.dossier_id)
            if item.id == hypothesis.id
        )

    def add_forecast(self, forecast: DossierForecast) -> DossierForecast:
        with self._transaction() as executor:
            self._require_dossier(executor, forecast.dossier_id, lock=True)
            cursor = executor.execute(
                self._sql(
                    """
                    INSERT INTO dossier_forecasts
                      (id, dossier_id, hypothesis_id, title, forecast_text, horizon,
                       status, confidence, trigger_conditions_json,
                       disconfirming_conditions_json, evidence_ids_json, version,
                       created_at, updated_at, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO NOTHING
                    """
                ),
                (
                    forecast.id,
                    forecast.dossier_id,
                    forecast.hypothesis_id,
                    forecast.title,
                    forecast.forecast_text,
                    forecast.horizon,
                    forecast.status,
                    forecast.confidence,
                    _json(forecast.trigger_conditions),
                    _json(forecast.disconfirming_conditions),
                    _json(forecast.evidence_ids),
                    forecast.version,
                    forecast.created_at,
                    forecast.updated_at,
                    _json(forecast.raw),
                ),
            )
            if int(cursor.rowcount or 0) == 1:
                self._touch(executor, forecast.dossier_id, forecast.updated_at)
        return next(
            item
            for item in self.list_forecasts(forecast.dossier_id)
            if item.id == forecast.id
        )

    def add_action(self, action: DossierAction) -> DossierAction:
        with self._transaction() as executor:
            self._require_dossier(executor, action.dossier_id, lock=True)
            cursor = executor.execute(
                self._sql(
                    """
                    INSERT INTO dossier_actions
                      (id, dossier_id, action_type, status, priority, objective,
                       target_ref_type, target_ref_id, assigned_agent_id, privacy_scope,
                       success_criteria_json, due_at, version, created_at, updated_at,
                       raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO NOTHING
                    """
                ),
                (
                    action.id,
                    action.dossier_id,
                    action.action_type,
                    action.status,
                    action.priority,
                    action.objective,
                    action.target_ref_type,
                    action.target_ref_id,
                    action.assigned_agent_id,
                    action.privacy_scope,
                    _json(action.success_criteria),
                    action.due_at,
                    action.version,
                    action.created_at,
                    action.updated_at,
                    _json(action.raw),
                ),
            )
            if int(cursor.rowcount or 0) == 1:
                self._touch(executor, action.dossier_id, action.updated_at)
        return next(
            item
            for item in self.list_actions(action.dossier_id)
            if item.id == action.id
        )

    def list_evidence(self, dossier_id: str) -> list[DossierEvidence]:
        return [
            self._evidence(row)
            for row in self._read_all(
                """
                SELECT * FROM dossier_evidence
                WHERE dossier_id = ? ORDER BY position, added_at, id
                """,
                (dossier_id,),
            )
        ]

    def list_questions(self, dossier_id: str) -> list[DossierQuestion]:
        return [
            self._question(row)
            for row in self._read_all(
                """
                SELECT * FROM dossier_questions
                WHERE dossier_id = ? ORDER BY depth, priority, created_at, id
                """,
                (dossier_id,),
            )
        ]

    def list_claims(self, dossier_id: str) -> list[DossierClaim]:
        return [
            self._claim(row)
            for row in self._read_all(
                "SELECT * FROM dossier_claims WHERE dossier_id = ? ORDER BY created_at, id",
                (dossier_id,),
            )
        ]

    def list_hypotheses(self, dossier_id: str) -> list[DossierHypothesis]:
        return [
            self._hypothesis(row)
            for row in self._read_all(
                "SELECT * FROM dossier_hypotheses WHERE dossier_id = ? ORDER BY created_at, id",
                (dossier_id,),
            )
        ]

    def list_forecasts(self, dossier_id: str) -> list[DossierForecast]:
        return [
            self._forecast(row)
            for row in self._read_all(
                "SELECT * FROM dossier_forecasts WHERE dossier_id = ? ORDER BY created_at, id",
                (dossier_id,),
            )
        ]

    def list_actions(self, dossier_id: str) -> list[DossierAction]:
        return [
            self._action(row)
            for row in self._read_all(
                "SELECT * FROM dossier_actions WHERE dossier_id = ? ORDER BY created_at, id",
                (dossier_id,),
            )
        ]

    def _count(self, statement: str, params: Sequence[Any] = ()) -> int:
        row = self._read_one(statement, params)
        if row is None:
            return 0
        return int(next(iter(row.values())))

    def count_dossiers(self) -> int:
        return self._count("SELECT COUNT(*) AS count FROM research_dossiers")

    def count_evidence(self, dossier_id: str) -> int:
        return self._count(
            "SELECT COUNT(*) AS count FROM dossier_evidence WHERE dossier_id = ?",
            (dossier_id,),
        )

    def count_hypotheses(self, dossier_id: str) -> int:
        return self._count(
            "SELECT COUNT(*) AS count FROM dossier_hypotheses WHERE dossier_id = ?",
            (dossier_id,),
        )

    def count_forecasts(self, dossier_id: str) -> int:
        return self._count(
            "SELECT COUNT(*) AS count FROM dossier_forecasts WHERE dossier_id = ?",
            (dossier_id,),
        )

    def count_actions(self, dossier_id: str) -> int:
        return self._count(
            "SELECT COUNT(*) AS count FROM dossier_actions WHERE dossier_id = ?",
            (dossier_id,),
        )

    def count_outputs(self, dossier_id: str) -> int:
        return self._count(
            """
            SELECT COUNT(*) AS count FROM dossier_evidence
            WHERE dossier_id = ? AND evidence_type IN ('report_output', 'studyos_export')
            """,
            (dossier_id,),
        )

    def migration_inventory(self) -> dict[str, int]:
        tables = (
            "research_dossiers",
            "dossier_evidence",
            "dossier_questions",
            "dossier_claims",
            "dossier_hypotheses",
            "dossier_forecasts",
            "dossier_actions",
            "dossier_events",
            "dossier_snapshots",
        )
        return {
            table: self._count(f"SELECT COUNT(*) AS count FROM {table}")
            for table in tables
        }

    def migration_state_sha256(self) -> str:
        tables = tuple(self.migration_inventory())
        state = {
            table: self._read_all(f"SELECT * FROM {table} ORDER BY id")
            for table in tables
        }
        payload = _json(state).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def store_snapshot(self, snapshot: DossierSnapshot) -> DossierSnapshot:
        existing = self._read_one(
            """
            SELECT * FROM dossier_snapshots
            WHERE dossier_id = ? AND dossier_version = ?
            """,
            (snapshot.dossier_id, snapshot.dossier_version),
        )
        if existing is not None:
            stored = self._snapshot(existing)
            if stored.content_sha256 != snapshot.content_sha256:
                raise DossierSnapshotConflict(
                    f"dossier {snapshot.dossier_id} version "
                    f"{snapshot.dossier_version} already has another snapshot"
                )
            return stored
        with self._transaction() as executor:
            self._require_dossier(executor, snapshot.dossier_id, lock=True)
            executor.execute(
                self._sql(
                    """
                    INSERT INTO dossier_snapshots
                      (id, dossier_id, dossier_version, event_sequence_no, snapshot_json,
                       content_sha256, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """
                ),
                (
                    snapshot.id,
                    snapshot.dossier_id,
                    snapshot.dossier_version,
                    snapshot.event_sequence_no,
                    _json(snapshot.snapshot),
                    snapshot.content_sha256,
                    snapshot.created_at,
                ),
            )
        return snapshot

    def latest_snapshot(self, dossier_id: str) -> DossierSnapshot | None:
        row = self._read_one(
            """
            SELECT * FROM dossier_snapshots
            WHERE dossier_id = ?
            ORDER BY dossier_version DESC, created_at DESC
            LIMIT 1
            """,
            (dossier_id,),
        )
        return self._snapshot(row) if row is not None else None
