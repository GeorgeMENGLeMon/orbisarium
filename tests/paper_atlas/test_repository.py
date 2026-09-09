from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import types
import uuid
from contextlib import AbstractContextManager, contextmanager
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from getinfo.paper_atlas.models import (
    PaperAtlasArtifact,
    PaperAtlasExplanatoryAsset,
    PaperAtlasNoveltyDelta,
    PaperAtlasOpportunityHypothesis,
    PaperCluster,
    PaperEdge,
    PaperNode,
)
from getinfo.paper_atlas.repository import (
    PaperAtlasEvidenceError,
    PaperAtlasIntegrityError,
    PaperAtlasNotFound,
    PaperAtlasPrivacyError,
    PaperAtlasRecordConflict,
    PaperAtlasRepository,
    PaperAtlasRepositoryError,
    PaperAtlasVersion,
    StoredPaperAtlasDataError,
    _artifact_json,
    _artifact_sha256,
    _canonical_artifact,
)
from getinfo.storage.migration_runner import apply_migrations


_LEGACY_WATERMARK_ID = (
    "getinfo_internal_paper_atlas_generated_asset_watermark_v1"
)
_LEGACY_WATERMARK_URI = (
    "paper-atlas://internal/generated-asset-watermark/v1"
)
_DD178AD_COMMIT = "dd178adaab02825f95a08e9bfee418f9ed3cb373"
_ROUND_THREE_COMMIT = "279b49998dc5723f58f9bd60d9807570ffe1deff"


def test_paper_atlas_migration_is_idempotent_and_indexed() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        first = apply_migrations(connection)
        second = apply_migrations(connection)

        assert first.current_version == 28
        assert first.applied_versions[-17:] == tuple(range(12, 29))
        assert second.current_version == 28
        assert second.applied_versions == ()

        tables = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {
            "paper_atlases",
            "paper_nodes",
            "paper_edges",
            "paper_atlas_versions",
            "paper_atlas_generated_assets",
            "paper_atlas_generated_asset_producers",
            "paper_atlas_generated_asset_versions",
            "paper_atlas_generated_asset_progress",
            "paper_atlas_task23_execution_records",
            "paper_atlas_task23_producer_receipts",
            "paper_atlas_task23_persistence_archive",
        } <= tables

        indexes = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            ).fetchall()
        }
        assert {
            "idx_paper_atlases_dossier_focal",
            "idx_paper_nodes_atlas_type",
            "idx_paper_edges_atlas_source",
            "idx_paper_edges_atlas_target",
            "idx_paper_edges_atlas_relation",
            "idx_paper_atlas_versions_created",
            "idx_paper_atlas_generated_producers_atlas",
            "idx_paper_atlas_generated_versions_asset",
            "idx_paper_atlas_generated_progress_version",
            "idx_paper_atlas_task23_execution_scope",
            "idx_paper_atlas_task23_receipt_execution",
            "idx_paper_atlas_outputs_receipt",
        } <= indexes
    finally:
        connection.close()


def _execute(connection: Any, dialect: str, statement: str, params: tuple[Any, ...]) -> None:
    sql = statement if dialect == "sqlite" else statement.replace("?", "%s")
    if dialect == "sqlite":
        connection.execute(sql, params)
        return
    with connection.cursor() as cursor:
        cursor.execute(sql, params)


def _fetchone(
    connection: Any,
    dialect: str,
    statement: str,
    params: tuple[Any, ...] = (),
) -> tuple[Any, ...] | None:
    sql = statement if dialect == "sqlite" else statement.replace("?", "%s")
    if dialect == "sqlite":
        return connection.execute(sql, params).fetchone()
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchone()


@cache
def _historical_repository_class(commit: str) -> type[Any]:
    root = Path(__file__).resolve().parents[2]
    completed = subprocess.run(
        [
            "git",
            "show",
            f"{commit}:src/getinfo/paper_atlas/repository.py",
        ],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    module_name = f"_paper_atlas_repository_{commit}"
    module = types.ModuleType(module_name)
    module.__file__ = f"{commit}:src/getinfo/paper_atlas/repository.py"
    sys.modules[module_name] = module
    exec(compile(completed.stdout, module.__file__, "exec"), module.__dict__)
    return module.PaperAtlasRepository


@contextmanager
def _repository_backend(
    dialect: str,
    database_url: str | None,
) -> Any:
    if dialect == "sqlite":
        connection = sqlite3.connect(":memory:")
        apply_migrations(connection)
        _seed_dossier(connection, dialect)
        try:
            yield connection, PaperAtlasRepository(connection, dialect=dialect)
        finally:
            connection.close()
        return

    if not database_url:
        pytest.skip("GETINFO_TEST_DATABASE_URL is not configured")
    psycopg = pytest.importorskip("psycopg")
    schema_name = f"getinfo_paper_atlas_projection_{uuid.uuid4().hex[:12]}"
    connection = psycopg.connect(database_url)
    try:
        with connection.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema_name}"')
            cursor.execute(f'SET search_path TO "{schema_name}"')
        connection.commit()
        apply_migrations(connection)
        _seed_dossier(connection, dialect)
        yield connection, PaperAtlasRepository(connection, dialect=dialect)
    finally:
        connection.rollback()
        with connection.cursor() as cursor:
            cursor.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
        connection.commit()
        connection.close()


class _TransactionStatus:
    def __init__(self) -> None:
        self.name = "IDLE"


class _StatefulCursor(AbstractContextManager["_StatefulCursor"]):
    def __init__(self, connection: "_StatefulPostgresConnection") -> None:
        self.connection = connection
        self.closed = False
        self.description: tuple[tuple[str], ...] = ()
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> "_StatefulCursor":
        return self

    def __exit__(self, *_args: Any) -> None:
        self.closed = True

    def execute(
        self,
        statement: str,
        params: tuple[Any, ...] = (),
    ) -> "_StatefulCursor":
        if self.connection.info.transaction_status.name == "IDLE":
            self.connection.info.transaction_status.name = "INTRANS"
        self.connection.statements.append((statement, params))
        if statement.lstrip().upper().startswith("SELECT"):
            self.description = (("value",),)
            self._rows = [(1,)]
        return self

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None


class _StatefulTransaction(AbstractContextManager[None]):
    def __init__(self, connection: "_StatefulPostgresConnection") -> None:
        self.connection = connection
        self.owns_outer = False

    def __enter__(self) -> None:
        self.connection.transaction_entries += 1
        if self.connection.info.transaction_status.name == "IDLE":
            self.owns_outer = True
            self.connection.info.transaction_status.name = "INTRANS"
        else:
            self.connection.savepoint_entries += 1
        return None

    def __exit__(self, exc_type: Any, _exc: Any, _tb: Any) -> None:
        if not self.owns_outer:
            return
        if exc_type is None:
            self.connection.committed_transactions += 1
        else:
            self.connection.rolled_back_transactions += 1
        self.connection.info.transaction_status.name = "IDLE"


