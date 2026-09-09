from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest

from getinfo.dossiers.models import DossierHypothesis
from getinfo.dossiers.postgres_repository import PostgresDossierRepository
from getinfo.dossiers.repository import SQLDossierRepository
from getinfo.dossiers.service import DossierService
from getinfo.dossiers.sqlite_repository import SQLiteDossierRepository
from getinfo.foresight.actions import ActionAccessClass, ActionBudget
from getinfo.foresight.convergence import ConvergenceBranch
from getinfo.foresight.opportunities import CausalHypothesis
from getinfo.foresight.orchestration import (
    ActionPlan,
    ConvergencePlan,
    ForecastPlan,
    ForecastResolutionRequest,
    ForesightInvocationGateway,
    ForesightOrchestrationRequest,
    OpportunityPlan,
    ProductionForesightOrchestrator,
    canonical_foresight_context_sha256,
)
from getinfo.foresight.forecasts import (
    ForecastContractReceipt,
    ForecastEntry,
    ForecastPersistenceConflict,
    ForecastResolution,
    ForecastOperationReceipt,
    LegacyForecast,
    canonical_forecast_contract_payload,
    canonical_payload_sha256,
    canonical_resolution_payload,
    canonical_supersession_payload,
)
from getinfo.foresight.trajectories import CoverageReceipt, TrajectoryObservation
from getinfo.foresight.resolution_outbox import ResolutionEventPublishFailure
from getinfo.harness.capabilities import (
    CostEstimate,
    ModelCapabilities,
    ModelRequest,
    ModelResponse,
    ProviderHealth,
)
from getinfo.harness.drivers import ModelRegistry
from getinfo.harness.invocation_journal import GovernedInvocationJournal
from getinfo.harness.provider_errors import (
    ProviderTelemetryError,
    ProviderTransportError,
)
from getinfo.storage.migration_runner import apply_migrations


UTC = dt.UTC
NOW = dt.datetime(2026, 7, 15, 12, 0, tzinfo=UTC)
KEY = b"task-12-production-orchestrator-integrity-key"


def _source_raw(
    suffix: str,
    *,
    owner_id: str | None = None,
    canonical_work_id: str | None = None,
) -> str:
    return json.dumps(
        {
            "foresight_identity": {
                "actor_id": f"lab_{suffix}",
                "actor_kind": "lab",
                "owner_id": owner_id or f"owner_{suffix}",
                "independence_group": f"origin_{suffix}",
                "canonical_work_id": canonical_work_id or f"work_{suffix}",
                "provenance_kind": {
                    "a": "official_release",
                    "b": "primary_research",
                    "c": "code_release",
                }.get(suffix, "official_release"),
            }
        },
        sort_keys=True,
    )


def _seed_canonical_source(
    connection: object,
    suffix: str,
    *,
    owner_id: str | None = None,
    canonical_work_id: str | None = None,
    dialect: str = "sqlite",
) -> None:
    def execute(statement: str, params: tuple[object, ...]) -> object:
        sql = statement if dialect == "sqlite" else statement.replace("?", "%s")
        return connection.execute(sql, params)  # type: ignore[attr-defined]

    now = NOW.isoformat()
    source_id = f"source_{suffix}"
    document_id = f"doc_{suffix}"
    execute(
        """
        INSERT INTO source_universe_sources
          (id, identity_key, display_name, source_type, canonical_url,
           lifecycle_status, trust_ceiling, parent_entity_id, privacy_scope,
           quality_json, admission_json, refresh_policy_json, created_at,
           updated_at, raw_json)
        VALUES (?, ?, ?, 'official_research_blog', ?, 'active', 'fact',
                ?, 'public', '{}', '{}', '{}', ?, ?, ?)
        """,
        (
            source_id,
            f"identity_{suffix}",
            f"Canonical Lab {suffix.upper()}",
            f"https://lab-{suffix}.example/research",
            f"lab_{suffix}",
            now,
            now,
            _source_raw(
                suffix,
                owner_id=owner_id,
                canonical_work_id=canonical_work_id,
            ),
        ),
    )
    execute(
        """
        INSERT INTO source_identity_evidence
          (id, source_id, evidence_type, source_url, claim_text, confidence,
           verified, independent, observed_at, raw_json)
        VALUES (?, ?, 'canonical_owner_page', ?, ?, 0.99, 1, 1, ?, '{}')
        """,
        (
            f"identity_evidence_{suffix}",
            source_id,
            f"https://lab-{suffix}.example/research",
            f"Canonical owner and actor identity for lab {suffix}.",
            now,
        ),
    )
    execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES (?, NULL, NULL, ?, ?, 'official_research_blog', 'public',
                'private_review_required', 'test_fixture', NULL, NULL, ?, ?, ?)
        """,
        (
            document_id,
            f"https://lab-{suffix}.example/research/update",
            f"Canonical update {suffix}",
            json.dumps({"source_id": source_id}),
            now,
            now,
        ),
    )
    text = f"Canonical research evidence for independent lab {suffix}. " * 8
    execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES (?, ?, 0, '[]', ?, ?, ?, '{}', ?)
        """,
        (
            f"chunk_{suffix}",
            document_id,
            text,
            len(text),
            f"content_{suffix}",
            now,
        ),
    )


class ReviewDriver:
    def __init__(self, *, critic_status: str = "pass") -> None:
        self.critic_status = critic_status
        self.calls = 0
        self.requests: list[ModelRequest] = []

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            provider="test_provider",
            model="test-high",
            reasoning_tier="high",
            structured_output=True,
            context_tokens=100_000,
        )

    def healthcheck(self) -> ProviderHealth:
        return ProviderHealth(
            provider="test_provider",
            model="test-high",
            status="available",
            checked_at=NOW.isoformat(),
        )

    def estimate(self, request: ModelRequest) -> CostEstimate:
        return CostEstimate(
            provider="test_provider",
            model="test-high",
            estimated_input_tokens=100,
            estimated_output_tokens=20,
            estimated_cost_usd=0.0,
            confidence="exact",
            basis="test",
        )

    def generate_json(self, request: ModelRequest) -> ModelResponse:
        self.calls += 1
        self.requests.append(request)
        return ModelResponse(
            status="completed",
            provider="test_provider",
            model="test-high",
            output={
                "candidate_sha256": request.metadata["candidate_sha256"],
                "critic_status": self.critic_status,
                "critic_findings": (
                    []
                    if self.critic_status == "pass"
                    else ["The forecast is not sufficiently falsifiable."]
                ),
            },
            trace_id=f"trace_{self.calls}",
        )

    def record_health(self, response: ModelResponse) -> None:
        return None


