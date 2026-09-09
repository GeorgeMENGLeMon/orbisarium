from __future__ import annotations

import base64
import math
from collections import Counter
from typing import Any

from getinfo.multimodal.capture import assert_trusted_screenshot_derivation
from getinfo.multimodal.clock_authority import (
    clock_timeline_sha256,
    terminal_decision_sha256 as build_terminal_decision_sha256,
    verify_terminal_event,
)
from getinfo.multimodal.screenshot_review import deterministic_review_findings
from getinfo.multimodal.validation import (
    generated_media_quality_blocker,
    minimum_revision_finding,
    strict_revalidate,
    validate_critic_exchange,
    validate_finding_target,
    validate_generated_critic_exchange,
    validate_generated_result_exchange,
    validate_model_route_operation,
    validate_revision_result_exchange,
)

_BUDGET_BLOCKERS = (
    "model_call_budget_exhausted",
    "model_cost_budget_exhausted",
    "wall_time_budget_exhausted",
)


def _validate_call_ledger(receipt: Any) -> None:
    records = receipt.call_records
    if tuple(record.sequence for record in records) != tuple(range(len(records))):
        raise ValueError("model call sequence is not contiguous")
    elapsed = tuple(record.elapsed_after_seconds for record in records)
    if elapsed != tuple(sorted(elapsed)):
        raise ValueError("model call elapsed times are not monotonic")
    if receipt.model_calls != len(records):
        raise ValueError("model_calls does not match replayed call history")
    replayed_cost = math.fsum(record.cost_usd for record in records)
    if not math.isclose(receipt.cost_usd, replayed_cost, abs_tol=1e-9):
        raise ValueError("cost_usd does not match replayed call history")
    if records and receipt.wall_time_seconds < max(
        record.elapsed_after_seconds for record in records
    ):
        raise ValueError("wall_time_seconds precedes a recorded model call")


def _typed_request_operations(receipt: Any) -> dict[str, str]:
    if hasattr(receipt, "generation_request"):
        pairs = (
            (
                receipt.generation_request.request_sha256,
                "image_generation",
            ),
            *(
                (request.request_sha256, "visual_critic")
                for request in receipt.review_requests
            ),
        )
    else:
        pairs = (
            *(
                (request.request_sha256, request.stage)
                for request in receipt.critic_requests
            ),
            *(
                (request.request_sha256, "artifact_revision")
                for request in receipt.revision_requests
            ),
        )
    operations = dict(pairs)
    if len(operations) != len(pairs):
        raise ValueError("typed model request hashes are not unique")
    return operations


def _expected_generated_selection_sha256(receipt: Any) -> str | None:
    if not hasattr(receipt, "generation_request"):
        return None
    from getinfo.multimodal.models import GeneratedMediaSelection

    reviews_by_request = {
        review.model_route.request_sha256: review
        for review in receipt.reviews
    }
    passing = tuple(
        request.candidate.candidate_id
        for request in receipt.review_requests
        if (
            (review := reviews_by_request.get(request.request_sha256))
            is not None
            and review.status == "pass"
            and not review.findings
        )
    )
    if not passing:
        return None
    selected_id = passing[0]
    return GeneratedMediaSelection(
        intent_sha256=receipt.intent.intent_sha256,
        selected_asset_id=selected_id,
        rejected_asset_ids=tuple(
            asset.asset_id
            for asset in receipt.assets
            if asset.asset_id != selected_id
        ),
        review_sha256s=tuple(
            review.review_sha256 for review in receipt.reviews
        ),
    ).selection_sha256


def _canonical_terminal_request_sha256(receipt: Any) -> str | None:
    operations = _typed_request_operations(receipt)
    called = {record.request_sha256 for record in receipt.call_records}
    pending = tuple(
        request_sha256
        for request_sha256 in operations
        if request_sha256 not in called
    )
    if pending:
        return pending[-1]
    if receipt.call_records:
        return receipt.call_records[-1].request_sha256
    if hasattr(receipt, "generation_request"):
        return receipt.generation_request.request_sha256
    return None


def _expected_terminal_phase_identity(
    receipt: Any,
) -> tuple[str, str | None, str | None]:
    is_generated = hasattr(receipt, "generation_request")
    expected_selection = _expected_generated_selection_sha256(receipt)
    if is_generated and receipt.status == "selected":
        if expected_selection is None:
            raise ValueError(
                "selected terminal decision has no derived selection event"
            )
        return "selection", None, expected_selection

    exhausted = tuple(
        item
        for item in receipt.capability_receipts
        if item.status == "exhausted"
    )
    if is_generated and receipt.status == "blocked_budget":
        selected_exhaustion = tuple(
            item
            for item in exhausted
            if item.selection_sha256 is not None
        )
        if selected_exhaustion:
            if (
                len(selected_exhaustion) != 1
                or expected_selection is None
                or selected_exhaustion[0].selection_sha256
                != expected_selection
            ):
                raise ValueError(
                    "blocked selection event changed canonical selection identity"
                )
            return "selection", None, expected_selection
        request_sha256 = (
            exhausted[0].request_sha256
            if len(exhausted) == 1
            else _canonical_terminal_request_sha256(receipt)
        )
        return "request", request_sha256, None

    if is_generated and receipt.status == "queued_capability_unavailable":
        queued = receipt.queued_request
        request_sha256 = (
            queued.capability_receipt.request_sha256
            if queued is not None
            else _canonical_terminal_request_sha256(receipt)
        )
        return "request", request_sha256, None

    if not is_generated and receipt.status == "blocked_budget":
        request_sha256 = (
            exhausted[0].request_sha256
            if len(exhausted) == 1
            else _canonical_terminal_request_sha256(receipt)
        )
        return (
            "request" if request_sha256 is not None else "finalization",
            request_sha256,
            None,
        )

    return (
        "finalization",
        _canonical_terminal_request_sha256(receipt),
        None,
    )


def _validate_terminal_budget_event(receipt: Any) -> None:
    event = receipt.terminal_budget_event
    event.verify_integrity()
    if event.sequence != len(receipt.estimate_records) + len(
        receipt.call_records
    ):
        raise ValueError("terminal budget event sequence is not canonical")
    if receipt.wall_time_seconds != event.elapsed_seconds:
        raise ValueError(
            "receipt terminal time does not equal its clock event"
        )
    prior_elapsed = tuple(
        item.elapsed_after_seconds
        for item in (
            *receipt.estimate_records,
            *receipt.call_records,
        )
    )
    if prior_elapsed and max(prior_elapsed) > event.elapsed_seconds:
        raise ValueError("terminal clock event precedes a persisted timed event")
    operations = _typed_request_operations(receipt)
    if (
        event.request_sha256 is not None
        and event.request_sha256 not in operations
    ):
        raise ValueError("terminal budget event targets an unknown request")
    (
        expected_phase,
        expected_request_sha256,
        expected_selection_sha256,
    ) = _expected_terminal_phase_identity(receipt)
    if (
        event.phase != expected_phase
        or event.request_sha256 != expected_request_sha256
        or event.selection_sha256 != expected_selection_sha256
    ):
        raise ValueError(
            "terminal budget event changed canonical status phase or identity"
        )
    if event.phase != "selection" and event.selection_sha256 is not None:
        raise ValueError(
            "non-selection terminal budget event retained a selection identity"
        )
    is_generated = hasattr(receipt, "generation_request")
    selection = getattr(receipt, "selection", None)
    queued = getattr(receipt, "queued_request", None)
    expected_decision = build_terminal_decision_sha256(
        status=receipt.status,
        blockers=receipt.blockers,
        selection_sha256=(
            selection.selection_sha256
            if selection is not None
            else None
        ),
        attempted_selection_sha256=expected_selection_sha256,
        queued_request_sha256=(
            queued.queue_sha256 if queued is not None else None
        ),
        capability_receipt_sha256s=tuple(
            item.capability_receipt_sha256
            for item in receipt.capability_receipts
        ),
        review_decision_sha256=(
            None
            if is_generated
            else receipt.decisions[-1].decision_sha256
        ),
    )
    if event.terminal_decision_sha256 != expected_decision:
        raise ValueError(
            "terminal clock event changed its budget terminal decision identity"
        )
    expected_timeline = clock_timeline_sha256(
        estimate_sha256s=tuple(
            item.estimate_sha256 for item in receipt.estimate_records
        ),
        call_sha256s=tuple(
            item.call_sha256 for item in receipt.call_records
        ),
        terminal_decision_sha256=expected_decision,
    )
    if event.timeline_sha256 != expected_timeline:
        raise ValueError(
            "terminal clock event changed its call and estimate timeline"
        )
    verify_terminal_event(
        event.authority_payload(),
        authority_id=event.authority_id,
        authority_sequence=event.authority_sequence,
        authority_tag=event.authority_tag,
    )