class _StatefulPostgresConnection:
    def __init__(self) -> None:
        self.info = type("Info", (), {"transaction_status": _TransactionStatus()})()
        self.transaction_entries = 0
        self.savepoint_entries = 0
        self.committed_transactions = 0
        self.rolled_back_transactions = 0
        self.statements: list[tuple[str, tuple[Any, ...]]] = []
        self.cursors: list[_StatefulCursor] = []

    def transaction(self) -> _StatefulTransaction:
        return _StatefulTransaction(self)

    def cursor(self) -> _StatefulCursor:
        cursor = _StatefulCursor(self)
        self.cursors.append(cursor)
        return cursor


def _seed_dossier(
    connection: Any,
    dialect: str,
    *,
    dossier_id: str = "dossier-1",
    privacy_scope: str = "private",
    seed_evidence: bool = True,
) -> None:
    _execute(
        connection,
        dialect,
        """
        INSERT INTO research_dossiers
          (id, slug, title, thesis, status, maturity, priority, privacy_scope,
           primary_topic_id, version, created_at, updated_at, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            dossier_id,
            f"paper-atlas-test-{dossier_id}",
            "Paper Atlas Test",
            "Test evidence-backed paper cartography.",
            "investigating",
            "researching",
            "p0",
            privacy_scope,
            "topic-paper-atlas",
            1,
            "2026-07-10T00:00:00Z",
            "2026-07-10T00:00:00Z",
            "{}",
        ),
    )
    if seed_evidence:
        _seed_default_evidence(
            connection,
            dialect,
            dossier_id=dossier_id,
        )
    connection.commit()


def _seed_default_evidence(
    connection: Any,
    dialect: str,
    *,
    dossier_id: str,
) -> None:
    _execute(
        connection,
        dialect,
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES (?, NULL, NULL, ?, ?, 'paper', 'public',
                'private_review_required', 'fixture', NULL, NULL, '{}', ?, ?)
        """,
        (
            f"document-evidence-{dossier_id}",
            f"https://example.test/{dossier_id}/paper",
            f"Evidence for {dossier_id}",
            "2026-07-10T00:00:00Z",
            "2026-07-10T00:00:00Z",
        ),
    )
    document_id = f"document-evidence-{dossier_id}"
    evidence_rows = (
        ("receipt-paper-a", "evidence-paper-a", "chunk-a", 0),
        ("receipt-paper-b", "evidence-paper-b", "chunk-b", 1),
        (
            "receipt-reference",
            "evidence-reference-a-b",
            "chunk-a-reference-1",
            2,
        ),
        ("receipt-computed", "computed-evidence", "chunk-computed", 3),
    )
    for receipt_suffix, evidence_id, chunk_id, position in evidence_rows:
        _execute(
            connection,
            dialect,
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text, char_count,
               content_hash, raw_json, created_at)
            VALUES (?, ?, ?, '[]', ?, ?, ?, '{}', ?)
            """,
            (
                f"{chunk_id}-{dossier_id}",
                document_id,
                position,
                f"Evidence text for {evidence_id}",
                len(f"Evidence text for {evidence_id}"),
                f"hash-{chunk_id}-{dossier_id}",
                "2026-07-10T00:00:00Z",
            ),
        )
        _execute(
            connection,
            dialect,
            """
            INSERT INTO dossier_evidence
              (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
               source_document_id, document_chunk_id, relation_type, claim_type,
               confidence, privacy_scope, position, added_at, raw_json)
            VALUES (?, ?, ?, 'document', 'source_document', ?, ?, ?, 'supports',
                    'fact', 1.0, 'public', ?, ?, '{}')
            """,
            (
                f"{receipt_suffix}-{dossier_id}",
                dossier_id,
                evidence_id,
                document_id,
                document_id,
                f"{chunk_id}-{dossier_id}",
                position,
                "2026-07-10T00:00:00Z",
            ),
        )


def _artifact(
    *,
    reverse_nodes: bool = False,
    privacy_scope: str = "private",
    edge_target: str = "paper-b",
    include_task3: bool = False,
) -> PaperAtlasArtifact:
    nodes = (
        PaperNode(
            id="paper-a",
            label="Paper A",
            node_type="paper",
            claim_type="fact",
            confidence=1.0,
            evidence_ids=("chunk-a-dossier-1",),
            discovery_method="metadata_resolver",
            entity_id="entity-paper-a",
        ),
        PaperNode(
            id="paper-b",
            label="Paper B",
            node_type="paper",
            claim_type="fact",
            confidence=0.98,
            evidence_ids=("chunk-b-dossier-1",),
            discovery_method="metadata_resolver",
            document_id="document-paper-b",
        ),
    )
    if reverse_nodes:
        nodes = tuple(reversed(nodes))
    return PaperAtlasArtifact(
        id="atlas-1",
        schema_version=2,
        dossier_id="dossier-1",
        focal_paper_id="paper-a",
        privacy_scope=privacy_scope,
        nodes=nodes,
        edges=(
            PaperEdge(
                id="edge-a-b",
                source_id="paper-a",
                target_id=edge_target,
                relation="cites",
                claim_type="fact",
                confidence=1.0,
                evidence_ids=("chunk-a-reference-1-dossier-1",),
                discovery_method="reference_parser",
            ),
        ),
        clusters=(
            PaperCluster(
                id="cluster-1",
                label="World Models",
                cluster_type="method_family",
                member_ids=("paper-b", "paper-a"),
                confidence=0.82,
                evidence_ids=("chunk-a-dossier-1", "chunk-b-dossier-1"),
                discovery_method="semantic_clustering",
            ),
        ),
        taxonomy={"field": ["world_models"]},
        layouts={"landscape": {"paper-a": {"x": 0, "y": 0}}},
        novelty_deltas=(
            PaperAtlasNoveltyDelta.create(
                id="delta-1",
                focal_paper_id="paper-a",
                comparison_paper_id="paper-b",
                component_type="architecture",
                delta_type="modified",
                basis="deterministically_computed",
                claim_type="computed_relation",
                confidence=0.8,
                explanation="Paper A changes the architecture relative to Paper B.",
                dossier_id="dossier-1",
                privacy_scope=privacy_scope,
                evidence_ids=("chunk-a-dossier-1", "chunk-b-dossier-1"),
                focal_chunk_ids=("chunk-a-dossier-1",),
                comparison_chunk_ids=("chunk-b-dossier-1",),
                discovery_method="method_component_set_difference",
            ),
        )
        if include_task3
        else (),
        unresolved_gaps=({"id": "gap-1"},),
        opportunity_hypotheses=(
            PaperAtlasOpportunityHypothesis.create(
                id="opportunity-1",
                source_kind="missing_ablation",
                claim_type="hypothesis",
                status="accepted",
                dossier_id="dossier-1",
                privacy_scope=privacy_scope,
                evidence_ids=("chunk-a-dossier-1",),
                research_problem_reframe="How much does component X contribute?",
                falsifiable_hypothesis=(
                    "Component X improves accuracy by at least 5 percentage points."
                ),
                mechanistic_rationale="X removes invalid trajectories.",
                minimum_experiment={
                    "steps": ["freeze", "run", "compare"],
                    "controls": ["same model"],
                    "seeds": [1, 2, 3],
                    "evaluation_protocol": "paired bootstrap",
                    "decision_threshold": "5 percentage points",
                    "metric_id": "held_out_accuracy",
                    "threshold": {
                        "value": 5,
                        "unit": "percentage_points",
                        "expected_operator": ">=",
                        "disconfirming_operator": "<",
                    },
                    "mechanism_probe": {
                        "mechanism": "invalid_trajectory_filtering",
                        "measurement": "invalid trajectories rejected",
                        "expected_effect": "rejections mediate the gain",
                        "disconfirming_effect": (
                            "gain occurs without rejections"
                        ),
                    },
                },
                gap="component X has not been isolated",
                baseline="model without X",
                candidate="same model with X",
                metric="held-out accuracy",
                metric_id="held_out_accuracy",
                mechanism_id="invalid_trajectory_filtering",
                expected_observation="Gain is at least 5 percentage points.",
                disconfirming_observation="Gain is below 5 percentage points.",
                data="public held-out benchmark",
                code="seeded evaluation harness",
                compute_estimate="under 5 GPU-hours",
                uncertainty=0.4,
                expires_at="2027-01-01T00:00:00Z",
                failure_modes=("leakage",),
                stop_rule="stop after three seeds",
                discovery_method="structural_opportunity_compiler",
            ),
        )
        if include_task3
        else (),
        experiment_paths=({"id": "experiment-1"},),
        explanatory_assets=(
            PaperAtlasExplanatoryAsset(
                id="explanation-1",
                asset_type="diagram",
                content_sha256="a" * 64,
                input_evidence_ids=("chunk-a-dossier-1",),
                generator="deterministic_svg",
                created_at="2026-07-10T00:00:00Z",
            ),
        ),
        evidence_coverage=1.0,
        build_receipts=(
            {"id": "build-1", "evidence_ids": ["chunk-a-dossier-1"]},
        ),
        review_receipts=({"id": "review-1", "status": "draft"},),
        created_at="2026-07-10T00:00:00Z",
    )


def _seed_generated_id_receipt(
    connection: Any,
    dialect: str,
    *,
    evidence_id: str = "explanation-1",
) -> None:
    _execute(
        connection,
        dialect,
        """
        INSERT INTO dossier_evidence
          (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
           source_document_id, document_chunk_id, relation_type, claim_type,
           confidence, privacy_scope, position, added_at, raw_json)
        VALUES (?, 'dossier-1', ?, 'document', 'source_document', ?,
                ?, ?, 'supports', 'fact', 1.0, 'public', 20, ?, '{}')
        """,
        (
            f"receipt-for-{evidence_id}",
            evidence_id,
            "document-evidence-dossier-1",
            "document-evidence-dossier-1",
            "chunk-a-dossier-1",
            "2026-07-10T00:00:00Z",
        ),
    )
    connection.commit()


def _candidate_citing_generated_id(
    artifact: PaperAtlasArtifact,
    *,
    evidence_id: str = "explanation-1",
) -> PaperAtlasArtifact:
    claim = PaperNode(
        id="paper-generated-after-progress",
        label="Generated media as fact",
        node_type="paper",
        claim_type="fact",
        confidence=1.0,
        evidence_ids=(evidence_id,),
        discovery_method="adversarial",
    )
    return artifact.model_copy(
        update={
            "nodes": (*artifact.nodes, claim),
            "explanatory_assets": (),
            "unresolved_gaps": ({"id": "generated-progress-gap"},),
        }
    )


def _seed_current_279_watermark(
    connection: Any,
    dialect: str,
) -> Any:
    repository_class = _historical_repository_class(
        _ROUND_THREE_COMMIT
    )
    historical_repository = repository_class(
        connection,
        dialect=dialect,
    )
    first = historical_repository.save(_artifact())
    historical_repository.save(_artifact())
    return first


def _new_sqlite_repository() -> tuple[sqlite3.Connection, PaperAtlasRepository]:
    connection = sqlite3.connect(":memory:")
    apply_migrations(connection)
    _seed_dossier(connection, "sqlite")
    return connection, PaperAtlasRepository(connection, dialect="sqlite")


def _exercise_repository_contract(repository: PaperAtlasRepository) -> None:
    first = repository.save(_artifact(reverse_nodes=True))
    duplicate = repository.save(_artifact(reverse_nodes=False))

    assert duplicate == first
    assert first.version == 1
    assert len(first.content_sha256) == 64
    assert [node.id for node in first.artifact.nodes] == ["paper-a", "paper-b"]
    assert first.artifact.clusters[0].member_ids == ("paper-a", "paper-b")
    assert repository.get_version("atlas-1", 1) == first
    assert repository.get_latest("atlas-1") == first

    second_artifact = first.artifact.model_copy(
        update={"unresolved_gaps": ({"id": "gap-2"},)}
    )
    second = repository.save(second_artifact)
    assert second.version == 2
    assert second.content_sha256 != first.content_sha256
    assert repository.get_latest("atlas-1") == second
    assert repository.get_version("atlas-1", 1) == first


@pytest.mark.parametrize("schema_version", [1, 3])
@pytest.mark.parametrize("dialect", ["sqlite", "postgres"])
def test_public_write_rejects_noncurrent_schema_version(
    dialect: str,
    schema_version: int,
    paper_atlas_database_url: str | None,
) -> None:
    with _repository_backend(
        dialect,
        paper_atlas_database_url,
    ) as (_, repository):
        downgraded = _artifact().model_copy(
            update={"schema_version": schema_version}
        )

        with pytest.raises(
            PaperAtlasIntegrityError,
            match="schema version 2",
        ):
            repository.save(downgraded)


def test_sqlite_repository_deduplicates_hashes_and_replays_immutable_versions() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        _exercise_repository_contract(repository)
        assert connection.execute("SELECT COUNT(*) FROM paper_nodes").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM paper_edges").fetchone()[0] == 1
        assert (
            connection.execute("SELECT COUNT(*) FROM paper_atlas_versions").fetchone()[0]
            == 2
        )
    finally:
        connection.close()


def test_replay_cannot_be_mutated_through_mutable_builtin_base_methods() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        replay = repository.save(_artifact())
        before = _artifact_json(replay.artifact)
        taxonomy = replay.artifact.taxonomy
        labels = taxonomy["field"]

        assert not isinstance(taxonomy, dict)
        assert not isinstance(labels, list)
        with pytest.raises(TypeError):
            dict.__setitem__(taxonomy, "injected", {"source": "after-read"})
        with pytest.raises(TypeError):
            list.append(labels, "after-read")
        with pytest.raises((AttributeError, TypeError)):
            object.__setattr__(taxonomy, "_items", ())
        with pytest.raises((AttributeError, TypeError)):
            object.__setattr__(labels, "_items", ())

        after = _artifact_json(replay.artifact)
        assert after == before
        assert replay.content_sha256 == _artifact_sha256(after)
    finally:
        connection.close()


def test_replay_authority_survives_top_level_model_dict_mutation() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        replay = repository.save(_artifact())
        before = _artifact_json(replay.artifact)
        disposable_view = replay.artifact

        dict.__setitem__(
            disposable_view.__dict__,
            "taxonomy",
            {"injected": ["after-read"]},
        )

        assert _artifact_json(disposable_view) != before
        authoritative_view = replay.artifact
        assert _artifact_json(authoritative_view) == before
        assert replay.content_sha256 == _artifact_sha256(before)
        assert "injected" not in authoritative_view.taxonomy
        assert not hasattr(replay, "__dict__")
    finally:
        connection.close()


def test_replay_authority_survives_nested_model_dict_mutation() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        replay = repository.save(_artifact())
        before = _artifact_json(replay.artifact)
        disposable_view = replay.artifact

        dict.__setitem__(
            disposable_view.nodes[0].__dict__,
            "properties",
            {"injected": ["after-read"]},
        )

        assert _artifact_json(disposable_view) != before
        authoritative_view = replay.artifact
        assert _artifact_json(authoritative_view) == before
        assert replay.content_sha256 == _artifact_sha256(before)
        assert "injected" not in authoritative_view.nodes[0].properties
        assert not hasattr(replay, "__dict__")
    finally:
        connection.close()


@pytest.mark.parametrize(
    "changes",
    [
        {"id": ""},
        {"atlas_id": "forged-atlas"},
        {"version": 0},
        {"content_sha256": "0" * 64},
        {"created_at": "2026-07-10T00:00:00"},
    ],
)
def test_public_version_construction_rejects_forged_authority(
    changes: dict[str, Any],
) -> None:
    artifact = _canonical_artifact(_artifact())
    payload_json = _artifact_json(artifact)
    values = {
        "id": "paper-atlas-version-valid",
        "atlas_id": artifact.id,
        "version": 1,
        "content_sha256": _artifact_sha256(payload_json),
        "created_at": artifact.created_at.isoformat(),
        "payload_json": payload_json,
    }
    values.update(changes)

    with pytest.raises(StoredPaperAtlasDataError):
        PaperAtlasVersion(**values)


def test_public_version_construction_accepts_canonical_authority() -> None:
    artifact = _canonical_artifact(_artifact())
    payload_json = _artifact_json(artifact)

    version = PaperAtlasVersion(
        "paper-atlas-version-valid",
        artifact.id,
        1,
        _artifact_sha256(payload_json),
        artifact.created_at.isoformat(),
        payload_json,
    )

    assert version.artifact == artifact
    assert version.content_sha256 == _artifact_sha256(payload_json)


def test_repository_rejects_dangling_endpoints_without_partial_writes() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        with pytest.raises(PaperAtlasIntegrityError, match="dangling"):
            repository.save(_artifact(edge_target="explanation-1"))

        assert connection.execute("SELECT COUNT(*) FROM paper_atlases").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM paper_nodes").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM paper_edges").fetchone()[0] == 0
        assert (
            connection.execute("SELECT COUNT(*) FROM paper_atlas_versions").fetchone()[0]
            == 0
        )
    finally:
        connection.close()


def test_sqlite_repository_rejects_caller_owned_transactions() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        connection.execute("BEGIN")
        with pytest.raises(PaperAtlasRepositoryError, match="caller-owned SQLite"):
            repository.save(_artifact())
        connection.commit()

        assert connection.execute("SELECT COUNT(*) FROM paper_atlases").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM paper_nodes").fetchone()[0] == 0
        assert (
            connection.execute("SELECT COUNT(*) FROM paper_atlas_versions").fetchone()[0]
            == 0
        )
    finally:
        connection.close()


def test_sqlite_caller_transaction_cannot_commit_mid_write_projection_leak() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        first = repository.save(_artifact())
        new_node = PaperNode(
            id="paper-0",
            label="Inserted Before Conflict",
            node_type="paper",
            claim_type="fact",
            confidence=1.0,
            evidence_ids=("chunk-a-dossier-1",),
            discovery_method="fixture",
        )
        changed_node = first.artifact.nodes[0].model_copy(
            update={"label": "Conflicting Label"}
        )
        conflicting = first.artifact.model_copy(
            update={
                "nodes": (
                    new_node,
                    changed_node,
                    first.artifact.nodes[1],
                ),
                "unresolved_gaps": ({"id": "failed-version"},),
            }
        )

        connection.execute("BEGIN")
        with pytest.raises(PaperAtlasRepositoryError):
            repository.save(conflicting)
        connection.commit()

        assert (
            connection.execute(
                "SELECT COUNT(*) FROM paper_nodes WHERE id = 'paper-0'"
            ).fetchone()[0]
            == 0
        )
        assert (
            connection.execute("SELECT COUNT(*) FROM paper_atlas_versions").fetchone()[0]
            == 1
        )
    finally:
        connection.close()


def test_postgres_reads_close_only_repository_owned_transactions() -> None:
    connection = _StatefulPostgresConnection()
    repository = PaperAtlasRepository(connection, dialect="postgres")

    assert repository._read_one("SELECT 1 AS value") == {"value": 1}
    assert connection.info.transaction_status.name == "IDLE"
    assert connection.committed_transactions == 1
    assert connection.savepoint_entries == 0

    with connection.transaction():
        assert repository._read_one("SELECT 1 AS value") == {"value": 1}
        assert connection.info.transaction_status.name == "INTRANS"
        assert connection.committed_transactions == 1
        assert connection.savepoint_entries == 1

    assert connection.info.transaction_status.name == "IDLE"
    assert connection.committed_transactions == 2
    assert all(cursor.closed for cursor in connection.cursors)


def test_repository_revalidates_factual_evidence_at_write_boundary() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        artifact = _artifact()
        bypassed_edge = artifact.edges[0].model_copy(update={"evidence_ids": ()})
        bypassed_artifact = artifact.model_copy(update={"edges": (bypassed_edge,)})

        with pytest.raises(PaperAtlasIntegrityError, match="evidence_ids"):
            repository.save(bypassed_artifact)
        assert connection.execute("SELECT COUNT(*) FROM paper_atlases").fetchone()[0] == 0
    finally:
        connection.close()


def test_repository_rejects_missing_factual_evidence_receipts() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        artifact = _artifact()
        missing = artifact.nodes[0].model_copy(
            update={"evidence_ids": ("missing-evidence",)}
        )
        invalid = artifact.model_copy(
            update={"nodes": (missing, artifact.nodes[1])}
        )

        with pytest.raises(PaperAtlasIntegrityError, match="missing-evidence"):
            repository.save(invalid)
        assert connection.execute("SELECT COUNT(*) FROM paper_atlases").fetchone()[0] == 0
    finally:
        connection.close()


def test_repository_rejects_cross_dossier_evidence_receipts() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        _seed_dossier(connection, "sqlite", dossier_id="dossier-2")
        _execute(
            connection,
            "sqlite",
            """
            INSERT INTO dossier_evidence
              (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
               source_document_id, document_chunk_id, relation_type, claim_type,
               confidence, privacy_scope, position, added_at, raw_json)
            VALUES (?, ?, ?, 'document', 'source_document', ?, ?, ?, 'supports',
                    'fact', 1.0, 'public', 10, ?, '{}')
            """,
            (
                "receipt-cross-dossier",
                "dossier-2",
                "cross-dossier-evidence",
                "document-evidence-dossier-2",
                "document-evidence-dossier-2",
                "chunk-a-dossier-2",
                "2026-07-10T00:00:00Z",
            ),
        )
        connection.commit()
        artifact = _artifact()
        cross_dossier = artifact.edges[0].model_copy(
            update={"evidence_ids": ("cross-dossier-evidence",)}
        )

        with pytest.raises(PaperAtlasIntegrityError, match="cross-dossier-evidence"):
            repository.save(artifact.model_copy(update={"edges": (cross_dossier,)}))
    finally:
        connection.close()


def test_generated_explanatory_assets_cannot_be_used_as_factual_evidence() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        artifact = _artifact()
        generated_evidence = artifact.edges[0].model_copy(
            update={"evidence_ids": ("explanation-1",)}
        )

        with pytest.raises(PaperAtlasIntegrityError, match="explanation-1"):
            repository.save(
                artifact.model_copy(update={"edges": (generated_evidence,)})
            )
        assert connection.execute("SELECT COUNT(*) FROM paper_atlases").fetchone()[0] == 0
    finally:
        connection.close()


def test_historical_generated_asset_cannot_establish_a_later_fact() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        first = repository.save(_artifact())
        connection.execute(
            "DELETE FROM artifacts WHERE id = 'explanation-1'"
        )
        connection.commit()
        _execute(
            connection,
            "sqlite",
            """
            INSERT INTO dossier_evidence
              (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
               source_document_id, document_chunk_id, relation_type, claim_type,
               confidence, privacy_scope, position, added_at, raw_json)
            VALUES (?, ?, ?, 'document', 'source_document', ?, ?, ?, 'supports',
                    'fact', 1.0, 'public', 20, ?, '{}')
            """,
            (
                "receipt-for-generated-id",
                "dossier-1",
                "explanation-1",
                "document-evidence-dossier-1",
                "document-evidence-dossier-1",
                "chunk-a-dossier-1",
                "2026-07-10T00:00:00Z",
            ),
        )
        connection.commit()
        generated_claim = PaperNode(
            id="paper-z-generated-claim",
            label="Generated media treated as fact",
            node_type="paper",
            claim_type="fact",
            confidence=1.0,
            evidence_ids=("explanation-1",),
            discovery_method="adversarial-fixture",
        )
        second = first.artifact.model_copy(
            update={
                "nodes": (*first.artifact.nodes, generated_claim),
                "explanatory_assets": (),
                "unresolved_gaps": ({"id": "gap-2"},),
            }
        )

        with pytest.raises(PaperAtlasEvidenceError, match="explanation-1"):
            repository.save(second)

        assert repository.get_latest("atlas-1") == first
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM paper_nodes "
                "WHERE id = 'paper-z-generated-claim'"
            ).fetchone()[0]
            == 0
        )
    finally:
        connection.close()


@pytest.mark.parametrize("dialect", ["sqlite", "postgres"])
def test_current_legacy_watermark_cannot_hide_deleted_generated_tombstone(
    dialect: str,
    paper_atlas_database_url: str | None,
) -> None:
    with _repository_backend(
        dialect,
        paper_atlas_database_url,
    ) as (connection, repository):
        first = _seed_current_279_watermark(connection, dialect)
        _execute(
            connection,
            dialect,
            "DELETE FROM artifacts WHERE id = ?",
            ("explanation-1",),
        )
        connection.commit()
        _seed_generated_id_receipt(connection, dialect)

        with pytest.raises(PaperAtlasEvidenceError, match="explanation-1"):
            repository.save(_candidate_citing_generated_id(first.artifact))

        assert _fetchone(
            connection,
            dialect,
            "SELECT COUNT(*) FROM paper_atlas_versions WHERE atlas_id = ?",
            ("atlas-1",),
        ) == (1,)
        assert _fetchone(
            connection,
            dialect,
            "SELECT COUNT(*) FROM paper_nodes WHERE id = ?",
            ("paper-generated-after-progress",),
        ) == (0,)


def test_missing_relational_tombstone_fails_closed() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        repository.save(_artifact())
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute(
            """
            DELETE FROM paper_atlas_generated_assets
            WHERE asset_id = 'explanation-1'
            """
        )
        connection.commit()
        connection.execute("PRAGMA foreign_keys = ON")

        with pytest.raises(StoredPaperAtlasDataError, match="projection"):
            repository.save(_artifact())
    finally:
        connection.close()


@pytest.mark.parametrize("dialect", ["sqlite", "postgres"])
@pytest.mark.parametrize("forgery", ["metadata", "high_progress"])
def test_forged_high_legacy_watermark_fails_closed(
    forgery: str,
    dialect: str,
    paper_atlas_database_url: str | None,
) -> None:
    with _repository_backend(
        dialect,
        paper_atlas_database_url,
    ) as (connection, repository):
        _seed_current_279_watermark(connection, dialect)
        forged_payload = {
            "schema_version": 1,
            "atlas_versions": {"atlas-1": 999999},
        }
        forged_json = json.dumps(
            forged_payload,
            sort_keys=True,
            separators=(",", ":"),
        )
        uri = _LEGACY_WATERMARK_URI
        content_sha256 = _artifact_sha256(forged_json)
        if forgery == "metadata":
            forged_payload["schema_version"] = 999
            forged_json = json.dumps(
                forged_payload,
                sort_keys=True,
                separators=(",", ":"),
            )
            uri = "paper-atlas://forged/watermark"
            content_sha256 = "0" * 64
        _execute(
            connection,
            dialect,
            """
            UPDATE artifacts
            SET uri = ?, content_sha256 = ?, raw_json = ?
            WHERE id = ?
            """,
            (
                uri,
                content_sha256,
                forged_json,
                _LEGACY_WATERMARK_ID,
            ),
        )
        connection.commit()

        with pytest.raises(StoredPaperAtlasDataError, match="watermark"):
            repository.save(_artifact())

        assert _fetchone(
            connection,
            dialect,
            "SELECT COUNT(*) FROM paper_atlas_versions",
        ) == (1,)


@pytest.mark.parametrize("dialect", ["sqlite", "postgres"])
def test_forged_high_relational_progress_fails_closed(
    dialect: str,
    paper_atlas_database_url: str | None,
) -> None:
    with _repository_backend(
        dialect,
        paper_atlas_database_url,
    ) as (connection, repository):
        repository.save(_artifact())
        _execute(
            connection,
            dialect,
            """
            UPDATE paper_atlas_generated_asset_progress
            SET last_processed_version = 999999
            WHERE atlas_id = 'atlas-1'
            """,
            (),
        )
        connection.commit()

        with pytest.raises(StoredPaperAtlasDataError, match="progress"):
            repository.save(_artifact())


@pytest.mark.parametrize(
    "payload",
    [
        {"schema_version": 1, "atlas_versions": []},
        {"schema_version": True, "atlas_versions": {}},
        {
            "schema_version": 1,
            "atlas_versions": {},
            "unknown": "field",
        },
    ],
)
def test_malformed_legacy_watermark_raises_typed_storage_error(
    payload: dict[str, Any],
) -> None:
    connection, repository = _new_sqlite_repository()
    try:
        _seed_current_279_watermark(connection, "sqlite")
        raw_json = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
        )
        connection.execute(
            """
            UPDATE artifacts
            SET uri = ?, content_sha256 = ?, raw_json = ?
            WHERE id = ?
            """,
            (
                _LEGACY_WATERMARK_URI,
                _artifact_sha256(raw_json),
                raw_json,
                _LEGACY_WATERMARK_ID,
            ),
        )
        connection.commit()

        with pytest.raises(StoredPaperAtlasDataError, match="watermark"):
            repository.save(_artifact())
    finally:
        connection.close()


@pytest.mark.parametrize("occupant", ["generated", "unrelated"])
@pytest.mark.parametrize("dialect", ["sqlite", "postgres"])
def test_dd178ad_fixed_watermark_id_occupants_do_not_block_upgrade(
    occupant: str,
    dialect: str,
    paper_atlas_database_url: str | None,
) -> None:
    with _repository_backend(
        dialect,
        paper_atlas_database_url,
    ) as (connection, repository):
        repository_class = _historical_repository_class(
            _DD178AD_COMMIT
        )
        historical_repository = repository_class(
            connection,
            dialect=dialect,
        )
        legacy = _artifact()
        if occupant == "generated":
            legacy_asset = legacy.explanatory_assets[0].model_copy(
                update={"id": _LEGACY_WATERMARK_ID}
            )
            legacy = legacy.model_copy(
                update={
                    "id": "legacy-watermark-id-atlas",
                    "explanatory_assets": (legacy_asset,),
                }
            )
        historical_repository.save(legacy)
        if occupant == "unrelated":
            _execute(
                connection,
                dialect,
                """
                INSERT INTO artifacts
                  (id, run_id, raw_event_id, artifact_type, uri,
                   content_sha256, media_type, size_bytes, created_at, raw_json)
                VALUES (?, NULL, NULL, 'legacy_unrelated',
                        'legacy://unrelated', NULL, NULL, NULL, ?, '{}')
                """,
                (
                    _LEGACY_WATERMARK_ID,
                    "2026-07-10T00:00:00Z",
                ),
            )
            connection.commit()

        unrelated_asset = _artifact().explanatory_assets[0].model_copy(
            update={
                "id": "upgrade-unrelated-explanation",
                "content_sha256": "b" * 64,
            }
        )
        unrelated = _artifact().model_copy(
            update={
                "id": "upgrade-unrelated-atlas",
                "explanatory_assets": (unrelated_asset,),
                "unresolved_gaps": ({"id": "upgrade-unrelated-gap"},),
            }
        )

        stored = repository.save(unrelated)

        assert stored.version == 1
        assert _fetchone(
            connection,
            dialect,
            """
            SELECT COUNT(*)
            FROM paper_atlas_generated_assets
            WHERE asset_id = ?
            """,
            (
                _LEGACY_WATERMARK_ID
                if occupant == "generated"
                else "upgrade-unrelated-explanation",
            ),
        ) == (1,)


def test_generated_asset_id_is_reserved_across_atlases() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        first = repository.save(_artifact())
        assert connection.execute(
            """
            SELECT COUNT(*)
            FROM paper_atlas_generated_assets
            WHERE asset_id = 'explanation-1'
            """
        ).fetchone() == (1,)
        _execute(
            connection,
            "sqlite",
            """
            INSERT INTO dossier_evidence
              (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
               source_document_id, document_chunk_id, relation_type, claim_type,
               confidence, privacy_scope, position, added_at, raw_json)
            VALUES (?, ?, ?, 'document', 'source_document', ?, ?, ?, 'supports',
                    'fact', 1.0, 'public', 20, ?, '{}')
            """,
            (
                "receipt-for-cross-atlas-generated-id",
                "dossier-1",
                "explanation-1",
                "document-evidence-dossier-1",
                "document-evidence-dossier-1",
                "chunk-a-dossier-1",
                "2026-07-10T00:00:00Z",
            ),
        )
        connection.commit()
        generated_claim = PaperNode(
            id="paper-z-cross-atlas-claim",
            label="Cross-atlas generated media treated as fact",
            node_type="paper",
            claim_type="fact",
            confidence=1.0,
            evidence_ids=("explanation-1",),
            discovery_method="adversarial-fixture",
        )
        second_atlas = first.artifact.model_copy(
            update={
                "id": "atlas-2",
                "nodes": (*first.artifact.nodes, generated_claim),
                "explanatory_assets": (),
                "unresolved_gaps": ({"id": "cross-atlas-gap"},),
            }
        )

        with pytest.raises(PaperAtlasEvidenceError, match="explanation-1"):
            repository.save(second_atlas)

        assert connection.execute("SELECT COUNT(*) FROM paper_atlases").fetchone()[0] == 1
    finally:
        connection.close()


def test_legacy_duplicate_generated_ids_backfill_without_bricking_new_saves() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        legacy_artifacts = (
            _artifact().model_copy(update={"id": "legacy-atlas-1"}),
            _artifact().model_copy(update={"id": "legacy-atlas-2"}),
        )
        for index, artifact in enumerate(legacy_artifacts, start=1):
            artifact = _canonical_artifact(artifact)
            payload_json = _artifact_json(artifact)
            connection.execute(
                """
                INSERT INTO paper_atlases
                  (id, dossier_id, focal_paper_id, privacy_scope, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    artifact.id,
                    artifact.dossier_id,
                    artifact.focal_paper_id,
                    artifact.privacy_scope,
                    artifact.created_at.isoformat(),
                ),
            )
            connection.execute(
                """
                INSERT INTO paper_atlas_versions
                  (id, atlas_id, version, schema_version, payload_json,
                   payload_sha256, created_at)
                VALUES (?, ?, 1, ?, ?, ?, ?)
                """,
                (
                    f"legacy-version-{index}",
                    artifact.id,
                    artifact.schema_version,
                    payload_json,
                    _artifact_sha256(payload_json),
                    artifact.created_at.isoformat(),
                ),
            )
        connection.commit()

        unrelated_asset = _artifact().explanatory_assets[0].model_copy(
            update={"id": "explanation-unrelated", "content_sha256": "b" * 64}
        )
        unrelated = _artifact().model_copy(
            update={
                "id": "atlas-unrelated",
                "explanatory_assets": (unrelated_asset,),
                "unresolved_gaps": ({"id": "unrelated-gap"},),
            }
        )

        saved = repository.save(unrelated)

        assert saved.version == 1
        assert connection.execute(
            """
            SELECT COUNT(*)
            FROM paper_atlas_generated_asset_producers
            WHERE asset_id = 'explanation-1'
            """
        ).fetchone() == (2,)
        progress = {
            str(row[0]): int(row[1])
            for row in connection.execute(
                """
                SELECT atlas_id, last_processed_version
                FROM paper_atlas_generated_asset_progress
                ORDER BY atlas_id
                """
            ).fetchall()
        }
        assert progress == {
            "atlas-unrelated": 1,
            "legacy-atlas-1": 1,
            "legacy-atlas-2": 1,
        }
    finally:
        connection.close()


