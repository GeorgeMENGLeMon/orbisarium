from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping
from contextlib import contextmanager
from math import isfinite
from typing import Any, Iterator, Literal, Sequence

from pydantic import ValidationError

from getinfo.paper_atlas.models import (
    PaperAtlasArtifact,
    PaperAtlasExplanatoryAsset,
)


_GENERATED_ASSET_ARTIFACT_TYPE = "paper_atlas_explanatory_asset"
_GENERATED_ASSET_WATERMARK_ARTIFACT_TYPE = (
    "paper_atlas_generated_asset_watermark"
)
_GENERATED_ASSET_WATERMARK_ID = (
    "getinfo_internal_paper_atlas_generated_asset_watermark_v1"
)
_GENERATED_ASSET_LOCK_NAME = "getinformation-paper-atlas-generated-assets"


class PaperAtlasRepositoryError(RuntimeError):
    pass


class PaperAtlasTransactionError(PaperAtlasRepositoryError):
    pass


class PaperAtlasNotFound(PaperAtlasRepositoryError):
    pass


class PaperAtlasIntegrityError(PaperAtlasRepositoryError):
    pass


class PaperAtlasEvidenceError(PaperAtlasIntegrityError):
    pass


class PaperAtlasPrivacyError(PaperAtlasRepositoryError):
    pass


class PaperAtlasRecordConflict(PaperAtlasRepositoryError):
    pass


class StoredPaperAtlasDataError(PaperAtlasRepositoryError):
    pass


class PaperAtlasVersion(tuple[Any, ...]):
    """Immutable version authority that reconstructs defensive artifact views."""

    __slots__ = ()

    def __new__(
        cls,
        id: str,
        atlas_id: str,
        version: int,
        content_sha256: str,
        created_at: str,
        payload_json: str,
    ) -> "PaperAtlasVersion":
        return tuple.__new__(
            cls,
            (
                id,
                atlas_id,
                version,
                content_sha256,
                created_at,
                payload_json,
            ),
        )

    @property
    def id(self) -> str:
        return str(tuple.__getitem__(self, 0))

    @property
    def atlas_id(self) -> str:
        return str(tuple.__getitem__(self, 1))

    @property
    def version(self) -> int:
        return int(tuple.__getitem__(self, 2))

    @property
    def content_sha256(self) -> str:
        return str(tuple.__getitem__(self, 3))

    @property
    def created_at(self) -> str:
        return str(tuple.__getitem__(self, 4))

    @property
    def artifact(self) -> PaperAtlasArtifact:
        return _artifact_from_canonical_payload(
            self._payload_json(),
            version_id=self.id,
            atlas_id=self.atlas_id,
        )

    def _payload_json(self) -> str:
        return str(tuple.__getitem__(self, 5))

    def __repr__(self) -> str:
        return (
            "PaperAtlasVersion("
            f"id={self.id!r}, atlas_id={self.atlas_id!r}, "
            f"version={self.version!r}, "
            f"content_sha256={self.content_sha256!r}, "
            f"created_at={self.created_at!r})"
        )


