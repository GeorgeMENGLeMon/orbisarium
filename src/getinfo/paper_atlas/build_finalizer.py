from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from getinfo.paper_atlas.artifact_projection import (
    ArtifactProjectionInput,
    ArtifactProjectionResult,
    PaperAtlasArtifactProjector,
)
from getinfo.paper_atlas.build_receipt import (
    AttemptSummary,
    BlockerAttemptBinding,
    PaperAtlasBuildReceipt,
)
from getinfo.paper_atlas.build_state import (
    PaperAtlasBuildState,
    build_state_sha256,
)
from getinfo.paper_atlas.contracts import (
    MANDATORY_OPERATIONS,
    PaperAtlasPolicy,
    artifact_sha256,
    digest,
)
from getinfo.paper_atlas.convergence import (
    ConvergenceState,
    has_converged,
    record_round,
)
from getinfo.paper_atlas.dependencies import AuthoritativeDependencySnapshot
from getinfo.paper_atlas.integrity import EvidenceAuthorityPort
from getinfo.paper_atlas.investigation_outbox import InvestigationImportPlan
from getinfo.paper_atlas.model_execution import (
    ModelAttemptRecord,
    ordered_replay_hashes,
)
from getinfo.paper_atlas.projection_records import (
    AcceptedOperation,
    BuildReceiptRef,
)
from getinfo.paper_atlas.semantic_validation import (
    corroboration_claims,
    semantic_snapshot,
)
from getinfo.paper_atlas.source_corroboration import (
    SourceCorroborationEvaluator,
    SourceCorroborationReport,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        arbitrary_types_allowed=True,
    )


class FinalAssessment(StrictModel):
    blockers: tuple[str, ...]
    convergence: ConvergenceState
    corroboration: SourceCorroborationReport | None
    critic_decision: str | None
    synthesis_recommendation: str | None
    minimum_claim_source_count: int


def reconstruct_convergence(
    *,
    operations: tuple[AcceptedOperation, ...],
    state: PaperAtlasBuildState,
    dependencies: AuthoritativeDependencySnapshot,
    evidence_authority: EvidenceAuthorityPort,
) -> ConvergenceState:
    prefix = tuple(
        item
        for item in operations
        if item.operation_name != "targeted_research"
        and item.operation_name
        not in {"opportunity_analysis", "experiment_compilation", "synthesis"}
    )
    if not prefix:
        return ConvergenceState.empty()
    baseline = semantic_snapshot(
        round_no=1,
        operations=prefix,
        open_gaps=state.open_gaps,
        dependencies=dependencies,
        authority=evidence_authority,
    )
    convergence = ConvergenceState(
        snapshots=(baseline,),
        deltas=(),
        zero_gain_rounds=0,
    )
    cumulative = list(prefix)
    targeted = [
        item
        for item in operations
        if item.operation_name == "targeted_research"
    ]
    for index, operation in enumerate(targeted, start=2):
        cumulative.append(operation)
        convergence = record_round(
            convergence,
            semantic_snapshot(
                round_no=index,
                operations=tuple(cumulative),
                open_gaps=state.open_gaps,
                dependencies=dependencies,
                authority=evidence_authority,
            ),
        )
    return convergence