class ProgrammingDefectDriver(ReviewDriver):
    def generate_json(self, request: ModelRequest) -> ModelResponse:
        raise AssertionError("programming defect")


class OperationalFailureDriver(ReviewDriver):
    def generate_json(self, request: ModelRequest) -> ModelResponse:
        raise ProviderTransportError("temporary network failure")


class FlakyReviewDriver(ReviewDriver):
    def generate_json(self, request: ModelRequest) -> ModelResponse:
        if self.calls == 0:
            self.calls += 1
            raise ProviderTransportError("temporary network failure")
        return super().generate_json(request)


class TelemetryFailureDriver(ReviewDriver):
    def record_health(self, response: ModelResponse) -> None:
        raise ProviderTelemetryError("health sink unavailable")


def _seed_runtime(
    connection: object,
    repository: SQLDossierRepository,
) -> tuple[DossierService, object]:
    service = DossierService(repository)
    dossier = service.create(
        slug="frontier-evaluation",
        title="Frontier evaluation",
        thesis="Independent labs are converging on intervention evaluation.",
    )
    for suffix in ("a", "b", "c"):
        _seed_canonical_source(
            connection,
            suffix,
            dialect=repository.dialect,
        )
        service.attach_evidence(
            dossier.id,
            evidence_id=f"ev_{suffix}",
            evidence_type="source_document",
            ref_type="source_document",
            ref_id=f"doc_{suffix}",
            relation_type="supports",
            claim_type="fact",
            confidence=0.9,
            privacy_scope="public",
            source_document_id=f"doc_{suffix}",
            document_chunk_id=f"chunk_{suffix}",
        )
    repository.add_hypothesis(
        DossierHypothesis(
            id="hypothesis_intervention_eval",
            dossier_id=dossier.id,
            question_id=None,
            title="Intervention evaluation becomes a shared bottleneck",
            statement=(
                "Independent releases will make intervention evaluation "
                "a shared model-development bottleneck."
            ),
            status="candidate",
            confidence=0.7,
            falsification_criteria="No fourth independent implementation appears.",
            evidence_ids=("ev_a", "ev_b", "ev_c"),
            version=1,
            created_at=NOW.isoformat(),
            updated_at=NOW.isoformat(),
        )
    )
    connection.commit()  # type: ignore[attr-defined]
    return service, service.snapshot(dossier.id)


@pytest.fixture
def dossier_runtime() -> tuple[
    sqlite3.Connection,
    SQLiteDossierRepository,
    DossierService,
    object,
]:
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    apply_migrations(connection)
    repository = SQLiteDossierRepository(connection)
    service, snapshot = _seed_runtime(connection, repository)
    try:
        yield connection, repository, service, snapshot
    finally:
        connection.close()


def _request(snapshot: object) -> ForesightOrchestrationRequest:
    dossier_id = str(getattr(snapshot, "dossier_id"))
    snapshot_id = str(getattr(snapshot, "id"))
    snapshot_sha256 = str(getattr(snapshot, "content_sha256"))
    context_id = "context_frontier"
    evidence_ids = ("ev_a", "ev_b", "ev_c")
    observations = tuple(
        TrajectoryObservation(
            dossier_id=dossier_id,
            evidence_id=f"ev_{suffix}",
            source_id=f"source_{suffix}",
            independence_group=f"origin_{suffix}",
            observed_at=NOW - dt.timedelta(days=days_ago),
            signal_kind="metric_adoption",
            value=value,
            provenance_kind=provenance,
        )
        for suffix, days_ago, value, provenance in (
            ("a", 20, 1.0, "official_release"),
            ("b", 10, 2.0, "primary_research"),
            ("c", 1, 3.0, "code_release"),
        )
    )
    branches = tuple(
        ConvergenceBranch(
            actor_id=f"lab_{suffix}",
            actor_kind="lab",
            field="world_models",
            source_id=f"source_{suffix}",
            independence_group=f"origin_{suffix}",
            evidence_ids=(f"ev_{suffix}",),
            provenance_kind=provenance,
            observed_at=NOW - dt.timedelta(days=1),
        )
        for suffix, provenance in (
            ("a", "official_release"),
            ("b", "primary_research"),
            ("c", "code_release"),
        )
    )
    return ForesightOrchestrationRequest(
        dossier_id=dossier_id,
        snapshot_id=snapshot_id,
        snapshot_sha256=snapshot_sha256,
        context_id=context_id,
        context_receipt_sha256=canonical_foresight_context_sha256(
            dossier_id=dossier_id,
            snapshot_id=snapshot_id,
            snapshot_sha256=snapshot_sha256,
            context_id=context_id,
            evidence_ids=evidence_ids,
        ),
        observations=observations,
        coverage=CoverageReceipt(
            receipt_id="coverage_frontier",
            window_days=30,
            window_start=NOW - dt.timedelta(days=30),
            window_end=NOW,
            expected_source_groups=("origin_a", "origin_b", "origin_c"),
            observed_source_groups=("origin_a", "origin_b", "origin_c"),
            missing_intervals=(),
            collection_status="complete",
        ),
        convergence=ConvergencePlan(
            branches=branches,
            shared_bottleneck="intervention evaluation",
            direction="adopt comparable intervention metrics",
            alternatives=("A shared benchmark synchronized release timing.",),
            expires_at=NOW + dt.timedelta(days=30),
        ),
        opportunity=OpportunityPlan(
            opportunity_type="research",
            why_now=(
                "Independent public releases expose a measurable intervention "
                "evaluation gap."
            ),
            enabling_changes=("Three public implementations",),
            prerequisites=("Reproduce one intervention metric",),
            competition=0.2,
            expected_value=0.8,
            cost=0.1,
            reversibility=0.9,
            user_fit=0.8,
            uncertainty=0.2,
            expires_at=NOW + dt.timedelta(days=20),
            novelty=0.8,
            enabling_change_strength=0.8,
            expected_information_gain=0.85,
            tractability=0.9,
            public_confidence=0.7,
            falsifiers=("No fourth independent implementation appears.",),
            causal_hypothesis=CausalHypothesis(
                catalyst="Three independent labs released intervention metrics.",
                mechanism="Comparable metrics lower the cost of evaluating control.",
                alternative_explanations=(
                    "One benchmark temporarily synchronized release timing.",
                ),
                counterfactual=(
                    "Without comparable metrics, cross-lab adoption remains flat."
                ),
                observable_discriminators=(
                    "A fourth independent project adopts the metric.",
                ),
                reversal_evidence=(
                    "Existing projects remove the metric after evaluation.",
                ),
            ),
        ),
        forecast=ForecastPlan(
            hypothesis_id="hypothesis_intervention_eval",
            domain="ai_research",
            statement=(
                "A fourth independent world-model project will publish a "
                "comparable intervention metric."
            ),
            probability=0.7,
            horizon=NOW + dt.timedelta(days=20),
            confirmation_triggers=(
                "A fourth independent repository publishes the metric.",
            ),
            falsifiers=(
                "No fourth independent implementation appears by the horizon.",
            ),
            resolution_rule=(
                "Confirm only when an independently maintained public repository "
                "publishes a measured implementation."
            ),
            reference_class="new evaluation metrics adopted by independent labs",
            base_rate=0.4,
            evidence_quality=0.85,
        ),
        action=ActionPlan(
            action_type="research",
            objective="Find and archive the fourth independent implementation.",
            budget=ActionBudget(
                max_minutes=60,
                max_cost_usd=0,
                max_external_calls=4,
            ),
            success_criteria=(
                "Archive one new independent measured implementation.",
            ),
            failure_criteria=(
                "Four bounded queries yield no independent implementation.",
            ),
            details={
                "missing_evidence": ["fourth independent implementation"],
                "query_plan": ["Search official repositories and papers."],
                "stop_condition": "Stop at one new group or four queries.",
            },
            access_class=ActionAccessClass.PUBLIC_OPEN,
            priority="p0",
        ),
        now=NOW,
    )