def _json(value: Any) -> str:
    _require_portable_json(value)
    try:
        return json.dumps(
            value,
            allow_nan=False,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    except (TypeError, ValueError) as exc:
        raise PaperAtlasIntegrityError(
            f"Paper Atlas payload is not canonical portable JSON: {exc}"
        ) from exc


def _require_portable_json(value: Any, *, path: str = "$") -> None:
    if isinstance(value, float) and not isfinite(value):
        raise PaperAtlasIntegrityError(
            f"Paper Atlas JSON number at {path} must be finite"
        )
    if isinstance(value, Mapping):
        for key, item in value.items():
            _require_portable_json(item, path=f"{path}.{key}")
        return
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _require_portable_json(item, path=f"{path}[{index}]")


def _row_dict(cursor: Any, row: Sequence[Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [str(item[0]) for item in cursor.description or ()]
    return dict(zip(columns, row, strict=False))


def _duplicates(values: Sequence[str]) -> set[str]:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for value in values:
        if value in seen:
            duplicates.add(value)
        else:
            seen.add(value)
    return duplicates


def _canonical_artifact(artifact: PaperAtlasArtifact) -> PaperAtlasArtifact:
    nodes = tuple(
        sorted(
            (
                node.model_copy(
                    update={"evidence_ids": tuple(sorted(node.evidence_ids))}
                )
                for node in artifact.nodes
            ),
            key=lambda node: node.id,
        )
    )
    edges = tuple(
        sorted(
            (
                edge.model_copy(
                    update={"evidence_ids": tuple(sorted(edge.evidence_ids))}
                )
                for edge in artifact.edges
            ),
            key=lambda edge: (
                edge.source_id,
                edge.target_id,
                edge.relation,
                edge.discovery_method,
                edge.id,
            ),
        )
    )
    clusters = tuple(
        sorted(
            (
                cluster.model_copy(
                    update={
                        "member_ids": tuple(sorted(cluster.member_ids)),
                        "evidence_ids": tuple(sorted(cluster.evidence_ids)),
                    }
                )
                for cluster in artifact.clusters
            ),
            key=lambda cluster: cluster.id,
        )
    )
    explanatory_assets = tuple(
        sorted(
            (
                asset.model_copy(
                    update={
                        "input_evidence_ids": tuple(
                            sorted(asset.input_evidence_ids)
                        )
                    }
                )
                for asset in artifact.explanatory_assets
            ),
            key=lambda asset: asset.id,
        )
    )
    return artifact.model_copy(
        update={
            "nodes": nodes,
            "edges": edges,
            "clusters": clusters,
            "explanatory_assets": explanatory_assets,
        }
    )


def _artifact_payload(artifact: PaperAtlasArtifact) -> dict[str, Any]:
    exclude = {"edges": {"__all__": {"visual_style"}}}
    python_payload = artifact.model_dump(mode="python", exclude=exclude)
    _require_portable_json(python_payload)
    return artifact.model_dump(mode="json", exclude=exclude)


def _artifact_json(artifact: PaperAtlasArtifact) -> str:
    return _json(_artifact_payload(artifact))


def _artifact_sha256(payload_json: str) -> str:
    return hashlib.sha256(payload_json.encode("utf-8")).hexdigest()


def _record_json(record: Any) -> str:
    _require_portable_json(record.model_dump(mode="python"))
    return _json(record.model_dump(mode="json"))


def _artifact_from_canonical_payload(
    payload_json: str,
    *,
    version_id: str,
    atlas_id: str,
) -> PaperAtlasArtifact:
    try:
        artifact = PaperAtlasArtifact.model_validate_json(payload_json)
    except (ValidationError, ValueError, TypeError) as exc:
        raise StoredPaperAtlasDataError(
            f"paper atlas version {version_id} contains invalid payload JSON"
        ) from exc
    canonical = _canonical_artifact(artifact)
    try:
        canonical_json = _artifact_json(canonical)
    except PaperAtlasIntegrityError as exc:
        raise StoredPaperAtlasDataError(
            f"paper atlas version {version_id} is not portable JSON"
        ) from exc
    if canonical_json != payload_json:
        raise StoredPaperAtlasDataError(
            f"paper atlas version {version_id} payload is not canonical"
        )
    if canonical.id != atlas_id:
        raise StoredPaperAtlasDataError(
            f"paper atlas version {version_id} has mismatched atlas id"
        )
    return canonical


class PaperAtlasRepository:
    """Portable SQLite/PostgreSQL persistence for immutable Paper Atlas versions."""

    def __init__(
        self,
        connection: Any,
        *,
        dialect: Literal["sqlite", "postgres"],
    ) -> None:
        if dialect not in {"sqlite", "postgres"}:
            raise ValueError("dialect must be sqlite or postgres")
        self.connection = connection
        self.dialect = dialect
        if dialect == "sqlite":
            self.connection.execute("PRAGMA foreign_keys = ON")

    def _sql(self, statement: str) -> str:
        return statement if self.dialect == "sqlite" else statement.replace("?", "%s")

    @contextmanager
    def _transaction(self) -> Iterator[Any]:
        if self.dialect == "sqlite":
            if self.connection.in_transaction:
                raise PaperAtlasTransactionError(
                    "caller-owned SQLite transactions cannot preserve the "
                    "repository's BEGIN IMMEDIATE guarantee"
                )
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                yield self.connection
                self.connection.commit()
            except Exception:
                if self.connection.in_transaction:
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

    def _execute_one(
        self,
        executor: Any,
        statement: str,
        params: Sequence[Any] = (),
    ) -> dict[str, Any] | None:
        cursor = executor.execute(self._sql(statement), tuple(params))
        return _row_dict(cursor, cursor.fetchone())

    def _execute_all(
        self,
        executor: Any,
        statement: str,
        params: Sequence[Any] = (),
    ) -> list[dict[str, Any]]:
        cursor = executor.execute(self._sql(statement), tuple(params))
        return [
            _row_dict(cursor, row) or {}
            for row in cursor.fetchall()
        ]

    @staticmethod
    def _validate_graph(artifact: PaperAtlasArtifact) -> None:
        node_ids = [node.id for node in artifact.nodes]
        duplicate_nodes = _duplicates(node_ids)
        if duplicate_nodes:
            raise PaperAtlasIntegrityError(
                f"duplicate node ids: {sorted(duplicate_nodes)}"
            )
        node_id_set = set(node_ids)
        if artifact.focal_paper_id not in node_id_set:
            raise PaperAtlasIntegrityError(
                f"focal paper {artifact.focal_paper_id} is a dangling node"
            )

        asset_ids = [asset.id for asset in artifact.explanatory_assets]
        duplicate_assets = _duplicates(asset_ids)
        if duplicate_assets:
            raise PaperAtlasIntegrityError(
                f"duplicate explanatory asset ids: {sorted(duplicate_assets)}"
            )
        graph_asset_overlap = node_id_set.intersection(asset_ids)
        if graph_asset_overlap:
            raise PaperAtlasIntegrityError(
                "explanatory assets cannot share graph node ids: "
                f"{sorted(graph_asset_overlap)}"
            )

        edge_ids = [edge.id for edge in artifact.edges]
        duplicate_edges = _duplicates(edge_ids)
        if duplicate_edges:
            raise PaperAtlasIntegrityError(
                f"duplicate edge ids: {sorted(duplicate_edges)}"
            )
        edge_keys = [
            (
                edge.source_id,
                edge.target_id,
                edge.relation,
                edge.discovery_method,
            )
            for edge in artifact.edges
        ]
        duplicate_edge_keys = _duplicates(
            ["\0".join(str(part) for part in key) for key in edge_keys]
        )
        if duplicate_edge_keys:
            raise PaperAtlasIntegrityError("duplicate semantic edge keys")
        for edge in artifact.edges:
            missing = {edge.source_id, edge.target_id} - node_id_set
            if missing:
                raise PaperAtlasIntegrityError(
                    f"edge {edge.id} has dangling endpoints: {sorted(missing)}"
                )

        cluster_ids = [cluster.id for cluster in artifact.clusters]
        duplicate_clusters = _duplicates(cluster_ids)
        if duplicate_clusters:
            raise PaperAtlasIntegrityError(
                f"duplicate cluster ids: {sorted(duplicate_clusters)}"
            )
        for cluster in artifact.clusters:
            missing = set(cluster.member_ids) - node_id_set
            if missing:
                raise PaperAtlasIntegrityError(
                    f"cluster {cluster.id} has dangling members: {sorted(missing)}"
                )

    def _require_dossier_privacy(
        self,
        executor: Any,
        artifact: PaperAtlasArtifact,
    ) -> None:
        lock = " FOR UPDATE" if self.dialect == "postgres" else ""
        row = self._execute_one(
            executor,
            f"SELECT privacy_scope FROM research_dossiers WHERE id = ?{lock}",
            (artifact.dossier_id,),
        )
        if row is None:
            raise PaperAtlasIntegrityError(
                f"dossier {artifact.dossier_id} does not exist"
            )
        dossier_scope = str(row["privacy_scope"])
        if artifact.privacy_scope != dossier_scope:
            raise PaperAtlasPrivacyError(
                f"atlas privacy_scope {artifact.privacy_scope!r} does not match "
                f"dossier privacy_scope {dossier_scope!r}"
            )

    def _lock_generated_asset_registry(self, executor: Any) -> None:
        if self.dialect == "postgres":
            executor.execute(
                "SELECT pg_advisory_xact_lock("
                f"hashtext('{_GENERATED_ASSET_LOCK_NAME}')::bigint)"
            )

    @staticmethod
    def _generated_asset_producer(
        artifact: PaperAtlasArtifact,
        asset: PaperAtlasExplanatoryAsset,
    ) -> dict[str, Any]:
        return {
            "atlas_id": artifact.id,
            "dossier_id": artifact.dossier_id,
            "asset": asset.model_dump(mode="json"),
        }

    @staticmethod
    def _generated_asset_registry_values(
        asset_id: str,
        producers: Sequence[dict[str, Any]],
    ) -> dict[str, Any]:
        unique_producers = {
            _json(producer): producer
            for producer in producers
        }
        ordered_producers = [
            unique_producers[key]
            for key in sorted(unique_producers)
        ]
        raw_json = _json(
            {
                "artifact_role": "explanation_only",
                "asset_id": asset_id,
                "legacy_collision": len(ordered_producers) > 1,
                "producers": ordered_producers,
            }
        )
        identity = hashlib.sha256(
            asset_id.encode("utf-8")
        ).hexdigest()
        created_at = min(
            str(producer["asset"]["created_at"])
            for producer in ordered_producers
        )
        return {
            "artifact_type": _GENERATED_ASSET_ARTIFACT_TYPE,
            "uri": f"paper-atlas://generated/{identity}",
            "content_sha256": _artifact_sha256(raw_json),
            "media_type": None,
            "created_at": created_at,
            "raw_json": raw_json,
        }

    @staticmethod
    def _stored_generated_asset_producers(
        asset_id: str,
        existing: dict[str, Any],
    ) -> list[dict[str, Any]]:
        if str(existing["artifact_type"]) != _GENERATED_ASSET_ARTIFACT_TYPE:
            raise PaperAtlasRecordConflict(
                f"generated explanatory asset {asset_id} collides with "
                f"artifact type {existing['artifact_type']!r}"
            )
        try:
            payload = json.loads(str(existing["raw_json"]))
        except (TypeError, ValueError) as exc:
            raise StoredPaperAtlasDataError(
                f"generated explanatory asset {asset_id} has invalid registry JSON"
            ) from exc
        if (
            isinstance(payload, dict)
            and payload.get("asset_id") == asset_id
            and isinstance(payload.get("producers"), list)
        ):
            producers = payload["producers"]
        elif (
            isinstance(payload, dict)
            and isinstance(payload.get("atlas_id"), str)
            and isinstance(payload.get("dossier_id"), str)
            and isinstance(payload.get("asset"), dict)
        ):
            producers = [
                {
                    "atlas_id": payload["atlas_id"],
                    "dossier_id": payload["dossier_id"],
                    "asset": payload["asset"],
                }
            ]
        else:
            raise StoredPaperAtlasDataError(
                f"generated explanatory asset {asset_id} has invalid provenance"
            )
        if not all(isinstance(producer, dict) for producer in producers):
            raise StoredPaperAtlasDataError(
                f"generated explanatory asset {asset_id} has invalid producers"
            )
        return list(producers)

    def _write_generated_asset_registry(
        self,
        executor: Any,
        asset_id: str,
        values: dict[str, Any],
        *,
        exists: bool,
    ) -> None:
        if not exists:
            executor.execute(
                self._sql(
                    """
                    INSERT INTO artifacts
                      (id, run_id, raw_event_id, artifact_type, uri,
                       content_sha256, media_type, size_bytes, created_at,
                       raw_json)
                    VALUES (?, NULL, NULL, ?, ?, ?, ?, NULL, ?, ?)
                    """
                ),
                (
                    asset_id,
                    values["artifact_type"],
                    values["uri"],
                    values["content_sha256"],
                    values["media_type"],
                    values["created_at"],
                    values["raw_json"],
                ),
            )
            return
        executor.execute(
            self._sql(
                """
                UPDATE artifacts
                SET artifact_type = ?, uri = ?, content_sha256 = ?,
                    media_type = ?, created_at = ?, raw_json = ?
                WHERE id = ?
                """
            ),
            (
                values["artifact_type"],
                values["uri"],
                values["content_sha256"],
                values["media_type"],
                values["created_at"],
                values["raw_json"],
                asset_id,
            ),
        )

    def _reserve_generated_assets(
        self,
        executor: Any,
        artifact: PaperAtlasArtifact,
        *,
        allow_legacy_collisions: bool = False,
    ) -> None:
        for asset in artifact.explanatory_assets:
            producer = self._generated_asset_producer(artifact, asset)
            producer_key = _json(producer)
            existing = self._execute_one(
                executor,
                """
                SELECT artifact_type, uri, content_sha256, media_type,
                       created_at, raw_json
                FROM artifacts
                WHERE id = ?
                """,
                (asset.id,),
            )
            producers = (
                []
                if existing is None
                else self._stored_generated_asset_producers(asset.id, existing)
            )
            known_producers = {_json(item) for item in producers}
            if producer_key not in known_producers and producers:
                if not allow_legacy_collisions:
                    raise PaperAtlasRecordConflict(
                        f"generated explanatory asset {asset.id} already has "
                        "a different producer"
                    )
                producers.append(producer)
            elif not producers:
                producers.append(producer)

            expected = self._generated_asset_registry_values(
                asset.id,
                producers,
            )
            if existing is not None and all(
                existing[field] == value
                for field, value in expected.items()
            ):
                continue
            if existing is not None and not allow_legacy_collisions:
                normalized_producers = {
                    _json(item)
                    for item in self._stored_generated_asset_producers(
                        asset.id,
                        existing,
                    )
                }
                if producer_key not in normalized_producers:
                    raise PaperAtlasRecordConflict(
                        f"generated explanatory asset {asset.id} already has "
                        "a different producer"
                    )
            self._write_generated_asset_registry(
                executor,
                asset.id,
                expected,
                exists=existing is not None,
            )

    def _load_generated_asset_watermark(
        self,
        executor: Any,
    ) -> tuple[dict[str, int], bool]:
        row = self._execute_one(
            executor,
            "SELECT artifact_type, raw_json FROM artifacts WHERE id = ?",
            (_GENERATED_ASSET_WATERMARK_ID,),
        )
        if row is None:
            return {}, False
        if (
            str(row["artifact_type"])
            != _GENERATED_ASSET_WATERMARK_ARTIFACT_TYPE
        ):
            raise PaperAtlasRecordConflict(
                "generated asset watermark id collides with another artifact"
            )
        try:
            payload = json.loads(str(row["raw_json"]))
            raw_versions = payload["atlas_versions"]
            atlas_versions = {
                str(atlas_id): int(version)
                for atlas_id, version in raw_versions.items()
            }
        except (KeyError, TypeError, ValueError) as exc:
            raise StoredPaperAtlasDataError(
                "generated asset watermark contains invalid JSON"
            ) from exc
        if any(version < 0 for version in atlas_versions.values()):
            raise StoredPaperAtlasDataError(
                "generated asset watermark contains a negative version"
            )
        return atlas_versions, True

    def _store_generated_asset_watermark(
        self,
        executor: Any,
        atlas_versions: dict[str, int],
        *,
        exists: bool,
    ) -> None:
        raw_json = _json(
            {
                "schema_version": 1,
                "atlas_versions": atlas_versions,
            }
        )
        values = (
            _GENERATED_ASSET_WATERMARK_ARTIFACT_TYPE,
            "paper-atlas://internal/generated-asset-watermark/v1",
            _artifact_sha256(raw_json),
            "1970-01-01T00:00:00Z",
            raw_json,
        )
        if not exists:
            executor.execute(
                self._sql(
                    """
                    INSERT INTO artifacts
                      (id, run_id, raw_event_id, artifact_type, uri,
                       content_sha256, media_type, size_bytes, created_at,
                       raw_json)
                    VALUES (?, NULL, NULL, ?, ?, ?, NULL, NULL, ?, ?)
                    """
                ),
                (_GENERATED_ASSET_WATERMARK_ID, *values),
            )
            return
        executor.execute(
            self._sql(
                """
                UPDATE artifacts
                SET artifact_type = ?, uri = ?, content_sha256 = ?,
                    created_at = ?, raw_json = ?
                WHERE id = ?
                """
            ),
            (*values, _GENERATED_ASSET_WATERMARK_ID),
        )

    def _synchronize_historical_generated_assets(
        self,
        executor: Any,
    ) -> None:
        atlas_versions, watermark_exists = (
            self._load_generated_asset_watermark(executor)
        )
        atlas_rows = self._execute_all(
            executor,
            "SELECT id FROM paper_atlases ORDER BY id",
        )
        changed = not watermark_exists
        for atlas_row in atlas_rows:
            atlas_id = str(atlas_row["id"])
            current_version = atlas_versions.get(atlas_id, 0)
            rows = self._execute_all(
                executor,
                """
                SELECT *
                FROM paper_atlas_versions
                WHERE atlas_id = ? AND version > ?
                ORDER BY version
                """,
                (atlas_id, current_version),
            )
            for row in rows:
                stored = self._version_from_row(row)
                self._reserve_generated_assets(
                    executor,
                    stored.artifact,
                    allow_legacy_collisions=True,
                )
                current_version = max(current_version, stored.version)
            if rows:
                atlas_versions[atlas_id] = current_version
                changed = True
        if changed:
            self._store_generated_asset_watermark(
                executor,
                atlas_versions,
                exists=watermark_exists,
            )

    def _registered_generated_asset_ids(
        self,
        executor: Any,
        evidence_ids: set[str],
    ) -> set[str]:
        registered: set[str] = set()
        for evidence_id in evidence_ids:
            row = self._execute_one(
                executor,
                "SELECT artifact_type FROM artifacts WHERE id = ?",
                (evidence_id,),
            )
            if (
                row is not None
                and str(row["artifact_type"]) == _GENERATED_ASSET_ARTIFACT_TYPE
            ):
                registered.add(evidence_id)
        return registered

    @staticmethod
    def _privacy_is_compatible(
        evidence_scope: str,
        atlas_scope: str,
    ) -> bool:
        return evidence_scope == "public" or evidence_scope == atlas_scope

    def _validate_evidence_bindings(
        self,
        executor: Any,
        artifact: PaperAtlasArtifact,
    ) -> None:
        evidence_ids = {
            evidence_id
            for record in (*artifact.nodes, *artifact.edges, *artifact.clusters)
            for evidence_id in record.evidence_ids
        }
        evidence_ids.update(
            evidence_id
            for asset in artifact.explanatory_assets
            for evidence_id in asset.input_evidence_ids
        )
        if not evidence_ids:
            return

        generated_ids = {asset.id for asset in artifact.explanatory_assets}
        generated_ids.update(
            self._registered_generated_asset_ids(executor, evidence_ids)
        )
        generated_evidence = evidence_ids.intersection(generated_ids)
        if generated_evidence:
            raise PaperAtlasEvidenceError(
                "generated explanatory assets cannot establish evidence: "
                f"{sorted(generated_evidence)}"
            )

        rows = self._execute_all(
            executor,
            """
            SELECT
              de.evidence_id,
              de.source_document_id,
              de.document_chunk_id,
              de.privacy_scope AS evidence_privacy_scope,
              sd.id AS resolved_document_id,
              sd.privacy_scope AS document_privacy_scope,
              dc.id AS resolved_chunk_id,
              dc.document_id AS chunk_document_id
            FROM dossier_evidence de
            LEFT JOIN document_chunks dc
              ON dc.id = de.document_chunk_id
            LEFT JOIN source_documents sd
              ON sd.id = COALESCE(de.source_document_id, dc.document_id)
            WHERE de.dossier_id = ?
            """,
            (artifact.dossier_id,),
        )
        candidates = {
            evidence_id: [
                row
                for row in rows
                if evidence_id
                in {
                    str(row["evidence_id"]),
                    (
                        str(row["document_chunk_id"])
                        if row["document_chunk_id"] is not None
                        else ""
                    ),
                }
            ]
            for evidence_id in evidence_ids
        }

        for evidence_id in sorted(evidence_ids):
            matches = candidates[evidence_id]
            if not matches:
                raise PaperAtlasEvidenceError(
                    f"evidence {evidence_id!r} is not authorized for dossier "
                    f"{artifact.dossier_id!r}"
                )

            valid_ownership: list[dict[str, Any]] = []
            for row in matches:
                source_document_id = row["source_document_id"]
                document_chunk_id = row["document_chunk_id"]
                if (
                    source_document_id is not None
                    and row["resolved_document_id"] is None
                ):
                    continue
                if (
                    document_chunk_id is not None
                    and row["resolved_chunk_id"] is None
                ):
                    continue
                if (
                    document_chunk_id is not None
                    and row["resolved_document_id"] is None
                ):
                    continue
                if (
                    source_document_id is not None
                    and document_chunk_id is not None
                    and str(row["chunk_document_id"])
                    != str(source_document_id)
                ):
                    continue
                valid_ownership.append(row)

            if not valid_ownership:
                raise PaperAtlasEvidenceError(
                    f"evidence {evidence_id!r} has invalid document/chunk ownership"
                )

            compatible = [
                row
                for row in valid_ownership
                if self._privacy_is_compatible(
                    str(row["evidence_privacy_scope"]),
                    artifact.privacy_scope,
                )
                and (
                    row["document_privacy_scope"] is None
                    or self._privacy_is_compatible(
                        str(row["document_privacy_scope"]),
                        artifact.privacy_scope,
                    )
                )
            ]
            if not compatible:
                raise PaperAtlasPrivacyError(
                    f"evidence {evidence_id!r} is not privacy-compatible with "
                    f"atlas scope {artifact.privacy_scope!r}"
                )

    def _lock_or_create_atlas(
        self,
        executor: Any,
        artifact: PaperAtlasArtifact,
    ) -> None:
        lock = " FOR UPDATE" if self.dialect == "postgres" else ""
        row = self._execute_one(
            executor,
            f"SELECT * FROM paper_atlases WHERE id = ?{lock}",
            (artifact.id,),
        )
        if row is None:
            executor.execute(
                self._sql(
                    """
                    INSERT INTO paper_atlases
                      (id, dossier_id, focal_paper_id, privacy_scope, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """
                ),
                (
                    artifact.id,
                    artifact.dossier_id,
                    artifact.focal_paper_id,
                    artifact.privacy_scope,
                    artifact.created_at.isoformat(),
                ),
            )
            return
        expected = {
            "dossier_id": artifact.dossier_id,
            "focal_paper_id": artifact.focal_paper_id,
            "privacy_scope": artifact.privacy_scope,
        }
        changed = [
            field
            for field, value in expected.items()
            if str(row[field]) != str(value)
        ]
        if changed:
            raise PaperAtlasRecordConflict(
                f"atlas {artifact.id} immutable identity changed: {changed}"
            )

    def _store_nodes(self, executor: Any, artifact: PaperAtlasArtifact) -> None:
        for node in artifact.nodes:
            raw_json = _record_json(node)
            existing = self._execute_one(
                executor,
                "SELECT raw_json FROM paper_nodes WHERE atlas_id = ? AND id = ?",
                (artifact.id, node.id),
            )
            if existing is not None:
                if str(existing["raw_json"]) != raw_json:
                    raise PaperAtlasRecordConflict(
                        f"stable paper node {node.id} cannot be mutated"
                    )
                continue
            executor.execute(
                self._sql(
                    """
                    INSERT INTO paper_nodes
                      (atlas_id, id, node_type, claim_type, confidence,
                       evidence_ids_json, discovery_method, entity_id, document_id,
                       version, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """
                ),
                (
                    artifact.id,
                    node.id,
                    node.node_type,
                    node.claim_type,
                    node.confidence,
                    _json(list(node.evidence_ids)),
                    node.discovery_method,
                    node.entity_id,
                    node.document_id,
                    node.version,
                    raw_json,
                ),
            )

    def _store_edges(self, executor: Any, artifact: PaperAtlasArtifact) -> None:
        for edge in artifact.edges:
            raw_json = _record_json(edge)
            existing = self._execute_one(
                executor,
                "SELECT raw_json FROM paper_edges WHERE atlas_id = ? AND id = ?",
                (artifact.id, edge.id),
            )
            if existing is not None:
                if str(existing["raw_json"]) != raw_json:
                    raise PaperAtlasRecordConflict(
                        f"stable paper edge {edge.id} cannot be mutated"
                    )
                continue
            semantic = self._execute_one(
                executor,
                """
                SELECT id FROM paper_edges
                WHERE atlas_id = ? AND source_id = ? AND target_id = ?
                  AND relation = ? AND discovery_method = ?
                """,
                (
                    artifact.id,
                    edge.source_id,
                    edge.target_id,
                    edge.relation,
                    edge.discovery_method,
                ),
            )
            if semantic is not None:
                raise PaperAtlasRecordConflict(
                    "semantic paper edge already uses stable id "
                    f"{semantic['id']}"
                )
            executor.execute(
                self._sql(
                    """
                    INSERT INTO paper_edges
                      (atlas_id, id, source_id, target_id, relation, claim_type,
                       confidence, evidence_ids_json, discovery_method, version,
                       raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """
                ),
                (
                    artifact.id,
                    edge.id,
                    edge.source_id,
                    edge.target_id,
                    edge.relation,
                    edge.claim_type,
                    edge.confidence,
                    _json(list(edge.evidence_ids)),
                    edge.discovery_method,
                    edge.version,
                    raw_json,
                ),
            )

    def _version_from_row(self, row: dict[str, Any]) -> PaperAtlasVersion:
        payload_json = str(row["payload_json"])
        expected_hash = str(row["payload_sha256"])
        if _artifact_sha256(payload_json) != expected_hash:
            raise StoredPaperAtlasDataError(
                f"paper atlas version {row['id']} payload hash mismatch"
            )
        stored = PaperAtlasVersion(
            str(row["id"]),
            str(row["atlas_id"]),
            int(row["version"]),
            expected_hash,
            str(row["created_at"]),
            payload_json,
        )
        stored.artifact
        return stored

    def save(self, artifact: PaperAtlasArtifact) -> PaperAtlasVersion:
        try:
            validated = PaperAtlasArtifact.model_validate(
                _artifact_payload(artifact)
            )
        except (ValidationError, ValueError, TypeError) as exc:
            raise PaperAtlasIntegrityError(
                f"invalid paper atlas artifact: {exc}"
            ) from exc
        canonical = _canonical_artifact(validated)
        self._validate_graph(canonical)
        payload_json = _artifact_json(canonical)
        content_sha256 = _artifact_sha256(payload_json)

        with self._transaction() as executor:
            self._lock_generated_asset_registry(executor)
            self._synchronize_historical_generated_assets(executor)
            self._require_dossier_privacy(executor, canonical)
            self._reserve_generated_assets(executor, canonical)
            self._validate_evidence_bindings(executor, canonical)
            self._lock_or_create_atlas(executor, canonical)
            existing = self._execute_one(
                executor,
                """
                SELECT * FROM paper_atlas_versions
                WHERE atlas_id = ? AND payload_sha256 = ?
                """,
                (canonical.id, content_sha256),
            )
            if existing is not None:
                return self._version_from_row(existing)

            self._store_nodes(executor, canonical)
            self._store_edges(executor, canonical)
            version_row = self._execute_one(
                executor,
                """
                SELECT COALESCE(MAX(version), 0) AS version
                FROM paper_atlas_versions
                WHERE atlas_id = ?
                """,
                (canonical.id,),
            )
            version = int(version_row["version"] if version_row else 0) + 1
            version_id = "paper_atlas_version_" + hashlib.sha256(
                f"{canonical.id}\0{content_sha256}".encode("utf-8")
            ).hexdigest()[:32]
            executor.execute(
                self._sql(
                    """
                    INSERT INTO paper_atlas_versions
                      (id, atlas_id, version, schema_version, payload_json,
                       payload_sha256, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """
                ),
                (
                    version_id,
                    canonical.id,
                    version,
                    canonical.schema_version,
                    payload_json,
                    content_sha256,
                    canonical.created_at.isoformat(),
                ),
            )
            stored = self._execute_one(
                executor,
                "SELECT * FROM paper_atlas_versions WHERE id = ?",
                (version_id,),
            )
            if stored is None:
                raise PaperAtlasRepositoryError(
                    f"paper atlas version {version_id} was not stored"
                )
            return self._version_from_row(stored)

    def get_version(self, atlas_id: str, version: int) -> PaperAtlasVersion:
        row = self._read_one(
            """
            SELECT * FROM paper_atlas_versions
            WHERE atlas_id = ? AND version = ?
            """,
            (atlas_id, version),
        )
        if row is None:
            raise PaperAtlasNotFound(f"{atlas_id} version {version}")
        return self._version_from_row(row)

    def get_latest(self, atlas_id: str) -> PaperAtlasVersion:
        row = self._read_one(
            """
            SELECT * FROM paper_atlas_versions
            WHERE atlas_id = ?
            ORDER BY version DESC
            LIMIT 1
            """,
            (atlas_id,),
        )
        if row is None:
            raise PaperAtlasNotFound(atlas_id)
        return self._version_from_row(row)