def assess_final_gates(
    *,
    operations: tuple[AcceptedOperation, ...],
    attempts: tuple[ModelAttemptRecord, ...],
    state: PaperAtlasBuildState,
    dependencies: AuthoritativeDependencySnapshot,
    evidence_authority: EvidenceAuthorityPort,
    corroboration_evaluator: SourceCorroborationEvaluator,
    policy: PaperAtlasPolicy,
) -> FinalAssessment:
    blockers: set[str] = set()
    convergence = reconstruct_convergence(
        operations=operations,
        state=state,
        dependencies=dependencies,
        evidence_authority=evidence_authority,
    )
    by_name = {item.operation_name: item for item in operations}
    if set(by_name) != set(MANDATORY_OPERATIONS):
        blockers.add("mandatory_operation_missing")
    critic = by_name.get("skeptical_critique")
    synthesis = by_name.get("synthesis")
    critic_decision = (
        str(critic.parsed_output.payload.gate_decision)
        if critic is not None
        else None
    )
    synthesis_recommendation = (
        str(synthesis.parsed_output.payload.completion_recommendation)
        if synthesis is not None
        else None
    )
    if critic_decision != "accept":
        blockers.add("critic_gate_not_accepted")
    if synthesis_recommendation != "complete":
        blockers.add("synthesis_not_complete")
    if not has_converged(
        convergence,
        required_zero_gain_rounds=policy.zero_gain_rounds_required,
    ):
        blockers.add("research_did_not_converge")
    if any(
        item.status == "open" and item.severity in {"high", "critical"}
        for item in state.open_gaps
    ):
        blockers.add("unresolved_high_or_critical_gap")
    if (
        convergence.snapshots
        and convergence.snapshots[
            -1
        ].open_high_critical_contradiction_sha256s
    ):
        blockers.add("critical_contradiction")
    if state.charged_model_cost_usd > Decimal(
        str(policy.max_model_cost_usd)
    ):
        blockers.add("model_cost_budget_exceeded")
    if state.duration.outstanding_reservations:
        blockers.add("duration_accounting_incomplete")
    if any(item.response.accounting_uncertain for item in attempts):
        blockers.add("model_accounting_uncertain")

    report: SourceCorroborationReport | None
    minimum_claim_source_count = 0
    try:
        claims = corroboration_claims(
            operations=operations,
            dependencies=dependencies,
            authority=evidence_authority,
        )
        report = corroboration_evaluator.evaluate(
            claims=claims,
            dossier_id=dependencies.seed_artifact.dossier_id,
            privacy_scope=dependencies.seed_artifact.privacy_scope,
        )
        counts = [
            len(item.independent_group_ids)
            for item in report.claim_reports
        ]
        minimum_claim_source_count = min(counts) if counts else 0
        if (
            not counts
            or any(
                count < policy.min_independent_sources
                for count in counts
            )
        ):
            blockers.add("source_independence_below_minimum")
    except (TypeError, ValueError):
        report = None
        blockers.add("source_corroboration_unavailable")
    return FinalAssessment(
        blockers=tuple(sorted(blockers)),
        convergence=convergence,
        corroboration=report,
        critic_decision=critic_decision,
        synthesis_recommendation=synthesis_recommendation,
        minimum_claim_source_count=minimum_claim_source_count,
    )


def project_artifact(
    *,
    build_id: str,
    state: PaperAtlasBuildState,
    dependencies: AuthoritativeDependencySnapshot,
    operations: tuple[AcceptedOperation, ...],
    attempts: tuple[ModelAttemptRecord, ...],
    investigations: tuple[InvestigationImportPlan, ...],
    assessment: FinalAssessment,
) -> ArtifactProjectionResult:
    if assessment.blockers or assessment.corroboration is None:
        raise ValueError("artifact projection requires satisfied final gates")
    receipt_intent = digest(
        {
            "build_id": build_id,
            "state_sha256": build_state_sha256(state),
            "attempt_record_sha256s": tuple(
                item.record_sha256 for item in attempts
            ),
            "convergence": assessment.convergence,
            "corroboration": assessment.corroboration.report_sha256,
        }
    )
    return PaperAtlasArtifactProjector.compile(
        ArtifactProjectionInput(
            seed=dependencies.seed_artifact,
            dependencies=dependencies,
            operations=operations,
            attempts=attempts,
            investigations=investigations,
            convergence=assessment.convergence,
            corroboration=assessment.corroboration,
            build_receipt_ref=BuildReceiptRef(
                build_id=build_id,
                receipt_sha256=receipt_intent,
            ),
        )
    )