def _validate_estimate_ledger(receipt: Any) -> None:
    estimates = receipt.estimate_records
    if tuple(item.sequence for item in estimates) != tuple(range(len(estimates))):
        raise ValueError("model estimate sequence is not contiguous")
    if tuple(item.elapsed_after_seconds for item in estimates) != tuple(
        sorted(item.elapsed_after_seconds for item in estimates)
    ):
        raise ValueError("model estimate elapsed times are not monotonic")
    operations = _typed_request_operations(receipt)
    estimate_requests = tuple(item.request_sha256 for item in estimates)
    if len(set(estimate_requests)) != len(estimate_requests):
        raise ValueError("model estimate requests are not unique")
    for estimate in estimates:
        if operations.get(estimate.request_sha256) != estimate.operation:
            raise ValueError("model estimate is not bound to its exact typed request")
        if receipt.wall_time_seconds < estimate.elapsed_after_seconds:
            raise ValueError("receipt wall time precedes a model estimate")

    calls_by_request = {
        record.request_sha256: record for record in receipt.call_records
    }
    if len(calls_by_request) != len(receipt.call_records):
        raise ValueError("model request has repeated call records")
    called_estimates = tuple(
        (item.operation, item.request_sha256)
        for item in estimates
        if item.request_sha256 in calls_by_request
    )
    called_records = tuple(
        (item.operation, item.request_sha256)
        for item in receipt.call_records
    )
    if called_estimates != called_records:
        raise ValueError("model calls do not match their estimate prefix")
    pending_estimates = tuple(
        item for item in estimates if item.request_sha256 not in calls_by_request
    )
    if len(pending_estimates) > 1 or (
        pending_estimates and pending_estimates[0] != estimates[-1]
    ):
        raise ValueError("model estimate history has a non-terminal pending request")

    replayed_calls = 0
    replayed_cost = 0.0
    for estimate in estimates:
        if (
            estimate.model_calls_before != replayed_calls
            or not math.isclose(
                estimate.cost_before_usd,
                replayed_cost,
                abs_tol=1e-9,
            )
        ):
            raise ValueError("model estimate ledger snapshot is not replayable")
        call = calls_by_request.get(estimate.request_sha256)
        if call is not None:
            if call.elapsed_after_seconds < estimate.elapsed_after_seconds:
                raise ValueError("model call elapsed time precedes its estimate")
            replayed_calls += 1
            replayed_cost = math.fsum((replayed_cost, call.cost_usd))


def _pending_request_sha256s(receipt: Any) -> tuple[str, ...]:
    operations = _typed_request_operations(receipt)
    called = {record.request_sha256 for record in receipt.call_records}
    return tuple(item for item in operations if item not in called)


def _derived_budget_exhaustion(
    receipt: Any,
) -> tuple[str, str | None, str | None] | None:
    policy = receipt.policy
    records = receipt.call_records
    if receipt.model_calls > policy.max_model_calls:
        trigger = records[policy.max_model_calls].request_sha256
        return "model_call_budget_exhausted", trigger, None
    if receipt.cost_usd > policy.max_cost_usd:
        cumulative = 0.0
        for record in records:
            cumulative = math.fsum((cumulative, record.cost_usd))
            if cumulative > policy.max_cost_usd:
                return (
                    "model_cost_budget_exhausted",
                    record.request_sha256,
                    None,
                )
        raise ValueError("model cost total cannot be replayed")
    calls_by_request = {
        record.request_sha256: record for record in records
    }
    observed_calls: set[str] = set()
    for estimate in receipt.estimate_records:
        if estimate.elapsed_after_seconds > policy.max_wall_time_seconds:
            return (
                "wall_time_budget_exhausted",
                estimate.request_sha256,
                None,
            )
        call = calls_by_request.get(estimate.request_sha256)
        if call is not None:
            observed_calls.add(call.request_sha256)
            if call.elapsed_after_seconds > policy.max_wall_time_seconds:
                return (
                    "wall_time_budget_exhausted",
                    call.request_sha256,
                    None,
                )
    for record in records:
        if (
            record.request_sha256 not in observed_calls
            and record.elapsed_after_seconds > policy.max_wall_time_seconds
        ):
            return (
                "wall_time_budget_exhausted",
                record.request_sha256,
                None,
            )
    terminal_event = receipt.terminal_budget_event
    if terminal_event.elapsed_seconds > policy.max_wall_time_seconds:
        return (
            "wall_time_budget_exhausted",
            terminal_event.request_sha256,
            terminal_event.selection_sha256,
        )

    pending = _pending_request_sha256s(receipt)
    if len(pending) != 1:
        return None
    request_sha256 = pending[0]
    if receipt.model_calls >= policy.max_model_calls:
        return "model_call_budget_exhausted", request_sha256, None
    estimate = next(
        (
            item
            for item in receipt.estimate_records
            if item.request_sha256 == request_sha256
        ),
        None,
    )
    if (
        estimate is not None
        and estimate.cost_before_usd + estimate.estimated_cost_usd
        > policy.max_cost_usd
    ):
        return "model_cost_budget_exhausted", request_sha256, None
    return None


def _validate_budget_truth(receipt: Any) -> None:
    derived = _derived_budget_exhaustion(receipt)
    blocker_codes = tuple(
        item for item in receipt.blockers if item in _BUDGET_BLOCKERS
    )
    exhausted_evidence = tuple(
        item
        for item in receipt.capability_receipts
        if item.status == "exhausted"
    )
    if derived is None:
        if (
            receipt.status == "blocked_budget"
            or blocker_codes
            or exhausted_evidence
        ):
            raise ValueError(
                "budget claims do not match recomputed state-machine exhaustion"
            )
        return
    code, request_sha256, selection_sha256 = derived
    if receipt.status != "blocked_budget":
        raise ValueError(
            "budget exhaustion requires canonical blocked_budget status"
        )
    if blocker_codes != (code,) or not receipt.blockers or receipt.blockers[0] != code:
        raise ValueError("budget blockers differ from derived exhaustion")
    expected_capability = (
        "wall_time_budget"
        if code == "wall_time_budget_exhausted"
        else "model_budget"
    )
    if len(exhausted_evidence) != 1:
        raise ValueError(
            "budget capability evidence does not exactly equal derived exhaustion"
        )
    evidence = exhausted_evidence[0]
    if (
        evidence.capability != expected_capability
        or evidence.reason != code
        or evidence.request_sha256 != request_sha256
        or evidence.selection_sha256 != selection_sha256
    ):
        raise ValueError(
            "budget capability evidence is not bound to the derived request"
        )