def test_fully_projected_atlases_use_one_batched_history_discovery_query() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        artifacts: list[PaperAtlasArtifact] = []
        for index in range(24):
            asset = _artifact().explanatory_assets[0].model_copy(
                update={
                    "id": f"scale-explanation-{index}",
                    "content_sha256": f"{index + 1:064x}",
                }
            )
            artifact = _artifact().model_copy(
                update={
                    "id": f"scale-atlas-{index}",
                    "explanatory_assets": (asset,),
                    "unresolved_gaps": ({"id": f"scale-gap-{index}"},),
                }
            )
            artifacts.append(artifact)
            repository.save(artifact)
        repository.save(artifacts[-1])

        statements: list[str] = []
        connection.set_trace_callback(statements.append)
        repository.save(artifacts[0])
        connection.set_trace_callback(None)

        history_discovery = [
            statement
            for statement in statements
            if "paper_atlas_versions" in statement
            and "version >" in statement
            and "ORDER BY" in statement
        ]
        assert len(history_discovery) == 1
    finally:
        connection.set_trace_callback(None)
        connection.close()


def test_repository_rejects_evidence_with_incompatible_privacy() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        _execute(
            connection,
            "sqlite",
            """
            INSERT INTO dossier_evidence
              (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
               source_document_id, document_chunk_id, relation_type, claim_type,
               confidence, privacy_scope, position, added_at, raw_json)
            VALUES (?, ?, ?, 'document', 'source_document', ?, ?, ?, 'supports',
                    'fact', 1.0, 'restricted', 10, ?, '{}')
            """,
            (
                "receipt-restricted",
                "dossier-1",
                "restricted-evidence",
                "document-evidence-dossier-1",
                "document-evidence-dossier-1",
                "chunk-a-dossier-1",
                "2026-07-10T00:00:00Z",
            ),
        )
        connection.commit()
        artifact = _artifact()
        restricted = artifact.nodes[0].model_copy(
            update={"evidence_ids": ("restricted-evidence",)}
        )

        with pytest.raises(PaperAtlasPrivacyError, match="restricted-evidence"):
            repository.save(
                artifact.model_copy(
                    update={"nodes": (restricted, artifact.nodes[1])}
                )
            )
    finally:
        connection.close()