def make_build_receipt(
    *,
    state: PaperAtlasBuildState,
    dependencies: AuthoritativeDependencySnapshot,
    policy: PaperAtlasPolicy,
    operations: tuple[AcceptedOperation, ...],
    attempts: tuple[ModelAttemptRecord, ...],
    investigations: tuple[InvestigationImportPlan, ...],
    assessment: FinalAssessment | None,
    status: str,
    blockers: tuple[str, ...],
    artifact_content_sha256: str | None = None,
) -> PaperAtlasBuildReceipt:
    request_replay, response_replay = ordered_replay_hashes(attempts)
    latest_attempt = attempts[-1] if attempts else None
    model_blockers = {
        "pinned_model_identity_mismatch",
        "malformed_operation_output",
        "missing_operation_result",
        "model_accounting_uncertain",
    }
    bindings = tuple(
        BlockerAttemptBinding(
            blocker_code=blocker,
            attempt_id=(
                latest_attempt.attempt_id
                if latest_attempt is not None and blocker in model_blockers
                else None
            ),
            attempt_record_sha256=(
                latest_attempt.record_sha256
                if latest_attempt is not None and blocker in model_blockers
                else None
            ),
        )
        for blocker in blockers
    )
    report = assessment.corroboration if assessment else None
    convergence = (
        assessment.convergence if assessment else ConvergenceState.empty()
    )
    return PaperAtlasBuildReceipt.create(
        build_id=state.build_id,
        predecessor_build_id=state.predecessor_build_id,
        dossier_id=dependencies.seed_artifact.dossier_id,
        focal_paper_id=dependencies.seed_artifact.focal_paper_id,
        status=status,
        blockers=blockers,
        blocker_attempt_bindings=bindings,
        request_sha256=state.request_sha256,
        dependency_sha256=state.dependency_sha256,
        policy_sha256=state.policy_sha256,
        pinned_model_route=state.pinned_route,
        completed_operations=tuple(
            item.operation_name for item in operations
        ),
        attempts=tuple(AttemptSummary.from_attempt(item) for item in attempts),
        request_replay_sha256=request_replay,
        response_replay_sha256=response_replay,
        accounting_uncertain=any(
            item.response.accounting_uncertain for item in attempts
        ),
        investigation_import_sha256s=tuple(
            item.plan_sha256 for item in investigations
        ),
        critic_decision=(
            assessment.critic_decision if assessment else None
        ),
        synthesis_recommendation=(
            assessment.synthesis_recommendation if assessment else None
        ),
        source_corroboration_report_sha256=(
            report.report_sha256 if report else None
        ),
        source_independence_count=(
            report.source_independence_count if report else 0
        ),
        minimum_claim_source_count=(
            assessment.minimum_claim_source_count if assessment else 0
        ),
        unresolved_critical_gap_sha256s=tuple(
            sorted(
                item.gap_sha256
                for item in state.open_gaps
                if item.status == "open"
                and item.severity in {"high", "critical"}
            )
        ),
        convergence_snapshot_sha256s=tuple(
            item.snapshot_sha256 for item in convergence.snapshots
        ),
        convergence_delta_sha256s=tuple(
            item.delta_sha256 for item in convergence.deltas
        ),
        zero_gain_rounds=convergence.zero_gain_rounds,
        charged_model_cost_usd=state.charged_model_cost_usd,
        consumed_wall_seconds=state.duration.consumed_seconds,
        outstanding_duration_reservation_sha256s=tuple(
            digest(item) for item in state.duration.outstanding_reservations
        ),
        checkpoint_state_sha256=build_state_sha256(state),
        checkpoint_revision=state.revision,
        initial_blackboard_sequence=state.initial_frontier.sequence_no,
        current_blackboard_sequence=state.current_frontier.sequence_no,
        current_blackboard_frontier_sha256=(
            state.current_frontier.snapshot_sha256
        ),
        artifact_version_id=state.artifact_version_id,
        artifact_sha256=artifact_content_sha256,
        projection_sha256=state.projection_sha256,
    )


__all__ = [
    "FinalAssessment",
    "assess_final_gates",
    "make_build_receipt",
    "project_artifact",
    "reconstruct_convergence",
]