def _validate_round_limits(receipt: Any) -> None:
    if receipt.review_rounds > receipt.policy.max_rounds:
        raise ValueError("review_rounds exceeds embedded max_rounds")
    if receipt.revision_rounds > receipt.policy.max_rounds:
        raise ValueError("revision_rounds exceeds embedded max_rounds")


def _validate_artifact_call_history(receipt: Any) -> None:
    if any(
        record.operation
        not in {"semantic_critic", "visual_critic", "artifact_revision"}
        for record in receipt.call_records
    ):
        raise ValueError("artifact receipt contains an extra call operation")
    route_hashes = tuple(route.route_sha256 for route in receipt.model_routes)
    recorded_route_hashes = tuple(
        record.model_route_sha256
        for record in receipt.call_records
        if record.model_route_sha256 is not None
    )
    if route_hashes != recorded_route_hashes:
        raise ValueError("model route ledger does not match model call history")
    routed_records = [
        record
        for record in receipt.call_records
        if record.model_route_sha256 is not None
    ]
    for route, record in zip(
        receipt.model_routes,
        routed_records,
        strict=True,
    ):
        validate_model_route_operation(
            route,
            operation=record.operation,
            request_sha256=record.request_sha256,
        )

    all_critic_records = [
        record
        for record in receipt.call_records
        if record.operation in {"semantic_critic", "visual_critic"}
    ]
    if len(all_critic_records) > len(receipt.critic_requests):
        raise ValueError("critic call history lacks persisted requests")
    for record, request in zip(
        all_critic_records,
        receipt.critic_requests[: len(all_critic_records)],
        strict=True,
    ):
        if (
            record.operation != request.stage
            or record.request_sha256 != request.request_sha256
        ):
            raise ValueError("critic request is not bound to its model call")
    pending_requests = receipt.critic_requests[len(all_critic_records) :]
    if pending_requests:
        if receipt.status == "completed_validated" or len(pending_requests) != 1:
            raise ValueError("critic requests do not match critic call history")
        pending = pending_requests[0]
        if not any(
            item.request_sha256 == pending.request_sha256
            and item.status in {"failed", "unavailable", "exhausted"}
            for item in receipt.capability_receipts
        ):
            raise ValueError("pending critic request lacks terminal capability evidence")

    critic_records = [
        record for record in all_critic_records if record.status == "completed"
    ]
    if len(critic_records) != len(receipt.critic_reviews):
        raise ValueError("critic results do not match completed critic calls")
    completed_requests = [
        request
        for record, request in zip(
            all_critic_records,
            receipt.critic_requests[: len(all_critic_records)],
            strict=True,
        )
        if record.status == "completed"
    ]
    for record, request, review in zip(
        critic_records,
        completed_requests,
        receipt.critic_reviews,
        strict=True,
    ):
        if (
            record.operation != review.stage
            or record.request_sha256 != request.request_sha256
            or record.request_sha256 != review.model_route.request_sha256
            or record.model_route_sha256 != review.model_route.route_sha256
            or record.result_sha256 != review.review_sha256
            or not math.isclose(record.cost_usd, review.cost_usd, abs_tol=1e-9)
        ):
            raise ValueError("critic result is not bound to its model call")
        validate_critic_exchange(
            request,
            review,
            context=request.context,
            expected_rubric=receipt.policy.rubric_for(
                request.candidate.artifact_type
            ),
        )

    revision_records = [
        record
        for record in receipt.call_records
        if record.operation == "artifact_revision"
    ]
    if len(revision_records) > len(receipt.revision_requests):
        raise ValueError("revision call history lacks persisted typed requests")
    for record, request in zip(
        revision_records,
        receipt.revision_requests[: len(revision_records)],
        strict=True,
    ):
        if record.request_sha256 != request.request_sha256:
            raise ValueError("revision request is not bound to its model call")
    pending_revision_requests = receipt.revision_requests[
        len(revision_records) :
    ]
    if pending_revision_requests:
        if len(pending_revision_requests) != 1:
            raise ValueError("revision requests do not match revision call history")
        pending = pending_revision_requests[0]
        if not any(
            item.request_sha256 == pending.request_sha256
            and item.status in {"failed", "unavailable", "exhausted"}
            for item in receipt.capability_receipts
        ):
            raise ValueError(
                "pending revision request lacks terminal capability evidence"
            )

    typed_revision_records = [
        record for record in revision_records if record.result_sha256 is not None
    ]
    if len(typed_revision_records) != len(receipt.revision_results):
        raise ValueError("revision call history has orphan or missing typed results")
    requests_by_sha256 = {
        request.request_sha256: request
        for request in receipt.revision_requests
    }
    if len(requests_by_sha256) != len(receipt.revision_requests):
        raise ValueError("revision request IDs are not unique")
    for record, result in zip(
        typed_revision_records,
        receipt.revision_results,
        strict=True,
    ):
        request = requests_by_sha256.get(record.request_sha256)
        if request is None:
            raise ValueError("revision result lacks its typed request")
        route_sha256 = (
            result.model_route.route_sha256
            if result.model_route is not None
            else None
        )
        if (
            record.status != result.status
            or record.model_route_sha256 != route_sha256
            or record.result_sha256 != result.result_sha256
            or not math.isclose(record.cost_usd, result.cost_usd, abs_tol=1e-9)
        ):
            raise ValueError("revision result is not bound to its model call")
        validate_revision_result_exchange(request=request, result=result)
    for record in revision_records:
        if record.result_sha256 is None and (
            record.status == "completed"
            or record.model_route_sha256 is not None
        ):
            raise ValueError(
                "discarded revision exchange retained an orphan route or completion"
            )

    completed_revisions = [
        record for record in revision_records if record.status == "completed"
    ]
    if len(completed_revisions) < receipt.revision_rounds:
        raise ValueError("accepted revision lacks a completed revision call")
    if (
        len(receipt.revision_requests) < receipt.revision_rounds
        or len(receipt.revision_results) < receipt.revision_rounds
    ):
        raise ValueError("accepted revision lacks typed request or result")
    for index in range(receipt.revision_rounds):
        request = receipt.revision_requests[index]
        result = receipt.revision_results[index]
        if (
            request.revision_number != index + 1
            or request.candidate != receipt.candidates[index]
            or result.status != "completed"
            or result.candidate != receipt.candidates[index + 1]
        ):
            raise ValueError(
                "accepted revision is not bound to its parent request and result"
            )

    if receipt.status == "completed_validated":
        if len(completed_revisions) != receipt.revision_rounds:
            raise ValueError("validated revisions do not match completed calls")
        if (
            len(receipt.revision_requests) != receipt.revision_rounds
            or len(receipt.revision_results) != receipt.revision_rounds
        ):
            raise ValueError(
                "validated revisions lack exact request and result history"
            )
        if receipt.review_rounds != receipt.revision_rounds + 1:
            raise ValueError("validated review history has impossible round counts")
        expected_operations: list[str] = []
        for round_index in range(1, receipt.review_rounds + 1):
            expected_operations.extend(("semantic_critic", "visual_critic"))
            if round_index <= receipt.revision_rounds:
                expected_operations.append("artifact_revision")
        actual_operations = [
            record.operation for record in receipt.call_records
        ]
        if actual_operations != expected_operations:
            raise ValueError("validated model call order is impossible")
        if any(record.status != "completed" for record in receipt.call_records):
            raise ValueError("validated history contains a non-completed model call")