def _orchestrator(
    tmp_path: Path,
    repository: SQLiteDossierRepository,
    driver: ReviewDriver | None,
) -> tuple[ProductionForesightOrchestrator, GovernedInvocationJournal]:
    journal = GovernedInvocationJournal(tmp_path / "invocations.jsonl", KEY)
    registry = ModelRegistry((driver,)) if driver is not None else ModelRegistry(())
    gateway = ForesightInvocationGateway(
        model_registry=registry,
        invocation_journal=journal,
        clock=lambda: NOW + dt.timedelta(days=60),
    )
    return ProductionForesightOrchestrator(repository, gateway), journal


def _governed_replacement(
    orchestrator: ProductionForesightOrchestrator,
    repository: SQLiteDossierRepository,
    original: ForecastEntry,
) -> tuple[ForecastEntry, object, object]:
    snapshot = repository.latest_snapshot(original.dossier_id)
    assert snapshot is not None
    created_at = NOW + dt.timedelta(days=1)
    forecast_id = "forecast_governed_revision"
    author_receipt_id = "invocation_revision_authoring"
    author_context_id = "context_revision_authoring"
    author_context_sha256 = canonical_foresight_context_sha256(
        dossier_id=original.dossier_id,
        snapshot_id=snapshot.id,
        snapshot_sha256=snapshot.content_sha256,
        context_id=author_context_id,
        evidence_ids=original.evidence_ids,
    )
    contract_payload = canonical_forecast_contract_payload(
        forecast_id=forecast_id,
        root_forecast_id=original.root_forecast_id,
        previous_revision_id=original.forecast_id,
        dossier_id=original.dossier_id,
        snapshot_id=snapshot.id,
        snapshot_sha256=snapshot.content_sha256,
        context_receipt_sha256=author_context_sha256,
        model_receipt_id=author_receipt_id,
        hypothesis_id=original.hypothesis_id,
        domain=original.domain,
        statement=original.statement + " Revision.",
        probability=0.64,
        horizon=original.horizon + dt.timedelta(days=10),
        created_at=created_at,
        confirmation_triggers=original.confirmation_triggers,
        falsifiers=original.falsifiers,
        resolution_rule=original.resolution_rule,
        reference_class=original.reference_class,
        base_rate=original.base_rate,
        evidence_ids=original.evidence_ids,
        source_ids=original.source_ids,
        evidence_quality=original.evidence_quality,
        outcome_kind=original.outcome_kind,
        scoring_rule=original.scoring_rule,
    )
    author_validation, author_expectation = (
        orchestrator.invocation_gateway.review(
            receipt_id=author_receipt_id,
            stage="foresight_revision_authoring",
            dossier_id=original.dossier_id,
            snapshot_id=snapshot.id,
            snapshot_sha256=snapshot.content_sha256,
            context_id=author_context_id,
            context_receipt_sha256=author_context_sha256,
            evidence_ids=original.evidence_ids,
            allowed_evidence_ids=original.evidence_ids,
            candidate=contract_payload,
            issued_at=created_at,
        )
    )
    assert author_validation.receipt is not None
    assert author_expectation is not None
    authored = author_validation.receipt
    contract_sha256 = canonical_payload_sha256(contract_payload)
    contract_receipt = ForecastContractReceipt(
        receipt_id="forecast_contract_" + contract_sha256[:24],
        contract_id="contract_" + forecast_id,
        contract_sha256=contract_sha256,
        verification_receipt_id=authored.receipt_id,
        dossier_id=original.dossier_id,
        snapshot_id=snapshot.id,
        snapshot_sha256=snapshot.content_sha256,
        context_receipt_sha256=author_context_sha256,
        model_receipt_id=authored.receipt_id,
        status="completed_validated",
        provider=authored.provider,
        model=authored.model,
        evidence_ids=authored.evidence_ids,
        issued_at=created_at,
    )
    supersession_payload = canonical_supersession_payload(
        previous_forecast_id=original.forecast_id,
        replacement_forecast_id=forecast_id,
        root_forecast_id=original.root_forecast_id,
        replacement_contract_sha256=contract_sha256,
    )
    supersession_receipt_id = "invocation_revision_supersession"
    supersession_context_id = "context_revision_supersession"
    supersession_context_sha256 = canonical_foresight_context_sha256(
        dossier_id=original.dossier_id,
        snapshot_id=snapshot.id,
        snapshot_sha256=snapshot.content_sha256,
        context_id=supersession_context_id,
        evidence_ids=original.evidence_ids,
    )
    supersession_validation, supersession_expectation = (
        orchestrator.invocation_gateway.review(
            receipt_id=supersession_receipt_id,
            stage="foresight_supersession",
            dossier_id=original.dossier_id,
            snapshot_id=snapshot.id,
            snapshot_sha256=snapshot.content_sha256,
            context_id=supersession_context_id,
            context_receipt_sha256=supersession_context_sha256,
            evidence_ids=original.evidence_ids,
            allowed_evidence_ids=original.evidence_ids,
            candidate=supersession_payload,
            issued_at=created_at,
        )
    )
    assert supersession_validation.receipt is not None
    assert supersession_expectation is not None
    replacement = ForecastEntry(
        forecast_id=forecast_id,
        root_forecast_id=original.root_forecast_id,
        previous_revision_id=original.forecast_id,
        dossier_id=original.dossier_id,
        snapshot_id=snapshot.id,
        snapshot_sha256=snapshot.content_sha256,
        context_receipt_sha256=author_context_sha256,
        model_receipt_id=authored.receipt_id,
        hypothesis_id=original.hypothesis_id,
        statement=str(contract_payload["statement"]),
        probability=float(contract_payload["probability"]),
        horizon=dt.datetime.fromisoformat(str(contract_payload["horizon"])),
        confirmation_triggers=original.confirmation_triggers,
        falsifiers=original.falsifiers,
        resolution_rule=original.resolution_rule,
        reference_class=original.reference_class,
        base_rate=original.base_rate,
        evidence_ids=original.evidence_ids,
        source_ids=original.source_ids,
        domain=original.domain,
        authoring_model=authored.model,
        contract_receipt_id=contract_receipt.receipt_id,
        created_at=created_at,
        evidence_quality=original.evidence_quality,
        outcome_kind=original.outcome_kind,
        scoring_rule=original.scoring_rule,
        contract_receipt=contract_receipt,
        supersession_receipt=ForecastOperationReceipt(
            receipt_id="forecast_supersession_"
            + canonical_payload_sha256(supersession_payload)[:24],
            operation="supersede",
            payload_sha256=canonical_payload_sha256(supersession_payload),
            verification_receipt_id=(
                supersession_validation.receipt.receipt_id
            ),
            status="completed_validated",
            issued_at=created_at,
        ),
    )
    return replacement, author_expectation, supersession_expectation


