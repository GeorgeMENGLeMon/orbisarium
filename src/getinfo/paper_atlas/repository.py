from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import weakref
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from typing import Any, Iterator, Literal, Sequence

from pydantic import ValidationError

from getinfo.paper_atlas.authority import (
    PAPER_NOVELTY_ALGORITHM_VERSION,
    PAPER_NOVELTY_TRANSFORM_ID,
    PAPER_OPPORTUNITY_ALGORITHM_VERSION,
    PAPER_OPPORTUNITY_TRANSFORM_ID,
    RepositoryPaperAuthority,
    is_exact_opportunity_source_receipt,
    require_repository_paper_authority,
)
from getinfo.paper_atlas.authority_models import EvidenceAuthorityIntegrityError
from getinfo.paper_atlas.analysis_provenance import (
    TASK23_EXECUTION_VERSION,
    TASK23_PRODUCER_VERSION,
    Task23EvidenceReceiptBinding,
    Task23ProducerExecutionRecord,
    Task23ProducerReceipt,
    producer_kind_for_output,
)
from getinfo.paper_atlas.integrity import (
    EvidenceReceipt,
    RELATION_ENDPOINT_INPUT_SCHEMA,
    RELATION_PAIR_ASSERTION_SCHEMA,
    content_sha256,
    canonical_json,
    hmac_sha256,
    relation_pair_assertion_payload,
    relation_source_payload_sha256,
)
from getinfo.paper_atlas.models import (
    PAPER_ATLAS_CURRENT_SCHEMA_VERSION,
    PAPER_RELATION_ENDPOINT_TYPES,
    PaperAtlasArtifact,
    PaperAtlasExplanatoryAsset,
)
from getinfo.paper_atlas.opportunities import (
    OpportunityAnalyzer,
    opportunity_derivation_claim_payload,
    opportunity_generated_design,
)
from getinfo.paper_atlas.production_capabilities import (
    require_task23_execution_capability,
)
from getinfo.paper_atlas.relation_authority import relation_claim_payload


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


def _analysis_output_evidence_ids(value: object) -> tuple[str, ...]:
    """Collect every source or transform receipt referenced by an output."""

    evidence_ids: set[str] = set()
    authority_receipt_ids: set[str] = set()

    def visit(item: object) -> None:
        if isinstance(item, dict):
            for key, nested in item.items():
                if key == "evidence_ids" and isinstance(
                    nested, (list, tuple)
                ):
                    evidence_ids.update(
                        str(entry)
                        for entry in nested
                        if str(entry).strip()
                    )
                elif key == "authority_receipt_id" and nested:
                    authority_receipt_ids.add(str(nested))
                else:
                    visit(nested)
        elif isinstance(item, (list, tuple)):
            for nested in item:
                visit(nested)

    visit(value)
    return tuple(sorted(evidence_ids | authority_receipt_ids))


@dataclass(frozen=True)
class _AuthorityBindingSeal:
    authority_object_id: int
    authority_instance_id: str
    repository_uuid: str
    repository_binding_sha256: str
    attestation_sha256: str
    signature_sha256: str


_AUTHORITY_BINDING_LOCK = threading.RLock()
_AUTHORITY_BINDINGS: weakref.WeakKeyDictionary[
    object,
    _AuthorityBindingSeal | None,
] = weakref.WeakKeyDictionary()


def _register_authority_binding(
    repository: object,
    seal: _AuthorityBindingSeal | None,
) -> None:
    with _AUTHORITY_BINDING_LOCK:
        _AUTHORITY_BINDINGS[repository] = seal