def test_repository_rejects_mismatched_document_chunk_ownership() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        _seed_dossier(connection, "sqlite", dossier_id="dossier-2")
        _execute(
            connection,
            "sqlite",
            """
            INSERT INTO dossier_evidence
              (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
               source_document_id, document_chunk_id, relation_type, claim_type,
               confidence, privacy_scope, position, added_at, raw_json)
            VALUES (?, ?, ?, 'document', 'source_document', ?, ?, ?, 'supports',
                    'fact', 1.0, 'public', 10, ?, '{}')
            """,
            (
                "receipt-mismatched-chunk",
                "dossier-1",
                "mismatched-chunk-evidence",
                "document-evidence-dossier-1",
                "document-evidence-dossier-1",
                "chunk-a-dossier-2",
                "2026-07-10T00:00:00Z",
            ),
        )
        connection.commit()
        artifact = _artifact()
        mismatched = artifact.nodes[0].model_copy(
            update={"evidence_ids": ("mismatched-chunk-evidence",)}
        )

        with pytest.raises(PaperAtlasIntegrityError, match="document|chunk"):
            repository.save(
                artifact.model_copy(
                    update={"nodes": (mismatched, artifact.nodes[1])}
                )
            )
    finally:
        connection.close()


@pytest.mark.parametrize(
    "evidence_location",
    ["computed_node", "hypothesis_edge", "explanatory_asset"],
)
def test_repository_resolves_all_supplied_provenance_evidence(
    evidence_location: str,
) -> None:
    connection, repository = _new_sqlite_repository()
    try:
        artifact = _artifact()
        if evidence_location == "computed_node":
            supplied = artifact.nodes[1].model_copy(
                update={
                    "claim_type": "computed_relation",
                    "evidence_ids": ("missing-computed-evidence",),
                }
            )
            invalid = artifact.model_copy(
                update={"nodes": (artifact.nodes[0], supplied)}
            )
            expected = "missing-computed-evidence"
        elif evidence_location == "hypothesis_edge":
            supplied = artifact.edges[0].model_copy(
                update={
                    "claim_type": "hypothesis",
                    "evidence_ids": ("missing-hypothesis-evidence",),
                }
            )
            invalid = artifact.model_copy(update={"edges": (supplied,)})
            expected = "missing-hypothesis-evidence"
        else:
            supplied = artifact.explanatory_assets[0].model_copy(
                update={"input_evidence_ids": ("missing-asset-input",)}
            )
            invalid = artifact.model_copy(
                update={"explanatory_assets": (supplied,)}
            )
            expected = "missing-asset-input"

        with pytest.raises(PaperAtlasIntegrityError, match=expected):
            repository.save(invalid)
    finally:
        connection.close()