def test_production_path_runs_snapshot_to_forecast_and_action_with_live_journal_write(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
) -> None:
    connection, repository, _service, snapshot = dossier_runtime
    driver = ReviewDriver()
    orchestrator, journal = _orchestrator(tmp_path, repository, driver)

    result = orchestrator.run(_request(snapshot))

    assert result.status == "completed_validated"
    assert result.trajectory is not None
    assert result.convergence is not None
    assert result.opportunity is not None
    assert result.forecast is not None
    assert result.action is not None
    assert result.action.status == "queued"
    assert driver.calls == 1
    assert result.invocation_expectation is not None
    assert result.invocation_expectation.provider == "test_provider"
    assert result.invocation_expectation.model == "test-high"
    assert result.invocation_expectation.permit_id.startswith("permit_")
    assert len(result.invocation_expectation.capability_contract_sha256) == 64
    assert len(result.invocation_expectation.config_revision) == 64
    journal_result = journal.resolve(
        result.forecast.model_receipt_id,
        result.invocation_expectation,
    )
    assert journal_result.status == "completed_validated"
    assert connection.execute(
        "SELECT COUNT(*) FROM dossier_forecasts WHERE raw_json LIKE '%forecast_entry%'"
    ).fetchone()[0] == 1


def test_successful_retry_replays_committed_bundle_before_stale_snapshot_check(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
) -> None:
    connection, repository, _service, snapshot = dossier_runtime
    request = _request(snapshot)
    initial_version = repository.get(request.dossier_id).version
    driver = ReviewDriver()
    orchestrator, _journal = _orchestrator(tmp_path, repository, driver)

    first = orchestrator.run(request)
    second = orchestrator.run(request)

    assert first.status == second.status == "completed_validated"
    assert first.forecast == second.forecast
    assert first.action == second.action
    assert driver.calls == 1
    assert connection.execute(
        "SELECT COUNT(*) FROM dossier_forecasts WHERE status='pending'"
    ).fetchone()[0] == 1
    assert connection.execute(
        "SELECT COUNT(*) FROM dossier_actions"
    ).fetchone()[0] == 1
    assert connection.execute(
        """
        SELECT COUNT(*) FROM dossier_events
        WHERE event_type='foresight.orchestration_completed'
        """
    ).fetchone()[0] == 1
    assert repository.get(request.dossier_id).version == initial_version + 1
    successor = repository.latest_snapshot(request.dossier_id)
    assert successor is not None
    assert successor.id != request.snapshot_id
    assert successor.dossier_version == initial_version + 1


def test_concurrent_identical_requests_coalesce_to_one_model_invocation(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
) -> None:
    connection, repository, _service, snapshot = dossier_runtime
    request = _request(snapshot)
    driver = ReviewDriver()
    orchestrator, _journal = _orchestrator(tmp_path, repository, driver)
    start = threading.Barrier(2)

    def run_request() -> object:
        start.wait(timeout=10)
        return orchestrator.run(request)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _index: run_request(), range(2)))

    assert [result.status for result in results] == [
        "completed_validated",
        "completed_validated",
    ]
    assert results[0].forecast == results[1].forecast
    assert results[0].action == results[1].action
    assert driver.calls == 1
    assert connection.execute(
        "SELECT COUNT(*) FROM foresight_operations"
    ).fetchone()[0] == 1
    assert connection.execute(
        "SELECT COUNT(*) FROM dossier_forecasts WHERE status='pending'"
    ).fetchone()[0] == 1
    assert connection.execute(
        "SELECT COUNT(*) FROM dossier_actions"
    ).fetchone()[0] == 1


def test_completed_operation_replay_rejects_tampered_result_json(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
) -> None:
    connection, repository, _service, snapshot = dossier_runtime
    request = _request(snapshot)
    driver = ReviewDriver()
    orchestrator, _journal = _orchestrator(tmp_path, repository, driver)

    first = orchestrator.run(request)
    assert first.status == "completed_validated"
    operation_key = connection.execute(
        "SELECT operation_key FROM foresight_operations"
    ).fetchone()[0]
    raw_result = json.loads(
        connection.execute(
            "SELECT result_json FROM foresight_operations WHERE operation_key=?",
            (operation_key,),
        ).fetchone()[0]
    )
    raw_result["action"]["objective"] = "FORGED replay objective"
    connection.execute(
        """
        UPDATE foresight_operations
        SET result_json=?
        WHERE operation_key=?
        """,
        (json.dumps(raw_result, sort_keys=True), operation_key),
    )
    connection.commit()

    replayed = orchestrator.run(request)

    assert replayed.status == "blocked_persistence_failure"
    assert replayed.blockers == ("committed_operation_integrity_mismatch",)
    assert driver.calls == 1


