from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Protocol, runtime_checkable

from fastapi import Request

from getinfo.api.schemas import jsonable
from getinfo.runtime.context import RuntimeContext


@dataclass(frozen=True)
class BackendResult:
    data: Any
    status: str = "ok"
    issues: tuple[str, ...] = ()

    @classmethod
    def ok(cls, data: Any) -> "BackendResult":
        return cls(data=data)

    @classmethod
    def degraded(cls, data: Any, *issues: str) -> "BackendResult":
        return cls(data=data, status="degraded", issues=tuple(issues))

    @classmethod
    def unavailable(cls, data: Any, *issues: str) -> "BackendResult":
        return cls(data=data, status="unavailable", issues=tuple(issues))


class ResourceNotFound(LookupError):
    def __init__(self, resource: str, resource_id: str) -> None:
        super().__init__(f"{resource} resource not found: {resource_id}")
        self.resource = resource
        self.resource_id = resource_id


class InvalidCursor(ValueError):
    pass


class BackendUnavailable(RuntimeError):
    pass


@runtime_checkable
class ControlPlaneBackend(Protocol):
    def read_overview(self) -> BackendResult: ...

    def list_resource(
        self,
        resource: str,
        *,
        filters: dict[str, str],
    ) -> BackendResult: ...

    def get_resource(self, resource: str, resource_id: str) -> BackendResult: ...

    def health(self) -> BackendResult: ...

    def readiness(self) -> BackendResult: ...


def _empty_section(
    issue: str,
    *,
    collection: bool = True,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "status": "degraded",
        "issues": [issue],
    }
    payload["items" if collection else "data"] = [] if collection else None
    return payload


def _unavailable_detail(
    resource: str,
    resource_id: str,
    issue: str,
) -> dict[str, Any]:
    def section() -> dict[str, Any]:
        return _empty_section(issue)

    if resource == "source_documents":
        return {
            "id": resource_id,
            "clean_content": None,
            "source_url": None,
            "title": None,
            "author": None,
            "publisher": None,
            "captured_at": None,
            "content_hash": None,
            "capture_method": None,
            "access_scope": None,
            "versions": [],
            "provenance": {"status": "unavailable", "issues": [issue]},
        }
    if resource in {"profiles_people", "profiles_organizations"}:
        return {
            "identity": {
                "id": resource_id,
                "verified": False,
                "status": "unavailable",
            },
            "channels": [],
            "affiliation_timeline": [],
            "research_topics": [],
            "works": [],
            "graph": section(),
            "recent_changes": [],
            "why_tracked": "",
            "unresolved_claims": [],
            "history": {},
        }
    if resource == "dossiers":
        return {
            "summary": {
                "id": resource_id,
                "status": "unavailable",
                "issues": [issue],
            },
            "evidence": section(),
            "timeline": section(),
            "graph": section(),
            "paper_atlas": _empty_section(issue, collection=False),
            "questions": section(),
            "hypotheses": section(),
            "experiments": section(),
            "forecasts": section(),
            "review_history": section(),
            "outputs": section(),
            "actions": section(),
        }
    return {"id": resource_id, "status": "unavailable", "issues": [issue]}