@pytest.mark.parametrize("record_type", ["novelty", "opportunity"])
def test_repository_revalidates_nested_task3_evidence(
    record_type: str,
) -> None:
    connection, repository = _new_sqlite_repository()
    try:
        artifact = _artifact(include_task3=True)
        if record_type == "novelty":
            current = artifact.novelty_deltas[0]
            invalid_record = PaperAtlasNoveltyDelta.create(
                **{
                    **current.model_dump(
                        mode="python",
                        exclude={
                            "content_sha256",
                            "evidence_ids",
                            "focal_chunk_ids",
                        },
                    ),
                    "evidence_ids": (
                        "missing-novelty-evidence",
                        *current.comparison_chunk_ids,
                    ),
                    "focal_chunk_ids": ("missing-novelty-evidence",),
                }
            )
            invalid = artifact.model_copy(
                update={
                    "novelty_deltas": (invalid_record,),
                    "opportunity_hypotheses": (),
                }
            )
            expected = "missing-novelty-evidence"
        else:
            current = artifact.opportunity_hypotheses[0]
            invalid_record = PaperAtlasOpportunityHypothesis.create(
                **{
                    **current.model_dump(
                        mode="python",
                        exclude={"content_sha256", "evidence_ids"},
                    ),
                    "evidence_ids": ("missing-opportunity-evidence",),
                }
            )
            invalid = artifact.model_copy(
                update={
                    "novelty_deltas": (),
                    "opportunity_hypotheses": (invalid_record,),
                }
            )
            expected = "missing-opportunity-evidence"

        with pytest.raises(PaperAtlasIntegrityError, match=expected):
            repository.save(invalid)
    finally:
        connection.close()


