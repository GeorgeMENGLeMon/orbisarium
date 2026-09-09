from __future__ import annotations

from typing import Any

from getinfo.harness.orchestrator import (
    GatewayBudgetExceeded,
    GovernedExecutionGateway,
)
from getinfo.paper_atlas.build_finalizer import reconstruct_convergence
from getinfo.paper_atlas.build_state import (
    BuildInterrupted,
    BuildRetryableBlocked,
    BuildTerminalFailed,
    ConvergenceRecorded,
    DependenciesResolved,
    OperationNeedsResearch,
    OperationRejected,
    PaperAtlasBuildState,
)
from getinfo.paper_atlas.contracts import FrontierInterrupt, PaperAtlasPolicy
from getinfo.paper_atlas.convergence import has_converged
from getinfo.paper_atlas.dependencies import AuthoritativeDependencySnapshot
from getinfo.paper_atlas.investigation_outbox import ExternalFrontierInterleave


def run_build_loop(
    *,
    runtime: Any,
    state: PaperAtlasBuildState,
    dependencies: AuthoritativeDependencySnapshot,
    policy: PaperAtlasPolicy,
    gateway: GovernedExecutionGateway,
    route: object,
    frontier_interrupt: FrontierInterrupt | None,
) -> object:
    while state.phase != "done":
        next_operation = runtime._next_operation(state, policy)
        if next_operation is None:
            assessment = runtime._assessment(
                state=state,
                dependencies=dependencies,
                policy=policy,
            )
            blockers = tuple(
                sorted(
                    (
                        set(assessment.blockers)
                        - {
                            "mandatory_operation_missing",
                            "synthesis_not_complete",
                        }
                    )
                    | {"research_did_not_converge"}
                )
            )
            status = runtime._terminal_status(blockers)
            blocker = (
                "critical_contradiction"
                if status == "blocked_critical_contradiction"
                else "research_did_not_converge"
            )
            state = runtime._append(
                state, BuildTerminalFailed(blocker_code=blocker)
            )
            return runtime._receipt(
                state=state,
                dependencies=dependencies,
                policy=policy,
                status=status,
                blockers=blockers,
                assessment=assessment,
                persist=True,
            )
        operation, round_no = next_operation
        try:
            state, outcome = runtime._execute_operation(
                state=state,
                dependencies=dependencies,
                policy=policy,
                route=route,
                gateway=gateway,
                operation=operation,
                round_no=round_no,
            )
        except GatewayBudgetExceeded:
            state = runtime.store.load_state(state.build_id)
            blocker = "hard_budget_exhausted"
            state = runtime._append(
                state, BuildTerminalFailed(blocker_code=blocker)
            )
            return runtime._receipt(
                state=state,
                dependencies=dependencies,
                policy=policy,
                status="blocked_budget",
                blockers=(blocker,),
                persist=True,
            )
        except ValueError as exc:
            if str(exc) != "critical_chunks_excluded_by_context_budget":
                raise
            state = runtime.store.load_state(state.build_id)
            blocker = (
                "missing_evidence:"
                "critical_chunks_excluded_by_context_budget"
            )
            state = runtime._append(
                state, BuildTerminalFailed(blocker_code=blocker)
            )
            return runtime._receipt(
                state=state,
                dependencies=dependencies,
                policy=policy,
                status="blocked_missing_evidence",
                blockers=(blocker,),
                persist=True,
            )
        if outcome.disposition == "terminal_quality_failure":
            blocker = outcome.blocker_code or "failed_quality_gate"
            state = runtime._append(
                state,
                OperationRejected(
                    operation_key=outcome.operation_key,
                    blocker_code=blocker,
                ),
            )
            return runtime._receipt(
                state=state,
                dependencies=dependencies,
                policy=policy,
                status="failed_quality_gate",
                blockers=(blocker,),
                persist=True,
            )
        if outcome.disposition == "retryable_blocked":
            blocker = outcome.blocker_code or "provider_unavailable"
            state = runtime._append(
                state, BuildRetryableBlocked(blocker_code=blocker)
            )
            return runtime._receipt(
                state=state,
                dependencies=dependencies,
                policy=policy,
                status="retryable_blocked",
                blockers=(blocker,),
            )
        investigation = None
        if outcome.disposition == "waiting_investigation":
            state_box = [state]
            try:
                investigation = runtime._investigate(
                    outcome=outcome,
                    state_box=state_box,
                    dependencies=dependencies,
                    policy=policy,
                )
            except ExternalFrontierInterleave:
                state = runtime._append(
                    state_box[0],
                    BuildInterrupted(
                        blocker_code="external_frontier_interleave",
                        successor_required=True,
                    ),
                )
                return runtime._receipt(
                    state=state,
                    dependencies=dependencies,
                    policy=policy,
                    status="interrupted",
                    blockers=state.blocker_codes,
                )
            state = state_box[0]
            retry_critic = (
                outcome.operation_name == "skeptical_critique"
                and outcome.critic_decision == "research_required"
            )
            if retry_critic or outcome.accepted_operation is None:
                state = runtime._append(
                    state,
                    OperationNeedsResearch(
                        operation_key=outcome.operation_key,
                        output_status="needs_more_context",
                        gap_sha256s=tuple(
                            item.gap_sha256
                            for item in outcome.opened_gaps
                        ),
                        opened_gaps=outcome.opened_gaps,
                        resolutions=investigation.resolutions,
                    ),
                )
                if not investigation.completed:
                    state = runtime._append(
                        state,
                        BuildRetryableBlocked(
                            blocker_code=investigation.blocker_code
                            or "investigation_incomplete"
                        ),
                    )
                    return runtime._receipt(
                        state=state,
                        dependencies=dependencies,
                        policy=policy,
                        status="retryable_blocked",
                        blockers=state.blocker_codes,
                    )
                state = runtime._append(state, DependenciesResolved())
                continue
            if not investigation.completed:
                state = runtime._append(
                    state,
                    BuildRetryableBlocked(
                        blocker_code=investigation.blocker_code
                        or "investigation_incomplete"
                    ),
                )
                return runtime._receipt(
                    state=state,
                    dependencies=dependencies,
                    policy=policy,
                    status="retryable_blocked",
                    blockers=state.blocker_codes,
                )
        state = runtime._accept(
            state,
            outcome,
            resolutions=(
                investigation.resolutions
                if investigation is not None
                else ()
            ),
        )
        if operation == "targeted_research":
            convergence = reconstruct_convergence(
                operations=runtime._operations(state),
                state=state,
                dependencies=dependencies,
                evidence_authority=runtime.evidence_authority,
            )
            delta = convergence.deltas[-1]
            state = runtime._append(
                state,
                ConvergenceRecorded(
                    snapshot_sha256=(
                        convergence.snapshots[-1].snapshot_sha256
                    ),
                    delta_sha256=delta.delta_sha256,
                    gain_count=delta.gain_count,
                    converged=has_converged(
                        convergence,
                        required_zero_gain_rounds=(
                            policy.zero_gain_rounds_required
                        ),
                    ),
                ),
            )
        if (
            frontier_interrupt is not None
            and operation == frontier_interrupt.after_operation
        ):
            state = runtime._append(
                state,
                BuildInterrupted(
                    blocker_code=frontier_interrupt.reason,
                    successor_required=False,
                ),
            )
            return runtime._receipt(
                state=state,
                dependencies=dependencies,
                policy=policy,
                status="interrupted",
                blockers=state.blocker_codes,
            )
    assessment = runtime._assessment(
        state=state,
        dependencies=dependencies,
        policy=policy,
    )
    if assessment.blockers:
        state = runtime._append(
            state,
            BuildTerminalFailed(blocker_code=assessment.blockers[0]),
        )
        return runtime._receipt(
            state=state,
            dependencies=dependencies,
            policy=policy,
            status=runtime._terminal_status(assessment.blockers),
            blockers=assessment.blockers,
            assessment=assessment,
            persist=True,
        )
    try:
        return runtime._finalize_artifact(
            state=state,
            dependencies=dependencies,
            policy=policy,
            assessment=assessment,
        )
    except (TypeError, ValueError):
        blocker = "artifact_projection_or_persistence_failed"
        state = runtime._append(
            state, BuildTerminalFailed(blocker_code=blocker)
        )
        return runtime._receipt(
            state=state,
            dependencies=dependencies,
            policy=policy,
            status="failed_quality_gate",
            blockers=(blocker,),
            assessment=assessment,
            persist=True,
        )


__all__ = ["run_build_loop"]
