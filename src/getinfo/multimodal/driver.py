from __future__ import annotations

import time
from collections.abc import Callable
from typing import Literal, Protocol, TypeAlias

from getinfo.multimodal.budget import BudgetLedger
from getinfo.multimodal.clock_authority import (
    _begin_run_observation,
    _GovernedTerminalOutcome,
    _issue_terminal_event,
    _observe_call_record,
    _observe_estimate_record,
    _observe_terminal_clock,
    _OpaqueRunObservation,
    _read_run_clock,
)
from getinfo.multimodal.models import (
    ArtifactCandidate,
    CapabilityReceipt,
    CriticRequest,
    CriticReview,
    GeneratedMediaAsset,
    GeneratedMediaIntent,
    GeneratedMediaReceipt,
    GeneratedMediaSelection,
    MediaCapabilities,
    MediaGenerationRequest,
    MediaGenerationResult,
    ModelCallEstimate,
    ModelCallEstimateRecord,
    ModelCallRecord,
    ModelRoute,
    QueuedMediaRequest,
    ReviewContextBinding,
    ReviewPolicy,
    RevisionRequest,
    RevisionResult,
)
from getinfo.multimodal.validation import (
    generated_media_quality_blocker,
    strict_revalidate,
    validate_generated_critic_exchange,
    validate_generated_result_exchange,
)


ModelRequest: TypeAlias = CriticRequest | RevisionRequest | MediaGenerationRequest
GenerationResult: TypeAlias = RevisionResult | MediaGenerationResult


class MediaModelDriver(Protocol):
    """Injected provider boundary; implementations may be local, remote, or fixtures."""

    def capabilities(self) -> MediaCapabilities: ...

    def estimate(self, request: ModelRequest) -> ModelCallEstimate: ...

    def review(self, request: CriticRequest) -> CriticReview: ...

    def generate(
        self,
        request: RevisionRequest | MediaGenerationRequest,
    ) -> GenerationResult: ...