@pytest.mark.parametrize("record_type", ["novelty", "opportunity"])
def test_repository_rejects_nested_task3_scope_mismatch(
    record_type: str,
) -> None:
    connection, repository = _new_sqlite_repository()
    try:
        artifact = _artifact(
            privacy_scope="private",
            include_task3=True,
        )
        if record_type == "novelty":
            current = artifact.novelty_deltas[0]
            invalid_record = PaperAtlasNoveltyDelta.create(
                **{
                    **current.model_dump(
                        mode="python",
                        exclude={"content_sha256", "privacy_scope"},
                    ),
                    "privacy_scope": "restricted",
                }
            )
            invalid = artifact.model_copy(
                update={"novelty_deltas": (invalid_record,)}
            )
        else:
            current = artifact.opportunity_hypotheses[0]
            invalid_record = PaperAtlasOpportunityHypothesis.create(
                **{
                    **current.model_dump(
                        mode="python",
                        exclude={"content_sha256", "privacy_scope"},
                    ),
                    "privacy_scope": "restricted",
                }
            )
            invalid = artifact.model_copy(
                update={"opportunity_hypotheses": (invalid_record,)}
            )

        with pytest.raises(PaperAtlasPrivacyError, match="scope"):
            repository.save(invalid)
    finally:
        connection.close()


