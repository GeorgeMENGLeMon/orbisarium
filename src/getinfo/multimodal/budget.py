from __future__ import annotations

from collections.abc import Callable

from getinfo.multimodal.models import ModelCallEstimate, ReviewPolicy


class BudgetLedger:
    """Single authority for model-call, cost, and wall-time budgets."""

    def __init__(
        self,
        policy: ReviewPolicy,
        clock: Callable[[], float],
    ) -> None:
        self.policy = policy
        self.clock = clock
        self._last_clock_value = float(clock())
        self.started = self._last_clock_value
        self.last_elapsed = 0.0
        self.model_calls = 0
        self.cost_usd = 0.0

    def elapsed(self) -> float:
        try:
            self._last_clock_value = float(self.clock())
        except StopIteration:
            pass
        self.last_elapsed = max(
            0.0,
            self._last_clock_value - self.started,
        )
        return self.last_elapsed

    def wall_blocker(self) -> str | None:
        if self.elapsed() > self.policy.max_wall_time_seconds:
            return "wall_time_budget_exhausted"
        return None

    def before_estimate(self) -> str | None:
        blocker = self.wall_blocker()
        if blocker is not None:
            return blocker
        if self.model_calls >= self.policy.max_model_calls:
            return "model_call_budget_exhausted"
        return None

    def after_estimate(self, estimate: ModelCallEstimate) -> str | None:
        blocker = self.wall_blocker()
        if blocker is not None:
            return blocker
        if self.cost_usd + estimate.estimated_cost_usd > self.policy.max_cost_usd:
            return "model_cost_budget_exhausted"
        return None

    def before_call(self) -> str | None:
        blocker = self.wall_blocker()
        if blocker is not None:
            return blocker
        if self.model_calls >= self.policy.max_model_calls:
            return "model_call_budget_exhausted"
        return None

    def record_call(self, cost_usd: float) -> str | None:
        self.model_calls += 1
        self.cost_usd += max(0.0, float(cost_usd))
        return self.exhaustion_blocker()

    def exhaustion_blocker(
        self,
        *,
        elapsed: float | None = None,
    ) -> str | None:
        if self.model_calls > self.policy.max_model_calls:
            return "model_call_budget_exhausted"
        if self.cost_usd > self.policy.max_cost_usd:
            return "model_cost_budget_exhausted"
        current_elapsed = self.elapsed() if elapsed is None else float(elapsed)
        if current_elapsed > self.policy.max_wall_time_seconds:
            return "wall_time_budget_exhausted"
        return None

    def before_selection(self) -> str | None:
        return self.wall_blocker()

    @property
    def remaining_model_calls(self) -> int:
        return max(0, self.policy.max_model_calls - self.model_calls)

    @property
    def remaining_cost_usd(self) -> float:
        return max(0.0, self.policy.max_cost_usd - self.cost_usd)

    @property
    def remaining_wall_time_seconds(self) -> float:
        return max(0.0, self.policy.max_wall_time_seconds - self.elapsed())


__all__ = ["BudgetLedger"]