class _GeneratedTrace:
    def __init__(
        self,
        *,
        intent: GeneratedMediaIntent,
        context: ReviewContextBinding,
        policy: ReviewPolicy,
        budget: BudgetLedger,
        generation_request: MediaGenerationRequest,
        clock_observation: _OpaqueRunObservation,
    ) -> None:
        self.intent = intent
        self.context = context
        self.policy = policy
        self.budget = budget
        self.generation_request = generation_request
        self.clock_observation = clock_observation
        self.generation_result: MediaGenerationResult | None = None
        self.assets: tuple[GeneratedMediaAsset, ...] = ()
        self.review_requests: list[CriticRequest] = []
        self.reviews: list[CriticReview] = []
        self.capability_receipts: list[CapabilityReceipt] = []
        self.estimate_records: list[ModelCallEstimateRecord] = []
        self.call_records: list[ModelCallRecord] = []

    def record_call(
        self,
        *,
        operation: Literal["image_generation", "visual_critic"],
        request_sha256: str,
        status: Literal["completed", "unavailable", "failed", "malformed"],
        cost_usd: float,
        route: ModelRoute | None,
        result_sha256: str | None,
        failure_reason: str | None,
    ) -> None:
        record = ModelCallRecord(
            sequence=len(self.call_records),
            operation=operation,
            request_sha256=request_sha256,
            status=status,
            cost_usd=cost_usd,
            elapsed_after_seconds=self.budget.last_elapsed,
            model_route_sha256=(
                route.route_sha256 if route is not None else None
            ),
            result_sha256=result_sha256,
            failure_reason=failure_reason,
        )
        self.call_records.append(record)
        _observe_call_record(self.clock_observation, record)

    def record_estimate(
        self,
        *,
        operation: Literal["image_generation", "visual_critic"],
        request_sha256: str,
        estimate: ModelCallEstimate,
    ) -> None:
        record = ModelCallEstimateRecord(
            sequence=len(self.estimate_records),
            operation=operation,
            request_sha256=request_sha256,
            estimated_cost_usd=estimate.estimated_cost_usd,
            model_calls_before=self.budget.model_calls,
            cost_before_usd=self.budget.cost_usd,
            elapsed_after_seconds=self.budget.last_elapsed,
        )
        self.estimate_records.append(record)
        _observe_estimate_record(self.clock_observation, record)

    def budget_request_sha256(self) -> str:
        called = {item.request_sha256 for item in self.call_records}
        pending = tuple(
            request.request_sha256
            for request in (
                self.generation_request,
                *self.review_requests,
            )
            if request.request_sha256 not in called
        )
        if pending:
            return pending[-1]
        if self.call_records:
            return self.call_records[-1].request_sha256
        return self.generation_request.request_sha256

    def capability(
        self,
        *,
        capability: str,
        status: str,
        reason: str,
        request_sha256: str | None = None,
        selection_sha256: str | None = None,
    ) -> CapabilityReceipt:
        receipt = CapabilityReceipt(
            capability=capability,
            status=status,
            reason=reason,
            request_sha256=request_sha256,
            selection_sha256=selection_sha256,
        )
        self.capability_receipts.append(receipt)
        return receipt

    def finish(
        self,
        status: str,
        *,
        blockers: tuple[str, ...],
        selection: GeneratedMediaSelection | None = None,
        queued_request: QueuedMediaRequest | None = None,
        terminal_request_sha256: str | None = None,
    ) -> GeneratedMediaReceipt:
        elapsed = _observe_terminal_clock(
            self.clock_observation
        )
        event_request_sha256 = (
            terminal_request_sha256 or self.budget_request_sha256()
        )
        final_status = status
        final_selection = selection
        final_queued_request = queued_request
        final_blockers = tuple(dict.fromkeys(blockers))
        budget_blocker = self.budget.exhaustion_blocker(elapsed=elapsed)
        if budget_blocker is not None:
            final_status = "blocked_budget"
            final_selection = None
            final_queued_request = None
            final_blockers = tuple(
                dict.fromkeys(
                    (budget_blocker, *final_blockers)
                )
            )
            if not any(
                item.status == "exhausted"
                and item.reason == budget_blocker
                and item.request_sha256
                == (None if selection is not None else event_request_sha256)
                and item.selection_sha256
                == (
                    selection.selection_sha256
                    if selection is not None
                    else None
                )
                for item in self.capability_receipts
            ):
                self.capability(
                    capability=(
                        "wall_time_budget"
                        if budget_blocker == "wall_time_budget_exhausted"
                        else "model_budget"
                    ),
                    status="exhausted",
                    reason=budget_blocker,
                    request_sha256=(
                        None
                        if selection is not None
                        else event_request_sha256
                    ),
                    selection_sha256=(
                        selection.selection_sha256
                        if selection is not None
                        else None
                    ),
                )
        event_phase: Literal["request", "selection", "finalization"]
        if selection is not None:
            event_phase = "selection"
        elif final_status in {
            "blocked_budget",
            "queued_capability_unavailable",
        }:
            event_phase = "request"
        else:
            event_phase = "finalization"
        event_request_sha256 = (
            None if event_phase == "selection" else event_request_sha256
        )
        event_selection_sha256 = (
            selection.selection_sha256
            if event_phase == "selection" and selection is not None
            else None
        )
        terminal_event = _issue_terminal_event(
            self.clock_observation,
            _GovernedTerminalOutcome(
                status=final_status,
                blockers=final_blockers,
                request_sha256=event_request_sha256,
                selection_sha256=(
                    final_selection.selection_sha256
                    if final_selection is not None
                    else None
                ),
                attempted_selection_sha256=event_selection_sha256,
                queued_request_sha256=(
                    final_queued_request.queue_sha256
                    if final_queued_request is not None
                    else None
                ),
                capability_receipt_sha256s=tuple(
                    item.capability_receipt_sha256
                    for item in self.capability_receipts
                ),
            ),
        )
        return GeneratedMediaReceipt(
            intent=self.intent,
            intent_sha256=self.intent.intent_sha256,
            context_binding_sha256=self.context.binding_sha256,
            policy=self.policy,
            status=final_status,
            generation_request=self.generation_request,
            generation_result=self.generation_result,
            assets=self.assets,
            review_requests=tuple(self.review_requests),
            reviews=tuple(self.reviews),
            selection=final_selection,
            queued_request=final_queued_request,
            capability_receipts=tuple(self.capability_receipts),
            estimate_records=tuple(self.estimate_records),
            call_records=tuple(self.call_records),
            terminal_budget_event=terminal_event,
            model_calls=self.budget.model_calls,
            cost_usd=self.budget.cost_usd,
            wall_time_seconds=elapsed,
            blockers=final_blockers,
        )