def _validate_capability_truth(receipt: Any) -> None:
    if receipt.status == "failed_provider" and not any(
        item.status == "failed" for item in receipt.capability_receipts
    ):
        raise ValueError("failed provider receipt lacks a failed capability record")
    if receipt.status == "blocked_capability" and not any(
        item.status in {"unavailable", "queued", "exhausted"}
        for item in receipt.capability_receipts
    ):
        raise ValueError("blocked capability receipt lacks a blocking capability record")
    if receipt.status == "blocked_budget":
        _validate_budget_truth(receipt)
    if receipt.status == "queued_capability_unavailable" and not any(
        item.status in {"unavailable", "queued"}
        for item in receipt.capability_receipts
    ):
        raise ValueError("queued capability receipt lacks unavailable evidence")


def _validate_artifact_finding_targets(receipt: Any) -> None:
    candidates = {
        candidate.candidate_sha256: candidate
        for candidate in receipt.candidates
    }
    contexts_by_candidate: dict[str, list[Any]] = {}
    for request in (
        *receipt.critic_requests,
        *receipt.revision_requests,
    ):
        contexts_by_candidate.setdefault(
            request.candidate.candidate_sha256,
            [],
        ).append(request.context)
    for finding in receipt.findings:
        candidate = candidates.get(finding.candidate_sha256)
        if candidate is None:
            raise ValueError("finding references an absent candidate")
        contexts = contexts_by_candidate.get(
            candidate.candidate_sha256,
            [],
        )
        if not contexts or any(context != contexts[0] for context in contexts):
            raise ValueError(
                "finding lacks one exact candidate review context"
            )
        validate_finding_target(
            finding,
            candidate=candidate,
            context=contexts[0],
        )


def _validate_decision_chain(receipt: Any) -> None:
    previous: str | None = None
    candidate_hashes = {candidate.candidate_sha256 for candidate in receipt.candidates}
    finding_hashes = {finding.finding_sha256 for finding in receipt.findings}
    for sequence, decision in enumerate(receipt.decisions):
        if decision.sequence != sequence:
            raise ValueError("decision sequence is not contiguous")
        if decision.previous_decision_sha256 != previous:
            raise ValueError("decision hash chain is broken")
        if decision.candidate_sha256 not in candidate_hashes:
            raise ValueError("decision references an absent candidate")
        if decision.context_binding_sha256 != receipt.context_binding_sha256:
            raise ValueError("decision changed review context")
        if not set(decision.finding_sha256s).issubset(finding_hashes):
            raise ValueError("decision references an absent finding")
        is_critic = decision.state in {"semantic_critic", "visual_critic"}
        critic_bindings = (
            decision.rubric_sha256,
            decision.request_sha256,
            decision.review_sha256,
        )
        if is_critic and any(item is None for item in critic_bindings):
            raise ValueError("critic decision lacks request/review/rubric binding")
        if not is_critic and any(item is not None for item in critic_bindings):
            raise ValueError("non-critic decision carries critic binding")
        previous = decision.decision_sha256
    first = receipt.decisions[0]
    if first.state != "draft" or first.candidate_sha256 != receipt.candidates[0].candidate_sha256:
        raise ValueError("review history must begin with the initial draft")
    terminal = receipt.decisions[-1]
    if terminal.state != receipt.status:
        raise ValueError("terminal decision does not match receipt status")
    if terminal.candidate_sha256 != receipt.final_candidate_sha256:
        raise ValueError("terminal decision does not match final candidate")
    if terminal.blockers != receipt.blockers:
        raise ValueError("terminal decision blockers do not match receipt blockers")


def _validate_candidate_chain(receipt: Any) -> None:
    candidates = receipt.candidates
    if receipt.final_candidate_sha256 != candidates[-1].candidate_sha256:
        raise ValueError("final candidate is not the accepted chain tip")
    if receipt.revision_rounds != len(candidates) - 1:
        raise ValueError("revision count does not match accepted candidate chain")
    first = candidates[0]
    if first.parent_candidate_sha256 is not None:
        raise ValueError("initial candidate cannot have a parent")
    for index, (parent, child) in enumerate(
        zip(candidates, candidates[1:])
    ):
        if child.parent_candidate_sha256 != parent.candidate_sha256:
            raise ValueError("candidate parent chain is broken")
        parent_bytes = (
            parent.content.encode("utf-8")
            if parent.content_encoding == "utf-8"
            else base64.b64decode(parent.content, validate=True)
        )
        child_bytes = (
            child.content.encode("utf-8")
            if child.content_encoding == "utf-8"
            else base64.b64decode(child.content, validate=True)
        )
        if child_bytes == parent_bytes:
            raise ValueError("accepted child revision is byte-identical to its parent")
        if child.artifact_id != parent.artifact_id:
            raise ValueError("candidate changed artifact identity")
        if child.artifact_type != parent.artifact_type:
            raise ValueError("candidate changed artifact type")
        if child.media_type != parent.media_type:
            raise ValueError("candidate changed media type")
        if child.context_binding_sha256 != parent.context_binding_sha256:
            raise ValueError("candidate changed review context")
        if parent.graph_manifest is not None:
            if child.graph_manifest is None:
                raise ValueError("graph candidate dropped its graph contract")
            if (
                child.graph_manifest.graph_contract_sha256
                != parent.graph_manifest.graph_contract_sha256
            ):
                raise ValueError("graph candidate changed its source contract")
        if index >= len(receipt.revision_requests):
            raise ValueError("accepted child lacks its exact revision request")
        request = receipt.revision_requests[index]
        parent_findings = {finding.finding_id for finding in request.findings}
        if not child.addressed_finding_ids or not set(
            child.addressed_finding_ids
        ).issubset(parent_findings):
            raise ValueError(
                "revision addressed findings outside its exact request"
            )