def test_replay_rejects_db_rewrite_even_when_embedded_contract_hash_is_recomputed(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
) -> None:
    connection, repository, _service, snapshot = dossier_runtime
    request = _request(snapshot)
    orchestrator, _journal = _orchestrator(
        tmp_path,
        repository,
        ReviewDriver(),
    )
    result = orchestrator.run(request)
    assert result.forecast is not None
    original = result.forecast
    forged_payload = canonical_forecast_contract_payload(
        forecast_id=original.forecast_id,
        root_forecast_id=original.root_forecast_id,
        previous_revision_id=original.previous_revision_id,
        dossier_id=original.dossier_id,
        snapshot_id=original.snapshot_id,
        snapshot_sha256=original.snapshot_sha256,
        context_receipt_sha256=original.context_receipt_sha256,
        model_receipt_id=original.model_receipt_id,
        hypothesis_id=original.hypothesis_id,
        domain=original.domain,
        statement="FORGED forecast statement",
        probability=0.99,
        horizon=original.horizon,
        created_at=original.created_at,
        confirmation_triggers=original.confirmation_triggers,
        falsifiers=original.falsifiers,
        resolution_rule=original.resolution_rule,
        reference_class=original.reference_class,
        base_rate=original.base_rate,
        evidence_ids=original.evidence_ids,
        source_ids=original.source_ids,
        evidence_quality=original.evidence_quality,
        outcome_kind=original.outcome_kind,
        scoring_rule=original.scoring_rule,
    )
    forged_receipt = replace(
        original.contract_receipt,
        contract_sha256=canonical_payload_sha256(forged_payload),
    )
    forged = replace(
        original,
        statement="FORGED forecast statement",
        probability=0.99,
        contract_receipt=forged_receipt,
    )
    raw = {
        "foresight_schema": "foresight.forecast_entry.v1",
        "record_type": "forecast_entry",
        "root_forecast_id": forged.root_forecast_id,
        "previous_revision_id": forged.previous_revision_id,
        "entry": forged.to_dict(),
    }
    connection.execute(
        """
        UPDATE dossier_forecasts
        SET title=?, forecast_text=?, confidence=?, raw_json=?
        WHERE id=?
        """,
        (
            forged.statement,
            forged.statement,
            forged.probability,
            json.dumps(raw, sort_keys=True),
            forged.forecast_id,
        ),
    )
    connection.commit()

    replayed = orchestrator.forecast_ledger(
        request.dossier_id
    ).get_forecast(forged.forecast_id)

    assert isinstance(replayed, LegacyForecast)
    assert "governed_contract_envelope_mismatch" in replayed.validation_reasons


def test_governed_supersession_requires_both_receipts_and_replay_envelope(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
) -> None:
    connection, repository, _service, snapshot = dossier_runtime
    orchestrator, _journal = _orchestrator(
        tmp_path,
        repository,
        ReviewDriver(),
    )
    created = orchestrator.run(_request(snapshot))
    assert created.forecast is not None
    replacement, authoring_expectation, supersession_expectation = (
        _governed_replacement(
            orchestrator,
            repository,
            created.forecast,
        )
    )
    ledger = orchestrator.forecast_ledger(created.forecast.dossier_id)

    with pytest.raises(
        ForecastPersistenceConflict,
        match="signed authoring and supersession",
    ):
        ledger.supersede(created.forecast.forecast_id, replacement)

    persisted = ledger.supersede(
        created.forecast.forecast_id,
        replacement,
        authoring_expectation=authoring_expectation,
        supersession_expectation=supersession_expectation,
    )
    assert persisted == replacement
    assert ledger.get_forecast(replacement.forecast_id) == replacement

    connection.execute(
        """
        DELETE FROM foresight_contract_envelopes
        WHERE record_type='supersession' AND record_id=?
        """,
        (replacement.forecast_id,),
    )
    connection.commit()
    replayed = orchestrator.forecast_ledger(
        replacement.dossier_id
    ).get_forecast(replacement.forecast_id)

    assert isinstance(replayed, LegacyForecast)
    assert (
        "governed_supersession_envelope_mismatch"
        in replayed.validation_reasons
    )


def test_programming_defect_from_model_driver_propagates(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
) -> None:
    _connection, repository, _service, snapshot = dossier_runtime
    orchestrator, _journal = _orchestrator(
        tmp_path,
        repository,
        ProgrammingDefectDriver(),
    )

    with pytest.raises(AssertionError, match="programming defect"):
        orchestrator.run(_request(snapshot))


def test_declared_operational_provider_error_returns_typed_blocker(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
) -> None:
    _connection, repository, _service, snapshot = dossier_runtime
    orchestrator, _journal = _orchestrator(
        tmp_path,
        repository,
        OperationalFailureDriver(),
    )

    result = orchestrator.run(_request(snapshot))

    assert result.status == "blocked_model_unavailable"
    assert result.blockers == ("model_invocation_failed:ProviderTransportError",)


def test_foresight_gateway_reuses_original_permit_after_operational_failure(
    tmp_path: Path,
) -> None:
    driver = FlakyReviewDriver()
    journal = GovernedInvocationJournal(tmp_path / "retry.jsonl", KEY)
    times = iter(
        (
            NOW + dt.timedelta(minutes=1),
            NOW + dt.timedelta(minutes=2),
            NOW + dt.timedelta(minutes=3),
            NOW + dt.timedelta(minutes=4),
        )
    )
    gateway = ForesightInvocationGateway(
        model_registry=ModelRegistry((driver,)),
        invocation_journal=journal,
        clock=lambda: next(times),
    )
    candidate = {
        "statement": "A falsifiable frontier forecast.",
        "evidence_ids": ["ev_a", "ev_b"],
    }
    values = {
        "receipt_id": "foresight_retry_receipt",
        "stage": "foresight_critic",
        "dossier_id": "dossier_1",
        "snapshot_id": "snapshot_1",
        "snapshot_sha256": "a" * 64,
        "context_id": "context_1",
        "context_receipt_sha256": "b" * 64,
        "evidence_ids": ("ev_a", "ev_b"),
        "allowed_evidence_ids": ("ev_a", "ev_b"),
        "candidate": candidate,
        "issued_at": NOW,
    }

    first, _ = gateway.review(**values)
    second, _ = gateway.review(**values)

    assert first.status == "blocked_model_unavailable"
    assert second.status == "completed_validated"
    assert driver.calls == 2
    assert journal.load_gateway_output("foresight_retry_receipt") is not None


def test_health_telemetry_failure_does_not_rewrite_successful_model_result(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
) -> None:
    _connection, repository, _service, snapshot = dossier_runtime
    orchestrator, _journal = _orchestrator(
        tmp_path,
        repository,
        TelemetryFailureDriver(),
    )

    result = orchestrator.run(_request(snapshot))

    assert result.status == "completed_validated"