class RepositoryBackend:
    """Read adapter over existing repositories with request-scoped connections."""

    def __init__(self, runtime_context: RuntimeContext) -> None:
        self.runtime_context = runtime_context

    @property
    def _dialect(self) -> str:
        return "postgres" if self.runtime_context.database_url else "sqlite"

    @contextmanager
    def _connection(self) -> Iterator[Any]:
        if self.runtime_context.database_url:
            try:
                import psycopg
            except ImportError as exc:  # pragma: no cover - optional deployment dependency
                raise BackendUnavailable("psycopg is not installed") from exc
            connection = psycopg.connect(
                self.runtime_context.database_url,
                connect_timeout=3,
                options="-c default_transaction_read_only=on -c statement_timeout=3000",
            )
            try:
                yield connection
            finally:
                connection.close()
            return

        path = self.runtime_context.runtime_state_db
        if not path.exists():
            raise BackendUnavailable(f"runtime database does not exist: {path}")
        uri = f"file:{path}?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=3)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def _profile_connection(self) -> Iterator[Any]:
        """Run the existing profile builder in a transaction that is always rolled back.

        ProfileService.build currently refreshes a derived canonical-identity bit. The
        control plane must remain read-only, so this adapter lets the service calculate
        its projection while preventing that incidental write from becoming durable.
        """
        if self.runtime_context.database_url:
            try:
                import psycopg
            except ImportError as exc:  # pragma: no cover - optional deployment dependency
                raise BackendUnavailable("psycopg is not installed") from exc
            connection = psycopg.connect(
                self.runtime_context.database_url,
                connect_timeout=3,
                options="-c statement_timeout=3000",
            )
            try:
                yield connection
            finally:
                connection.rollback()
                connection.close()
            return

        path = self.runtime_context.runtime_state_db
        if not path.exists():
            raise BackendUnavailable(f"runtime database does not exist: {path}")
        connection = sqlite3.connect(path, timeout=3)
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN")
        try:
            yield connection
        finally:
            connection.rollback()
            connection.close()

    def _object_root(self) -> Path:
        candidates = (
            self.runtime_context.data_root / "source-objects",
            self.runtime_context.data_root / "objects",
        )
        return next((path for path in candidates if path.exists()), candidates[0])

    def _dossiers(self, connection: Any):
        if self._dialect == "postgres":
            from getinfo.dossiers.postgres_repository import PostgresDossierRepository

            return PostgresDossierRepository(connection)
        from getinfo.dossiers.sqlite_repository import SQLiteDossierRepository

        return SQLiteDossierRepository(connection)

    def _source_registry(self, connection: Any):
        from getinfo.sources.registry import SourceUniverseRepository

        return SourceUniverseRepository(connection, dialect=self._dialect)

    def _documents(self, connection: Any):
        from getinfo.source_documents.repository import SourceDocumentRepository

        object_root = self._object_root()
        if not object_root.exists():
            raise BackendUnavailable(
                f"source document object root does not exist: {object_root}"
            )
        return SourceDocumentRepository(
            connection,
            object_root=object_root,
            dialect=self._dialect,
        )

    def _profile_service(self, connection: Any):
        from getinfo.sources.profiles import ProfileService

        return ProfileService(connection, dialect=self._dialect)

    def _paper_atlas(self, connection: Any):
        from getinfo.paper_atlas.repository import PaperAtlasRepository

        return PaperAtlasRepository(connection, dialect=self._dialect)

    def _sql(self, statement: str) -> str:
        return statement if self._dialect == "sqlite" else statement.replace("?", "%s")

    @staticmethod
    def _row_dict(cursor: Any, row: Any | None) -> dict[str, Any] | None:
        if row is None:
            return None
        if isinstance(row, sqlite3.Row):
            return dict(row)
        columns = [str(item[0]) for item in cursor.description or ()]
        return dict(zip(columns, row, strict=False))

    def _read_all(
        self,
        connection: Any,
        statement: str,
        params: tuple[Any, ...] = (),
    ) -> list[dict[str, Any]]:
        if self._dialect == "sqlite":
            cursor = connection.execute(self._sql(statement), params)
            return [
                item
                for row in cursor.fetchall()
                if (item := self._row_dict(cursor, row)) is not None
            ]
        with connection.cursor() as cursor:
            cursor.execute(self._sql(statement), params)
            return [
                item
                for row in cursor.fetchall()
                if (item := self._row_dict(cursor, row)) is not None
            ]

    def _read_one(
        self,
        connection: Any,
        statement: str,
        params: tuple[Any, ...] = (),
    ) -> dict[str, Any] | None:
        rows = self._read_all(connection, statement, params)
        return rows[0] if rows else None

    def _table_exists(self, connection: Any, table_name: str) -> bool:
        if self._dialect == "sqlite":
            row = self._read_one(
                connection,
                """
                SELECT name
                FROM sqlite_master
                WHERE type IN ('table', 'view') AND name=?
                """,
                (table_name,),
            )
            return row is not None
        row = self._read_one(
            connection,
            "SELECT to_regclass(?) AS relation_name",
            (table_name,),
        )
        return bool(row and row.get("relation_name"))

    def _missing_tables(
        self,
        connection: Any,
        *table_names: str,
    ) -> list[str]:
        return [
            table_name
            for table_name in table_names
            if not self._table_exists(connection, table_name)
        ]

    @staticmethod
    def _schema_issue(section_name: str, missing_tables: list[str]) -> str:
        return (
            f"{section_name} schema is not installed in this runtime snapshot "
            f"(missing: {', '.join(missing_tables)})"
        )

    @staticmethod
    def _load_json(value: Any, default: Any) -> Any:
        if value in (None, ""):
            return default
        if isinstance(value, (dict, list)):
            return value
        try:
            return json.loads(str(value))
        except (TypeError, ValueError, json.JSONDecodeError):
            return default

    @classmethod
    def _decode_row(
        cls,
        row: dict[str, Any],
        *json_fields: str,
    ) -> dict[str, Any]:
        payload = dict(row)
        for field in json_fields:
            if field in payload:
                payload[field] = cls._load_json(payload[field], {})
        return payload

    @staticmethod
    def _empty_data_section(*, collection: bool = True) -> dict[str, Any]:
        if collection:
            return {"status": "empty", "items": []}
        return {"status": "empty", "data": None}

    @staticmethod
    def _source_payload(source: Any, channels: list[Any]) -> dict[str, Any]:
        payload = jsonable(source)
        payload["channels"] = jsonable(channels)
        return payload

    def read_overview(self) -> BackendResult:
        runtime = {
            "environment": self.runtime_context.environment,
            "profile": self.runtime_context.profile.name,
            "database_backend": self._dialect,
            "runtime_root": str(self.runtime_context.runtime_root),
        }
        try:
            with self._connection() as connection:
                dossiers = self._dossiers(connection)
                sources = self._source_registry(connection)
                data = {
                    "runtime": {**runtime, "status": "healthy"},
                    "alerts": [],
                    "active_dossiers": dossiers.count_dossiers(),
                    "research_budget": {
                        "status": "degraded",
                        "issues": ["budget repository is not exposed yet"],
                    },
                    "latest_outputs": [],
                    "source_count": len(sources.list_sources()),
                }
                return BackendResult.degraded(
                    data,
                    "latest output and research budget repositories are not exposed",
                )
        except Exception as exc:
            return BackendResult.unavailable(
                {
                    "runtime": {**runtime, "status": "degraded"},
                    "alerts": [{"severity": "error", "message": str(exc)}],
                    "active_dossiers": 0,
                    "research_budget": {"status": "unavailable"},
                    "latest_outputs": [],
                },
                str(exc),
            )

    def list_resource(
        self,
        resource: str,
        *,
        filters: dict[str, str],
    ) -> BackendResult:
        if resource == "operations":
            health = self.health()
            return BackendResult(
                data=[health.data],
                status=health.status,
                issues=health.issues,
            )
        if resource != "sources":
            return BackendResult.degraded(
                [],
                f"{resource} collection repository does not expose a bounded list operation",
            )
        try:
            with self._connection() as connection:
                repository = self._source_registry(connection)
                items = [
                    self._source_payload(
                        source,
                        repository.list_channels(source.id),
                    )
                    for source in repository.list_sources()
                ]
            for key, value in filters.items():
                if key == "q":
                    needle = value.casefold()
                    items = [
                        item
                        for item in items
                        if needle in str(item).casefold()
                    ]
                    continue
                aliases = {
                    "status": "lifecycle_status",
                    "source_type": "source_type",
                    "privacy_scope": "privacy_scope",
                }
                field = aliases.get(key, key)
                items = [item for item in items if str(item.get(field)) == value]
            return BackendResult.ok(items)
        except Exception as exc:
            return BackendResult.unavailable([], str(exc))

    def _document_detail(self, connection: Any, document_id: str) -> BackendResult:
        repository = self._documents(connection)
        try:
            version = repository.latest_version(document_id)
        except KeyError as exc:
            raise ResourceNotFound("source_documents", document_id) from exc
        representation = repository.latest_clean_representation(
            document_id,
            version_id=version.id,
        )
        clean_content = (
            repository.read_representation(representation.id)
            if representation is not None
            else None
        )
        version_payload = {
            "version_id": version.id,
            "version_number": version.version_number,
            "content_hash": version.content_sha256,
            "semantic_hash": version.semantic_sha256,
            "captured_at": version.captured_at,
            "content_type": version.content_type,
            "byte_count": version.byte_count,
        }
        payload = {
            "id": document_id,
            "clean_content": clean_content,
            "source_url": version.source_url,
            "title": version.title,
            "author": version.author,
            "publisher": version.publisher,
            "captured_at": version.captured_at,
            "content_hash": version.content_sha256,
            "capture_method": version.capture_method,
            "access_scope": version.privacy_scope,
            "versions": [version_payload],
            "provenance": {
                "rights_basis": version.rights_basis,
                "capture_method": version.capture_method,
                "privacy_scope": version.privacy_scope,
                "version_id": version.id,
                "semantic_hash": version.semantic_sha256,
                "raw": jsonable(version.raw),
            },
        }
        issues = ["full version history is not exposed by the document repository"]
        if clean_content is None:
            issues.append("clean representation is unavailable; raw content was not exposed")
        return BackendResult.degraded(payload, *issues)

    def _source_detail(self, connection: Any, source_id: str) -> BackendResult:
        repository = self._source_registry(connection)
        try:
            source = repository.get(source_id)
        except KeyError as exc:
            raise ResourceNotFound("sources", source_id) from exc
        return BackendResult.ok(
            self._source_payload(source, repository.list_channels(source.id))
        )

    def _profile_detail(self, connection: Any, entity_id: str) -> BackendResult:
        try:
            profile = self._profile_service(connection).build(entity_id)
        except KeyError as exc:
            raise ResourceNotFound("profiles_people", entity_id) from exc
        payload = {
            "identity": {
                "id": profile.entity_id,
                "entity_type": profile.entity_type,
                "display_name": profile.display_name,
                "canonical_url": profile.canonical_url,
                "verified": profile.canonical_identity,
            },
            "channels": jsonable(profile.channels),
            "affiliation_timeline": jsonable(profile.affiliation_timeline),
            "research_topics": list(profile.research_topics),
            "works": {
                "papers": list(profile.papers),
                "projects": list(profile.projects),
                "code_repositories": list(profile.code_repositories),
                "talks": list(profile.talks),
                "blogs": list(profile.blogs),
            },
            "graph": {
                "status": "degraded",
                "items": [],
                "issues": ["profile graph projection is not exposed yet"],
            },
            "recent_changes": list(profile.recent_changes),
            "why_tracked": profile.why_tracked,
            "unresolved_claims": jsonable(profile.unresolved_claims),
            "history": {
                "education": list(profile.education),
                "employment": list(profile.employment),
                "people_movements": list(profile.people_movements),
            },
        }
        return BackendResult.degraded(payload, "profile graph projection is unavailable")

    def _paper_atlas_projection(
        self,
        connection: Any,
        dossier_id: str,
    ) -> dict[str, Any]:
        missing_tables = self._missing_tables(
            connection,
            "paper_atlases",
            "paper_atlas_versions",
        )
        if missing_tables:
            return _empty_section(
                self._schema_issue("Paper Atlas", missing_tables),
                collection=False,
            )
        atlas = self._read_one(
            connection,
            """
            SELECT id, focal_paper_id, privacy_scope, created_at
            FROM paper_atlases
            WHERE dossier_id=?
            ORDER BY created_at DESC, id
            LIMIT 1
            """,
            (dossier_id,),
        )
        if atlas is None:
            return self._empty_data_section(collection=False)
        try:
            version = self._paper_atlas(connection).get_latest(str(atlas["id"]))
        except Exception as exc:
            return {
                "status": "degraded",
                "data": {
                    "atlas_id": atlas["id"],
                    "focal_paper_id": atlas["focal_paper_id"],
                    "privacy_scope": atlas["privacy_scope"],
                    "created_at": atlas["created_at"],
                },
                "issues": [f"latest Paper Atlas version is unavailable: {exc}"],
            }
        return {
            "status": "ok",
            "data": {
                "atlas_id": version.atlas_id,
                "version_id": version.id,
                "version": version.version,
                "content_hash": version.content_sha256,
                "focal_paper_id": atlas["focal_paper_id"],
                "privacy_scope": atlas["privacy_scope"],
                "created_at": version.created_at,
                "artifact": jsonable(version.artifact),
            },
        }

    def _dossier_graph_projection(
        self,
        connection: Any,
        evidence: list[Any],
    ) -> dict[str, Any]:
        missing_tables = self._missing_tables(
            connection,
            "source_documents",
            "event_entities",
            "entity_edges",
            "entities",
        )
        if missing_tables:
            return {
                "status": "degraded",
                "nodes": [],
                "edges": [],
                "source_event_ids": [],
                "issues": [
                    self._schema_issue("Dossier graph", missing_tables)
                ],
            }
        event_ids: set[str] = set()
        entity_ids: set[str] = set()
        document_ids: set[str] = set()
        for item in evidence:
            if item.source_document_id:
                document_ids.add(str(item.source_document_id))
            if item.ref_type in {"entity", "person", "organization", "lab"}:
                entity_ids.add(str(item.ref_id))
            if item.ref_type in {"normalized_event", "event", "raw_event"}:
                event_ids.add(str(item.ref_id))
            raw = item.raw if isinstance(item.raw, dict) else {}
            for key in (
                "normalized_event_id",
                "source_event_id",
                "raw_event_id",
                "event_id",
            ):
                value = raw.get(key)
                if value:
                    event_ids.add(str(value))

        if document_ids:
            placeholders = ",".join("?" for _ in document_ids)
            rows = self._read_all(
                connection,
                f"""
                SELECT normalized_event_id, raw_event_id
                FROM source_documents
                WHERE id IN ({placeholders})
                """,
                tuple(sorted(document_ids)),
            )
            for row in rows:
                event_ids.update(
                    str(value)
                    for value in (
                        row.get("normalized_event_id"),
                        row.get("raw_event_id"),
                    )
                    if value
                )

        roles: dict[str, list[dict[str, Any]]] = {}
        if event_ids:
            placeholders = ",".join("?" for _ in event_ids)
            rows = self._read_all(
                connection,
                f"""
                SELECT event_id, entity_id, role, confidence, evidence
                FROM event_entities
                WHERE event_id IN ({placeholders})
                ORDER BY confidence DESC, entity_id
                LIMIT 200
                """,
                tuple(sorted(event_ids)),
            )
            for row in rows:
                entity_id = str(row["entity_id"])
                entity_ids.add(entity_id)
                roles.setdefault(entity_id, []).append(row)

        edge_rows: list[dict[str, Any]] = []
        conditions: list[str] = []
        params: list[Any] = []
        if event_ids:
            placeholders = ",".join("?" for _ in event_ids)
            conditions.append(f"evidence_event_id IN ({placeholders})")
            params.extend(sorted(event_ids))
        if entity_ids:
            placeholders = ",".join("?" for _ in entity_ids)
            conditions.extend(
                (
                    f"from_entity_id IN ({placeholders})",
                    f"to_entity_id IN ({placeholders})",
                )
            )
            params.extend(sorted(entity_ids))
            params.extend(sorted(entity_ids))
        if conditions:
            edge_rows = self._read_all(
                connection,
                f"""
                SELECT id, from_entity_id, to_entity_id, edge_type, confidence,
                       evidence_url, evidence_event_id, raw_json,
                       first_seen_at, last_seen_at
                FROM entity_edges
                WHERE {" OR ".join(conditions)}
                ORDER BY confidence DESC, last_seen_at DESC
                LIMIT 200
                """,
                tuple(params),
            )
            for row in edge_rows:
                entity_ids.update(
                    (str(row["from_entity_id"]), str(row["to_entity_id"]))
                )

        nodes: list[dict[str, Any]] = []
        if entity_ids:
            placeholders = ",".join("?" for _ in entity_ids)
            rows = self._read_all(
                connection,
                f"""
                SELECT id, entity_type, display_name, canonical_url, status,
                       priority, trust_score, raw_json, created_at, updated_at
                FROM entities
                WHERE id IN ({placeholders})
                ORDER BY display_name, id
                """,
                tuple(sorted(entity_ids)),
            )
            nodes = [
                {
                    **self._decode_row(row, "raw_json"),
                    "roles": roles.get(str(row["id"]), []),
                }
                for row in rows
            ]
        edges = [self._decode_row(row, "raw_json") for row in edge_rows]
        if not nodes and not edges:
            return {
                "status": "empty",
                "nodes": [],
                "edges": [],
                "source_event_ids": sorted(event_ids),
            }
        return {
            "status": "ok",
            "nodes": nodes,
            "edges": edges,
            "source_event_ids": sorted(event_ids),
        }

    def _experiment_projection(
        self,
        connection: Any,
        *,
        topic_id: str | None,
    ) -> dict[str, Any]:
        if not topic_id:
            return self._empty_data_section()
        missing_tables = self._missing_tables(
            connection,
            "experiment_runs",
            "result_evaluations",
            "experiment_decisions",
            "experiment_artifacts",
        )
        if missing_tables:
            return _empty_section(
                self._schema_issue("Experiment", missing_tables)
            )
        rows = self._read_all(
            connection,
            """
            SELECT id, run_id, analysis_artifact_id, topic_id, status,
                   experiment_type, title, plan_json, started_at, finished_at,
                   raw_json
            FROM experiment_runs
            WHERE topic_id=?
            ORDER BY started_at DESC, id
            LIMIT 25
            """,
            (topic_id,),
        )
        items: list[dict[str, Any]] = []
        for row in rows:
            experiment_id = str(row["id"])
            evaluation = self._read_one(
                connection,
                """
                SELECT id, status, metric_json, finding, raw_json, created_at
                FROM result_evaluations
                WHERE experiment_run_id=?
                ORDER BY created_at DESC, id
                LIMIT 1
                """,
                (experiment_id,),
            )
            decision = self._read_one(
                connection,
                """
                SELECT id, topic_id, decision_type, status, metric_json,
                       rationale, proposal_uri, raw_json, created_at, updated_at
                FROM experiment_decisions
                WHERE experiment_run_id=?
                ORDER BY updated_at DESC, id
                LIMIT 1
                """,
                (experiment_id,),
            )
            artifacts = self._read_all(
                connection,
                """
                SELECT id, artifact_type, uri, content_sha256, raw_json, created_at
                FROM experiment_artifacts
                WHERE experiment_run_id=?
                ORDER BY created_at, id
                LIMIT 50
                """,
                (experiment_id,),
            )
            items.append(
                {
                    **self._decode_row(row, "plan_json", "raw_json"),
                    "evaluation": (
                        self._decode_row(evaluation, "metric_json", "raw_json")
                        if evaluation is not None
                        else None
                    ),
                    "decision": (
                        self._decode_row(decision, "metric_json", "raw_json")
                        if decision is not None
                        else None
                    ),
                    "artifacts": [
                        self._decode_row(item, "raw_json") for item in artifacts
                    ],
                }
            )
        return (
            {"status": "ok", "items": items}
            if items
            else self._empty_data_section()
        )

    def _artifact_projection(
        self,
        connection: Any,
        artifact_id: Any,
    ) -> dict[str, Any] | None:
        if not artifact_id:
            return None
        row = self._read_one(
            connection,
            """
            SELECT id, artifact_type, uri, content_sha256, media_type,
                   size_bytes, created_at, raw_json
            FROM artifacts
            WHERE id=?
            """,
            (str(artifact_id),),
        )
        return self._decode_row(row, "raw_json") if row is not None else None

    def _output_projection(
        self,
        connection: Any,
        *,
        dossier_id: str,
        topic_id: str | None,
        evidence: list[Any],
    ) -> dict[str, Any]:
        missing_tables = self._missing_tables(
            connection,
            "report_outputs",
            "artifacts",
            "studyos_exports",
        )
        if missing_tables:
            return _empty_section(
                self._schema_issue("Report output", missing_tables)
            )
        direct_output_ids = {
            str(item.ref_id)
            for item in evidence
            if item.evidence_type in {"report_output", "studyos_export"}
            or item.ref_type in {"report_output", "studyos_export"}
        }
        event_ids: set[str] = set()
        for item in evidence:
            if item.ref_type in {"normalized_event", "event"}:
                event_ids.add(str(item.ref_id))
            raw = item.raw if isinstance(item.raw, dict) else {}
            for key in ("normalized_event_id", "source_event_id", "event_id"):
                if raw.get(key):
                    event_ids.add(str(raw[key]))

        rows = self._read_all(
            connection,
            """
            SELECT id, run_id, product_id, title, status, markdown_artifact_id,
                   html_artifact_id, source_event_ids_json, target_channels_json,
                   quality_report_id, created_at, updated_at, raw_json
            FROM report_outputs
            ORDER BY created_at DESC, id
            LIMIT 100
            """,
        )
        items: list[dict[str, Any]] = []
        for row in rows:
            raw = self._load_json(row.get("raw_json"), {})
            source_event_ids = set(
                str(item)
                for item in self._load_json(
                    row.get("source_event_ids_json"),
                    [],
                )
            )
            dossier_ids = {
                str(item)
                for item in (
                    raw.get("dossier_ids", [])
                    if isinstance(raw, dict)
                    else []
                )
            }
            topic_ids = {
                str(item)
                for item in (
                    raw.get("topic_ids", [])
                    if isinstance(raw, dict)
                    else []
                )
            }
            matches = (
                str(row["id"]) in direct_output_ids
                or (isinstance(raw, dict) and raw.get("dossier_id") == dossier_id)
                or dossier_id in dossier_ids
                or bool(topic_id and topic_id in topic_ids)
                or bool(event_ids.intersection(source_event_ids))
            )
            if not matches:
                continue
            exports = self._read_all(
                connection,
                """
                SELECT id, run_id, product_id, export_kind, status, source_path,
                       target_path, privacy_scope, evidence_ids_json,
                       created_at, updated_at, raw_json
                FROM studyos_exports
                WHERE report_output_id=?
                ORDER BY created_at DESC, id
                LIMIT 20
                """,
                (str(row["id"]),),
            )
            items.append(
                {
                    **self._decode_row(
                        row,
                        "source_event_ids_json",
                        "target_channels_json",
                        "raw_json",
                    ),
                    "markdown": self._artifact_projection(
                        connection,
                        row.get("markdown_artifact_id"),
                    ),
                    "html": self._artifact_projection(
                        connection,
                        row.get("html_artifact_id"),
                    ),
                    "studyos_exports": [
                        self._decode_row(
                            item,
                            "evidence_ids_json",
                            "raw_json",
                        )
                        for item in exports
                    ],
                }
            )
        return (
            {"status": "ok", "items": items}
            if items
            else self._empty_data_section()
        )

    def _review_history_projection(
        self,
        connection: Any,
        *,
        dossier_id: str,
        events: list[Any],
        paper_atlas: dict[str, Any],
    ) -> dict[str, Any]:
        review_tokens = ("review", "critic", "promotion", "foresight")
        items: list[dict[str, Any]] = [
            {"kind": "dossier_event", **jsonable(event)}
            for event in events
            if any(token in event.event_type.casefold() for token in review_tokens)
        ]
        issues: list[str] = []
        if self._table_exists(connection, "foresight_operations"):
            operations = self._read_all(
                connection,
                """
                SELECT operation_key, status, forecast_id, action_id,
                       completion_event_id, successor_snapshot_id, result_json,
                       error_type, created_at, updated_at
                FROM foresight_operations
                WHERE dossier_id=?
                ORDER BY updated_at DESC, operation_key
                LIMIT 50
                """,
                (dossier_id,),
            )
        else:
            operations = []
            issues.append(
                self._schema_issue(
                    "Foresight review history",
                    ["foresight_operations"],
                )
            )
        items.extend(
            {
                "kind": "foresight_operation",
                **self._decode_row(operation, "result_json"),
            }
            for operation in operations
        )
        atlas_data = paper_atlas.get("data")
        if isinstance(atlas_data, dict):
            artifact = atlas_data.get("artifact")
            if isinstance(artifact, dict):
                for receipt in artifact.get("review_receipts", []):
                    items.append(
                        {
                            "kind": "paper_atlas_review",
                            "atlas_id": atlas_data.get("atlas_id"),
                            "version_id": atlas_data.get("version_id"),
                            "review": receipt,
                        }
                    )
        if issues:
            return {"status": "degraded", "items": items, "issues": issues}
        return {"status": "ok", "items": items} if items else self._empty_data_section()

    def _dossier_detail(self, connection: Any, dossier_id: str) -> BackendResult:
        from getinfo.dossiers.repository import DossierNotFound

        repository = self._dossiers(connection)
        try:
            dossier = repository.get(dossier_id)
        except DossierNotFound as exc:
            raise ResourceNotFound("dossiers", dossier_id) from exc
        evidence = repository.list_evidence(dossier_id)
        events = repository.list_events(dossier_id)
        paper_atlas = self._paper_atlas_projection(connection, dossier_id)
        graph = self._dossier_graph_projection(connection, evidence)
        experiments = self._experiment_projection(
            connection,
            topic_id=dossier.primary_topic_id,
        )
        outputs = self._output_projection(
            connection,
            dossier_id=dossier_id,
            topic_id=dossier.primary_topic_id,
            evidence=evidence,
        )
        review_history = self._review_history_projection(
            connection,
            dossier_id=dossier_id,
            events=events,
            paper_atlas=paper_atlas,
        )
        payload = {
            "summary": jsonable(dossier),
            "evidence": {
                "status": "ok",
                "items": jsonable(evidence),
            },
            "timeline": {
                "status": "ok",
                "items": jsonable(events),
            },
            "graph": graph,
            "paper_atlas": paper_atlas,
            "questions": {
                "status": "ok",
                "items": jsonable(repository.list_questions(dossier_id)),
            },
            "hypotheses": {
                "status": "ok",
                "items": jsonable(repository.list_hypotheses(dossier_id)),
            },
            "experiments": experiments,
            "forecasts": {
                "status": "ok",
                "items": jsonable(repository.list_forecasts(dossier_id)),
            },
            "review_history": review_history,
            "outputs": outputs,
            "actions": {
                "status": "ok",
                "items": jsonable(repository.list_actions(dossier_id)),
            },
        }
        section_issues = [
            str(issue)
            for section in (
                graph,
                paper_atlas,
                experiments,
                review_history,
                outputs,
            )
            if section.get("status") in {"degraded", "unavailable"}
            for issue in section.get("issues", [])
        ]
        return (
            BackendResult.degraded(payload, *section_issues)
            if section_issues
            else BackendResult.ok(payload)
        )

    def _paper_atlas_detail(self, connection: Any, atlas_id: str) -> BackendResult:
        from getinfo.paper_atlas.repository import PaperAtlasNotFound

        try:
            version = self._paper_atlas(connection).get_latest(atlas_id)
        except PaperAtlasNotFound as exc:
            raise ResourceNotFound("paper_atlas", atlas_id) from exc
        return BackendResult.ok(
            {
                "atlas_id": atlas_id,
                "version": version.version,
                "content_hash": version.content_sha256,
                "created_at": version.created_at,
                "artifact": jsonable(version.artifact),
            }
        )

    def get_resource(self, resource: str, resource_id: str) -> BackendResult:
        try:
            if resource in {"profiles_people", "profiles_organizations"}:
                with self._profile_connection() as connection:
                    return self._profile_detail(connection, resource_id)
            with self._connection() as connection:
                if resource == "sources":
                    return self._source_detail(connection, resource_id)
                if resource == "source_documents":
                    return self._document_detail(connection, resource_id)
                if resource == "dossiers":
                    return self._dossier_detail(connection, resource_id)
                if resource == "paper_atlas":
                    return self._paper_atlas_detail(connection, resource_id)
                return BackendResult.degraded(
                    {"id": resource_id},
                    f"{resource} detail repository is not exposed",
                )
        except ResourceNotFound:
            raise
        except Exception as exc:
            issue = str(exc)
            return BackendResult.unavailable(
                _unavailable_detail(resource, resource_id, issue),
                issue,
            )

    def health(self) -> BackendResult:
        data = {
            "status": "healthy",
            "environment": self.runtime_context.environment,
            "checks": [{"id": "process", "status": "pass"}],
        }
        try:
            with self._connection() as connection:
                if self._dialect == "sqlite":
                    connection.execute("SELECT 1").fetchone()
                else:
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT 1")
                        cursor.fetchone()
            data["checks"].append({"id": "database", "status": "pass"})
            return BackendResult.ok(data)
        except Exception as exc:
            data["status"] = "degraded"
            data["checks"].append(
                {"id": "database", "status": "fail", "message": str(exc)}
            )
            return BackendResult.degraded(data, str(exc))

    def readiness(self) -> BackendResult:
        health = self.health()
        if health.status == "ok":
            return BackendResult.ok(
                {**health.data, "status": "ready"}
            )
        return BackendResult.unavailable(
            {**health.data, "status": "not_ready"},
            *health.issues,
        )


def backend_from_runtime(
    runtime_context: ControlPlaneBackend | RuntimeContext | None,
) -> ControlPlaneBackend:
    if runtime_context is not None and isinstance(runtime_context, ControlPlaneBackend):
        return runtime_context
    context = (
        runtime_context
        if isinstance(runtime_context, RuntimeContext)
        else RuntimeContext.from_environment(Path.cwd())
    )
    return RepositoryBackend(context)


def get_backend(request: Request) -> ControlPlaneBackend:
    return request.app.state.control_plane_backend