def _validate_revision_request_findings(receipt: Any) -> None:
    findings_by_hash = {
        finding.finding_sha256: finding for finding in receipt.findings
    }
    if len(findings_by_hash) != len(receipt.findings):
        raise ValueError("receipt finding hashes are not unique")
    revision_decisions = [
        decision
        for decision in receipt.decisions
        if decision.state == "revision_required"
    ]
    request_hashes = tuple(
        request.request_sha256 for request in receipt.revision_requests
    )
    if len(set(request_hashes)) != len(request_hashes):
        raise ValueError("revision requests are not unique")
    if tuple(
        request.revision_number for request in receipt.revision_requests
    ) != tuple(range(1, len(receipt.revision_requests) + 1)):
        raise ValueError("revision request numbers are not contiguous")
    if len(receipt.revision_requests) > receipt.revision_rounds + 1:
        raise ValueError("revision request history extends beyond the current tip")

    derived_by_round: dict[int, tuple[Any, ...]] = {}
    for decision in revision_decisions:
        candidate_positions = tuple(
            index
            for index, candidate in enumerate(receipt.candidates)
            if candidate.candidate_sha256 == decision.candidate_sha256
        )
        if len(candidate_positions) != 1:
            raise ValueError(
                "revision-required decision lacks one accepted candidate"
            )
        candidate_index = candidate_positions[0]
        expected_round = candidate_index + 1
        if decision.round_index != expected_round:
            raise ValueError(
                "revision-required round is not contiguous with its candidate"
            )
        stage_decisions = tuple(
            item
            for item in receipt.decisions
            if item.round_index == decision.round_index
            and item.candidate_sha256 == decision.candidate_sha256
            and item.state
            in {
                "deterministic_check",
                "semantic_critic",
                "visual_critic",
            }
        )
        if tuple(item.state for item in stage_decisions) != (
            "deterministic_check",
            "semantic_critic",
            "visual_critic",
        ):
            raise ValueError(
                "revision-required decision lacks exact round review evidence"
            )
        derived_hashes = tuple(
            finding_sha256
            for item in stage_decisions
            for finding_sha256 in item.finding_sha256s
        )
        derived = tuple(findings_by_hash[item] for item in derived_hashes)
        if not derived:
            contexts = tuple(
                request.context
                for request in receipt.critic_requests
                if request.candidate.candidate_sha256
                == decision.candidate_sha256
            )
            if not contexts or any(context != contexts[0] for context in contexts):
                raise ValueError(
                    "minimum revision finding lacks one exact review context"
                )
            required = minimum_revision_finding(
                receipt.candidates[candidate_index],
                contexts[0],
                expected_round,
            )
            if findings_by_hash.get(required.finding_sha256) != required:
                raise ValueError(
                    "minimum revision finding is not canonically derived"
                )
            derived = (required,)
            derived_hashes = (required.finding_sha256,)
        if decision.finding_sha256s != derived_hashes:
            raise ValueError(
                "revision-required findings differ from the derived active round"
            )
        derived_by_round[decision.round_index] = derived

    for position, request in enumerate(receipt.revision_requests):
        parent_index = position
        if parent_index >= len(receipt.candidates):
            raise ValueError("revision request has no immediate parent candidate")
        parent = receipt.candidates[parent_index]
        if (
            request.candidate != parent
            or request.context.binding_sha256
            != receipt.context_binding_sha256
        ):
            raise ValueError(
                "revision request changed its immediate parent or review context"
            )
        request_hashes = tuple(
            finding.finding_sha256 for finding in request.findings
        )
        for finding in request.findings:
            if findings_by_hash.get(finding.finding_sha256) != finding:
                raise ValueError(
                    "revision request finding is not an exact receipt finding"
                )
        matching_decisions = [
            decision
            for decision in revision_decisions
            if decision.candidate_sha256 == parent.candidate_sha256
            and decision.round_index == request.revision_number
        ]
        if len(matching_decisions) != 1:
            raise ValueError(
                "revision request lacks one exact active-finding decision"
            )
        derived = derived_by_round.get(request.revision_number)
        if derived is None or request.findings != derived:
            raise ValueError(
                "revision request findings differ from the derived active round"
            )
        if parent_index + 1 < len(receipt.candidates):
            child = receipt.candidates[parent_index + 1]
            request_ids = {finding.finding_id for finding in request.findings}
            addressed = set(child.addressed_finding_ids)
            if not addressed or not addressed.issubset(request_ids):
                raise ValueError(
                    "accepted child addressed findings outside its exact request"
                )
    if len(receipt.revision_requests) > receipt.revision_rounds:
        pending = receipt.revision_requests[-1]
        if (
            pending.revision_number != receipt.revision_rounds + 1
            or pending.candidate != receipt.candidates[-1]
        ):
            raise ValueError(
                "pending terminal revision request does not target the current tip"
            )


def _validate_artifact_reviews(receipt: Any) -> None:
    candidate_hashes = {
        item.candidate_sha256 for item in receipt.candidates
    }
    for finding in receipt.findings:
        if finding.candidate_sha256 not in candidate_hashes:
            raise ValueError("finding references an absent candidate")
        if finding.context_binding_sha256 != receipt.context_binding_sha256:
            raise ValueError("finding changed review context")
    route_hashes = {route.route_sha256 for route in receipt.model_routes}
    for request in receipt.critic_requests:
        if request.candidate.candidate_sha256 not in candidate_hashes:
            raise ValueError("critic request references an absent candidate")
        if request.context.binding_sha256 != receipt.context_binding_sha256:
            raise ValueError("critic request changed review context")
        if request.rubric != receipt.policy.rubric_for(
            request.candidate.artifact_type
        ):
            raise ValueError("critic request changed policy rubric")
    for review in receipt.critic_reviews:
        if review.candidate_sha256 not in candidate_hashes:
            raise ValueError("critic review references an absent candidate")
        if review.context_binding_sha256 != receipt.context_binding_sha256:
            raise ValueError("critic review changed review context")
        if review.model_route.route_sha256 not in route_hashes:
            raise ValueError("critic review route is absent from route ledger")

    critic_records = [
        record
        for record in receipt.call_records
        if record.operation in {"semantic_critic", "visual_critic"}
    ]
    completed_requests = [
        request
        for record, request in zip(
            critic_records,
            receipt.critic_requests[: len(critic_records)],
            strict=True,
        )
        if record.status == "completed"
    ]
    completed_pairs = {
        (request.candidate.candidate_sha256, request.stage): (
            request,
            review,
        )
        for request, review in zip(
            completed_requests,
            receipt.critic_reviews,
            strict=True,
        )
    }
    if len(completed_pairs) != len(receipt.critic_reviews):
        raise ValueError("duplicate critic review target")
    for decision in receipt.decisions:
        if decision.state not in {"semantic_critic", "visual_critic"}:
            continue
        pair = completed_pairs.get(
            (decision.candidate_sha256, decision.state)
        )
        if pair is None:
            raise ValueError("critic decision has no exact request/review pair")
        request, review = pair
        if (
            decision.request_sha256 != request.request_sha256
            or decision.review_sha256 != review.review_sha256
            or decision.rubric_sha256 != request.rubric_sha256
        ):
            raise ValueError("critic decision binding is inconsistent")
        expected_findings = tuple(
            finding.finding_sha256 for finding in review.findings
        )
        if decision.finding_sha256s != expected_findings:
            raise ValueError(
                "critic decision findings differ from its exact review"
            )

    deterministic_decisions = tuple(
        decision
        for decision in receipt.decisions
        if decision.state == "deterministic_check"
    )
    for decision in deterministic_decisions:
        exact_findings = tuple(
            finding.finding_sha256
            for finding in receipt.findings
            if finding.stage == "deterministic_check"
            and finding.candidate_sha256 == decision.candidate_sha256
        )
        if decision.finding_sha256s != exact_findings:
            raise ValueError(
                "deterministic decision findings differ from its exact round"
            )