def test_caller_fabricated_source_actor_and_independence_values_are_rejected(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
) -> None:
    connection, repository, _service, snapshot = dossier_runtime
    request = _request(snapshot)
    fabricated_observations = tuple(
        replace(
            item,
            source_id=f"fabricated_source_{index}",
            independence_group=f"fabricated_group_{index}",
        )
        for index, item in enumerate(request.observations, start=1)
    )
    fabricated_branches = tuple(
        replace(
            item,
            actor_id=f"fabricated_actor_{index}",
            source_id=f"fabricated_source_{index}",
            independence_group=f"fabricated_group_{index}",
        )
        for index, item in enumerate(request.convergence.branches, start=1)
    )
    request = replace(
        request,
        observations=fabricated_observations,
        convergence=replace(request.convergence, branches=fabricated_branches),
    )
    orchestrator, _journal = _orchestrator(tmp_path, repository, ReviewDriver())

    result = orchestrator.run(request)

    assert result.status == "blocked_untrusted_provenance"
    assert "caller_source_identity_mismatch" in result.blockers
    assert connection.execute("SELECT COUNT(*) FROM dossier_forecasts").fetchone()[0] == 0


@pytest.mark.parametrize("dependency_kind", ["same_owner", "mirrored_work", "derivative_work"])
def test_same_owner_mirror_and_derivative_sources_do_not_establish_convergence(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
    dependency_kind: str,
) -> None:
    connection, repository, service, snapshot = dossier_runtime
    for suffix in ("b", "c"):
        raw = json.loads(
            connection.execute(
                "SELECT raw_json FROM source_universe_sources WHERE id=?",
                (f"source_{suffix}",),
            ).fetchone()[0]
        )
        identity = raw["foresight_identity"]
        if dependency_kind == "same_owner":
            identity["owner_id"] = "owner_a"
        else:
            identity["canonical_work_id"] = "work_a"
            identity["derivation_kind"] = (
                "mirror" if dependency_kind == "mirrored_work" else "derivative"
            )
        connection.execute(
            "UPDATE source_universe_sources SET raw_json=? WHERE id=?",
            (json.dumps(raw, sort_keys=True), f"source_{suffix}"),
        )
    connection.execute("DELETE FROM dossier_snapshots WHERE dossier_id=?", (snapshot.dossier_id,))
    connection.commit()
    canonical_snapshot = service.snapshot(snapshot.dossier_id)
    orchestrator, _journal = _orchestrator(tmp_path, repository, ReviewDriver())

    result = orchestrator.run(_request(canonical_snapshot))

    assert result.status == "deferred_insufficient_convergence"
    assert "canonical_independence_not_established" in result.blockers
    assert connection.execute("SELECT COUNT(*) FROM dossier_forecasts").fetchone()[0] == 0
    assert connection.execute(
        "SELECT COUNT(*) FROM dossier_actions"
    ).fetchone()[0] == 0
    assert connection.execute(
        """
        SELECT COUNT(*) FROM dossier_events
        WHERE event_type = 'foresight.orchestration_completed'
        """
    ).fetchone()[0] == 0


def test_late_action_failure_rolls_back_forecast_action_and_completion_event(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
) -> None:
    connection, repository, _service, snapshot = dossier_runtime
    connection.execute(
        """
        CREATE TRIGGER reject_foresight_action
        BEFORE INSERT ON dossier_actions
        WHEN NEW.target_ref_type = 'forecast'
        BEGIN
          SELECT RAISE(ABORT, 'injected late action failure');
        END
        """
    )
    connection.commit()
    driver = ReviewDriver()
    orchestrator, journal = _orchestrator(tmp_path, repository, driver)

    result = orchestrator.run(_request(snapshot))

    assert result.status == "blocked_persistence_failure"
    assert result.forecast is None
    assert result.action is None
    assert connection.execute(
        "SELECT COUNT(*) FROM dossier_forecasts"
    ).fetchone()[0] == 0
    assert connection.execute(
        "SELECT COUNT(*) FROM dossier_actions"
    ).fetchone()[0] == 0
    assert connection.execute(
        """
        SELECT COUNT(*) FROM dossier_events
        WHERE event_type = 'foresight.orchestration_completed'
        """
    ).fetchone()[0] == 0
    assert driver.calls == 1
    assert len(journal.path.read_text(encoding="utf-8").splitlines()) == 2


def test_late_completion_event_failure_rolls_back_forecast_and_action(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
) -> None:
    connection, repository, _service, snapshot = dossier_runtime
    connection.execute(
        """
        CREATE TRIGGER reject_foresight_completion_event
        BEFORE INSERT ON dossier_events
        WHEN NEW.event_type = 'foresight.orchestration_completed'
        BEGIN
          SELECT RAISE(ABORT, 'injected late completion event failure');
        END
        """
    )
    connection.commit()
    orchestrator, journal = _orchestrator(
        tmp_path,
        repository,
        ReviewDriver(),
    )

    result = orchestrator.run(_request(snapshot))

    assert result.status == "blocked_persistence_failure"
    assert result.forecast is None
    assert result.action is None
    assert connection.execute(
        "SELECT COUNT(*) FROM dossier_forecasts"
    ).fetchone()[0] == 0
    assert connection.execute(
        "SELECT COUNT(*) FROM dossier_actions"
    ).fetchone()[0] == 0
    assert connection.execute(
        """
        SELECT COUNT(*) FROM dossier_events
        WHERE event_type = 'foresight.orchestration_completed'
        """
    ).fetchone()[0] == 0
    assert len(journal.path.read_text(encoding="utf-8").splitlines()) == 2