def _registered_authority_binding(
    repository: object,
) -> tuple[bool, _AuthorityBindingSeal | None]:
    with _AUTHORITY_BINDING_LOCK:
        if repository not in _AUTHORITY_BINDINGS:
            return False, None
        return True, _AUTHORITY_BINDINGS[repository]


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
    novelty_deltas = tuple(
        sorted(
            (
                item.model_copy(
                    update={
                        "evidence_ids": tuple(sorted(item.evidence_ids)),
                        "focal_chunk_ids": tuple(
                            sorted(item.focal_chunk_ids)
                        ),
                        "comparison_chunk_ids": tuple(
                            sorted(item.comparison_chunk_ids)
                        ),
                    }
                )
                for item in artifact.novelty_deltas
            ),
            key=lambda item: item.id,
        )
    )
    opportunity_hypotheses = tuple(
        sorted(
            (
                item.model_copy(
                    update={
                        "evidence_ids": tuple(sorted(item.evidence_ids)),
                        "failure_modes": tuple(sorted(item.failure_modes)),
                    }
                )
                for item in artifact.opportunity_hypotheses
            ),
            key=lambda item: item.id,
        )
    )
    return artifact.model_copy(
        update={
            "nodes": nodes,
            "edges": edges,
            "clusters": clusters,
            "explanatory_assets": explanatory_assets,
            "novelty_deltas": novelty_deltas,
            "opportunity_hypotheses": opportunity_hypotheses,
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

    _SEALED_AUTHORITY_FIELDS = frozenset(
        {
            "_authority",
            "_authority_attestation",
            "_authority_binding_seal",
            "_authority_binding_sealed",
        }
    )

    def __setattr__(self, name: str, value: object) -> None:
        if (
            name in self._SEALED_AUTHORITY_FIELDS
            and self.__dict__.get("_authority_binding_sealed") is True
        ):
            raise AttributeError("repository authority binding is sealed")
        object.__setattr__(self, name, value)

    def __init__(
        self,
        connection: Any,
        *,
        dialect: Literal["sqlite", "postgres"],
        authority: RepositoryPaperAuthority | None = None,
    ) -> None:
        if dialect not in {"sqlite", "postgres"}:
            raise ValueError("dialect must be sqlite or postgres")
        self._authority_binding_sealed = False
        self.connection = connection
        self.dialect = dialect
        self._authority = require_repository_paper_authority(
            authority,
            allow_none=True,
        )
        self._authority_attestation = (
            None
            if self._authority is None
            else self._authority.repository_attestation
        )
        authority_binding_seal = (
            None
            if self._authority_attestation is None
            else _AuthorityBindingSeal(
                authority_object_id=id(self._authority),
                authority_instance_id=(
                    self._authority_attestation.authority_instance_id
                ),
                repository_uuid=self._authority_attestation.repository_uuid,
                repository_binding_sha256=(
                    self._authority_attestation.repository_binding_sha256
                ),
                attestation_sha256=(
                    self._authority_attestation.attestation_sha256
                ),
                signature_sha256=(
                    self._authority_attestation.signature_sha256
                ),
            )
        )
        if authority is not None and authority.dialect != dialect:
            raise ValueError(
                "Paper Atlas repository and authority dialects must match"
            )
        if dialect == "sqlite":
            self.connection.execute("PRAGMA foreign_keys = ON")
        _register_authority_binding(self, authority_binding_seal)
        self._authority_binding_sealed = True

    @property
    def authority(self) -> RepositoryPaperAuthority | None:
        return self._authority

    def validate_authority(
        self,
        executor: Any | None = None,
    ) -> RepositoryPaperAuthority | None:
        registered, seal = _registered_authority_binding(self)
        authority = require_repository_paper_authority(
            self._authority,
            allow_none=True,
            verify_repository=executor is None,
        )
        if not registered:
            raise EvidenceAuthorityIntegrityError(
                "repository authority violates its immutable construction seal"
            )
        if seal is None and authority is None:
            return None
        if seal is None or authority is None:
            raise EvidenceAuthorityIntegrityError(
                "repository authority violates its immutable construction seal"
            )
        current = (
            authority.repository_attestation
            if executor is None
            else self._authority_attestation
        )
        pinned = self._authority_attestation
        if (
            pinned is None
            or id(authority) != seal.authority_object_id
            or current != pinned
            or (
                current.authority_instance_id,
                current.repository_uuid,
                current.repository_binding_sha256,
                current.attestation_sha256,
                current.signature_sha256,
            )
            != (
                seal.authority_instance_id,
                seal.repository_uuid,
                seal.repository_binding_sha256,
                seal.attestation_sha256,
                seal.signature_sha256,
            )
        ):
            raise EvidenceAuthorityIntegrityError(
                "repository authority violates its immutable construction seal"
            )
        if executor is not None:
            authority.verify_repository_executor(executor)
        return authority

    def _sql(self, statement: str) -> str:
        return statement if self.dialect == "sqlite" else statement.replace("?", "%s")

    def _lock_task23_source_scope(
        self,
        executor: Any,
        *,
        source_atlas_version_id: str,
    ) -> None:
        """Freeze one producer scope and its canonical source identity inputs."""

        if self.dialect != "postgres":
            return
        lock_key = int.from_bytes(
            hashlib.sha256(
                (
                    "paper-atlas-task23-source-scope:"
                    + source_atlas_version_id
                ).encode("utf-8")
            ).digest()[:8],
            "big",
            signed=True,
        )
        executor.execute(
            "SELECT pg_advisory_xact_lock(%s)",
            (lock_key,),
        )
        executor.execute(
            """
            LOCK TABLE
              source_documents,
              source_identity_aliases_v2,
              source_universe_sources,
              source_identity_evidence
            IN SHARE MODE
            """
        )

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
                self.validate_authority(self.connection)
                yield self.connection
                self.connection.commit()
            except Exception:
                if self.connection.in_transaction:
                    self.connection.rollback()
                raise
            return
        with self.connection.transaction():
            with self.connection.cursor() as cursor:
                self.validate_authority(cursor)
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
                _row_dict(cursor, row) or {}
                for row in cursor.fetchall()
            ]
        with self._transaction() as cursor:
            cursor.execute(self._sql(statement), tuple(params))
            return [
                _row_dict(cursor, row) or {}
                for row in cursor.fetchall()
            ]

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
                (
                    edge.relation_receipt_id
                    if edge.claim_type == "computed_relation"
                    else ""
                ),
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
            source_type = next(
                node.node_type
                for node in artifact.nodes
                if node.id == edge.source_id
            )
            target_type = next(
                node.node_type
                for node in artifact.nodes
                if node.id == edge.target_id
            )
            allowed_source, allowed_target = PAPER_RELATION_ENDPOINT_TYPES[
                edge.relation
            ]
            if (
                source_type not in allowed_source
                or target_type not in allowed_target
            ):
                raise PaperAtlasIntegrityError(
                    f"edge {edge.id} relation {edge.relation} has incompatible "
                    f"endpoint types {source_type}->{target_type}"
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

        novelty_ids = [item.id for item in artifact.novelty_deltas]
        if _duplicates(novelty_ids):
            raise PaperAtlasIntegrityError("duplicate novelty delta ids")
        opportunity_ids = [
            item.id for item in artifact.opportunity_hypotheses
        ]
        if _duplicates(opportunity_ids):
            raise PaperAtlasIntegrityError(
                "duplicate opportunity hypothesis ids"
            )
        for item in artifact.novelty_deltas:
            if item.dossier_id != artifact.dossier_id:
                raise PaperAtlasIntegrityError(
                    f"novelty {item.id} belongs to another dossier"
                )
            if item.privacy_scope != artifact.privacy_scope:
                raise PaperAtlasPrivacyError(
                    f"novelty {item.id} privacy scope does not match atlas"
                )
            if {
                item.focal_paper_id,
                item.comparison_paper_id,
            } - node_id_set:
                raise PaperAtlasIntegrityError(
                    f"novelty {item.id} references unresolved papers"
                )
        for item in artifact.opportunity_hypotheses:
            if item.dossier_id != artifact.dossier_id:
                raise PaperAtlasIntegrityError(
                    f"opportunity {item.id} belongs to another dossier"
                )
            if item.privacy_scope != artifact.privacy_scope:
                raise PaperAtlasPrivacyError(
                    f"opportunity {item.id} privacy scope does not match atlas"
                )
            if item.expires_at <= artifact.created_at:
                raise PaperAtlasIntegrityError(
                    f"opportunity {item.id} is expired at atlas creation"
                )

    def _authority_receipt(
        self,
        executor: Any,
        receipt_id: str,
        *,
        visited: set[str] | None = None,
    ) -> Any:
        authority = self.validate_authority(executor)
        if authority is None:
            raise PaperAtlasIntegrityError(
                "issuer-bound Paper Atlas authority is required"
            )
        row = self._execute_one(
            executor,
            "SELECT * FROM paper_authority_receipts WHERE id = ?",
            (receipt_id,),
        )
        if row is None:
            raise PaperAtlasIntegrityError(
                f"authority receipt {receipt_id} does not exist"
            )
        try:
            receipt = authority.verify_stored_receipt_row(
                row,
                executor=executor,
            )
        except EvidenceAuthorityIntegrityError as exc:
            raise PaperAtlasIntegrityError(
                f"authority receipt {receipt_id} failed signature verification"
            ) from exc
        if receipt.issuer_id != authority.issuer_id:
            raise PaperAtlasIntegrityError(
                f"authority receipt {receipt_id} has the wrong issuer"
            )
        seen = visited if visited is not None else set()
        if receipt_id in seen:
            raise PaperAtlasIntegrityError(
                f"authority receipt dependency cycle at {receipt_id}"
            )
        seen.add(receipt_id)
        for input_id in receipt.input_receipt_ids:
            self._authority_receipt(
                executor,
                input_id,
                visited=seen,
            )
        seen.remove(receipt_id)
        return receipt

    @staticmethod
    def _replay_relation_score(edge: Any) -> float:
        inputs = dict(edge.relation_inputs or {})
        relation = edge.relation
        if relation in {
            "benchmark_overlap",
            "bibliographic_coupling",
            "co_citation",
            "dataset_overlap",
            "method_component_overlap",
            "same_lab",
            "shared_author",
        }:
            numerator = float(
                inputs.get(
                    "intersection_count",
                    inputs.get("shared_citing_count", 0),
                )
            )
            denominator = float(
                inputs.get(
                    "union_count",
                    inputs.get("citing_union_count", 0),
                )
            )
            if denominator <= 0:
                raise PaperAtlasIntegrityError(
                    f"relation {edge.id} has an invalid denominator"
                )
            return numerator / denominator
        if relation == "benchmark_disagreement":
            focal = float(inputs["normalized_focal_value"])
            target = float(inputs["normalized_target_value"])
            difference = abs(focal - target)
            declared = float(inputs["normalized_absolute_difference"])
            if abs(difference - declared) > 1e-12:
                raise PaperAtlasIntegrityError(
                    f"relation {edge.id} benchmark difference does not replay"
                )
            return min(1.0, difference)
        if relation == "semantic_neighbor":
            return float(inputs["similarity"])
        return float(edge.relation_score)

    def _validate_relation_authority(
        self,
        executor: Any,
        artifact: PaperAtlasArtifact,
    ) -> None:
        authority = self.validate_authority(executor)
        node_types = {node.id: node.node_type for node in artifact.nodes}
        for edge in artifact.edges:
            if edge.claim_type == "fact":
                if authority is None:
                    continue
                if edge.relation_receipt_id is None:
                    raise PaperAtlasIntegrityError(
                        f"factual edge {edge.id} has no relation receipt"
                    )
                receipt = self._authority_receipt(
                    executor,
                    edge.relation_receipt_id,
                )
                expected_binding = (
                    edge.relation_receipt_issuer_id,
                    edge.relation_receipt_sha256,
                    edge.relation_receipt_signature_sha256,
                )
                actual_binding = (
                    receipt.issuer_id,
                    receipt.receipt_sha256,
                    receipt.signature_sha256,
                )
                payload = dict(receipt.claim_payload)
                try:
                    relation_source_payload_sha256(payload)
                    canonical_pair = relation_pair_assertion_payload(
                        subject_id=payload.get("subject_id"),
                        object_id=payload.get("object_id"),
                        predicate=payload.get("predicate"),
                        observation=payload.get("observation"),
                    )
                except (TypeError, ValueError) as exc:
                    raise PaperAtlasIntegrityError(
                        f"factual edge {edge.id} terminal source payload "
                        "is invalid"
                    ) from exc
                if (
                    expected_binding != actual_binding
                    or receipt.id not in edge.evidence_ids
                    or receipt.receipt_type != "source"
                    or receipt.extraction_id is None
                    or receipt.purpose != "relation"
                    or payload.get("schema")
                    != RELATION_PAIR_ASSERTION_SCHEMA
                    or canonical_pair != payload
                    or canonical_pair["subject_id"] != edge.source_id
                    or canonical_pair["object_id"] != edge.target_id
                    or canonical_pair["predicate"] != edge.relation
                ):
                    raise PaperAtlasIntegrityError(
                        f"factual edge {edge.id} terminal source payload "
                        "does not match the stored relation"
                    )
                for evidence_id in edge.evidence_ids:
                    terminal = self._authority_receipt(
                        executor,
                        evidence_id,
                    )
                    terminal_payload = dict(terminal.claim_payload)
                    if (
                        terminal.receipt_type != "source"
                        or terminal.extraction_id is None
                        or terminal.purpose != "relation"
                        or terminal_payload != payload
                    ):
                        raise PaperAtlasIntegrityError(
                            f"factual edge {edge.id} terminal source payload "
                            "does not match the stored relation"
                        )
                continue
            if edge.claim_type != "computed_relation":
                continue
            if edge.relation_receipt_id is None:
                raise PaperAtlasIntegrityError(
                    f"computed edge {edge.id} has no relation receipt"
                )
            receipt = self._authority_receipt(
                executor,
                edge.relation_receipt_id,
            )
            expected_binding = (
                edge.relation_receipt_issuer_id,
                edge.relation_receipt_sha256,
                edge.relation_receipt_signature_sha256,
            )
            actual_binding = (
                receipt.issuer_id,
                receipt.receipt_sha256,
                receipt.signature_sha256,
            )
            if expected_binding != actual_binding:
                raise PaperAtlasIntegrityError(
                    f"computed edge {edge.id} receipt binding mismatch"
                )
            if (
                receipt.purpose != "relation"
                or receipt.receipt_type != "governed_transform"
                or receipt.transform_id
                != "paper-relation-computation.v1"
                or receipt.subject_id != edge.source_id
                or receipt.object_id != edge.target_id
                or receipt.predicate != edge.relation
                or tuple(receipt.input_receipt_ids)
                != tuple(sorted(set(edge.evidence_ids)))
            ):
                raise PaperAtlasIntegrityError(
                    f"computed edge {edge.id} receipt claim mismatch"
                )
            endpoint_coverage: set[str] = set()
            for evidence_id in edge.evidence_ids:
                terminal = self._authority_receipt(
                    executor,
                    evidence_id,
                )
                payload = dict(terminal.claim_payload)
                try:
                    relation_source_payload_sha256(payload)
                except (TypeError, ValueError) as exc:
                    raise PaperAtlasIntegrityError(
                        f"computed edge {edge.id} has an invalid endpoint "
                        "source payload"
                    ) from exc
                paper_id = str(payload.get("paper_id") or "")
                if (
                    terminal.receipt_type != "source"
                    or terminal.extraction_id is None
                    or terminal.purpose != "relation"
                    or payload.get("schema")
                    != RELATION_ENDPOINT_INPUT_SCHEMA
                    or payload.get("predicate") != edge.relation
                    or paper_id not in {edge.source_id, edge.target_id}
                    or terminal.subject_id != paper_id
                    or terminal.object_id != paper_id
                ):
                    raise PaperAtlasIntegrityError(
                        f"computed edge {edge.id} endpoint source payload "
                        "does not match the stored relation"
                    )
                endpoint_coverage.add(paper_id)
            if endpoint_coverage != {edge.source_id, edge.target_id}:
                raise PaperAtlasIntegrityError(
                    f"computed edge {edge.id} does not have exact endpoint "
                    "source payloads"
                )
            expected_claim = relation_claim_payload(
                source_id=edge.source_id,
                target_id=edge.target_id,
                relation=edge.relation,
                claim_type=edge.claim_type,
                status="accepted",
                score=float(edge.relation_score),
                confidence=edge.confidence,
                evidence_ids=tuple(sorted(set(edge.evidence_ids))),
                discovery_method=edge.discovery_method,
                algorithm_version=str(edge.relation_algorithm_version),
                inputs=dict(edge.relation_inputs or {}),
                source_node_type=node_types[edge.source_id],
                target_node_type=node_types[edge.target_id],
                blockers=(),
            )
            if receipt.claim_payload_sha256 != content_sha256(expected_claim):
                raise PaperAtlasIntegrityError(
                    f"computed edge {edge.id} receipt payload mismatch"
                )
            replayed_score = self._replay_relation_score(edge)
            if (
                edge.relation_score is None
                or abs(replayed_score - edge.relation_score) > 1e-12
                or abs(edge.confidence - edge.relation_score) > 1e-12
            ):
                raise PaperAtlasIntegrityError(
                    f"computed edge {edge.id} score does not replay"
                )

    def _validate_task3_authority(
        self,
        executor: Any,
        artifact: PaperAtlasArtifact,
    ) -> None:
        for item in artifact.novelty_deltas:
            self._reject_generic_derived_task3_evidence(
                executor,
                record_type="novelty",
                record_id=item.id,
                evidence_ids=item.evidence_ids,
            )
            binding = (
                item.authority_receipt_id,
                item.authority_issuer_id,
                item.authority_receipt_sha256,
                item.authority_signature_sha256,
            )
            if not any(binding):
                raise PaperAtlasIntegrityError(
                    f"novelty {item.id} has no authority receipt"
                )
            if not all(binding):
                raise PaperAtlasIntegrityError(
                    f"novelty {item.id} has an incomplete authority receipt"
                )
            receipt = self._authority_receipt(
                executor,
                str(item.authority_receipt_id),
            )
            expected_kind = (
                "unproven_novelty_hypothesis"
                if item.delta_type == "unproven"
                else "novelty_computation"
            )
            if (
                receipt.authorized is not True
                or receipt.receipt_type != "governed_transform"
                or receipt.transform_id != PAPER_NOVELTY_TRANSFORM_ID
                or receipt.kind != expected_kind
                or receipt.source_span
                != (
                    "derived:novelty:"
                    + PAPER_NOVELTY_ALGORITHM_VERSION
                )
                or item.authority_authorized is not True
                or item.authority_receipt_type
                != "governed_transform"
                or item.authority_transform_id
                != PAPER_NOVELTY_TRANSFORM_ID
                or item.authority_kind != expected_kind
            ):
                raise PaperAtlasIntegrityError(
                    f"novelty {item.id} authority receipt must be an "
                    "authorized governed transform"
                )
            if (
                (
                    receipt.issuer_id,
                    receipt.receipt_sha256,
                    receipt.signature_sha256,
                )
                != binding[1:]
                or receipt.purpose != "novelty"
                or receipt.subject_id != item.focal_paper_id
                or receipt.object_id != item.comparison_paper_id
                or receipt.predicate != "novelty_delta"
                or tuple(receipt.input_receipt_ids)
                != tuple(sorted(set(item.evidence_ids)))
            ):
                raise PaperAtlasIntegrityError(
                    f"novelty {item.id} receipt binding mismatch"
                )
            claim = {
                "delta_id": item.id,
                "focal_paper_id": item.focal_paper_id,
                "comparison_paper_id": item.comparison_paper_id,
                "component_type": item.component_type,
                "delta_type": item.delta_type,
                "basis": item.basis,
                "explanation": item.explanation,
                "focal_chunk_ids": list(item.focal_chunk_ids),
                "comparison_chunk_ids": list(
                    item.comparison_chunk_ids
                ),
                "evidence_ids": list(item.evidence_ids),
                "confidence": item.confidence,
                "blockers": list(item.blockers),
            }
            if receipt.claim_payload_sha256 != content_sha256(claim):
                raise PaperAtlasIntegrityError(
                    f"novelty {item.id} receipt payload mismatch"
                )
            authority = self.validate_authority(executor)
            if authority is None:
                raise PaperAtlasIntegrityError(
                    f"novelty {item.id} has no repository authority"
                )
            try:
                authority.verify_novelty_receipt(
                    receipt,
                    expected_claim=claim,
                    executor=executor,
                )
            except EvidenceAuthorityIntegrityError as exc:
                raise PaperAtlasIntegrityError(
                    f"novelty {item.id} deterministic replay failed"
                ) from exc

        for item in artifact.opportunity_hypotheses:
            self._reject_generic_derived_task3_evidence(
                executor,
                record_type="opportunity",
                record_id=item.id,
                evidence_ids=item.evidence_ids,
            )
            binding = (
                item.authority_receipt_id,
                item.authority_issuer_id,
                item.authority_receipt_sha256,
                item.authority_signature_sha256,
            )
            if not any(binding):
                raise PaperAtlasIntegrityError(
                    f"opportunity {item.id} has no authority receipt"
                )
            if not all(binding):
                raise PaperAtlasIntegrityError(
                    f"opportunity {item.id} has an incomplete authority receipt"
                )
            receipt = self._authority_receipt(
                executor,
                str(item.authority_receipt_id),
            )
            if (
                receipt.authorized is not True
                or receipt.receipt_type != "governed_transform"
                or receipt.transform_id != PAPER_OPPORTUNITY_TRANSFORM_ID
                or receipt.kind != "opportunity_hypothesis"
                or receipt.source_span
                != (
                    "derived:opportunity:"
                    + PAPER_OPPORTUNITY_ALGORITHM_VERSION
                )
            ):
                raise PaperAtlasIntegrityError(
                    f"opportunity {item.id} receipt is not the dedicated "
                    "governed transform"
                )
            if (
                (
                    receipt.issuer_id,
                    receipt.receipt_sha256,
                    receipt.signature_sha256,
                )
                != binding[1:]
                or receipt.purpose != "opportunity"
                or receipt.subject_id != item.id
                or receipt.object_id != item.id
                or receipt.predicate != item.source_kind
                or tuple(receipt.input_receipt_ids)
                != tuple(sorted(set(item.evidence_ids)))
            ):
                raise PaperAtlasIntegrityError(
                    f"opportunity {item.id} receipt binding mismatch"
                )
            source_receipts = tuple(
                self._authority_receipt(executor, evidence_id)
                for evidence_id in item.evidence_ids
            )
            if any(
                not is_exact_opportunity_source_receipt(
                    source_receipt,
                    dossier_id=artifact.dossier_id,
                    privacy_scope=artifact.privacy_scope,
                    source_kind=item.source_kind,
                    opportunity_id=item.id,
                )
                for source_receipt in source_receipts
            ):
                raise PaperAtlasIntegrityError(
                    f"opportunity {item.id} source observation must be "
                    "an exact replayed source receipt"
                )
            derivation = dict(receipt.claim_payload)
            algorithm_version = str(
                derivation.get("algorithm_version") or ""
            ).strip()
            generated_design = opportunity_generated_design(item)
            provenance = derivation.get("provenance")
            if not isinstance(provenance, Mapping):
                raise PaperAtlasIntegrityError(
                    f"opportunity {item.id} derivation provenance is missing"
                )
            try:
                claim = opportunity_derivation_claim_payload(
                    algorithm_version=algorithm_version,
                    input_receipt_ids=item.evidence_ids,
                    source_observation_sha256s=(
                        source_receipt.claim_payload_sha256
                        for source_receipt in source_receipts
                    ),
                    generated_design=generated_design,
                    provenance=provenance,
                )
            except ValueError as exc:
                raise PaperAtlasIntegrityError(
                    f"opportunity {item.id} derivation provenance is invalid"
                ) from exc
            if claim["replayability"] == "deterministic":
                authority = self.validate_authority(executor)
                if authority is None:
                    raise PaperAtlasIntegrityError(
                        f"opportunity {item.id} deterministic provenance "
                        "has no authority"
                    )
                try:
                    source_bound_input = (
                        authority.replay_opportunity_structural_input(
                            dossier_id=artifact.dossier_id,
                            privacy_scope=artifact.privacy_scope,
                            opportunity_id=item.id,
                            source_kind=item.source_kind,
                            input_receipt_ids=item.evidence_ids,
                            executor=executor,
                        )
                    )
                except EvidenceAuthorityIntegrityError as exc:
                    raise PaperAtlasIntegrityError(
                        f"opportunity {item.id} deterministic structural "
                        "input is not source-bound"
                    ) from exc
                if (
                    provenance.get("transform_input")
                    != source_bound_input
                ):
                    raise PaperAtlasIntegrityError(
                        f"opportunity {item.id} deterministic structural "
                        "input mismatches its source observations"
                    )
                try:
                    replayed_design = OpportunityAnalyzer.replay_derivation(
                        provenance
                    )
                except ValueError as exc:
                    raise PaperAtlasIntegrityError(
                        f"opportunity {item.id} deterministic derivation "
                        "does not replay"
                    ) from exc
                if replayed_design != generated_design:
                    raise PaperAtlasIntegrityError(
                        f"opportunity {item.id} deterministic derivation "
                        "output mismatch"
                    )
            elif claim["replayability"] == "authenticated_not_executable":
                authority = self.validate_authority(executor)
                if authority is None:
                    raise PaperAtlasIntegrityError(
                        f"opportunity {item.id} model provenance has no authority"
                    )
                try:
                    authority.verify_model_invocation_provenance(
                        provenance,
                        generated_design=generated_design,
                        dossier_id=artifact.dossier_id,
                        privacy_scope=artifact.privacy_scope,
                        input_receipt_ids=item.evidence_ids,
                        executor=executor,
                    )
                except EvidenceAuthorityIntegrityError as exc:
                    raise PaperAtlasIntegrityError(
                        f"opportunity {item.id} model provenance is unauthenticated"
                    ) from exc
            elif claim["replayability"] == "unauthenticated_external_claim":
                raise PaperAtlasIntegrityError(
                    f"opportunity {item.id} model provenance is an "
                    "unauthenticated external claim"
                )
            if (
                derivation.get("schema")
                != "paper-opportunity-derivation.v2"
                or derivation.get("claim_classification")
                != "derived_inference"
                or algorithm_version
                != PAPER_OPPORTUNITY_ALGORITHM_VERSION
                or receipt.claim_payload_sha256 != content_sha256(claim)
            ):
                raise PaperAtlasIntegrityError(
                    f"opportunity {item.id} receipt payload mismatch"
                )

    def _reject_generic_derived_task3_evidence(
        self,
        executor: Any,
        *,
        record_type: Literal["novelty", "opportunity"],
        record_id: str,
        evidence_ids: Sequence[str],
    ) -> None:
        pending = list(evidence_ids)
        visited: set[str] = set()
        while pending:
            evidence_id = pending.pop()
            if evidence_id in visited:
                continue
            visited.add(evidence_id)
            row = self._execute_one(
                executor,
                "SELECT id FROM paper_authority_receipts WHERE id = ?",
                (evidence_id,),
            )
            if row is None:
                continue
            receipt = self._authority_receipt(executor, evidence_id)
            if receipt.receipt_type == "generic_derived":
                raise PaperAtlasIntegrityError(
                    "generic_derived receipts cannot establish "
                    f"{record_type} evidence: {record_id}"
                )
            pending.extend(receipt.input_receipt_ids)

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
        from getinfo.paper_atlas.projection_records import (
            parse_task4_projection_records,
            task4_research_evidence_ids,
        )

        task4_records = parse_task4_projection_records(artifact)
        evidence_ids = {
            evidence_id
            for record in (*artifact.nodes, *artifact.edges, *artifact.clusters)
            for evidence_id in record.evidence_ids
        }
        evidence_ids.update(task4_research_evidence_ids(task4_records))
        evidence_ids.update(
            evidence_id
            for asset in artifact.explanatory_assets
            for evidence_id in asset.input_evidence_ids
        )
        evidence_ids.update(
            evidence_id
            for item in artifact.novelty_deltas
            for evidence_id in item.evidence_ids
        )
        evidence_ids.update(
            evidence_id
            for item in artifact.opportunity_hypotheses
            for evidence_id in item.evidence_ids
        )
        expanded_evidence_ids: set[str] = set()
        for evidence_id in sorted(evidence_ids):
            authority_row = self._execute_one(
                executor,
                "SELECT id FROM paper_authority_receipts WHERE id = ?",
                (evidence_id,),
            )
            if authority_row is None:
                expanded_evidence_ids.add(evidence_id)
                continue
            receipt = self._authority_receipt(executor, evidence_id)
            pending = [receipt]
            while pending:
                current = pending.pop()
                if current.input_receipt_ids:
                    pending.extend(
                        self._authority_receipt(executor, input_id)
                        for input_id in current.input_receipt_ids
                    )
                elif current.source_evidence_id:
                    expanded_evidence_ids.add(current.source_evidence_id)
                else:
                    raise PaperAtlasEvidenceError(
                        f"authority receipt {current.id} has no source evidence"
                    )
        evidence_ids = expanded_evidence_ids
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
                  AND COALESCE(relation_receipt_id, '') = ?
                """,
                (
                    artifact.id,
                    edge.source_id,
                    edge.target_id,
                    edge.relation,
                    edge.discovery_method,
                    edge.relation_receipt_id or "",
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
                       relation_receipt_id, relation_receipt_issuer_id,
                       relation_receipt_sha256,
                       relation_receipt_signature_sha256, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    edge.relation_receipt_id,
                    edge.relation_receipt_issuer_id,
                    edge.relation_receipt_sha256,
                    edge.relation_receipt_signature_sha256,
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
        if validated.schema_version != PAPER_ATLAS_CURRENT_SCHEMA_VERSION:
            raise PaperAtlasIntegrityError(
                "paper atlas public writes require schema version "
                f"{PAPER_ATLAS_CURRENT_SCHEMA_VERSION}"
            )
        canonical = _canonical_artifact(validated)
        self._validate_graph(canonical)
        payload_json = _artifact_json(canonical)
        content_sha256 = _artifact_sha256(payload_json)

        with self._transaction() as executor:
            from getinfo.paper_atlas.projection_validation import (
                validate_repository_projection,
            )

            self._lock_generated_asset_projection(executor)
            self._synchronize_historical_generated_assets(executor)
            self._require_dossier_privacy(executor, canonical)
            self._reserve_generated_assets(executor, canonical)
            validate_repository_projection(
                repository=self,
                executor=executor,
                artifact=canonical,
            )
            self._validate_relation_authority(executor, canonical)
            self._validate_evidence_bindings(executor, canonical)
            self._validate_task3_authority(executor, canonical)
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

    @staticmethod
    def _require_task23_sha256(value: str, *, field_name: str) -> None:
        if (
            type(value) is not str
            or len(value) != 64
            or any(character not in "0123456789abcdef" for character in value)
        ):
            raise PaperAtlasIntegrityError(
                f"analysis producer {field_name} must be a canonical SHA-256"
            )

    def _begin_task23_producer_execution(
        self,
        *,
        capability: object,
        invocation_id: str,
        atlas_id: str,
        source_atlas_version_id: str,
        output_kind: str,
        producer_kind: str,
        producer_version: str,
        request_sha256: str,
        input_sha256: str,
        code_identity_sha256: str,
    ) -> str:
        """Open a durable producer journal before any producer code executes."""

        require_task23_execution_capability(capability)
        authority = self.validate_authority()
        if authority is None:
            raise PaperAtlasIntegrityError(
                "analysis producer execution requires repository authority"
            )
        if type(invocation_id) is not str or not invocation_id.strip():
            raise PaperAtlasIntegrityError(
                "analysis producer invocation id is required"
            )
        try:
            expected_producer = producer_kind_for_output(output_kind)
        except ValueError as exc:
            raise PaperAtlasIntegrityError(
                "analysis producer output kind is unsupported"
            ) from exc
        if (
            producer_kind != expected_producer
            or producer_version != TASK23_PRODUCER_VERSION
        ):
            raise PaperAtlasIntegrityError(
                "analysis producer definition does not match the registered output kind"
            )
        for field_name, value in (
            ("request hash", request_sha256),
            ("input hash", input_sha256),
            ("code identity hash", code_identity_sha256),
        ):
            self._require_task23_sha256(value, field_name=field_name)

        started_at = datetime.now().astimezone().isoformat()
        record_seed = {
            "execution_version": TASK23_EXECUTION_VERSION,
            "invocation_id": invocation_id,
            "atlas_id": atlas_id,
            "source_atlas_version_id": source_atlas_version_id,
            "output_kind": output_kind,
            "producer_kind": producer_kind,
            "producer_version": producer_version,
            "request_sha256": request_sha256,
            "input_sha256": input_sha256,
            "code_identity_sha256": code_identity_sha256,
        }
        execution_record_id = (
            "paper_atlas_task23_execution_"
            + content_sha256(record_seed)[:32]
        )
        with self._transaction() as executor:
            atlas = self._execute_one(
                executor,
                "SELECT id FROM paper_atlases WHERE id=?",
                (atlas_id,),
            )
            version = self._execute_one(
                executor,
                """
                SELECT id FROM paper_atlas_versions
                WHERE id=? AND atlas_id=?
                """,
                (source_atlas_version_id, atlas_id),
            )
            if atlas is None:
                raise PaperAtlasNotFound(atlas_id)
            if version is None:
                raise PaperAtlasIntegrityError(
                    "analysis producer source version mismatch"
                )
            invocation_lock = (
                " FOR UPDATE" if self.dialect == "postgres" else ""
            )
            existing = self._execute_one(
                executor,
                f"""
                SELECT * FROM paper_atlas_task23_execution_records
                WHERE atlas_id=? AND source_atlas_version_id=?
                  AND invocation_id=?
                {invocation_lock}
                """,
                (atlas_id, source_atlas_version_id, invocation_id),
            )
            if existing is not None:
                identity_matches = (
                    str(existing["id"]) == execution_record_id
                    and str(existing["output_kind"]) == output_kind
                    and str(existing["producer_kind"]) == producer_kind
                    and str(existing["producer_version"]) == producer_version
                    and str(existing["request_sha256"]) == request_sha256
                    and str(existing["input_sha256"]) == input_sha256
                    and str(existing["code_identity_sha256"])
                    == code_identity_sha256
                )
                existing_status = str(existing["status"])
                is_sealed_pending_registration = (
                    existing_status == "running"
                    and bool(existing.get("record_json"))
                    and bool(existing.get("record_sha256"))
                    and bool(existing.get("signature_sha256"))
                    and bool(existing.get("completed_at"))
                )
                if (
                    identity_matches
                    and (
                        existing_status == "failed"
                        or is_sealed_pending_registration
                    )
                ):
                    executor.execute(
                        self._sql(
                            """
                            DELETE FROM paper_atlas_task23_producer_receipts
                            WHERE source_atlas_version_id=?
                              AND execution_record_id=?
                            """
                        ),
                        (source_atlas_version_id, execution_record_id),
                    )
                    executor.execute(
                        self._sql(
                            """
                            UPDATE paper_atlas_task23_execution_records
                            SET status=?, record_json=NULL,
                                record_sha256=NULL, signature_sha256=NULL,
                                started_at=?, completed_at=NULL,
                                error_type=NULL
                            WHERE source_atlas_version_id=? AND id=?
                              AND status=?
                            """
                        ),
                        (
                            "running",
                            started_at,
                            source_atlas_version_id,
                            execution_record_id,
                            existing_status,
                        ),
                    )
                    return execution_record_id
                raise PaperAtlasRecordConflict(
                    f"analysis producer invocation already exists: {invocation_id}"
                )
            inserted = executor.execute(
                self._sql(
                    """
                    INSERT INTO paper_atlas_task23_execution_records
                      (id, invocation_id, atlas_id, source_atlas_version_id,
                       output_kind, producer_kind, producer_version,
                       request_sha256, input_sha256, code_identity_sha256,
                       status, started_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT DO NOTHING
                    """
                ),
                (
                    execution_record_id,
                    invocation_id,
                    atlas_id,
                    source_atlas_version_id,
                    output_kind,
                    producer_kind,
                    producer_version,
                    request_sha256,
                    input_sha256,
                    code_identity_sha256,
                    "running",
                    started_at,
                ),
            )
            if int(getattr(inserted, "rowcount", -1)) != 1:
                conflict = self._execute_one(
                    executor,
                    f"""
                    SELECT id FROM paper_atlas_task23_execution_records
                    WHERE atlas_id=? AND source_atlas_version_id=?
                      AND invocation_id=?
                    {invocation_lock}
                    """,
                    (atlas_id, source_atlas_version_id, invocation_id),
                )
                conflict_id = (
                    str(conflict["id"]) if conflict is not None else "unknown"
                )
                raise PaperAtlasRecordConflict(
                    "analysis producer invocation already exists: "
                    f"{invocation_id} ({conflict_id})"
                )
        return execution_record_id

    def _fail_task23_producer_execution(
        self,
        *,
        capability: object,
        source_atlas_version_id: str,
        execution_record_id: str,
        error_type: str,
    ) -> None:
        """Persist a bounded failure without rewriting completed executions."""

        require_task23_execution_capability(capability)
        if type(error_type) is not str or not error_type.strip():
            error_type = "ProducerExecutionError"
        with self._transaction() as executor:
            row = self._execute_one(
                executor,
                """
                SELECT status FROM paper_atlas_task23_execution_records
                WHERE source_atlas_version_id=? AND id=?
                """,
                (source_atlas_version_id, execution_record_id),
            )
            if row is None:
                raise PaperAtlasIntegrityError(
                    "analysis producer execution record is missing"
                )
            current_status = str(row["status"])
            if current_status != "running":
                return
            executor.execute(
                self._sql(
                    """
                    DELETE FROM paper_atlas_task23_producer_receipts
                    WHERE source_atlas_version_id=?
                      AND execution_record_id=?
                    """
                ),
                (source_atlas_version_id, execution_record_id),
            )
            executor.execute(
                self._sql(
                    """
                    UPDATE paper_atlas_task23_execution_records
                    SET status=?, record_json=NULL, record_sha256=NULL,
                        signature_sha256=NULL, completed_at=?, error_type=?
                    WHERE source_atlas_version_id=? AND id=? AND status=?
                    """
                ),
                (
                    "failed",
                    datetime.now().astimezone().isoformat(),
                    error_type[:128],
                    source_atlas_version_id,
                    execution_record_id,
                    current_status,
                ),
            )

    def _task23_output_authority_bindings(
        self,
        *,
        atlas_id: str,
        source_atlas_version_id: str,
        expected_output_kind: str,
        output: object,
    ) -> tuple[
        str,
        str,
        str,
        str,
        tuple[Task23EvidenceReceiptBinding, ...],
        str,
    ]:
        """Resolve one output to its immutable atlas, identity, and source roots."""

        from getinfo.dossiers.repository import SQLDossierRepository
        from getinfo.paper_atlas.dependencies import _scope, analysis_output_kind

        authority = self.validate_authority()
        if authority is None:
            raise PaperAtlasIntegrityError(
                "analysis producer completion requires repository authority"
            )
        try:
            kind = analysis_output_kind(output)  # type: ignore[arg-type]
            payload = output.model_dump(mode="json")  # type: ignore[union-attr]
        except (AttributeError, TypeError, ValueError) as exc:
            raise PaperAtlasIntegrityError(
                "analysis producer returned an unsupported output"
            ) from exc
        if kind.value != expected_output_kind:
            raise PaperAtlasIntegrityError(
                "analysis producer returned the wrong output kind"
            )
        payload_sha256 = content_sha256(payload)
        output_focal, output_dossier, output_privacy = _scope(output)  # type: ignore[arg-type]
        atlas = self._read_one(
            "SELECT * FROM paper_atlases WHERE id=?",
            (atlas_id,),
        )
        if atlas is None:
            raise PaperAtlasNotFound(atlas_id)
        if self._read_one(
            """
            SELECT id FROM paper_atlas_versions
            WHERE id=? AND atlas_id=?
            """,
            (source_atlas_version_id, atlas_id),
        ) is None:
            raise PaperAtlasIntegrityError(
                "analysis producer source version mismatch"
            )
        dossier_id = str(atlas["dossier_id"])
        privacy_scope = str(atlas["privacy_scope"])
        focal_paper_id = str(atlas["focal_paper_id"])
        if (
            (output_focal is not None and output_focal != focal_paper_id)
            or output_dossier not in {None, dossier_id}
            or output_privacy not in {None, privacy_scope}
        ):
            raise PaperAtlasIntegrityError("analysis output atlas scope mismatch")

        identity = authority.get_identity_receipt(
            focal_paper_id,
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
        )
        if identity is None or identity.authority_receipt_sha256 is None:
            raise PaperAtlasIntegrityError(
                "analysis output focal identity is unresolved"
            )
        source_repository = SQLDossierRepository(
            self.connection,
            dialect=self.dialect,
        )
        source_receipts: dict[str, EvidenceReceipt] = {}
        pending_evidence_ids = list(_analysis_output_evidence_ids(payload))
        visited_evidence_ids: set[str] = set()
        while pending_evidence_ids:
            evidence_id = pending_evidence_ids.pop()
            if evidence_id in visited_evidence_ids:
                continue
            visited_evidence_ids.add(evidence_id)
            receipt = authority.get_receipt(evidence_id)
            if (
                receipt is None
                or not receipt.authorized
                or receipt.dossier_id != dossier_id
                or receipt.privacy_scope != privacy_scope
                or receipt.receipt_sha256 is None
            ):
                raise PaperAtlasIntegrityError(
                    "analysis producer evidence receipt mismatch: "
                    f"{expected_output_kind}:{evidence_id}"
                )
            if receipt.source_document_id is not None:
                source_receipts[receipt.id] = receipt
                continue
            if (
                receipt.receipt_type != "governed_transform"
                or not receipt.input_receipt_ids
            ):
                raise PaperAtlasIntegrityError(
                    "analysis producer evidence has no source lineage: "
                    f"{expected_output_kind}:{evidence_id}"
                )
            pending_evidence_ids.extend(receipt.input_receipt_ids)

        bindings: list[Task23EvidenceReceiptBinding] = []
        for evidence_id, receipt in sorted(source_receipts.items()):
            assert receipt.source_document_id is not None
            assert receipt.receipt_sha256 is not None
            source_identity = (
                source_repository.canonical_source_identity_for_document(
                    receipt.source_document_id
                )
            )
            if source_identity is None:
                raise PaperAtlasIntegrityError(
                    "analysis producer canonical source identity is missing"
                )
            bindings.append(
                Task23EvidenceReceiptBinding(
                    evidence_id=evidence_id,
                    receipt_sha256=receipt.receipt_sha256,
                    canonical_source_identity_sha256=(
                        source_identity.identity_sha256
                    ),
                )
            )
        if not bindings:
            raise PaperAtlasIntegrityError(
                "analysis producer output has no authoritative evidence: "
                + expected_output_kind
            )
        canonical_bindings = tuple(
            sorted(bindings, key=lambda item: item.evidence_id)
        )
        canonical_source_root_sha256 = content_sha256(
            [item.model_dump(mode="json") for item in canonical_bindings]
        )
        return (
            payload_sha256,
            dossier_id,
            focal_paper_id,
            privacy_scope,
            canonical_bindings,
            identity.authority_receipt_sha256,
        )

    def _validate_task23_current_source_bindings(
        self,
        receipt: Task23ProducerReceipt,
        *,
        executor: Any | None = None,
    ) -> None:
        """Re-resolve signed evidence against the current canonical source graph."""

        from getinfo.dossiers.repository import SQLDossierRepository

        authority = self.validate_authority(executor)
        if authority is None:
            raise PaperAtlasIntegrityError(
                "analysis producer source validation requires repository authority"
            )
        source_repository = SQLDossierRepository(
            self.connection,
            dialect=self.dialect,
        )
        current_bindings: list[Task23EvidenceReceiptBinding] = []
        for expected in receipt.evidence_receipts:
            current = (
                self._authority_receipt(executor, expected.evidence_id)
                if executor is not None
                else authority.get_receipt(expected.evidence_id)
            )
            if (
                current is None
                or not current.authorized
                or current.dossier_id != receipt.dossier_id
                or current.privacy_scope != receipt.privacy_scope
                or current.source_document_id is None
                or current.receipt_sha256 != expected.receipt_sha256
            ):
                raise PaperAtlasIntegrityError(
                    "analysis producer evidence receipt is stale: "
                    + expected.evidence_id
                )
            source_identity = (
                source_repository.canonical_source_identity_for_document(
                    current.source_document_id,
                    executor=executor,
                )
            )
            if (
                source_identity is None
                or source_identity.identity_sha256
                != expected.canonical_source_identity_sha256
            ):
                raise PaperAtlasIntegrityError(
                    "analysis producer canonical source identity is stale: "
                    + expected.evidence_id
                )
            current_bindings.append(
                Task23EvidenceReceiptBinding(
                    evidence_id=current.id,
                    receipt_sha256=current.receipt_sha256,
                    canonical_source_identity_sha256=(
                        source_identity.identity_sha256
                    ),
                )
            )
        ordered = tuple(
            sorted(current_bindings, key=lambda item: item.evidence_id)
        )
        current_root = content_sha256(
            [item.model_dump(mode="json") for item in ordered]
        )
        if (
            ordered != receipt.evidence_receipts
            or current_root != receipt.canonical_source_root_sha256
        ):
            raise PaperAtlasIntegrityError(
                "analysis producer canonical source root is stale"
            )

    def _complete_task23_producer_execution(
        self,
        *,
        capability: object,
        source_atlas_version_id: str,
        execution_record_id: str,
        output: object,
    ) -> Task23ProducerReceipt:
        """Seal output only after its registered producer execution returned."""

        require_task23_execution_capability(capability)
        execution_row = self._read_one(
            """
            SELECT * FROM paper_atlas_task23_execution_records
            WHERE source_atlas_version_id=? AND id=?
            """,
            (source_atlas_version_id, execution_record_id),
        )
        if execution_row is None:
            raise PaperAtlasIntegrityError(
                "analysis producer execution record is missing"
            )
        if str(execution_row["status"]) != "running":
            raise PaperAtlasIntegrityError(
                "analysis producer execution is not running"
            )
        (
            payload_sha256,
            dossier_id,
            focal_paper_id,
            privacy_scope,
            bindings,
            identity_receipt_sha256,
        ) = self._task23_output_authority_bindings(
            atlas_id=str(execution_row["atlas_id"]),
            source_atlas_version_id=str(
                execution_row["source_atlas_version_id"]
            ),
            expected_output_kind=str(execution_row["output_kind"]),
            output=output,
        )
        authority = self.validate_authority()
        if authority is None:
            raise PaperAtlasIntegrityError(
                "analysis producer completion requires repository authority"
            )
        completed_at = datetime.now().astimezone().isoformat()
        attestation = authority.repository_attestation
        canonical_source_root_sha256 = content_sha256(
            [item.model_dump(mode="json") for item in bindings]
        )
        execution_base = {
            "record_id": execution_record_id,
            "execution_version": TASK23_EXECUTION_VERSION,
            "invocation_id": str(execution_row["invocation_id"]),
            "producer_kind": str(execution_row["producer_kind"]),
            "producer_version": str(execution_row["producer_version"]),
            "output_kind": str(execution_row["output_kind"]),
            "atlas_id": str(execution_row["atlas_id"]),
            "source_atlas_version_id": str(
                execution_row["source_atlas_version_id"]
            ),
            "dossier_id": dossier_id,
            "focal_paper_id": focal_paper_id,
            "privacy_scope": privacy_scope,
            "request_sha256": str(execution_row["request_sha256"]),
            "input_sha256": str(execution_row["input_sha256"]),
            "code_identity_sha256": str(
                execution_row["code_identity_sha256"]
            ),
            "canonical_payload_sha256": payload_sha256,
            "evidence_receipts": [
                item.model_dump(mode="json") for item in bindings
            ],
            "canonical_source_root_sha256": canonical_source_root_sha256,
            "focal_identity_receipt_sha256": identity_receipt_sha256,
            "authority_issuer_id": authority.issuer_id,
            "authority_attestation_sha256": attestation.attestation_sha256,
            "started_at": str(execution_row["started_at"]),
            "completed_at": completed_at,
        }
        execution_body = {
            **execution_base,
            "journal_sha256": content_sha256(execution_base),
        }
        execution_signature = hmac_sha256(
            authority._signing_key,
            {"issuer_id": authority.issuer_id, "body": execution_body},
        )
        execution_record = Task23ProducerExecutionRecord(
            **execution_body,
            signature_sha256=execution_signature,
        )
        execution_payload = execution_record.model_dump(mode="json")
        execution_record_sha256 = content_sha256(execution_payload)

        receipt_unsigned = {
            "producer_kind": execution_record.producer_kind,
            "producer_version": execution_record.producer_version,
            "output_kind": execution_record.output_kind,
            "atlas_id": execution_record.atlas_id,
            "source_atlas_version_id": (
                execution_record.source_atlas_version_id
            ),
            "dossier_id": dossier_id,
            "focal_paper_id": focal_paper_id,
            "privacy_scope": privacy_scope,
            "canonical_payload_sha256": payload_sha256,
            "execution_record_id": execution_record.record_id,
            "execution_record_sha256": execution_record_sha256,
            "canonical_source_root_sha256": canonical_source_root_sha256,
            "evidence_receipts": [
                item.model_dump(mode="json") for item in bindings
            ],
            "focal_identity_receipt_sha256": identity_receipt_sha256,
            "authority_issuer_id": authority.issuer_id,
            "authority_attestation_sha256": attestation.attestation_sha256,
        }
        receipt_id = (
            "paper_atlas_task23_" + content_sha256(receipt_unsigned)[:32]
        )
        receipt_body = {"record_id": receipt_id, **receipt_unsigned}
        receipt_signature = hmac_sha256(
            authority._signing_key,
            {"issuer_id": authority.issuer_id, "body": receipt_body},
        )
        receipt = Task23ProducerReceipt(
            **receipt_body,
            signature_sha256=receipt_signature,
        )
        serialized_execution = canonical_json(execution_payload)
        serialized_receipt = canonical_json(
            receipt.model_dump(mode="json")
        )
        receipt_sha256 = content_sha256(receipt.model_dump(mode="json"))

        with self._transaction() as executor:
            self._lock_task23_source_scope(
                executor,
                source_atlas_version_id=source_atlas_version_id,
            )
            current = self._execute_one(
                executor,
                """
                SELECT * FROM paper_atlas_task23_execution_records
                WHERE source_atlas_version_id=? AND id=?
                """,
                (source_atlas_version_id, execution_record_id),
            )
            if (
                current is None
                or str(current["status"]) != "running"
                or str(current["invocation_id"])
                != execution_record.invocation_id
                or str(current["atlas_id"]) != execution_record.atlas_id
                or str(current["source_atlas_version_id"])
                != execution_record.source_atlas_version_id
                or str(current["output_kind"])
                != execution_record.output_kind
                or str(current["producer_kind"])
                != execution_record.producer_kind
                or str(current["producer_version"])
                != execution_record.producer_version
                or str(current["request_sha256"])
                != execution_record.request_sha256
                or str(current["input_sha256"])
                != execution_record.input_sha256
                or str(current["code_identity_sha256"])
                != execution_record.code_identity_sha256
            ):
                raise PaperAtlasIntegrityError(
                    "analysis producer execution changed before completion"
                )
            self._validate_task23_current_source_bindings(
                receipt,
                executor=executor,
            )
            executor.execute(
                self._sql(
                    """
                    UPDATE paper_atlas_task23_execution_records
                    SET status=?, record_json=?, record_sha256=?,
                        signature_sha256=?, completed_at=?, error_type=NULL
                    WHERE source_atlas_version_id=? AND id=? AND status=?
                    """
                ),
                (
                    "running",
                    serialized_execution,
                    execution_record_sha256,
                    execution_record.signature_sha256,
                    completed_at,
                    source_atlas_version_id,
                    execution_record_id,
                    "running",
                ),
            )
            executor.execute(
                self._sql(
                    """
                    INSERT INTO paper_atlas_task23_producer_receipts
                      (source_atlas_version_id, id, atlas_id, output_kind,
                       canonical_payload_sha256,
                       receipt_json, receipt_sha256, signature_sha256,
                       created_at, execution_record_id,
                       execution_record_sha256,
                       canonical_source_root_sha256)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(
                      source_atlas_version_id, execution_record_id
                    )
                    DO NOTHING
                    """
                ),
                (
                    receipt.source_atlas_version_id,
                    receipt.record_id,
                    receipt.atlas_id,
                    receipt.output_kind,
                    receipt.canonical_payload_sha256,
                    serialized_receipt,
                    receipt_sha256,
                    receipt.signature_sha256,
                    completed_at,
                    execution_record.record_id,
                    execution_record_sha256,
                    canonical_source_root_sha256,
                ),
            )
            stored = self._execute_one(
                executor,
                """
                SELECT id FROM paper_atlas_task23_producer_receipts
                WHERE source_atlas_version_id=?
                  AND execution_record_id=?
                """,
                (
                    receipt.source_atlas_version_id,
                    receipt.execution_record_id,
                ),
            )
            if stored is None:
                raise PaperAtlasRepositoryError(
                    "analysis producer receipt disappeared"
                )
            stored_receipt_id = str(stored["id"])
        return self._load_analysis_output_producer_receipt(
            stored_receipt_id,
            source_atlas_version_id=receipt.source_atlas_version_id,
            allow_pending_registration=True,
        )

    def _load_task23_producer_execution_record(
        self,
        execution_record_id: str,
        *,
        source_atlas_version_id: str,
        allowed_statuses: tuple[str, ...] = ("completed",),
    ) -> Task23ProducerExecutionRecord:
        row = self._read_one(
            """
            SELECT * FROM paper_atlas_task23_execution_records
            WHERE source_atlas_version_id=? AND id=?
            """,
            (source_atlas_version_id, execution_record_id),
        )
        if (
            row is None
            or str(row["status"]) not in allowed_statuses
            or not row.get("record_json")
            or not row.get("record_sha256")
            or not row.get("signature_sha256")
            or not row.get("completed_at")
        ):
            raise PaperAtlasIntegrityError(
                "analysis producer execution record is incomplete"
            )
        try:
            record = Task23ProducerExecutionRecord.model_validate(
                json.loads(str(row["record_json"]))
            )
        except (TypeError, ValueError, ValidationError) as exc:
            raise PaperAtlasIntegrityError(
                "analysis producer execution record is malformed"
            ) from exc
        authority = self.validate_authority()
        record_sha256 = content_sha256(record.model_dump(mode="json"))
        if authority is None or (
            record.record_id != execution_record_id
            or record.record_id != str(row["id"])
            or record.invocation_id != str(row["invocation_id"])
            or record.atlas_id != str(row["atlas_id"])
            or record.source_atlas_version_id
            != str(row["source_atlas_version_id"])
            or record.output_kind != str(row["output_kind"])
            or record.producer_kind != str(row["producer_kind"])
            or record.producer_version != str(row["producer_version"])
            or record.request_sha256 != str(row["request_sha256"])
            or record.input_sha256 != str(row["input_sha256"])
            or record.code_identity_sha256
            != str(row["code_identity_sha256"])
            or record.started_at != str(row["started_at"])
            or record.completed_at != str(row["completed_at"])
            or record.authority_issuer_id != authority.issuer_id
            or record.authority_attestation_sha256
            != authority.repository_attestation.attestation_sha256
            or record.signature_sha256 != str(row["signature_sha256"])
            or record_sha256 != str(row["record_sha256"])
            or hmac_sha256(
                authority._signing_key,
                {
                    "issuer_id": authority.issuer_id,
                    "body": record.unsigned_body(),
                },
            )
            != record.signature_sha256
        ):
            raise PaperAtlasIntegrityError(
                "analysis producer execution record is unauthenticated"
            )
        if self._read_one(
            """
            SELECT id FROM paper_atlas_versions
            WHERE id=? AND atlas_id=?
            """,
            (record.source_atlas_version_id, record.atlas_id),
        ) is None:
            raise PaperAtlasIntegrityError(
                "analysis producer execution source version is stale"
            )
        return record

    def _load_analysis_output_producer_receipt(
        self,
        receipt_id: str,
        *,
        source_atlas_version_id: str,
        allow_pending_registration: bool = False,
    ) -> Task23ProducerReceipt:
        row = self._read_one(
            """
            SELECT * FROM paper_atlas_task23_producer_receipts
            WHERE source_atlas_version_id=? AND id=?
            """,
            (source_atlas_version_id, receipt_id),
        )
        if row is None:
            raise PaperAtlasIntegrityError("analysis producer receipt is missing")
        try:
            receipt = Task23ProducerReceipt.model_validate(
                json.loads(str(row["receipt_json"]))
            )
        except (TypeError, ValueError, ValidationError) as exc:
            raise PaperAtlasIntegrityError("analysis producer receipt is malformed") from exc
        execution_record = self._load_task23_producer_execution_record(
            receipt.execution_record_id,
            source_atlas_version_id=receipt.source_atlas_version_id,
            allowed_statuses=(
                ("completed", "running")
                if allow_pending_registration
                else ("completed",)
            ),
        )
        authority = self.validate_authority()
        execution_record_sha256 = content_sha256(
            execution_record.model_dump(mode="json")
        )
        if authority is None or (
            receipt.authority_issuer_id != authority.issuer_id
            or receipt.authority_attestation_sha256
            != authority.repository_attestation.attestation_sha256
            or receipt.record_id != str(row["id"])
            or receipt.atlas_id != str(row["atlas_id"])
            or receipt.output_kind != str(row["output_kind"])
            or receipt.canonical_payload_sha256
            != str(row["canonical_payload_sha256"])
            or receipt.execution_record_id
            != str(row.get("execution_record_id") or "")
            or receipt.execution_record_sha256
            != str(row.get("execution_record_sha256") or "")
            or receipt.canonical_source_root_sha256
            != str(row.get("canonical_source_root_sha256") or "")
            or receipt.signature_sha256 != str(row["signature_sha256"])
            or content_sha256(receipt.model_dump(mode="json"))
            != str(row["receipt_sha256"])
            or hmac_sha256(
                authority._signing_key,
                {
                    "issuer_id": authority.issuer_id,
                    "body": receipt.unsigned_body(),
                },
            )
            != receipt.signature_sha256
            or receipt.execution_record_id != execution_record.record_id
            or receipt.execution_record_sha256
            != execution_record_sha256
            or receipt.producer_kind != execution_record.producer_kind
            or receipt.producer_version != execution_record.producer_version
            or receipt.output_kind != execution_record.output_kind
            or receipt.atlas_id != execution_record.atlas_id
            or receipt.source_atlas_version_id
            != execution_record.source_atlas_version_id
            or receipt.dossier_id != execution_record.dossier_id
            or receipt.focal_paper_id != execution_record.focal_paper_id
            or receipt.privacy_scope != execution_record.privacy_scope
            or receipt.canonical_payload_sha256
            != execution_record.canonical_payload_sha256
            or receipt.evidence_receipts
            != execution_record.evidence_receipts
            or receipt.canonical_source_root_sha256
            != execution_record.canonical_source_root_sha256
            or receipt.focal_identity_receipt_sha256
            != execution_record.focal_identity_receipt_sha256
        ):
            raise PaperAtlasIntegrityError("analysis producer receipt is unauthenticated")
        self._validate_task23_current_source_bindings(receipt)
        return receipt

    def register_analysis_output(
        self,
        *,
        atlas_id: str,
        source_atlas_version_id: str,
        output: object,
        producer_receipt: Task23ProducerReceipt,
    ) -> object:
        from getinfo.paper_atlas.dependencies import (
            StoredPaperAtlasAnalysisOutput,
            _scope,
            analysis_output_kind,
            analysis_output_status,
            authoritative_object_refs,
        )

        authority = self.validate_authority()
        if authority is None:
            raise PaperAtlasIntegrityError(
                "analysis output registration requires repository authority"
            )
        kind = analysis_output_kind(output)  # type: ignore[arg-type]
        payload = output.model_dump(mode="json")  # type: ignore[union-attr]
        payload_json = _json(payload)
        payload_sha256 = hashlib.sha256(
            payload_json.encode("utf-8")
        ).hexdigest()
        if type(producer_receipt) is not Task23ProducerReceipt:
            raise PaperAtlasIntegrityError(
                "analysis output requires an immutable Task 2/3 producer receipt"
            )
        stored_producer = self._load_analysis_output_producer_receipt(
            producer_receipt.record_id,
            source_atlas_version_id=source_atlas_version_id,
            allow_pending_registration=True,
        )
        if stored_producer != producer_receipt:
            raise PaperAtlasIntegrityError("analysis producer receipt was tampered")
        output_focal, output_dossier, output_privacy = _scope(output)  # type: ignore[arg-type]
        now = datetime.now().astimezone().isoformat()

        # The sealed authority owns its SQLite read transaction. Resolve every
        # authority receipt while this repository connection is idle, then
        # lock and re-check the atlas scope before recording the output.
        atlas = self._read_one(
            "SELECT * FROM paper_atlases WHERE id=?",
            (atlas_id,),
        )
        if atlas is None:
            raise PaperAtlasNotFound(atlas_id)
        dossier_id = str(atlas["dossier_id"])
        privacy_scope = str(atlas["privacy_scope"])
        focal_paper_id = str(atlas["focal_paper_id"])
        if (
            (output_focal is not None and output_focal != focal_paper_id)
            or output_dossier not in {None, dossier_id}
            or output_privacy not in {None, privacy_scope}
        ):
            raise PaperAtlasIntegrityError("analysis output atlas scope mismatch")
        if (
            stored_producer.atlas_id != atlas_id
            or stored_producer.source_atlas_version_id != source_atlas_version_id
            or stored_producer.output_kind != kind.value
            or stored_producer.canonical_payload_sha256 != payload_sha256
            or stored_producer.dossier_id != dossier_id
            or stored_producer.focal_paper_id != focal_paper_id
            or stored_producer.privacy_scope != privacy_scope
        ):
            raise PaperAtlasIntegrityError("analysis producer receipt scope mismatch")
        identity = authority.get_identity_receipt(
            focal_paper_id,
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
        )
        if identity is None:
            raise PaperAtlasIntegrityError(
                "analysis output focal identity is unresolved"
            )
        if (
            stored_producer.focal_identity_receipt_sha256
            != identity.authority_receipt_sha256
        ):
            raise PaperAtlasIntegrityError(
                "analysis producer focal identity receipt is stale"
            )
        references = authoritative_object_refs(output)  # type: ignore[arg-type]
        for reference in references:
            if reference.authority_receipt_id is None:
                continue
            receipt = authority.get_receipt(reference.authority_receipt_id)
            if (
                receipt is None
                or receipt.receipt_sha256
                != reference.authority_receipt_sha256
                or receipt.dossier_id != dossier_id
                or receipt.privacy_scope != privacy_scope
            ):
                raise PaperAtlasIntegrityError(
                    "analysis output authority receipt mismatch"
                )
        output_id = "paper_atlas_output_" + hashlib.sha256(
            (
                f"{atlas_id}\0{source_atlas_version_id}\0"
                f"{kind.value}\0{payload_sha256}"
            ).encode("utf-8")
        ).hexdigest()[:32]
        attestation = authority.repository_attestation
        status = analysis_output_status(output)  # type: ignore[arg-type]
        with self._transaction() as executor:
            self._lock_task23_source_scope(
                executor,
                source_atlas_version_id=source_atlas_version_id,
            )
            atlas = self._execute_one(
                executor,
                "SELECT * FROM paper_atlases WHERE id=?",
                (atlas_id,),
            )
            if atlas is None:
                raise PaperAtlasNotFound(atlas_id)
            if (
                str(atlas["dossier_id"]) != dossier_id
                or str(atlas["privacy_scope"]) != privacy_scope
                or str(atlas["focal_paper_id"]) != focal_paper_id
            ):
                raise PaperAtlasIntegrityError(
                    "analysis output atlas scope changed during authority resolution"
                )
            version = self._execute_one(
                executor,
                """
                SELECT id FROM paper_atlas_versions
                WHERE id=? AND atlas_id=?
                """,
                (source_atlas_version_id, atlas_id),
            )
            if version is None:
                raise PaperAtlasIntegrityError(
                    "analysis output source version mismatch"
                )
            self._validate_task23_current_source_bindings(
                stored_producer,
                executor=executor,
            )
            execution = self._execute_one(
                executor,
                """
                SELECT status
                FROM paper_atlas_task23_execution_records
                WHERE source_atlas_version_id=? AND id=?
                """,
                (
                    source_atlas_version_id,
                    stored_producer.execution_record_id,
                ),
            )
            if (
                execution is None
                or str(execution["status"])
                not in {"running", "completed"}
            ):
                raise PaperAtlasIntegrityError(
                    "analysis producer execution is not registrable"
                )
            executor.execute(
                self._sql(
                    """
                    INSERT INTO paper_atlas_analysis_outputs
                      (id, atlas_id, source_atlas_version_id, dossier_id,
                       focal_paper_id, privacy_scope, output_kind, status,
                       payload_json, payload_sha256, authority_issuer_id,
                       authority_attestation_sha256,
                       identity_authority_receipt_sha256, producer_receipt_id,
                       created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(
                      atlas_id, source_atlas_version_id, output_kind,
                      payload_sha256
                    )
                    DO NOTHING
                    """
                ),
                (
                    output_id,
                    atlas_id,
                    source_atlas_version_id,
                    dossier_id,
                    focal_paper_id,
                    privacy_scope,
                    kind.value,
                    status,
                    payload_json,
                    payload_sha256,
                    authority.issuer_id,
                    attestation.attestation_sha256,
                    identity.authority_receipt_sha256,
                    stored_producer.record_id,
                    now,
                ),
            )
            row = self._execute_one(
                executor,
                """
                SELECT * FROM paper_atlas_analysis_outputs
                WHERE atlas_id=? AND source_atlas_version_id=?
                  AND output_kind=? AND payload_sha256=?
                """,
                (
                    atlas_id,
                    source_atlas_version_id,
                    kind.value,
                    payload_sha256,
                ),
            )
            if row is None:
                raise PaperAtlasRepositoryError(
                    "analysis output registration disappeared"
                )
            if str(execution["status"]) == "running":
                executor.execute(
                    self._sql(
                        """
                        UPDATE paper_atlas_task23_execution_records
                        SET status=?, error_type=NULL
                        WHERE source_atlas_version_id=? AND id=?
                          AND status=?
                        """
                    ),
                    (
                        "completed",
                        source_atlas_version_id,
                        stored_producer.execution_record_id,
                        "running",
                    ),
                )
                completed = self._execute_one(
                    executor,
                    """
                    SELECT status
                    FROM paper_atlas_task23_execution_records
                    WHERE source_atlas_version_id=? AND id=?
                    """,
                    (
                        source_atlas_version_id,
                        stored_producer.execution_record_id,
                    ),
                )
                if completed is None or str(completed["status"]) != "completed":
                    raise PaperAtlasRepositoryError(
                        "analysis producer registration state disappeared"
                    )
        persisted_producer = self._load_analysis_output_producer_receipt(
            str(row["producer_receipt_id"]),
            source_atlas_version_id=str(row["source_atlas_version_id"]),
        )
        return StoredPaperAtlasAnalysisOutput(
            output_id=str(row["id"]),
            atlas_id=str(row["atlas_id"]),
            source_atlas_version_id=str(row["source_atlas_version_id"]),
            dossier_id=str(row["dossier_id"]),
            focal_paper_id=str(row["focal_paper_id"]),
            privacy_scope=str(row["privacy_scope"]),
            kind=kind,
            status=str(row["status"]),
            payload_sha256=str(row["payload_sha256"]),
            payload=output,
            authority_issuer_id=str(row["authority_issuer_id"]),
            authority_attestation_sha256=str(
                row["authority_attestation_sha256"]
            ),
            identity_authority_receipt_sha256=str(
                row["identity_authority_receipt_sha256"]
            ),
            producer_receipt=persisted_producer,
            created_at=str(row["created_at"]),
        )

    def get_analysis_output(
        self,
        output_id: str,
        *,
        source_atlas_version_id: str | None = None,
    ) -> object:
        from getinfo.paper_atlas.dependencies import (
            PaperAtlasAnalysisOutputKind,
            StoredPaperAtlasAnalysisOutput,
            parse_analysis_output,
        )

        if source_atlas_version_id is not None:
            row = self._read_one(
                """
                SELECT * FROM paper_atlas_analysis_outputs
                WHERE source_atlas_version_id=? AND id=?
                """,
                (source_atlas_version_id, output_id),
            )
        else:
            rows = self._read_all(
                "SELECT * FROM paper_atlas_analysis_outputs WHERE id=?",
                (output_id,),
            )
            if len(rows) > 1:
                raise PaperAtlasRecordConflict(
                    "analysis output id is ambiguous across atlas versions: "
                    + output_id
                )
            row = rows[0] if rows else None
        if row is None:
            raise PaperAtlasNotFound(output_id)
        payload_json = str(row["payload_json"])
        payload_sha256 = hashlib.sha256(
            payload_json.encode("utf-8")
        ).hexdigest()
        if payload_sha256 != str(row["payload_sha256"]):
            raise StoredPaperAtlasDataError(
                f"analysis output {output_id} payload hash mismatch"
            )
        try:
            kind = PaperAtlasAnalysisOutputKind(str(row["output_kind"]))
            payload = parse_analysis_output(kind, json.loads(payload_json))
        except (ValueError, TypeError, ValidationError) as exc:
            raise StoredPaperAtlasDataError(
                f"analysis output {output_id} payload is invalid"
            ) from exc
        authority = self.validate_authority()
        if (
            authority is None
            or str(row["authority_issuer_id"]) != authority.issuer_id
            or str(row["authority_attestation_sha256"])
            != authority.repository_attestation.attestation_sha256
        ):
            raise StoredPaperAtlasDataError(
                f"analysis output {output_id} authority changed"
            )
        producer_receipt_id = row.get("producer_receipt_id")
        identity_receipt_sha256 = row.get("identity_authority_receipt_sha256")
        source_atlas_version_id = row.get("source_atlas_version_id")
        if (
            not producer_receipt_id
            or not identity_receipt_sha256
            or not source_atlas_version_id
        ):
            raise StoredPaperAtlasDataError(
                f"analysis output {output_id} producer identity binding is missing"
            )
        try:
            producer_receipt = self._load_analysis_output_producer_receipt(
                str(producer_receipt_id),
                source_atlas_version_id=str(source_atlas_version_id),
            )
        except PaperAtlasIntegrityError as exc:
            raise StoredPaperAtlasDataError(
                f"analysis output {output_id} producer receipt is invalid"
            ) from exc
        if (
            producer_receipt.atlas_id != str(row["atlas_id"])
            or producer_receipt.source_atlas_version_id
            != str(source_atlas_version_id)
            or producer_receipt.output_kind != kind.value
            or producer_receipt.canonical_payload_sha256 != payload_sha256
            or producer_receipt.dossier_id != str(row["dossier_id"])
            or producer_receipt.focal_paper_id != str(row["focal_paper_id"])
            or producer_receipt.privacy_scope != str(row["privacy_scope"])
            or producer_receipt.focal_identity_receipt_sha256
            != str(identity_receipt_sha256)
        ):
            raise StoredPaperAtlasDataError(
                f"analysis output {output_id} producer scope mismatch"
            )
        return StoredPaperAtlasAnalysisOutput(
            output_id=str(row["id"]),
            atlas_id=str(row["atlas_id"]),
            source_atlas_version_id=str(source_atlas_version_id),
            dossier_id=str(row["dossier_id"]),
            focal_paper_id=str(row["focal_paper_id"]),
            privacy_scope=str(row["privacy_scope"]),
            kind=kind,
            status=str(row["status"]),
            payload_sha256=payload_sha256,
            payload=payload,
            authority_issuer_id=str(row["authority_issuer_id"]),
            authority_attestation_sha256=str(
                row["authority_attestation_sha256"]
            ),
            identity_authority_receipt_sha256=str(identity_receipt_sha256),
            producer_receipt=producer_receipt,
            created_at=str(row["created_at"]),
        )

    def get_latest_for_focal(
        self,
        *,
        dossier_id: str,
        focal_paper_id: str,
    ) -> PaperAtlasVersion:
        row = self._read_one(
            """
            SELECT v.*
            FROM paper_atlas_versions v
            JOIN paper_atlases a ON a.id=v.atlas_id
            WHERE a.dossier_id=? AND a.focal_paper_id=?
            ORDER BY v.created_at DESC, v.version DESC
            LIMIT 1
            """,
            (dossier_id, focal_paper_id),
        )
        if row is None:
            raise PaperAtlasNotFound(
                f"{dossier_id}:{focal_paper_id}"
            )
        return self._version_from_row(row)