def _validate_publishable_artifact(receipt: Any) -> None:
    policy = receipt.policy
    if receipt.blockers:
        raise ValueError("validated receipt cannot retain blockers")
    if receipt.revision_rounds < policy.min_revision_rounds:
        raise ValueError("validated receipt has too few revisions")
    _validate_round_limits(receipt)
    if receipt.model_calls > policy.max_model_calls:
        raise ValueError("validated receipt exceeded model call budget")
    if receipt.cost_usd > policy.max_cost_usd:
        raise ValueError("validated receipt exceeded model cost budget")
    if receipt.wall_time_seconds > policy.max_wall_time_seconds:
        raise ValueError("validated receipt exceeded wall-time budget")

    deterministic = [
        decision
        for decision in receipt.decisions
        if decision.state == "deterministic_check"
    ]
    if receipt.review_rounds != len(deterministic):
        raise ValueError("review round count does not match deterministic history")
    if tuple(item.round_index for item in deterministic) != tuple(
        range(1, receipt.review_rounds + 1)
    ):
        raise ValueError("deterministic review rounds are not contiguous")
    if len(deterministic) != len(receipt.candidates):
        raise ValueError("deterministic history does not cover every accepted candidate")
    for candidate, decision in zip(
        receipt.candidates,
        deterministic,
        strict=True,
    ):
        if decision.candidate_sha256 != candidate.candidate_sha256:
            raise ValueError(
                "deterministic round is not bound to its exact candidate"
            )
        matching_requests = [
            request
            for request in receipt.critic_requests
            if request.candidate.candidate_sha256
            == candidate.candidate_sha256
        ]
        if not matching_requests:
            raise ValueError(
                "deterministic candidate lacks a replayable review context"
            )
        if any(request.candidate != candidate for request in matching_requests):
            raise ValueError("critic request changed exact accepted candidate")
        canonical = deterministic_review_findings(
            candidate,
            matching_requests[0].context,
        )
        canonical_hashes = {
            finding.finding_sha256 for finding in canonical
        }
        if not canonical_hashes.issubset(decision.finding_sha256s):
            raise ValueError(
                "deterministic decision omitted canonical review findings"
            )

    state_by_round: dict[int, list[str]] = {}
    for decision in receipt.decisions:
        if decision.round_index > 0:
            state_by_round.setdefault(decision.round_index, []).append(decision.state)
    for round_index in range(1, receipt.review_rounds + 1):
        states = state_by_round.get(round_index, [])
        for required in ("deterministic_check", "semantic_critic", "visual_critic"):
            if states.count(required) != 1:
                raise ValueError(
                    f"publishable round {round_index} lacks mandatory {required}"
                )
        positions = [states.index(item) for item in (
            "deterministic_check",
            "semantic_critic",
            "visual_critic",
        )]
        if positions != sorted(positions):
            raise ValueError("mandatory critics ran out of order")

    stage_counts = Counter(review.stage for review in receipt.critic_reviews)
    if stage_counts["semantic_critic"] != receipt.review_rounds:
        raise ValueError("semantic critic history is incomplete")
    if stage_counts["visual_critic"] != receipt.review_rounds:
        raise ValueError("visual critic history is incomplete")
    final_candidate = receipt.final_candidate_sha256
    final_reviews = [
        review
        for review in receipt.critic_reviews
        if review.candidate_sha256 == final_candidate
    ]
    if {review.stage for review in final_reviews} != {
        "semantic_critic",
        "visual_critic",
    } or any(review.status != "pass" or review.findings for review in final_reviews):
        raise ValueError("final candidate lacks two passing mandatory critics")

    requests_by_candidate: dict[str, list[Any]] = {}
    reviews_by_candidate: dict[str, list[Any]] = {}
    for request in receipt.critic_requests:
        requests_by_candidate.setdefault(
            request.candidate.candidate_sha256,
            [],
        ).append(request)
    for review in receipt.critic_reviews:
        reviews_by_candidate.setdefault(
            review.candidate_sha256,
            [],
        ).append(review)
    for candidate in receipt.candidates:
        candidate_hash = candidate.candidate_sha256
        requests = requests_by_candidate.get(candidate_hash, [])
        reviews = reviews_by_candidate.get(candidate_hash, [])
        if [item.stage for item in requests] != [
            "semantic_critic",
            "visual_critic",
        ]:
            raise ValueError(
                "accepted candidate lacks exact semantic and visual requests"
            )
        if [item.stage for item in reviews] != [
            "semantic_critic",
            "visual_critic",
        ]:
            raise ValueError(
                "accepted candidate lacks exact semantic and visual reviews"
            )
        for request, review in zip(requests, reviews, strict=True):
            validate_critic_exchange(
                request,
                review,
                context=request.context,
                expected_rubric=receipt.policy.rubric_for(
                    candidate.artifact_type
                ),
            )


def validate_artifact_review_receipt(receipt: Any) -> None:
    if receipt.policy_sha256 != receipt.policy.policy_sha256:
        raise ValueError("policy hash does not match embedded policy")
    _validate_round_limits(receipt)
    _validate_call_ledger(receipt)
    _validate_estimate_ledger(receipt)
    _validate_artifact_call_history(receipt)
    _validate_candidate_chain(receipt)
    _validate_artifact_finding_targets(receipt)
    _validate_decision_chain(receipt)
    _validate_artifact_reviews(receipt)
    _validate_revision_request_findings(receipt)
    _validate_terminal_budget_event(receipt)
    _validate_budget_truth(receipt)
    _validate_capability_truth(receipt)
    if receipt.status == "completed_validated":
        _validate_publishable_artifact(receipt)


def _validate_generated_intent_assets(receipt: Any) -> None:
    intent = receipt.intent
    if receipt.intent_sha256 != intent.intent_sha256:
        raise ValueError("generated receipt intent hash mismatch")
    if receipt.context_binding_sha256 != intent.context_binding_sha256:
        raise ValueError("generated receipt context mismatch")
    if receipt.generation_request.intent != intent:
        raise ValueError("generation request changed intent")
    if (
        receipt.generation_request.context.binding_sha256
        != receipt.context_binding_sha256
    ):
        raise ValueError("generation request changed context")
    if receipt.generation_result is not None:
        if receipt.generation_result.intent_sha256 != intent.intent_sha256:
            raise ValueError("generation result changed intent")
        if receipt.generation_result.assets != receipt.assets:
            raise ValueError("receipt assets differ from generation result")
        validate_generated_result_exchange(
            request=receipt.generation_request,
            result=receipt.generation_result,
            intent=intent,
            context=receipt.generation_request.context,
            allow_quality_mismatch=(
                receipt.status == "failed_quality_gate"
            ),
        )
        if receipt.generation_result.status == "completed":
            quality_blocker = generated_media_quality_blocker(
                intent,
                receipt.generation_result.assets,
            )
            if quality_blocker is not None:
                if (
                    receipt.status != "failed_quality_gate"
                    or quality_blocker not in receipt.blockers
                ):
                    raise ValueError(
                        "generated media quality mismatch lacks an exact terminal blocker"
                    )
        elif receipt.generation_result.assets:
            raise ValueError(
                "non-completed generation result retained assets"
            )
    if (
        receipt.status == "queued_capability_unavailable"
        and receipt.assets
        and (
            receipt.queued_request is None
            or receipt.queued_request.review_request is None
        )
    ):
        raise ValueError(
            "generation-stage queued receipt cannot retain assets"
        )
    if receipt.assets:
        asset_ids = [asset.asset_id for asset in receipt.assets]
        if len(asset_ids) != len(set(asset_ids)):
            raise ValueError("generated asset IDs are not unique")
        for asset in receipt.assets:
            if asset.intent_sha256 != intent.intent_sha256:
                raise ValueError("generated asset changed intent")
            if asset.input_evidence_ids != intent.input_evidence_ids:
                raise ValueError("generated asset changed evidence binding")
            if (
                asset.artifact_role != "explanation_only"
                or asset.establishes_facts
                or asset.can_be_evidence
            ):
                raise ValueError("generated asset is not explanation-only")