def test_forged_contract_envelope_is_rejected_before_canonical_persistence(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection, repository, _service, snapshot = dossier_runtime
    orchestrator, _journal = _orchestrator(
        tmp_path,
        repository,
        ReviewDriver(),
    )
    real_seal = orchestrator.contract_integrity.seal

    def forged_seal(**kwargs: object):
        return replace(
            real_seal(**kwargs),
            envelope_hmac_sha256="0" * 64,
        )

    monkeypatch.setattr(orchestrator.contract_integrity, "seal", forged_seal)

    result = orchestrator.run(_request(snapshot))

    assert result.status == "blocked_persistence_failure"
    assert connection.execute(
        "SELECT COUNT(*) FROM dossier_forecasts"
    ).fetchone()[0] == 0
    assert connection.execute(
        "SELECT COUNT(*) FROM dossier_actions"
    ).fetchone()[0] == 0
    assert connection.execute(
        """
        SELECT COUNT(*) FROM dossier_events
        WHERE event_type='foresight.orchestration_completed'
        """
    ).fetchone()[0] == 0


def test_unrelated_unit_of_work_error_is_not_hidden_as_persistence_block(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _connection, repository, _service, snapshot = dossier_runtime
    orchestrator, _journal = _orchestrator(
        tmp_path,
        repository,
        ReviewDriver(),
    )

    class BrokenLedger:
        def append_bundle(self, *_args: object, **_kwargs: object) -> object:
            raise RuntimeError("unrelated implementation defect")

    monkeypatch.setattr(
        orchestrator,
        "forecast_ledger",
        lambda _dossier_id: BrokenLedger(),
    )

    with pytest.raises(RuntimeError, match="unrelated implementation defect"):
        orchestrator.run(_request(snapshot))


@pytest.mark.parametrize(
    ("failure_kind", "expected_status"),
    [
        ("stale_snapshot", "deferred_stale_snapshot"),
        ("unbound_evidence", "blocked_missing_evidence"),
        ("unbound_context", "blocked_unbound_context"),
        ("missing_model", "blocked_model_unavailable"),
        ("failed_critic", "failed_quality_gate"),
    ],
)
def test_production_orchestration_fails_closed_without_forecast_or_action(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
    failure_kind: str,
    expected_status: str,
) -> None:
    connection, repository, _service, snapshot = dossier_runtime
    request = _request(snapshot)
    driver: ReviewDriver | None = ReviewDriver()
    if failure_kind == "stale_snapshot":
        request = replace(
            request,
            snapshot_id="snapshot_old",
            snapshot_sha256="d" * 64,
        )
    elif failure_kind == "unbound_evidence":
        observations = list(request.observations)
        observations[0] = replace(observations[0], evidence_id="ev_unbound")
        request = replace(request, observations=tuple(observations))
    elif failure_kind == "unbound_context":
        request = replace(request, context_receipt_sha256="f" * 64)
    elif failure_kind == "missing_model":
        driver = None
    elif failure_kind == "failed_critic":
        driver = ReviewDriver(critic_status="fail")
    orchestrator, _journal = _orchestrator(tmp_path, repository, driver)

    result = orchestrator.run(request)

    assert result.status == expected_status
    assert result.forecast is None
    assert result.action is None
    assert connection.execute(
        "SELECT COUNT(*) FROM dossier_forecasts"
    ).fetchone()[0] == 0
    assert connection.execute(
        "SELECT COUNT(*) FROM dossier_actions"
    ).fetchone()[0] == 0


def test_resolution_appends_brier_and_calibration_without_mutating_forecast_core(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
) -> None:
    connection, repository, service, snapshot = dossier_runtime
    driver = ReviewDriver()
    orchestrator, _journal = _orchestrator(tmp_path, repository, driver)
    created = orchestrator.run(_request(snapshot))
    assert created.forecast is not None
    immutable_before = created.forecast.to_dict()
    _seed_canonical_source(connection, "outcome")
    connection.commit()
    service.attach_evidence(
        created.forecast.dossier_id,
        evidence_id="ev_outcome",
        evidence_type="source_document",
        ref_type="source_document",
        ref_id="doc_outcome",
        relation_type="resolves",
        claim_type="fact",
        confidence=0.95,
        privacy_scope="public",
        source_document_id="doc_outcome",
        document_chunk_id="chunk_outcome",
    )
    resolution_snapshot = service.snapshot(created.forecast.dossier_id)
    resolution_context_id = "context_resolution"
    resolution_context_sha256 = canonical_foresight_context_sha256(
        dossier_id=created.forecast.dossier_id,
        snapshot_id=resolution_snapshot.id,
        snapshot_sha256=resolution_snapshot.content_sha256,
        context_id=resolution_context_id,
        evidence_ids=("ev_outcome",),
    )

    resolution_request = ForecastResolutionRequest(
        dossier_id=created.forecast.dossier_id,
        forecast_id=created.forecast.forecast_id,
        snapshot_id=resolution_snapshot.id,
        snapshot_sha256=resolution_snapshot.content_sha256,
        context_id=resolution_context_id,
        context_receipt_sha256=resolution_context_sha256,
        status="confirmed",
        outcome=True,
        resolution_evidence_ids=("ev_outcome",),
        source_ids=("source_outcome",),
        resolved_at=NOW + dt.timedelta(days=14),
    )
    resolved = orchestrator.resolve(resolution_request)
    retried = orchestrator.resolve(resolution_request)

    assert resolved.status == "completed_validated"
    assert resolved.resolution is not None
    assert retried.status == "completed_validated"
    assert retried.resolution == resolved.resolution
    assert resolved.resolution.brier_score == pytest.approx(0.09)
    replayed_resolution = orchestrator.forecast_ledger(
        created.forecast.dossier_id
    ).history(created.forecast.root_forecast_id).resolutions[0]
    assert isinstance(replayed_resolution, ForecastResolution)
    assert replayed_resolution == resolved.resolution
    reloaded = orchestrator.forecast_ledger(
        created.forecast.dossier_id
    ).get_forecast(created.forecast.forecast_id)
    assert reloaded.to_dict() == immutable_before
    aggregate = connection.execute(
        """
        SELECT domain, horizon_bucket, resolved_count, mean_brier_score
        FROM foresight_calibration_aggregates
        WHERE dossier_id = ?
        """,
        (created.forecast.dossier_id,),
    ).fetchone()
    assert aggregate == ("ai_research", "0-30d", 1, pytest.approx(0.09))
    assert driver.calls == 2


def test_resolution_replay_rejects_rewritten_payload_with_recomputed_embedded_hash(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
) -> None:
    connection, repository, service, snapshot = dossier_runtime
    orchestrator, _journal = _orchestrator(
        tmp_path,
        repository,
        ReviewDriver(),
    )
    created = orchestrator.run(_request(snapshot))
    assert created.forecast is not None
    _seed_canonical_source(connection, "outcome")
    connection.commit()
    service.attach_evidence(
        created.forecast.dossier_id,
        evidence_id="ev_outcome",
        evidence_type="source_document",
        ref_type="source_document",
        ref_id="doc_outcome",
        relation_type="resolves",
        claim_type="fact",
        confidence=0.95,
        privacy_scope="public",
        source_document_id="doc_outcome",
        document_chunk_id="chunk_outcome",
    )
    resolution_snapshot = service.snapshot(created.forecast.dossier_id)
    context_id = "context_resolution_rewrite"
    context_sha256 = canonical_foresight_context_sha256(
        dossier_id=created.forecast.dossier_id,
        snapshot_id=resolution_snapshot.id,
        snapshot_sha256=resolution_snapshot.content_sha256,
        context_id=context_id,
        evidence_ids=("ev_outcome",),
    )
    result = orchestrator.resolve(
        ForecastResolutionRequest(
            dossier_id=created.forecast.dossier_id,
            forecast_id=created.forecast.forecast_id,
            snapshot_id=resolution_snapshot.id,
            snapshot_sha256=resolution_snapshot.content_sha256,
            context_id=context_id,
            context_receipt_sha256=context_sha256,
            status="confirmed",
            outcome=True,
            resolution_evidence_ids=("ev_outcome",),
            source_ids=("source_outcome",),
            resolved_at=NOW + dt.timedelta(days=14),
        )
    )
    assert result.resolution is not None
    resolution = result.resolution
    forged_payload = canonical_resolution_payload(
        forecast_id=resolution.forecast_id,
        root_forecast_id=resolution.root_forecast_id,
        forecast_contract_sha256=resolution.forecast_contract_sha256,
        status=resolution.status,
        outcome=resolution.outcome,
        resolution_evidence_ids=resolution.resolution_evidence_ids,
        source_ids=("source_forged",),
        resolved_at=resolution.resolved_at,
        brier_score=resolution.brier_score,
        score=resolution.score,
        scoring_rule=resolution.scoring_rule,
    )
    forged_operation = replace(
        resolution.operation_receipt,
        payload_sha256=canonical_payload_sha256(forged_payload),
    )
    forged_resolution = replace(
        resolution,
        source_ids=("source_forged",),
        operation_receipt=forged_operation,
    )
    raw = {
        "foresight_schema": "foresight.forecast_resolution.v1",
        "record_type": "forecast_resolution",
        "root_forecast_id": forged_resolution.root_forecast_id,
        "forecast_id": forged_resolution.forecast_id,
        "resolution": forged_resolution.to_dict(),
    }
    connection.execute(
        "UPDATE dossier_forecasts SET raw_json=? WHERE id=?",
        (
            json.dumps(raw, sort_keys=True),
            forged_resolution.resolution_id,
        ),
    )
    connection.commit()

    replayed = orchestrator.forecast_ledger(
        created.forecast.dossier_id
    ).get_forecast(forged_resolution.resolution_id)

    assert isinstance(replayed, LegacyForecast)
    assert "governed_contract_envelope_mismatch" in replayed.validation_reasons


def test_resolution_event_outbox_survives_publish_failure_and_retries_once(
    tmp_path: Path,
    dossier_runtime: tuple[
        sqlite3.Connection,
        SQLiteDossierRepository,
        DossierService,
        object,
    ],
) -> None:
    connection, repository, service, snapshot = dossier_runtime
    orchestrator, _journal = _orchestrator(
        tmp_path,
        repository,
        ReviewDriver(),
    )
    created = orchestrator.run(_request(snapshot))
    assert created.forecast is not None
    _seed_canonical_source(connection, "outcome")
    connection.commit()
    service.attach_evidence(
        created.forecast.dossier_id,
        evidence_id="ev_outcome",
        evidence_type="source_document",
        ref_type="source_document",
        ref_id="doc_outcome",
        relation_type="resolves",
        claim_type="fact",
        confidence=0.95,
        privacy_scope="public",
        source_document_id="doc_outcome",
        document_chunk_id="chunk_outcome",
    )
    resolution_snapshot = service.snapshot(created.forecast.dossier_id)
    context_id = "context_resolution_outbox"
    context_sha256 = canonical_foresight_context_sha256(
        dossier_id=created.forecast.dossier_id,
        snapshot_id=resolution_snapshot.id,
        snapshot_sha256=resolution_snapshot.content_sha256,
        context_id=context_id,
        evidence_ids=("ev_outcome",),
    )
    connection.execute(
        """
        CREATE TRIGGER reject_resolution_event
        BEFORE INSERT ON dossier_events
        WHEN NEW.event_type = 'foresight.forecast_resolved'
        BEGIN
          SELECT RAISE(ABORT, 'injected resolution event failure');
        END
        """
    )
    connection.commit()

    result = orchestrator.resolve(
        ForecastResolutionRequest(
            dossier_id=created.forecast.dossier_id,
            forecast_id=created.forecast.forecast_id,
            snapshot_id=resolution_snapshot.id,
            snapshot_sha256=resolution_snapshot.content_sha256,
            context_id=context_id,
            context_receipt_sha256=context_sha256,
            status="confirmed",
            outcome=True,
            resolution_evidence_ids=("ev_outcome",),
            source_ids=("source_outcome",),
            resolved_at=NOW + dt.timedelta(days=14),
        )
    )

    assert result.status == "completed_validated_event_pending"
    assert result.resolution is not None
    assert connection.execute(
        "SELECT status FROM foresight_resolution_outbox"
    ).fetchone()[0] == "pending"
    assert connection.execute(
        """
        SELECT COUNT(*) FROM dossier_events
        WHERE event_type='foresight.forecast_resolved'
        """
    ).fetchone()[0] == 0
    assert connection.execute(
        "SELECT COUNT(*) FROM foresight_calibration_aggregates"
    ).fetchone()[0] == 1

    original_payload = connection.execute(
        "SELECT event_payload_json FROM foresight_resolution_outbox"
    ).fetchone()[0]
    connection.execute(
        """
        UPDATE foresight_resolution_outbox
        SET event_payload_json='{"forged":true}'
        """
    )
    connection.commit()
    connection.execute("DROP TRIGGER reject_resolution_event")
    connection.commit()
    with pytest.raises(
        ResolutionEventPublishFailure,
        match="integrity mismatch",
    ):
        orchestrator.flush_resolution_outbox()
    connection.execute(
        """
        UPDATE foresight_resolution_outbox
        SET event_payload_json=?
        """,
        (original_payload,),
    )
    connection.commit()
    published_at = NOW + dt.timedelta(days=15)
    orchestrator.resolution_service.outbox._clock = lambda: published_at
    assert orchestrator.flush_resolution_outbox() == 1
    assert orchestrator.flush_resolution_outbox() == 0
    outbox_row = connection.execute(
        """
        SELECT status, created_at, published_at
        FROM foresight_resolution_outbox
        """
    ).fetchone()
    assert outbox_row[0] == "published"
    assert outbox_row[2] == published_at.isoformat()
    assert outbox_row[2] != outbox_row[1]
    assert connection.execute(
        """
        SELECT COUNT(*) FROM dossier_events
        WHERE event_type='foresight.forecast_resolved'
        """
    ).fetchone()[0] == 1
