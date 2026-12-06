from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Mapping

from getinfo.foresight.actions import ActionAccessClass, ActionBudget, CompiledAction
from getinfo.foresight.convergence import (
    ConvergenceBranch,
    ConvergenceSignal,
)
from getinfo.foresight.forecasts import ForecastEntry, ForecastResolution
from getinfo.foresight.opportunities import CausalHypothesis, OpportunityVector
from getinfo.foresight.trajectories import (
    CoverageReceipt,
    Trajectory,
    TrajectoryObservation,
)
from getinfo.harness.invocation_journal import InvocationExpectation


@dataclass(frozen=True)
class ConvergencePlan:
    branches: tuple[ConvergenceBranch, ...]
    shared_bottleneck: str
    direction: str
    alternatives: tuple[str, ...]
    expires_at: dt.datetime
    minimum_independent_branches: int = 3


@dataclass(frozen=True)
class OpportunityPlan:
    opportunity_type: str
    why_now: str
    enabling_changes: tuple[str, ...]
    prerequisites: tuple[str, ...]
    competition: float
    expected_value: float
    cost: float
    reversibility: float
    user_fit: float
    uncertainty: float
    expires_at: dt.datetime
    novelty: float
    enabling_change_strength: float
    expected_information_gain: float
    tractability: float
    public_confidence: float
    falsifiers: tuple[str, ...]
    causal_hypothesis: CausalHypothesis | None


@dataclass(frozen=True)
class ForecastPlan:
    hypothesis_id: str
    domain: str
    statement: str
    probability: float
    horizon: dt.datetime
    confirmation_triggers: tuple[str, ...]
    falsifiers: tuple[str, ...]
    resolution_rule: str
    reference_class: str
    base_rate: float
    evidence_quality: float
    outcome_kind: str = "binary"
    scoring_rule: str = "brier"


@dataclass(frozen=True)
class ActionPlan:
    action_type: str
    objective: str
    budget: ActionBudget
    success_criteria: tuple[str, ...]
    failure_criteria: tuple[str, ...]
    details: Mapping[str, object]
    privacy_scope: str = "public"
    access_class: ActionAccessClass = ActionAccessClass.UNKNOWN
    priority: str = "p1"
    assigned_agent_id: str | None = None
    external_publish: bool = False
    provider_activation: bool = False
    destructive: bool = False
    private_browser: bool = False
    login_required: bool = False
    private_feed: bool = False


@dataclass(frozen=True)
class ForesightOrchestrationRequest:
    dossier_id: str
    snapshot_id: str
    snapshot_sha256: str
    context_id: str
    context_receipt_sha256: str
    observations: tuple[TrajectoryObservation, ...]
    coverage: CoverageReceipt
    convergence: ConvergencePlan
    opportunity: OpportunityPlan
    forecast: ForecastPlan
    action: ActionPlan
    now: dt.datetime


@dataclass(frozen=True)
class ForecastResolutionRequest:
    dossier_id: str
    forecast_id: str
    snapshot_id: str
    snapshot_sha256: str
    context_id: str
    context_receipt_sha256: str
    status: str
    outcome: bool | float | str | None
    resolution_evidence_ids: tuple[str, ...]
    source_ids: tuple[str, ...]
    resolved_at: dt.datetime
    score: float | None = None


@dataclass(frozen=True)
class ForesightOrchestrationResult:
    status: str
    blockers: tuple[str, ...]
    trajectory: Trajectory | None = None
    convergence: ConvergenceSignal | None = None
    opportunity: OpportunityVector | None = None
    forecast: ForecastEntry | None = None
    action: CompiledAction | None = None
    invocation_expectation: InvocationExpectation | None = None


@dataclass(frozen=True)
class ForesightResolutionResult:
    status: str
    blockers: tuple[str, ...]
    resolution: ForecastResolution | None = None
    invocation_expectation: InvocationExpectation | None = None


__all__ = [
    "ActionPlan",
    "ConvergencePlan",
    "ForecastPlan",
    "ForecastResolutionRequest",
    "ForesightOrchestrationRequest",
    "ForesightOrchestrationResult",
    "ForesightResolutionResult",
    "OpportunityPlan",
]
