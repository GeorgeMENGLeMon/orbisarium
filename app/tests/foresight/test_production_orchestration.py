from __future__ import annotations

import datetime as dt
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from getinfo.dossiers.models import DossierHypothesis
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
from getinfo.foresight.trajectories import CoverageReceipt, TrajectoryObservation
from getinfo.harness.capabilities import (
    CostEstimate,
    ModelCapabilities,
    ModelRequest,
    ModelResponse,
    ProviderHealth,
)
from getinfo.harness.drivers import ModelRegistry
from getinfo.harness.invocation_journal import GovernedInvocationJournal
from getinfo.storage.migration_runner import apply_migrations


UTC = dt.UTC
NOW = dt.datetime(2026, 7, 15, 12, 0, tzinfo=UTC)
KEY = b"task-12-production-orchestrator-integrity-key"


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


@pytest.fixture
def dossier_runtime() -> tuple[
    sqlite3.Connection,
    SQLiteDossierRepository,
    DossierService,
    object,
]:
    connection = sqlite3.connect(":memory:")
    apply_migrations(connection)
    repository = SQLiteDossierRepository(connection)
    service = DossierService(repository)
    dossier = service.create(
        slug="frontier-evaluation",
        title="Frontier evaluation",
        thesis="Independent labs are converging on intervention evaluation.",
    )
    for suffix in ("a", "b", "c"):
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
    snapshot = service.snapshot(dossier.id)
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
    )
    return ProductionForesightOrchestrator(repository, gateway), journal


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
    journal_result = journal.resolve(
        result.forecast.model_receipt_id,
        result.invocation_expectation,
    )
    assert journal_result.status == "completed_validated"
    assert connection.execute(
        "SELECT COUNT(*) FROM dossier_forecasts WHERE raw_json LIKE '%forecast_entry%'"
    ).fetchone()[0] == 1
    assert connection.execute(
        "SELECT COUNT(*) FROM dossier_actions"
    ).fetchone()[0] == 1
    assert connection.execute(
        """
        SELECT COUNT(*) FROM dossier_events
        WHERE event_type = 'foresight.orchestration_completed'
        """
    ).fetchone()[0] == 1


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
    assert len(journal.path.read_text(encoding="utf-8").splitlines()) == 1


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
    assert len(journal.path.read_text(encoding="utf-8").splitlines()) == 1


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

    resolved = orchestrator.resolve(
        ForecastResolutionRequest(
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
    )

    assert resolved.status == "completed_validated"
    assert resolved.resolution is not None
    assert resolved.resolution.brier_score == pytest.approx(0.09)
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
