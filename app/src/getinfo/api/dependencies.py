from __future__ import annotations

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

    def _dossier_detail(self, connection: Any, dossier_id: str) -> BackendResult:
        from getinfo.dossiers.repository import DossierNotFound

        repository = self._dossiers(connection)
        try:
            dossier = repository.get(dossier_id)
        except DossierNotFound as exc:
            raise ResourceNotFound("dossiers", dossier_id) from exc
        degraded = {
            "graph": _empty_section("dossier graph projection is not exposed"),
            "paper_atlas": _empty_section(
                "dossier-to-atlas lookup is not exposed",
                collection=False,
            ),
            "experiments": _empty_section(
                "dossier experiment lookup is not exposed"
            ),
            "review_history": _empty_section(
                "formal review repository is not exposed"
            ),
            "outputs": _empty_section("dossier output lookup is not exposed"),
        }
        payload = {
            "summary": jsonable(dossier),
            "evidence": {
                "status": "ok",
                "items": jsonable(repository.list_evidence(dossier_id)),
            },
            "timeline": {
                "status": "ok",
                "items": jsonable(repository.list_events(dossier_id)),
            },
            **degraded,
            "questions": {
                "status": "ok",
                "items": jsonable(repository.list_questions(dossier_id)),
            },
            "hypotheses": {
                "status": "ok",
                "items": jsonable(repository.list_hypotheses(dossier_id)),
            },
            "forecasts": {
                "status": "ok",
                "items": jsonable(repository.list_forecasts(dossier_id)),
            },
            "actions": {
                "status": "ok",
                "items": jsonable(repository.list_actions(dossier_id)),
            },
        }
        return BackendResult.degraded(
            payload,
            "graph, Paper Atlas, experiment, review, and output projections are incomplete",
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