def test_repository_preserves_dossier_privacy_scope() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        with pytest.raises(PaperAtlasPrivacyError, match="privacy_scope"):
            repository.save(_artifact(privacy_scope="public"))
        assert connection.execute("SELECT COUNT(*) FROM paper_atlases").fetchone()[0] == 0
    finally:
        connection.close()


@pytest.mark.parametrize(
    ("location", "value"),
    [
        ("record_properties", float("nan")),
        ("taxonomy", float("inf")),
        ("build_receipt", float("-inf")),
    ],
)
def test_repository_rejects_nested_non_finite_json_numbers(
    location: str,
    value: float,
) -> None:
    connection, repository = _new_sqlite_repository()
    try:
        artifact = _artifact()
        if location == "record_properties":
            invalid_node = artifact.nodes[0].model_copy(
                update={"properties": {"metrics": {"score": value}}}
            )
            invalid = artifact.model_copy(
                update={"nodes": (invalid_node, artifact.nodes[1])}
            )
        elif location == "taxonomy":
            invalid = artifact.model_copy(
                update={"taxonomy": {"metrics": {"score": value}}}
            )
        else:
            invalid = artifact.model_copy(
                update={
                    "build_receipts": (
                        {"id": "build-invalid", "metrics": [{"score": value}]},
                    )
                }
            )

        with pytest.raises(PaperAtlasIntegrityError, match="finite|JSON"):
            repository.save(invalid)
        assert connection.execute("SELECT COUNT(*) FROM paper_atlases").fetchone()[0] == 0
        assert (
            connection.execute("SELECT COUNT(*) FROM paper_atlas_versions").fetchone()[0]
            == 0
        )
    finally:
        connection.close()