def _validate_generated_reviews(receipt: Any) -> None:
    assets = {asset.asset_id: asset for asset in receipt.assets}
    asset_order = tuple(asset.asset_id for asset in receipt.assets)
    request_asset_order = tuple(
        request.candidate.candidate_id
        for request in receipt.review_requests
    )
    if len(request_asset_order) > len(asset_order) or request_asset_order != (
        asset_order[: len(request_asset_order)]
    ):
        raise ValueError(
            "generated asset to review request mapping is not an exact ordered bijection"
        )
    if len(set(request_asset_order)) != len(request_asset_order):
        raise ValueError("generated asset has duplicate review requests")

    requests = {
        request.request_sha256: request
        for request in receipt.review_requests
    }
    if len(requests) != len(receipt.review_requests):
        raise ValueError("generated review request IDs are not unique")
    reviewed_request_order = tuple(
        review.model_route.request_sha256 for review in receipt.reviews
    )
    expected_review_order = tuple(requests)[: len(receipt.reviews)]
    if reviewed_request_order != expected_review_order:
        raise ValueError(
            "generated request to review mapping is not canonical"
        )
    reviewed_requests: set[str] = set()
    for review in receipt.reviews:
        request = requests.get(review.model_route.request_sha256)
        if request is None:
            raise ValueError("generated review changed its request identity")
        if request.request_sha256 in reviewed_requests:
            raise ValueError("generated review request has repeated results")
        reviewed_requests.add(request.request_sha256)
        asset = request.generated_media_asset
        if request.generated_media_intent != receipt.intent or asset is None:
            raise ValueError("generated critic lacks full intent and provenance")
        if assets.get(asset.asset_id) != asset:
            raise ValueError("generated critic reviewed an unbound asset")
        if request.candidate.candidate_id != asset.asset_id:
            raise ValueError("generated critic candidate does not match asset")
        if (
            review.stage != "visual_critic"
            or review.candidate_sha256 != request.candidate.candidate_sha256
            or review.context_binding_sha256 != receipt.context_binding_sha256
            or review.model_route.request_sha256 != request.request_sha256
        ):
            raise ValueError("generated critic result is not request-bound")
        if review.status == "invalid":
            raise ValueError("invalid generated critic result must be discarded")
        validate_generated_critic_exchange(
            request=request,
            review=review,
            intent=receipt.intent,
            context=receipt.generation_request.context,
            policy=receipt.policy,
        )
    for request in receipt.review_requests:
        if request.request_sha256 in reviewed_requests:
            continue
        call_evidence = any(
            record.operation == "visual_critic"
            and record.request_sha256 == request.request_sha256
            and record.status in {"failed", "malformed", "unavailable"}
            for record in receipt.call_records
        )
        capability_evidence = any(
            item.request_sha256 == request.request_sha256
            and item.status in {"failed", "unavailable", "exhausted"}
            for item in receipt.capability_receipts
        )
        if not call_evidence and not capability_evidence:
            raise ValueError(
                "generated review request lacks result or terminal evidence"
            )


def _validate_generated_call_history(receipt: Any) -> None:
    if any(
        record.operation not in {"image_generation", "visual_critic"}
        for record in receipt.call_records
    ):
        raise ValueError("generated receipt contains an extra call operation")
    generation_records = [
        record
        for record in receipt.call_records
        if record.operation == "image_generation"
    ]
    visual_records = [
        record
        for record in receipt.call_records
        if record.operation == "visual_critic"
    ]
    if len(generation_records) > 1:
        raise ValueError("generated receipt contains repeated generation calls")
    if (
        receipt.generation_result is not None
        or receipt.assets
        or receipt.review_requests
        or visual_records
    ) and len(generation_records) != 1:
        raise ValueError(
            "generated terminal history lacks one exact image generation call"
        )
    if generation_records and (
        not receipt.call_records
        or receipt.call_records[0] != generation_records[0]
    ):
        raise ValueError(
            "image generation must be the first generated terminal call"
        )
    if generation_records:
        expected_operations = (
            "image_generation",
            *("visual_critic" for _ in visual_records),
        )
        if tuple(
            record.operation for record in receipt.call_records
        ) != expected_operations:
            raise ValueError(
                "generated terminal calls do not follow generation order"
            )
    expected_visual_request_prefix = tuple(
        request.request_sha256
        for request in receipt.review_requests[: len(visual_records)]
    )
    if tuple(
        record.request_sha256 for record in visual_records
    ) != expected_visual_request_prefix:
        raise ValueError(
            "visual critic calls do not match the exact request prefix"
        )

    if receipt.generation_result is not None:
        if len(generation_records) != 1:
            raise ValueError("generation result lacks its model call")
        record = generation_records[0]
        result = receipt.generation_result
        route_sha256 = (
            result.model_route.route_sha256
            if result.model_route is not None
            else None
        )
        if (
            record.request_sha256
            != receipt.generation_request.request_sha256
            or record.status != result.status
            or record.model_route_sha256 != route_sha256
            or record.result_sha256 != result.result_sha256
            or not math.isclose(record.cost_usd, result.cost_usd, abs_tol=1e-9)
        ):
            raise ValueError("generation result is not bound to its model call")
        if result.model_route is not None:
            validate_model_route_operation(
                result.model_route,
                operation="image_generation",
                request_sha256=receipt.generation_request.request_sha256,
            )
    elif generation_records:
        record = generation_records[0]
        if record.request_sha256 != receipt.generation_request.request_sha256:
            raise ValueError("failed generation call changed request identity")
        if record.status == "completed":
            raise ValueError("completed generation call lacks a typed result")
        if (
            record.model_route_sha256 is not None
            or record.result_sha256 is not None
        ):
            raise ValueError(
                "discarded generation exchange retained orphan route or result hashes"
            )

    request_by_sha256 = {
        request.request_sha256: request
        for request in receipt.review_requests
    }
    if len(request_by_sha256) != len(receipt.review_requests):
        raise ValueError("generated critic request IDs are not unique")
    records_by_request: dict[str, list[Any]] = {}
    for record in visual_records:
        if record.request_sha256 not in request_by_sha256:
            raise ValueError("visual critic call has no typed request")
        records_by_request.setdefault(record.request_sha256, []).append(record)
    if any(len(records) != 1 for records in records_by_request.values()):
        raise ValueError("visual critic request has repeated call records")
    review_by_request = {
        review.model_route.request_sha256: review
        for review in receipt.reviews
    }
    if len(review_by_request) != len(receipt.reviews):
        raise ValueError("visual critic request has repeated typed results")
    for request in receipt.review_requests:
        matching_records = records_by_request.get(request.request_sha256, [])
        review = review_by_request.get(request.request_sha256)
        if review is None:
            if matching_records:
                record = matching_records[0]
                if record.status == "completed":
                    raise ValueError("completed visual critic call lacks typed result")
                if (
                    record.model_route_sha256 is not None
                    or record.result_sha256 is not None
                ):
                    raise ValueError(
                        "discarded visual critic exchange retained orphan hashes"
                    )
            continue
        if len(matching_records) != 1:
            raise ValueError("visual critic result lacks its exact request and call")
        record = matching_records[0]
        expected_status = {
            "pass": "completed",
            "needs_revision": "completed",
            "unavailable": "unavailable",
            "invalid": "malformed",
        }[review.status]
        if (
            record.status != expected_status
            or record.model_route_sha256 != review.model_route.route_sha256
            or record.result_sha256 != review.review_sha256
            or not math.isclose(record.cost_usd, review.cost_usd, abs_tol=1e-9)
        ):
            raise ValueError("visual critic result is not bound to its model call")
        validate_model_route_operation(
            review.model_route,
            operation="visual_critic",
            request_sha256=request.request_sha256,
        )

    if receipt.status == "selected":
        expected_operations = [
            "image_generation",
            *("visual_critic" for _ in receipt.assets),
        ]
        if [
            record.operation for record in receipt.call_records
        ] != expected_operations:
            raise ValueError("selected media has an impossible model call order")
        if any(record.status != "completed" for record in receipt.call_records):
            raise ValueError("selected media contains a non-completed model call")


