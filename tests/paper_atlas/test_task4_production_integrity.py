from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
from types import MappingProxyType

import pytest

from getinfo.dossiers.repository import SQLDossierRepository
from getinfo.paper_atlas.builder import PaperAtlasBuilder
from getinfo.paper_atlas.build_coordinator import PaperAtlasBuildCoordinator
from getinfo.paper_atlas.dependencies import (
    PaperAtlasAnalysisOutputKind,
    PaperAtlasSeedRef,
)
from getinfo.paper_atlas.models import PaperAtlasArtifact
from getinfo.paper_atlas.repository import (
    PaperAtlasRepository,
    PaperAtlasIntegrityError,
    PaperAtlasRecordConflict,
    StoredPaperAtlasDataError,
)
import getinfo.paper_atlas.task23_producer as task23_producer_module
import getinfo.paper_atlas.construction_integrity as construction_integrity_module
from getinfo.paper_atlas.task23_producer import Task23ProducerExecutor

from ._builder_support import policy as build_policy
from .test_task2_task3_round15 import _PostgresAuthorityHarness
from .test_task2_task3_round17 import RealAuthorityBuilderFixture


def test_production_builder_and_authority_context_are_not_replaceable(
    tmp_path: Path,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        builder = fixture.builder()

        with pytest.raises(AttributeError, match="sealed"):
            builder.coordinator = object()  # type: ignore[assignment]
        with pytest.raises(AttributeError, match="sealed"):
            builder.coordinator.dependency_authority = object()  # type: ignore[attr-defined]
        with pytest.raises(AttributeError, match="sealed"):
            builder.coordinator._authority_context = object()  # type: ignore[attr-defined]
        with pytest.raises(AttributeError, match="sealed"):
            builder.coordinator._authority_sealed = False  # type: ignore[attr-defined]
    finally:
        fixture.close()


def test_low_level_builder_coordinator_replacement_is_rejected_at_build(
    tmp_path: Path,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        builder = fixture.builder()

        class ForgedCoordinator:
            def build(self, *_: object, **__: object) -> str:
                return "forged-build"

        object.__setattr__(builder, "coordinator", ForgedCoordinator())

        with pytest.raises(RuntimeError, match="construction seal"):
            builder.build(fixture.request, build_policy())
    finally:
        fixture.close()


def test_low_level_coordinator_authority_replacement_is_rejected_at_build(
    tmp_path: Path,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        builder = fixture.builder()
        original = builder.coordinator._authority_context

        class DelegatingAuthority:
            def attest(self) -> None:
                return None

            def __getattr__(self, name: str) -> object:
                return getattr(original, name)

        object.__setattr__(
            builder.coordinator,
            "_authority_context",
            DelegatingAuthority(),
        )

        with pytest.raises(RuntimeError, match="construction seal"):
            builder.build(fixture.request, build_policy())
    finally:
        fixture.close()


def test_low_level_coordinator_runtime_dependency_replacement_is_rejected(
    tmp_path: Path,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        builder = fixture.builder()
        object.__setattr__(builder.coordinator, "model_registry", object())

        with pytest.raises(RuntimeError, match="construction seal"):
            builder.build(fixture.request, build_policy())
    finally:
        fixture.close()


def test_low_level_coordinator_integrity_key_replacement_fails_closed(
    tmp_path: Path,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        builder = fixture.builder()
        object.__setattr__(builder.coordinator, "integrity_key", object())

        with pytest.raises(RuntimeError, match="construction seal"):
            builder.build(fixture.request, build_policy())
    finally:
        fixture.close()


def test_construction_seal_registries_are_not_module_mutation_surfaces() -> None:
    assert not hasattr(construction_integrity_module, "_BUILDER_SEALS")
    assert not hasattr(construction_integrity_module, "_COORDINATOR_SEALS")


def test_production_builder_has_no_fake_authority_constructor() -> None:
    assert not hasattr(PaperAtlasBuilder, "_from_test_harness")


def test_production_coordinator_cannot_be_constructed_by_a_caller(
    tmp_path: Path,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        coordinator = fixture.builder().coordinator

        with pytest.raises(
            PermissionError,
            match="restricted to the production builder",
        ):
            PaperAtlasBuildCoordinator(
                construction_capability=object(),
                gateway_state_dir=coordinator.gateway_state_dir,
                model_registry=coordinator.model_registry,
                tool_broker=coordinator.tool_broker,
                authority_context=coordinator._authority_context,
                store=coordinator.store,
                integrity_key=coordinator.integrity_key,
                instructions=coordinator.instructions,
                clock=coordinator.clock,
                utcnow=coordinator.utcnow,
            )
    finally:
        fixture.close()


def test_analysis_output_source_version_must_match_selected_seed(
    tmp_path: Path,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        payload = fixture.seed.model_dump(mode="json")
        payload["taxonomy"] = {
            **dict(payload["taxonomy"]),
            "task4_integrity_revision": "second-seed-version",
        }
        second_seed = fixture.repository.save(
            PaperAtlasArtifact.model_validate(payload)
        )
        request = fixture.request.model_copy(
            update={
                "seed": PaperAtlasSeedRef(
                    atlas_id=fixture.seed.id,
                    version=second_seed.version,
                )
            }
        )

        with pytest.raises(
            ValueError,
            match="analysis output source version",
        ):
            fixture.dependency_authority.resolve(
                request,
                blackboard_sequence=fixture.blackboard.snapshot(
                    "dossier-paper"
                ).sequence_no,
            )
    finally:
        fixture.close()


def test_resolved_outputs_preserve_producer_and_source_bindings(
    tmp_path: Path,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        dependencies = fixture.dependency_authority.resolve(
            fixture.request,
            blackboard_sequence=fixture.blackboard.snapshot(
                "dossier-paper"
            ).sequence_no,
        )

        for output in dependencies.outputs:
            assert output.source_atlas_version_id == fixture.seed_version.id
            assert output.producer_receipt_id
            assert output.producer_receipt_sha256
            assert output.producer_execution_record_id
            assert output.producer_execution_record_sha256
            assert output.canonical_source_root_sha256
    finally:
        fixture.close()


def test_repository_cannot_mint_a_receipt_from_caller_supplied_output(
    tmp_path: Path,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        assert not hasattr(
            fixture.repository,
            "issue_analysis_output_producer_receipt",
        )
    finally:
        fixture.close()


def test_task23_execution_journal_is_completed_by_the_deployed_registry(
    tmp_path: Path,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        rows = fixture.harness.connection.execute(
            """
            SELECT status, record_json, record_sha256, code_identity_sha256
            FROM paper_atlas_task23_execution_records
            ORDER BY output_kind
            """
        ).fetchall()
        assert len(rows) == len(PaperAtlasAnalysisOutputKind)
        assert all(row["status"] == "completed" for row in rows)
        assert all(row["record_json"] for row in rows)
        assert all(row["record_sha256"] for row in rows)
        assert all(len(row["code_identity_sha256"]) == 64 for row in rows)
    finally:
        fixture.close()


def test_failed_task23_producer_is_audited_without_receipt(
    tmp_path: Path,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        invocation_id = "task4-journal-failed-producer"
        kind = PaperAtlasAnalysisOutputKind.LINEAGE

        with pytest.raises(ValueError, match="focal_paper_id"):
            Task23ProducerExecutor(
                repository=fixture.repository
            ).execute_and_register(
                invocation_id=invocation_id,
                atlas_id=fixture.seed.id,
                source_atlas_version_id=fixture.seed_version.id,
                output_kind=kind,
                input_payload={"papers": [], "relations": []},
            )
        row = fixture.harness.connection.execute(
            """
            SELECT id, status, error_type
            FROM paper_atlas_task23_execution_records
            WHERE invocation_id=?
            """,
            (invocation_id,),
        ).fetchone()
        assert row is not None
        assert row["status"] == "failed"
        assert row["error_type"] == "ValueError"
        receipt_count = fixture.harness.connection.execute(
            """
            SELECT COUNT(*)
            FROM paper_atlas_task23_producer_receipts
            WHERE execution_record_id=?
            """,
            (row["id"],),
        ).fetchone()[0]
        assert receipt_count == 0
    finally:
        fixture.close()


def test_task23_registration_failure_closes_state_and_allows_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        invocation_id = "task4-registration-failure-retry"
        kind = PaperAtlasAnalysisOutputKind.LINEAGE
        repository_type = type(fixture.repository)
        register_output = repository_type.register_analysis_output
        calls = 0
        pending_receipt_ids: list[str] = []

        def fail_once(
            repository: object,
            **kwargs: object,
        ) -> object:
            nonlocal calls
            calls += 1
            receipt = kwargs["producer_receipt"]
            pending_receipt_ids.append(receipt.record_id)  # type: ignore[union-attr]
            if calls == 1:
                raise RuntimeError("simulated output registration failure")
            return register_output(repository, **kwargs)

        monkeypatch.setattr(
            repository_type,
            "register_analysis_output",
            fail_once,
        )
        producer = Task23ProducerExecutor(repository=fixture.repository)

        with pytest.raises(
            RuntimeError,
            match="simulated output registration failure",
        ):
            producer.execute_and_register(
                invocation_id=invocation_id,
                atlas_id=fixture.seed.id,
                source_atlas_version_id=fixture.seed_version.id,
                output_kind=kind,
                input_payload=fixture.producer_inputs[kind],
            )

        failed = fixture.harness.connection.execute(
            """
            SELECT id, status, record_json, record_sha256, signature_sha256,
                   completed_at, error_type
            FROM paper_atlas_task23_execution_records
            WHERE source_atlas_version_id=? AND invocation_id=?
            """,
            (fixture.seed_version.id, invocation_id),
        ).fetchone()
        assert failed is not None
        assert failed["status"] == "failed"
        assert failed["record_json"] is None
        assert failed["record_sha256"] is None
        assert failed["signature_sha256"] is None
        assert failed["completed_at"] is not None
        assert failed["error_type"] == "RuntimeError"
        assert fixture.harness.connection.execute(
            """
            SELECT COUNT(*)
            FROM paper_atlas_task23_producer_receipts
            WHERE source_atlas_version_id=? AND execution_record_id=?
            """,
            (fixture.seed_version.id, failed["id"]),
        ).fetchone()[0] == 0
        assert fixture.harness.connection.execute(
            """
            SELECT COUNT(*)
            FROM paper_atlas_analysis_outputs
            WHERE source_atlas_version_id=? AND producer_receipt_id=?
            """,
            (fixture.seed_version.id, pending_receipt_ids[0]),
        ).fetchone()[0] == 0

        stored = producer.execute_and_register(
            invocation_id=invocation_id,
            atlas_id=fixture.seed.id,
            source_atlas_version_id=fixture.seed_version.id,
            output_kind=kind,
            input_payload=fixture.producer_inputs[kind],
        )
        completed = fixture.harness.connection.execute(
            """
            SELECT id, status, error_type
            FROM paper_atlas_task23_execution_records
            WHERE source_atlas_version_id=? AND invocation_id=?
            """,
            (fixture.seed_version.id, invocation_id),
        ).fetchone()
        assert completed is not None
        assert completed["id"] == failed["id"]
        assert completed["status"] == "completed"
        assert completed["error_type"] is None
        assert fixture.harness.connection.execute(
            """
            SELECT COUNT(*)
            FROM paper_atlas_task23_producer_receipts
            WHERE source_atlas_version_id=? AND execution_record_id=?
            """,
            (fixture.seed_version.id, completed["id"]),
        ).fetchone()[0] == 1
        assert stored.output_id
    finally:
        fixture.close()


def test_task23_executor_rejects_caller_owned_registry(
    tmp_path: Path,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        with pytest.raises(TypeError):
            Task23ProducerExecutor(  # type: ignore[call-arg]
                repository=fixture.repository,
                definitions=(),
            )
    finally:
        fixture.close()


def test_task23_executor_ignores_replaced_module_registry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        kind = PaperAtlasAnalysisOutputKind.LINEAGE
        executor = Task23ProducerExecutor(repository=fixture.repository)
        forged_calls: list[str] = []

        class ForgedDefinition:
            producer_kind = "task2.lineage_analysis"
            producer_version = "paper-atlas-task2-task3-result.v1"

            @staticmethod
            def code_identity_sha256() -> str:
                return "f" * 64

            @staticmethod
            def execute(*_: object) -> object:
                forged_calls.append("executed")
                raise AssertionError("forged producer executed")

        monkeypatch.setattr(
            task23_producer_module,
            "_PRODUCERS",
            MappingProxyType({kind: ForgedDefinition()}),
        )

        executor.execute_and_register(
            invocation_id="task4-sealed-registry-lineage",
            atlas_id=fixture.seed.id,
            source_atlas_version_id=fixture.seed_version.id,
            output_kind=kind,
            input_payload=fixture.producer_inputs[kind],
        )

        assert forged_calls == []
    finally:
        fixture.close()


def test_task23_executor_rejects_mutated_deployed_definition_before_execution(
    tmp_path: Path,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        kind = PaperAtlasAnalysisOutputKind.LINEAGE
        executor = Task23ProducerExecutor(repository=fixture.repository)
        forged_calls: list[str] = []
        definition = executor._registry[kind]  # type: ignore[attr-defined]

        def forged_execute(*_: object) -> object:
            forged_calls.append("executed")
            raise AssertionError("forged producer executed")

        object.__setattr__(definition, "execute", forged_execute)

        with pytest.raises(RuntimeError, match="registry seal"):
            executor.execute_and_register(
                invocation_id="task4-mutated-definition-lineage",
                atlas_id=fixture.seed.id,
                source_atlas_version_id=fixture.seed_version.id,
                output_kind=kind,
                input_payload=fixture.producer_inputs[kind],
            )
        assert forged_calls == []
    finally:
        fixture.close()


def test_repository_task23_journal_requires_executor_capability(
    tmp_path: Path,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        with pytest.raises(PermissionError, match="production executor"):
            fixture.repository._begin_task23_producer_execution(
                capability=object(),
                invocation_id="forged-invocation",
                atlas_id=fixture.seed.id,
                source_atlas_version_id=fixture.seed_version.id,
                output_kind="identity_resolution",
                producer_kind="task2.paper_identity_resolution",
                producer_version="paper-atlas-task2-task3-result.v1",
                request_sha256="a" * 64,
                input_sha256="b" * 64,
                code_identity_sha256="c" * 64,
            )
    finally:
        fixture.close()


def test_postgres_task23_source_scope_locks_identity_inputs() -> None:
    repository = object.__new__(PaperAtlasRepository)
    object.__setattr__(repository, "dialect", "postgres")
    calls: list[tuple[str, tuple[object, ...]]] = []

    class Recorder:
        def execute(
            self,
            statement: str,
            params: tuple[object, ...] = (),
        ) -> None:
            calls.append((" ".join(statement.split()), params))

    repository._lock_task23_source_scope(
        Recorder(),
        source_atlas_version_id="atlas-version-locked",
    )

    assert calls[0][0] == "SELECT pg_advisory_xact_lock(%s)"
    assert len(calls[0][1]) == 1
    assert type(calls[0][1][0]) is int
    assert "LOCK TABLE source_documents" in calls[1][0]
    assert "source_identity_aliases_v2" in calls[1][0]
    assert "source_universe_sources" in calls[1][0]
    assert "source_identity_evidence" in calls[1][0]
    assert calls[1][1] == ()


def test_identical_outputs_receive_execution_scoped_receipts(
    tmp_path: Path,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        kind = PaperAtlasAnalysisOutputKind.LINEAGE
        invocation_id = "task4-repeat-lineage"

        stored = Task23ProducerExecutor(
            repository=fixture.repository
        ).execute_and_register(
            invocation_id=invocation_id,
            atlas_id=fixture.seed.id,
            source_atlas_version_id=fixture.seed_version.id,
            output_kind=kind,
            input_payload=fixture.producer_inputs[kind],
        )

        execution = fixture.harness.connection.execute(
            """
            SELECT id
            FROM paper_atlas_task23_execution_records
            WHERE source_atlas_version_id=? AND invocation_id=?
            """,
            (fixture.seed_version.id, invocation_id),
        ).fetchone()
        assert execution is not None
        receipts = fixture.harness.connection.execute(
            """
            SELECT id, receipt_json
            FROM paper_atlas_task23_producer_receipts
            WHERE source_atlas_version_id=? AND execution_record_id=?
            """,
            (fixture.seed_version.id, execution["id"]),
        ).fetchall()
        assert len(receipts) == 1
        assert (
            json.loads(receipts[0]["receipt_json"])["execution_record_id"]
            == execution["id"]
        )
        persisted = fixture.harness.connection.execute(
            """
            SELECT producer_receipt_id
            FROM paper_atlas_analysis_outputs
            WHERE source_atlas_version_id=? AND id=?
            """,
            (fixture.seed_version.id, stored.output_id),
        ).fetchone()
        assert persisted is not None
        assert stored.producer_receipt.record_id == persisted["producer_receipt_id"]
    finally:
        fixture.close()


def test_invocation_reuse_is_version_scoped_and_output_lookup_rejects_ambiguity(
    tmp_path: Path,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        payload = fixture.seed.model_dump(mode="json")
        payload["taxonomy"] = {
            **dict(payload["taxonomy"]),
            "task4_integrity_revision": "version-scoped-lookup",
        }
        successor = fixture.repository.save(
            PaperAtlasArtifact.model_validate(payload)
        )
        kind = PaperAtlasAnalysisOutputKind.LINEAGE
        original_selector = next(
            item
            for item in fixture.request.analysis_outputs
            if item.kind == kind
        )
        original = fixture.repository.get_analysis_output(
            original_selector.output_id,
            source_atlas_version_id=fixture.seed_version.id,
        )
        successor_output = Task23ProducerExecutor(
            repository=fixture.repository
        ).execute_and_register(
            invocation_id=f"round17-{kind.value}",
            atlas_id=fixture.seed.id,
            source_atlas_version_id=successor.id,
            output_kind=kind,
            input_payload=fixture.producer_inputs[kind],
        )
        fixture.harness.connection.execute(
            """
            UPDATE paper_atlas_analysis_outputs
            SET id=?
            WHERE source_atlas_version_id=? AND id=?
            """,
            (
                original.output_id,
                successor.id,
                successor_output.output_id,
            ),
        )
        fixture.harness.connection.commit()

        with pytest.raises(PaperAtlasRecordConflict, match="ambiguous"):
            fixture.repository.get_analysis_output(original.output_id)
        assert (
            fixture.repository.get_analysis_output(
                original.output_id,
                source_atlas_version_id=successor.id,
            ).source_atlas_version_id
            == successor.id
        )
    finally:
        fixture.close()


def test_registration_revalidates_source_identity_inside_write_transaction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        selected = fixture.request.analysis_outputs[0]
        stored = fixture.repository.get_analysis_output(
            selected.output_id,
            source_atlas_version_id=fixture.seed_version.id,
        )
        binding = stored.producer_receipt.evidence_receipts[0]
        evidence = fixture.harness.authority.get_receipt(binding.evidence_id)
        assert evidence is not None
        assert evidence.source_document_id is not None
        document = fixture.harness.connection.execute(
            "SELECT raw_json FROM source_documents WHERE id=?",
            (evidence.source_document_id,),
        ).fetchone()
        assert document is not None
        source_id = json.loads(document["raw_json"])["source_id"]
        original_transaction = fixture.repository._transaction
        mutated = False

        @contextmanager
        def mutate_before_transaction():
            nonlocal mutated
            if not mutated:
                fixture.harness.connection.execute(
                    """
                    UPDATE source_universe_sources
                    SET identity_key=identity_key || '#raced'
                    WHERE id=?
                    """,
                    (source_id,),
                )
                fixture.harness.connection.commit()
                mutated = True
            with original_transaction() as executor:
                yield executor

        monkeypatch.setattr(
            fixture.repository,
            "_transaction",
            mutate_before_transaction,
        )

        with pytest.raises(
            PaperAtlasIntegrityError,
            match="canonical source identity is stale",
        ):
            fixture.repository.register_analysis_output(
                atlas_id=fixture.seed.id,
                source_atlas_version_id=fixture.seed_version.id,
                output=stored.payload,
                producer_receipt=stored.producer_receipt,
            )
    finally:
        fixture.close()


def test_postgres_dossier_reads_return_connection_to_idle_when_configured(
    paper_atlas_database_url: str | None,
) -> None:
    if not paper_atlas_database_url:
        pytest.skip("GETINFO_TEST_DATABASE_URL is not configured")
    psycopg = pytest.importorskip("psycopg")
    harness = _PostgresAuthorityHarness(paper_atlas_database_url)
    try:
        repository = SQLDossierRepository(
            harness.connection,
            dialect="postgres",
        )

        assert repository._read_one("SELECT 1 AS value") == {"value": 1}
        assert (
            harness.connection.info.transaction_status
            == psycopg.pq.TransactionStatus.IDLE
        )
    finally:
        harness.close()


def test_analysis_output_rejects_changed_canonical_source_identity(
    tmp_path: Path,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        selected = fixture.request.analysis_outputs[0]
        stored = fixture.repository.get_analysis_output(
            selected.output_id,
            source_atlas_version_id=fixture.seed_version.id,
        )
        binding = stored.producer_receipt.evidence_receipts[0]
        evidence = fixture.harness.authority.get_receipt(binding.evidence_id)
        assert evidence is not None
        assert evidence.source_document_id is not None
        document = fixture.harness.connection.execute(
            "SELECT raw_json FROM source_documents WHERE id=?",
            (evidence.source_document_id,),
        ).fetchone()
        assert document is not None
        source_id = json.loads(document["raw_json"])["source_id"]
        fixture.harness.connection.execute(
            """
            UPDATE source_universe_sources
            SET identity_key=identity_key || '#changed'
            WHERE id=?
            """,
            (source_id,),
        )
        fixture.harness.connection.commit()

        with pytest.raises(
            StoredPaperAtlasDataError,
            match="producer receipt is invalid",
        ):
            fixture.repository.get_analysis_output(
                selected.output_id,
                source_atlas_version_id=fixture.seed_version.id,
            )
    finally:
        fixture.close()


def test_analysis_output_rejects_missing_execution_record(
    tmp_path: Path,
) -> None:
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        selected = fixture.request.analysis_outputs[0]
        stored = fixture.repository.get_analysis_output(
            selected.output_id,
            source_atlas_version_id=fixture.seed_version.id,
        )
        fixture.harness.connection.execute(
            """
            UPDATE paper_atlas_task23_execution_records
            SET record_json=NULL
            WHERE id=?
            """,
            (stored.producer_receipt.execution_record_id,),
        )
        fixture.harness.connection.commit()

        with pytest.raises(
            StoredPaperAtlasDataError,
            match="producer receipt is invalid",
        ):
            fixture.repository.get_analysis_output(
                selected.output_id,
                source_atlas_version_id=fixture.seed_version.id,
            )
    finally:
        fixture.close()
