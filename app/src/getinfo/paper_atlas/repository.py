from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping
from contextlib import contextmanager
from datetime import datetime
from math import isfinite
from typing import Any, Iterator, Literal, Sequence

from pydantic import ValidationError

from getinfo.paper_atlas.models import (
    PaperAtlasArtifact,
    PaperAtlasExplanatoryAsset,
)


_LEGACY_WATERMARK_ARTIFACT_TYPE = (
    "paper_atlas_generated_asset_watermark"
)
_LEGACY_WATERMARK_ID = (
    "getinfo_internal_paper_atlas_generated_asset_watermark_v1"
)
_LEGACY_WATERMARK_URI = (
    "paper-atlas://internal/generated-asset-watermark/v1"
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
        if type(id) is not str or not id.strip():
            raise StoredPaperAtlasDataError(
                "paper atlas version id must be a non-empty string"
            )
        if type(atlas_id) is not str or not atlas_id.strip():
            raise StoredPaperAtlasDataError(
                f"paper atlas version {id} atlas id must be a non-empty string"
            )
        if type(version) is not int or version < 1:
            raise StoredPaperAtlasDataError(
                f"paper atlas version {id} number must be a positive integer"
            )
        if (
            type(content_sha256) is not str
            or len(content_sha256) != 64
            or any(character not in "0123456789abcdef" for character in content_sha256)
        ):
            raise StoredPaperAtlasDataError(
                f"paper atlas version {id} has invalid payload hash"
            )
        if type(payload_json) is not str:
            raise StoredPaperAtlasDataError(
                f"paper atlas version {id} payload must be canonical JSON text"
            )
        if _artifact_sha256(payload_json) != content_sha256:
            raise StoredPaperAtlasDataError(
                f"paper atlas version {id} payload hash mismatch"
            )
        if type(created_at) is not str:
            raise StoredPaperAtlasDataError(
                f"paper atlas version {id} created_at must be an aware timestamp"
            )
        try:
            parsed_created_at = datetime.fromisoformat(
                created_at.replace("Z", "+00:00")
            )
        except ValueError as exc:
            raise StoredPaperAtlasDataError(
                f"paper atlas version {id} created_at is invalid"
            ) from exc
        if parsed_created_at.tzinfo is None:
            raise StoredPaperAtlasDataError(
                f"paper atlas version {id} created_at must be timezone-aware"
            )
        artifact = _artifact_from_canonical_payload(
            payload_json,
            version_id=id,
            atlas_id=atlas_id,
        )
        if created_at != artifact.created_at.isoformat():
            raise StoredPaperAtlasDataError(
                f"paper atlas version {id} created_at mismatches its payload"
            )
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

    def _lock_generated_asset_projection(self, executor: Any) -> None:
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

    def _audit_legacy_generated_asset_watermark(
        self,
        executor: Any,
    ) -> None:
        row = self._execute_one(
            executor,
            """
            SELECT artifact_type, uri, content_sha256, raw_json
            FROM artifacts
            WHERE id = ?
            """,
            (_LEGACY_WATERMARK_ID,),
        )
        if row is None:
            return
        if str(row["artifact_type"]) != _LEGACY_WATERMARK_ARTIFACT_TYPE:
            return

        raw_json = row["raw_json"]
        if type(raw_json) is not str:
            raise StoredPaperAtlasDataError(
                "legacy generated asset watermark JSON is not text"
            )
        try:
            payload = json.loads(raw_json)
            canonical_json = _json(payload)
        except (json.JSONDecodeError, PaperAtlasIntegrityError) as exc:
            raise StoredPaperAtlasDataError(
                "legacy generated asset watermark contains invalid JSON"
            ) from exc
        if canonical_json != raw_json:
            raise StoredPaperAtlasDataError(
                "legacy generated asset watermark JSON is not canonical"
            )
        if (
            type(payload) is not dict
            or set(payload) != {"schema_version", "atlas_versions"}
            or type(payload.get("schema_version")) is not int
            or payload.get("schema_version") != 1
            or type(payload.get("atlas_versions")) is not dict
        ):
            raise StoredPaperAtlasDataError(
                "legacy generated asset watermark has an invalid shape"
            )
        atlas_versions = payload["atlas_versions"]
        if any(
            type(atlas_id) is not str
            or not atlas_id
            or type(version) is not int
            or version < 0
            for atlas_id, version in atlas_versions.items()
        ):
            raise StoredPaperAtlasDataError(
                "legacy generated asset watermark has invalid progress"
            )
        if str(row["uri"]) != _LEGACY_WATERMARK_URI:
            raise StoredPaperAtlasDataError(
                "legacy generated asset watermark has an invalid URI"
            )
        if str(row["content_sha256"]) != _artifact_sha256(raw_json):
            raise StoredPaperAtlasDataError(
                "legacy generated asset watermark hash mismatch"
            )

        actual_rows = self._execute_all(
            executor,
            """
            SELECT atlas_id, MAX(version) AS version
            FROM paper_atlas_versions
            GROUP BY atlas_id
            """,
        )
        actual_versions = {
            str(actual["atlas_id"]): int(actual["version"])
            for actual in actual_rows
        }
        if any(
            atlas_id not in actual_versions
            or version > actual_versions[atlas_id]
            for atlas_id, version in atlas_versions.items()
        ):
            raise StoredPaperAtlasDataError(
                "legacy generated asset watermark progress exceeds history"
            )

        executor.execute(
            self._sql(
                """
                DELETE FROM artifacts
                WHERE id = ? AND artifact_type = ?
                """
            ),
            (_LEGACY_WATERMARK_ID, _LEGACY_WATERMARK_ARTIFACT_TYPE),
        )

    def _validate_generated_asset_projection(
        self,
        executor: Any,
    ) -> None:
        invalid_progress = self._execute_one(
            executor,
            """
            SELECT p.atlas_id
            FROM paper_atlas_generated_asset_progress p
            LEFT JOIN paper_atlas_versions v
              ON v.atlas_id = p.atlas_id
            GROUP BY
              p.atlas_id,
              p.last_processed_version,
              p.projected_version_count
            HAVING p.last_processed_version > COALESCE(MAX(v.version), 0)
                OR p.projected_version_count <> SUM(
                  CASE
                    WHEN v.version <= p.last_processed_version THEN 1
                    ELSE 0
                  END
                )
            LIMIT 1
            """,
        )
        if invalid_progress is not None:
            raise StoredPaperAtlasDataError(
                "generated asset projection progress is inconsistent with history"
            )

        invalid_asset_count = self._execute_one(
            executor,
            """
            SELECT p.atlas_id
            FROM paper_atlas_generated_asset_progress p
            LEFT JOIN paper_atlas_generated_asset_versions av
              ON av.atlas_id = p.atlas_id
             AND av.atlas_version <= p.last_processed_version
            GROUP BY p.atlas_id, p.projected_asset_count
            HAVING p.projected_asset_count <> COUNT(av.asset_id)
            LIMIT 1
            """,
        )
        if invalid_asset_count is not None:
            raise StoredPaperAtlasDataError(
                "generated asset projection is missing version links"
            )

        out_of_progress = self._execute_one(
            executor,
            """
            SELECT av.asset_id
            FROM paper_atlas_generated_asset_versions av
            LEFT JOIN paper_atlas_generated_asset_progress p
              ON p.atlas_id = av.atlas_id
            WHERE p.atlas_id IS NULL
               OR av.atlas_version > p.last_processed_version
            LIMIT 1
            """,
        )
        if out_of_progress is not None:
            raise StoredPaperAtlasDataError(
                "generated asset version link exceeds projection progress"
            )

        dangling_projection = self._execute_one(
            executor,
            """
            SELECT av.asset_id
            FROM paper_atlas_generated_asset_versions av
            LEFT JOIN paper_atlas_generated_asset_producers producer
              ON producer.asset_id = av.asset_id
             AND producer.producer_sha256 = av.producer_sha256
            LEFT JOIN paper_atlas_generated_assets asset
              ON asset.asset_id = av.asset_id
            WHERE producer.asset_id IS NULL OR asset.asset_id IS NULL
            LIMIT 1
            """,
        )
        if dangling_projection is not None:
            raise StoredPaperAtlasDataError(
                "generated asset projection has dangling authority rows"
            )

        orphaned_tombstone = self._execute_one(
            executor,
            """
            SELECT asset.asset_id
            FROM paper_atlas_generated_assets asset
            LEFT JOIN paper_atlas_generated_asset_producers producer
              ON producer.asset_id = asset.asset_id
            WHERE producer.asset_id IS NULL
            LIMIT 1
            """,
        )
        if orphaned_tombstone is not None:
            raise StoredPaperAtlasDataError(
                "generated asset tombstone has no historical producer"
            )

        orphaned_producer = self._execute_one(
            executor,
            """
            SELECT producer.asset_id
            FROM paper_atlas_generated_asset_producers producer
            LEFT JOIN paper_atlas_generated_asset_versions av
              ON av.asset_id = producer.asset_id
             AND av.producer_sha256 = producer.producer_sha256
            WHERE av.asset_id IS NULL
            LIMIT 1
            """,
        )
        if orphaned_producer is not None:
            raise StoredPaperAtlasDataError(
                "generated asset authority is not bound to immutable history"
            )

    def _reserve_generated_assets(
        self,
        executor: Any,
        artifact: PaperAtlasArtifact,
        *,
        allow_legacy_collisions: bool = False,
    ) -> dict[str, str]:
        producer_hashes: dict[str, str] = {}
        for asset in artifact.explanatory_assets:
            producer = self._generated_asset_producer(artifact, asset)
            producer_json = _json(producer)
            producer_sha256 = _artifact_sha256(producer_json)
            producer_hashes[asset.id] = producer_sha256
            existing_producers = self._execute_all(
                executor,
                """
                SELECT producer_sha256, asset_json
                FROM paper_atlas_generated_asset_producers
                WHERE asset_id = ?
                ORDER BY producer_sha256
                """,
                (asset.id,),
            )
            matching = [
                row
                for row in existing_producers
                if str(row["producer_sha256"]) == producer_sha256
            ]
            if matching:
                if str(matching[0]["asset_json"]) != producer_json:
                    raise StoredPaperAtlasDataError(
                        f"generated explanatory asset {asset.id} has "
                        "a producer hash collision"
                    )
                continue
            if existing_producers and not allow_legacy_collisions:
                raise PaperAtlasRecordConflict(
                    f"generated explanatory asset {asset.id} already has "
                    "a different producer"
                )
            tombstone = self._execute_one(
                executor,
                """
                SELECT asset_id
                FROM paper_atlas_generated_assets
                WHERE asset_id = ?
                """,
                (asset.id,),
            )
            if tombstone is None:
                executor.execute(
                    self._sql(
                        """
                        INSERT INTO paper_atlas_generated_assets
                          (asset_id, first_generated_at)
                        VALUES (?, ?)
                        """
                    ),
                    (asset.id, asset.created_at.isoformat()),
                )
            executor.execute(
                self._sql(
                    """
                    INSERT INTO paper_atlas_generated_asset_producers
                      (asset_id, producer_sha256, atlas_id, dossier_id,
                       asset_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """
                ),
                (
                    asset.id,
                    producer_sha256,
                    artifact.id,
                    artifact.dossier_id,
                    producer_json,
                    asset.created_at.isoformat(),
                ),
            )
        return producer_hashes

    def _project_generated_asset_version(
        self,
        executor: Any,
        artifact: PaperAtlasArtifact,
        version: int,
        *,
        allow_legacy_collisions: bool,
        progress: tuple[int, int, int],
    ) -> tuple[int, int, int]:
        last_version, version_count, asset_count = progress
        if version != last_version + 1:
            raise StoredPaperAtlasDataError(
                f"paper atlas {artifact.id} generated asset progress "
                f"expected version {last_version + 1}, found {version}"
            )
        producer_hashes = self._reserve_generated_assets(
            executor,
            artifact,
            allow_legacy_collisions=allow_legacy_collisions,
        )
        for asset in artifact.explanatory_assets:
            producer_sha256 = producer_hashes[asset.id]
            existing = self._execute_one(
                executor,
                """
                SELECT producer_sha256
                FROM paper_atlas_generated_asset_versions
                WHERE atlas_id = ? AND atlas_version = ? AND asset_id = ?
                """,
                (artifact.id, version, asset.id),
            )
            if existing is not None:
                if str(existing["producer_sha256"]) != producer_sha256:
                    raise StoredPaperAtlasDataError(
                        f"paper atlas {artifact.id} version {version} has "
                        f"conflicting generated asset {asset.id}"
                    )
                continue
            executor.execute(
                self._sql(
                    """
                    INSERT INTO paper_atlas_generated_asset_versions
                      (atlas_id, atlas_version, asset_id, producer_sha256)
                    VALUES (?, ?, ?, ?)
                    """
                ),
                (artifact.id, version, asset.id, producer_sha256),
            )
        return (
            version,
            version_count + 1,
            asset_count + len(artifact.explanatory_assets),
        )

    def _store_generated_asset_progress(
        self,
        executor: Any,
        atlas_id: str,
        progress: tuple[int, int, int],
        *,
        exists: bool,
        updated_at: str,
    ) -> None:
        last_version, version_count, asset_count = progress
        if not exists:
            executor.execute(
                self._sql(
                    """
                    INSERT INTO paper_atlas_generated_asset_progress
                      (atlas_id, last_processed_version,
                       projected_version_count, projected_asset_count,
                       updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """
                ),
                (
                    atlas_id,
                    last_version,
                    version_count,
                    asset_count,
                    updated_at,
                ),
            )
            return
        executor.execute(
            self._sql(
                """
                UPDATE paper_atlas_generated_asset_progress
                SET last_processed_version = ?,
                    projected_version_count = ?,
                    projected_asset_count = ?,
                    updated_at = ?
                WHERE atlas_id = ?
                """
            ),
            (
                last_version,
                version_count,
                asset_count,
                updated_at,
                atlas_id,
            ),
        )

    def _synchronize_historical_generated_assets(
        self,
        executor: Any,
    ) -> None:
        self._audit_legacy_generated_asset_watermark(executor)
        self._validate_generated_asset_projection(executor)
        rows = self._execute_all(
            executor,
            """
            SELECT
              v.*,
              COALESCE(p.last_processed_version, 0) AS projected_last_version,
              COALESCE(p.projected_version_count, 0)
                AS projected_version_count,
              COALESCE(p.projected_asset_count, 0)
                AS projected_asset_count,
              CASE WHEN p.atlas_id IS NULL THEN 0 ELSE 1 END
                AS progress_exists
            FROM paper_atlas_versions v
            LEFT JOIN paper_atlas_generated_asset_progress p
              ON p.atlas_id = v.atlas_id
            WHERE v.version > COALESCE(p.last_processed_version, 0)
            ORDER BY v.atlas_id, v.version
            """,
        )
        active_atlas_id: str | None = None
        progress = (0, 0, 0)
        progress_exists = False
        updated_at = ""
        for row in rows:
            atlas_id = str(row["atlas_id"])
            if active_atlas_id != atlas_id:
                if active_atlas_id is not None:
                    self._store_generated_asset_progress(
                        executor,
                        active_atlas_id,
                        progress,
                        exists=progress_exists,
                        updated_at=updated_at,
                    )
                active_atlas_id = atlas_id
                progress = (
                    int(row["projected_last_version"]),
                    int(row["projected_version_count"]),
                    int(row["projected_asset_count"]),
                )
                progress_exists = bool(row["progress_exists"])
            stored = self._version_from_row(row)
            progress = self._project_generated_asset_version(
                executor,
                stored.artifact,
                stored.version,
                allow_legacy_collisions=True,
                progress=progress,
            )
            updated_at = stored.created_at
        if active_atlas_id is not None:
            self._store_generated_asset_progress(
                executor,
                active_atlas_id,
                progress,
                exists=progress_exists,
                updated_at=updated_at,
            )

    def _project_current_generated_asset_version(
        self,
        executor: Any,
        artifact: PaperAtlasArtifact,
        version: int,
    ) -> None:
        row = self._execute_one(
            executor,
            """
            SELECT last_processed_version, projected_version_count,
                   projected_asset_count
            FROM paper_atlas_generated_asset_progress
            WHERE atlas_id = ?
            """,
            (artifact.id,),
        )
        progress = (
            (0, 0, 0)
            if row is None
            else (
                int(row["last_processed_version"]),
                int(row["projected_version_count"]),
                int(row["projected_asset_count"]),
            )
        )
        progress = self._project_generated_asset_version(
            executor,
            artifact,
            version,
            allow_legacy_collisions=False,
            progress=progress,
        )
        self._store_generated_asset_progress(
            executor,
            artifact.id,
            progress,
            exists=row is not None,
            updated_at=artifact.created_at.isoformat(),
        )

    def _registered_generated_asset_ids(
        self,
        executor: Any,
        evidence_ids: set[str],
    ) -> set[str]:
        if not evidence_ids:
            return set()
        placeholders = ",".join("?" for _ in evidence_ids)
        rows = self._execute_all(
            executor,
            f"""
            SELECT asset_id
            FROM paper_atlas_generated_assets
            WHERE asset_id IN ({placeholders})
            """,
            tuple(sorted(evidence_ids)),
        )
        return {str(row["asset_id"]) for row in rows}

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
        return PaperAtlasVersion(
            row["id"],
            row["atlas_id"],
            row["version"],
            row["payload_sha256"],
            row["created_at"],
            row["payload_json"],
        )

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
            self._lock_generated_asset_projection(executor)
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
            self._project_current_generated_asset_version(
                executor,
                canonical,
                version,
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