class GeneratedMediaCoordinator:
    def __init__(
        self,
        driver: MediaModelDriver,
        *,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._driver = driver
        self._clock = clock or time.monotonic

    def run(
        self,
        intent: GeneratedMediaIntent,
        *,
        context: ReviewContextBinding,
        policy: ReviewPolicy,
    ) -> GeneratedMediaReceipt:
        self._validate_inputs(intent, context)
        clock_observation = _begin_run_observation(self._clock)
        budget = BudgetLedger(
            policy,
            lambda: _read_run_clock(clock_observation),
        )
        generation_request = MediaGenerationRequest(
            intent=intent,
            context=context,
            remaining_model_calls=budget.remaining_model_calls,
            remaining_cost_usd=budget.remaining_cost_usd,
            remaining_wall_time_seconds=budget.remaining_wall_time_seconds,
        )
        trace = _GeneratedTrace(
            intent=intent,
            context=context,
            policy=policy,
            budget=budget,
            generation_request=generation_request,
            clock_observation=clock_observation,
        )

        capability_terminal = self._require_capabilities(trace)
        if capability_terminal is not None:
            return capability_terminal
        generation_terminal = self._generate_assets(trace)
        if generation_terminal is not None:
            return generation_terminal
        review_terminal = self._review_assets(trace)
        if review_terminal is not None:
            return review_terminal
        return self._select_asset(trace)

    def _require_capabilities(
        self,
        trace: _GeneratedTrace,
    ) -> GeneratedMediaReceipt | None:
        capabilities, failure = self._safe_capabilities(trace.budget)
        if failure is not None:
            if failure == "wall_time_budget_exhausted":
                return self._blocked_budget(
                    trace,
                    failure,
                    trace.generation_request.request_sha256,
                )
            trace.capability(
                capability="provider_runtime",
                status="failed",
                reason=failure,
            )
            return trace.finish("failed_provider", blockers=(failure,))
        assert capabilities is not None
        if not capabilities.image_generation:
            return self._queue_unavailable(
                trace,
                reason=self._capability_reason(
                    capabilities,
                    token="image",
                    default="image_generation_unavailable",
                ),
                capability="image_generation",
            )
        if not capabilities.vision_review:
            return self._queue_unavailable(
                trace,
                reason=self._capability_reason(
                    capabilities,
                    token="vision",
                    default="vision_review_unavailable",
                ),
                capability="vision_review",
            )
        return None

    def _generate_assets(
        self,
        trace: _GeneratedTrace,
    ) -> GeneratedMediaReceipt | None:
        request = trace.generation_request
        blocker, failure = self._prepare_call(
            request,
            trace=trace,
            operation="image_generation",
        )
        if blocker is not None:
            return self._blocked_budget(trace, blocker, request.request_sha256)
        if failure is not None:
            trace.capability(
                capability="image_generation",
                status="failed",
                reason=failure,
                request_sha256=request.request_sha256,
            )
            return trace.finish("failed_provider", blockers=(failure,))

        terminal = self._execute_generation(trace)
        if terminal is not None:
            return terminal
        result = trace.generation_result
        assert result is not None
        if result.status == "unavailable":
            return self._queue_unavailable(
                trace,
                reason=result.unavailable_reason or "image_generation_unavailable",
                capability="image_generation",
            )
        if result.status == "failed":
            reason = result.unavailable_reason or "image_generation_failed"
            trace.capability(
                capability="image_generation",
                status="failed",
                reason=reason,
                request_sha256=request.request_sha256,
            )
            return trace.finish("failed_provider", blockers=(reason,))
        validation_blocker = self._validate_generation_result(trace, result)
        if validation_blocker is not None:
            return trace.finish(
                "failed_quality_gate",
                blockers=(validation_blocker,),
            )
        return None

    def _review_assets(
        self,
        trace: _GeneratedTrace,
    ) -> GeneratedMediaReceipt | None:
        for asset in trace.assets:
            request = self._review_request(
                intent=trace.intent,
                asset=asset,
                context=trace.context,
                policy=trace.policy,
                budget=trace.budget,
            )
            trace.review_requests.append(request)
            blocker, failure = self._prepare_call(
                request,
                trace=trace,
                operation="visual_critic",
            )
            if blocker is not None:
                return self._blocked_budget(
                    trace,
                    blocker,
                    request.request_sha256,
                )
            if failure is not None:
                trace.capability(
                    capability="vision_review",
                    status="failed",
                    reason=failure,
                    request_sha256=request.request_sha256,
                )
                return trace.finish("failed_provider", blockers=(failure,))
            terminal = self._execute_visual_review(trace, request)
            if terminal is not None:
                return terminal
        return None

    def _select_asset(
        self,
        trace: _GeneratedTrace,
    ) -> GeneratedMediaReceipt:
        reviews_by_request = {
            review.model_route.request_sha256: review
            for review in trace.reviews
        }
        passing = []
        for request in trace.review_requests:
            review = reviews_by_request.get(request.request_sha256)
            if review is not None and self._review_is_valid_pass(
                review,
                request,
                trace.context,
                trace.policy,
            ):
                passing.append(request.candidate.candidate_id)
        if not passing:
            return trace.finish(
                "failed_quality_gate",
                blockers=("no_generated_candidate_passed_visual_review",),
            )
        selected_id = passing[0]
        selection = GeneratedMediaSelection(
            intent_sha256=trace.intent.intent_sha256,
            selected_asset_id=selected_id,
            rejected_asset_ids=tuple(
                asset.asset_id
                for asset in trace.assets
                if asset.asset_id != selected_id
            ),
            review_sha256s=tuple(
                review.review_sha256 for review in trace.reviews
            ),
        )
        return trace.finish("selected", blockers=(), selection=selection)

    @staticmethod
    def _validate_inputs(
        intent: GeneratedMediaIntent,
        context: ReviewContextBinding,
    ) -> None:
        intent.verify_integrity()
        context.verify_integrity()
        if intent.artifact_id != context.artifact_id:
            raise ValueError("generated media intent belongs to another artifact")
        if intent.context_binding_sha256 != context.binding_sha256:
            raise ValueError("generated media intent has a stale review binding")
        if not set(intent.input_evidence_ids).issubset(context.evidence_ids):
            raise ValueError("generated media intent cites evidence outside the context")

    def _safe_capabilities(
        self,
        budget: BudgetLedger,
    ) -> tuple[MediaCapabilities | None, str | None]:
        if budget.wall_blocker() is not None:
            return None, "wall_time_budget_exhausted"
        try:
            raw = self._driver.capabilities()
        except Exception as exc:
            return None, f"driver_capabilities_failed:{type(exc).__name__}"
        if budget.wall_blocker() is not None:
            return None, "wall_time_budget_exhausted"
        try:
            capabilities = strict_revalidate(raw, MediaCapabilities)
        except (TypeError, ValueError):
            return None, "driver_capabilities_malformed"
        return capabilities, None

    def _prepare_call(
        self,
        request: ModelRequest,
        *,
        trace: _GeneratedTrace,
        operation: Literal["image_generation", "visual_critic"],
    ) -> tuple[str | None, str | None]:
        budget = trace.budget
        blocker = budget.before_estimate()
        if blocker is not None:
            return blocker, None
        try:
            raw_estimate = self._driver.estimate(request)
        except Exception as exc:
            return None, f"driver_estimate_failed:{type(exc).__name__}"
        try:
            estimate = strict_revalidate(raw_estimate, ModelCallEstimate)
        except (TypeError, ValueError):
            return None, "driver_estimate_malformed"
        blocker = budget.after_estimate(estimate)
        trace.record_estimate(
            operation=operation,
            request_sha256=request.request_sha256,
            estimate=estimate,
        )
        if blocker is not None:
            return blocker, None
        return budget.before_call(), None

    def _execute_generation(
        self,
        trace: _GeneratedTrace,
    ) -> GeneratedMediaReceipt | None:
        request = trace.generation_request
        try:
            raw = self._driver.generate(request)
        except Exception as exc:
            post_blocker = trace.budget.record_call(0.0)
            reason = f"driver_generation_failed:{type(exc).__name__}"
            trace.record_call(
                operation="image_generation",
                request_sha256=request.request_sha256,
                status="failed",
                cost_usd=0.0,
                route=None,
                result_sha256=None,
                failure_reason=reason,
            )
            return self._provider_failure(
                trace,
                capability="image_generation",
                reason=reason,
                request_sha256=request.request_sha256,
                budget_blocker=post_blocker,
            )
        try:
            result = strict_revalidate(raw, MediaGenerationResult)
        except (TypeError, ValueError):
            post_blocker = trace.budget.record_call(0.0)
            reason = "driver_generation_malformed"
            trace.record_call(
                operation="image_generation",
                request_sha256=request.request_sha256,
                status="malformed",
                cost_usd=0.0,
                route=None,
                result_sha256=None,
                failure_reason=reason,
            )
            return self._provider_failure(
                trace,
                capability="image_generation",
                reason=reason,
                request_sha256=request.request_sha256,
                budget_blocker=post_blocker,
            )
        try:
            validate_generated_result_exchange(
                request=request,
                result=result,
                intent=trace.intent,
                context=trace.context,
                allow_quality_mismatch=True,
            )
        except (TypeError, ValueError):
            post_blocker = trace.budget.record_call(result.cost_usd)
            reason = "driver_generation_contract_invalid"
            trace.record_call(
                operation="image_generation",
                request_sha256=request.request_sha256,
                status="malformed",
                cost_usd=result.cost_usd,
                route=None,
                result_sha256=None,
                failure_reason=reason,
            )
            return self._provider_failure(
                trace,
                capability="image_generation",
                reason=reason,
                request_sha256=request.request_sha256,
                budget_blocker=post_blocker,
            )
        trace.generation_result = result
        trace.assets = result.assets
        post_blocker = trace.budget.record_call(result.cost_usd)
        trace.record_call(
            operation="image_generation",
            request_sha256=request.request_sha256,
            status=result.status,
            cost_usd=result.cost_usd,
            route=result.model_route,
            result_sha256=result.result_sha256,
            failure_reason=(
                result.unavailable_reason
                if result.status != "completed"
                else None
            ),
        )
        if post_blocker is not None:
            return self._blocked_budget(
                trace,
                post_blocker,
                request.request_sha256,
            )
        return None

    def _execute_visual_review(
        self,
        trace: _GeneratedTrace,
        request: CriticRequest,
    ) -> GeneratedMediaReceipt | None:
        try:
            raw = self._driver.review(request)
        except Exception as exc:
            post_blocker = trace.budget.record_call(0.0)
            reason = f"driver_review_failed:{type(exc).__name__}"
            trace.record_call(
                operation="visual_critic",
                request_sha256=request.request_sha256,
                status="failed",
                cost_usd=0.0,
                route=None,
                result_sha256=None,
                failure_reason=reason,
            )
            return self._provider_failure(
                trace,
                capability="vision_review",
                reason=reason,
                request_sha256=request.request_sha256,
                budget_blocker=post_blocker,
            )
        try:
            review = strict_revalidate(raw, CriticReview)
        except (TypeError, ValueError):
            post_blocker = trace.budget.record_call(0.0)
            reason = "driver_review_malformed"
            trace.record_call(
                operation="visual_critic",
                request_sha256=request.request_sha256,
                status="malformed",
                cost_usd=0.0,
                route=None,
                result_sha256=None,
                failure_reason=reason,
            )
            return self._provider_failure(
                trace,
                capability="vision_review",
                reason=reason,
                request_sha256=request.request_sha256,
                budget_blocker=post_blocker,
            )
        try:
            validate_generated_critic_exchange(
                request=request,
                review=review,
                intent=trace.intent,
                context=trace.context,
                policy=trace.policy,
            )
        except (TypeError, ValueError):
            post_blocker = trace.budget.record_call(review.cost_usd)
            reason = "driver_review_contract_invalid"
            trace.record_call(
                operation="visual_critic",
                request_sha256=request.request_sha256,
                status="malformed",
                cost_usd=review.cost_usd,
                route=None,
                result_sha256=None,
                failure_reason=reason,
            )
            return self._provider_failure(
                trace,
                capability="vision_review",
                reason=reason,
                request_sha256=request.request_sha256,
                budget_blocker=post_blocker,
            )
        post_blocker = trace.budget.record_call(review.cost_usd)
        call_status = (
            "unavailable"
            if review.status == "unavailable"
            else "malformed"
            if review.status == "invalid"
            else "completed"
        )
        unavailable_reason = (
            (review.unavailable_reason or "").strip()
            or "vision_review_unavailable"
        )
        if review.status != "invalid":
            trace.reviews.append(review)
        trace.record_call(
            operation="visual_critic",
            request_sha256=request.request_sha256,
            status=call_status,
            cost_usd=review.cost_usd,
            route=(
                review.model_route
                if review.status != "invalid"
                else None
            ),
            result_sha256=(
                review.review_sha256
                if review.status != "invalid"
                else None
            ),
            failure_reason=(
                unavailable_reason
                if review.status == "unavailable"
                else "critic_status_invalid"
                if review.status == "invalid"
                else None
            ),
        )
        if post_blocker is not None:
            return self._blocked_budget(
                trace,
                post_blocker,
                request.request_sha256,
            )
        if review.status == "unavailable":
            return self._queue_unavailable(
                trace,
                reason=unavailable_reason,
                capability="vision_review",
                review_request=request,
            )
        if review.status == "invalid":
            reason = "driver_visual_critic_invalid"
            trace.capability(
                capability="vision_review",
                status="failed",
                reason=reason,
                request_sha256=request.request_sha256,
            )
            return trace.finish("failed_provider", blockers=(reason,))
        return None

    @staticmethod
    def _review_request(
        *,
        intent: GeneratedMediaIntent,
        asset: GeneratedMediaAsset,
        context: ReviewContextBinding,
        policy: ReviewPolicy,
        budget: BudgetLedger,
    ) -> CriticRequest:
        candidate = ArtifactCandidate(
            candidate_id=asset.asset_id,
            artifact_id=context.artifact_id,
            artifact_type="generated_image",
            media_type=asset.media_type,
            content=asset.content_base64,
            content_encoding="base64",
            content_sha256=asset.content_sha256,
            context_binding_sha256=context.binding_sha256,
            evidence_ids=asset.input_evidence_ids,
        )
        return CriticRequest(
            stage="visual_critic",
            candidate=candidate,
            context=context,
            rubric=policy.generated_image_rubric,
            remaining_model_calls=budget.remaining_model_calls,
            remaining_cost_usd=budget.remaining_cost_usd,
            remaining_wall_time_seconds=budget.remaining_wall_time_seconds,
            generated_media_intent=intent,
            generated_media_asset=asset,
        )

    @staticmethod
    def _validate_generation_result(
        trace: _GeneratedTrace,
        result: MediaGenerationResult,
    ) -> str | None:
        request = trace.generation_request
        intent = trace.intent
        try:
            validate_generated_result_exchange(
                request=request,
                result=result,
                intent=intent,
                context=trace.context,
                allow_quality_mismatch=True,
            )
        except ValueError as exc:
            return f"generated_media_provenance_invalid:{exc}"
        return generated_media_quality_blocker(intent, result.assets)

    @staticmethod
    def _review_is_valid_pass(
        review: CriticReview,
        request: CriticRequest,
        context: ReviewContextBinding,
        policy: ReviewPolicy,
    ) -> bool:
        try:
            validate_generated_critic_exchange(
                request=request,
                review=review,
                intent=request.generated_media_intent,
                context=context,
                policy=policy,
            )
        except (TypeError, ValueError):
            return False
        return (
            review.status == "pass"
            and review.stage == "visual_critic"
            and review.candidate_sha256
            == request.candidate.candidate_sha256
            and review.context_binding_sha256 == context.binding_sha256
            and review.screenshot_sha256 is None
            and review.model_route.request_sha256 == request.request_sha256
            and not review.findings
        )

    @staticmethod
    def _capability_reason(
        capabilities: MediaCapabilities,
        *,
        token: str,
        default: str,
    ) -> str:
        return next(
            (
                item
                for item in capabilities.unavailable_reasons
                if token in item
            ),
            default,
        )

    @staticmethod
    def _queue_unavailable(
        trace: _GeneratedTrace,
        *,
        reason: str,
        capability: str,
        review_request: CriticRequest | None = None,
    ) -> GeneratedMediaReceipt:
        pending_request_sha256 = (
            review_request.request_sha256
            if review_request is not None
            else trace.generation_request.request_sha256
        )
        capability_receipt = trace.capability(
            capability=capability,
            status="unavailable",
            reason=reason,
            request_sha256=pending_request_sha256,
        )
        queued = QueuedMediaRequest(
            generation_request=trace.generation_request,
            review_request=review_request,
            capability_receipt=capability_receipt,
        )
        return trace.finish(
            "queued_capability_unavailable",
            blockers=(reason,),
            queued_request=queued,
            terminal_request_sha256=pending_request_sha256,
        )

    @staticmethod
    def _provider_failure(
        trace: _GeneratedTrace,
        *,
        capability: str,
        reason: str,
        request_sha256: str,
        budget_blocker: str | None,
    ) -> GeneratedMediaReceipt:
        trace.capability(
            capability=capability,
            status="failed",
            reason=reason,
            request_sha256=request_sha256,
        )
        if budget_blocker is not None:
            return GeneratedMediaCoordinator._blocked_budget(
                trace,
                budget_blocker,
                request_sha256,
                secondary_blockers=(reason,),
            )
        return trace.finish("failed_provider", blockers=(reason,))

    @staticmethod
    def _blocked_budget(
        trace: _GeneratedTrace,
        blocker: str,
        request_sha256: str,
        *,
        secondary_blockers: tuple[str, ...] = (),
    ) -> GeneratedMediaReceipt:
        trace.capability(
            capability=(
                "wall_time_budget"
                if blocker == "wall_time_budget_exhausted"
                else "model_budget"
            ),
            status="exhausted",
            reason=blocker,
            request_sha256=request_sha256,
        )
        return trace.finish(
            "blocked_budget",
            blockers=(blocker, *secondary_blockers),
            terminal_request_sha256=request_sha256,
        )


__all__ = ["GeneratedMediaCoordinator", "MediaModelDriver"]