def _validate_selected_generated_receipt(receipt: Any) -> None:
    if receipt.blockers:
        raise ValueError("selected media receipt cannot retain blockers")
    if receipt.generation_result is None or receipt.generation_result.status != "completed":
        raise ValueError("selected media lacks a completed generation result")
    if len(receipt.assets) != receipt.intent.requested_candidates:
        raise ValueError("generated candidate count does not match intent")
    for asset in receipt.assets:
        if asset.version != receipt.intent.version:
            raise ValueError("generated asset version does not match intent")
        if asset.media_type != receipt.intent.media_type:
            raise ValueError("generated asset media type does not match intent")
    if receipt.wall_time_seconds > receipt.policy.max_wall_time_seconds:
        raise ValueError("selected media exceeded wall-time budget")
    if receipt.model_calls > receipt.policy.max_model_calls:
        raise ValueError("selected media exceeded model-call budget")
    if receipt.cost_usd > receipt.policy.max_cost_usd:
        raise ValueError("selected media exceeded model-cost budget")
    if receipt.selection is None:
        raise ValueError("selected media receipt lacks a selection")
    if receipt.selection.intent_sha256 != receipt.intent_sha256:
        raise ValueError("selection changed generated media intent")
    if receipt.queued_request is not None:
        raise ValueError("selected media cannot also be queued")
    if len(receipt.review_requests) != len(receipt.assets):
        raise ValueError(
            "selected media lacks an exact asset to request bijection"
        )
    if len(receipt.reviews) != len(receipt.assets):
        raise ValueError("every generated asset requires visual review")
    if receipt.selection.review_sha256s != tuple(
        review.review_sha256 for review in receipt.reviews
    ):
        raise ValueError("selection review hashes do not match review history")
    asset_ids = {asset.asset_id for asset in receipt.assets}
    if receipt.selection.selected_asset_id not in asset_ids:
        raise ValueError("selection references an absent asset")
    if set(receipt.selection.rejected_asset_ids) != (
        asset_ids - {receipt.selection.selected_asset_id}
    ):
        raise ValueError("selection does not account for every rejected asset")
    selected_requests = tuple(
        request
        for request in receipt.review_requests
        if request.candidate.candidate_id
        == receipt.selection.selected_asset_id
    )
    if len(selected_requests) != 1:
        raise ValueError("selected asset lacks its exact critic request")
    selected_request = selected_requests[0]
    reviews_by_request = {
        review.model_route.request_sha256: review
        for review in receipt.reviews
    }
    selected_review = reviews_by_request.get(selected_request.request_sha256)
    if selected_review is None:
        raise ValueError("selected asset lacks its own request-bound review")
    if selected_review.status != "pass" or selected_review.findings:
        raise ValueError(
            "selected asset own review did not pass without findings"
        )


def _validate_queued_generated_receipt(receipt: Any) -> None:
    queued = receipt.queued_request
    if queued is None:
        raise ValueError("queued media receipt lacks queued request")
    if queued.generation_request != receipt.generation_request:
        raise ValueError("queued media request changed generation identity")
    matching_capabilities = tuple(
        item
        for item in receipt.capability_receipts
        if item == queued.capability_receipt
    )
    if len(matching_capabilities) != 1:
        raise ValueError(
            "queued media capability is not retained exactly once"
        )
    capability = queued.capability_receipt
    if capability.status not in {"unavailable", "queued"}:
        raise ValueError("queued media capability is not unavailable")
    if capability.reason not in receipt.blockers:
        raise ValueError("queued media blocker differs from capability reason")

    review_request = queued.review_request
    if review_request is None:
        if receipt.assets or receipt.review_requests or receipt.reviews:
            raise ValueError(
                "generation-stage queue retained post-generation history"
            )
        if (
            capability.request_sha256
            != receipt.generation_request.request_sha256
        ):
            raise ValueError(
                "queued generation capability changed request identity"
            )
        return

    if capability.capability != "vision_review":
        raise ValueError("queued visual request changed capability")
    if (
        not receipt.review_requests
        or review_request != receipt.review_requests[-1]
        or capability.request_sha256 != review_request.request_sha256
    ):
        raise ValueError(
            "queued visual capability is not bound to the exact pending review"
        )
    if (
        receipt.generation_result is None
        or receipt.generation_result.status != "completed"
        or not receipt.assets
    ):
        raise ValueError(
            "queued visual review lacks completed generated provenance"
        )
    matching_reviews = tuple(
        review
        for review in receipt.reviews
        if review.model_route.request_sha256
        == review_request.request_sha256
    )
    if len(matching_reviews) != 1 or matching_reviews[0].status != "unavailable":
        raise ValueError(
            "queued visual request lacks its exact unavailable result"
        )


def validate_generated_media_receipt(receipt: Any) -> None:
    _validate_call_ledger(receipt)
    _validate_estimate_ledger(receipt)
    _validate_generated_call_history(receipt)
    _validate_generated_intent_assets(receipt)
    _validate_generated_reviews(receipt)
    _validate_terminal_budget_event(receipt)
    _validate_budget_truth(receipt)
    _validate_capability_truth(receipt)
    if receipt.status == "selected":
        _validate_selected_generated_receipt(receipt)
    else:
        if receipt.selection is not None:
            raise ValueError("non-selected media receipt cannot contain a selection")
    if receipt.status == "queued_capability_unavailable":
        _validate_queued_generated_receipt(receipt)
    elif receipt.queued_request is not None:
        raise ValueError("only unavailable media may be queued")


def assert_artifact_receipt_publishable(receipt: Any) -> Any:
    from getinfo.multimodal.models import ArtifactReviewReceipt

    validated = strict_revalidate(receipt, ArtifactReviewReceipt)
    if validated.status != "completed_validated":
        raise ValueError("artifact receipt is not completed_validated")
    validate_artifact_review_receipt(validated)
    _validate_publishable_artifact(validated)
    for candidate in validated.candidates:
        if candidate.artifact_type in {"report", "graph"}:
            assert_trusted_screenshot_derivation(candidate, force=True)
    return validated


def assert_generated_media_receipt_publishable(receipt: Any) -> Any:
    from getinfo.multimodal.models import GeneratedMediaReceipt

    validated = strict_revalidate(receipt, GeneratedMediaReceipt)
    if validated.status != "selected":
        raise ValueError("generated media receipt is not selected")
    validate_generated_media_receipt(validated)
    _validate_selected_generated_receipt(validated)
    return validated


__all__ = [
    "assert_artifact_receipt_publishable",
    "assert_generated_media_receipt_publishable",
    "validate_artifact_review_receipt",
    "validate_generated_media_receipt",
]