def test_repository_rejects_mutation_of_stable_graph_records() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        first = repository.save(_artifact())
        changed_node = first.artifact.nodes[0].model_copy(update={"label": "Renamed"})
        changed_artifact = first.artifact.model_copy(
            update={"nodes": (changed_node, first.artifact.nodes[1])}
        )

        with pytest.raises(PaperAtlasRecordConflict, match="paper-a"):
            repository.save(changed_artifact)
        assert (
            connection.execute("SELECT COUNT(*) FROM paper_atlas_versions").fetchone()[0]
            == 1
        )
        assert repository.get_latest("atlas-1") == first
    finally:
        connection.close()


def test_repository_detects_tampered_version_payload() -> None:
    connection, repository = _new_sqlite_repository()
    try:
        repository.save(_artifact())
        connection.execute(
            """
            UPDATE paper_atlas_versions
            SET payload_json = '{"tampered":true}'
            WHERE atlas_id = 'atlas-1' AND version = 1
            """
        )
        connection.commit()

        with pytest.raises(StoredPaperAtlasDataError, match="hash"):
            repository.get_version("atlas-1", 1)
    finally:
        connection.close()


def test_postgres_repository_contract_is_durable_after_reconnect_when_configured(
    paper_atlas_database_url: str | None,
) -> None:
    database_url = paper_atlas_database_url
    if not database_url:
        pytest.skip("GETINFO_TEST_DATABASE_URL is not configured")
    psycopg = pytest.importorskip("psycopg")
    schema_name = f"getinfo_paper_atlas_test_{uuid.uuid4().hex[:12]}"
    connection = psycopg.connect(database_url)
    try:
        with connection.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema_name}"')
            cursor.execute(f'SET search_path TO "{schema_name}"')
        connection.commit()
        apply_migrations(connection)
        _seed_dossier(connection, "postgres")
        repository = PaperAtlasRepository(connection, dialect="postgres")
        _exercise_repository_contract(repository)
        connection.close()

        connection = psycopg.connect(database_url)
        with connection.cursor() as cursor:
            cursor.execute(f'SET search_path TO "{schema_name}"')
        connection.commit()
        persisted = PaperAtlasRepository(
            connection,
            dialect="postgres",
        ).get_latest("atlas-1")
        assert persisted.version == 2
        assert persisted.artifact.unresolved_gaps == ({"id": "gap-2"},)
    finally:
        if connection.closed:
            connection = psycopg.connect(database_url)
        connection.rollback()
        with connection.cursor() as cursor:
            cursor.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
        connection.commit()
        connection.close()


def test_postgres_savepoint_rolls_back_with_caller_when_configured(
    paper_atlas_database_url: str | None,
) -> None:
    database_url = paper_atlas_database_url
    if not database_url:
        pytest.skip("GETINFO_TEST_DATABASE_URL is not configured")
    psycopg = pytest.importorskip("psycopg")
    schema_name = f"getinfo_paper_atlas_nested_{uuid.uuid4().hex[:12]}"
    connection = psycopg.connect(database_url)
    try:
        with connection.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema_name}"')
            cursor.execute(f'SET search_path TO "{schema_name}"')
        connection.commit()
        apply_migrations(connection)
        _seed_dossier(connection, "postgres")
        repository = PaperAtlasRepository(connection, dialect="postgres")

        with pytest.raises(RuntimeError, match="rollback caller"):
            with connection.transaction():
                repository.save(_artifact())
                raise RuntimeError("rollback caller")

        with pytest.raises(PaperAtlasNotFound):
            repository.get_latest("atlas-1")
    finally:
        if connection.closed:
            connection = psycopg.connect(database_url)
        connection.rollback()
        with connection.cursor() as cursor:
            cursor.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
        connection.commit()
        connection.close()
