from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Literal

from getinfo.experiments.models import (
    ExperimentRun,
    MetricComparison,
    MetricSpec,
)


FalsificationResult = Literal["falsified", "not_falsified", "inconclusive"]
ComparisonField = Literal["improvement", "candidate_statistic", "failure_kind"]
ComparisonOperator = Literal["lt", "lte", "gt", "gte", "matches"]

_NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)"
_IMPROVEMENT_PATTERN = re.compile(
    rf"(?:candidate\s+(?:(?P<metric>[a-z0-9_.-]+)\s+)?)?"
    rf"(?:improvement|delta)\s+(?:is\s+)?"
    rf"(?P<operator>below|less\s+than|at\s+most|no\s+more\s+than|"
    rf"above|greater\s+than|at\s+least)\s+(?P<threshold>{_NUMBER})",
    re.IGNORECASE,
)
_CANDIDATE_PATTERN = re.compile(
    rf"candidate\s+(?P<metric>[a-z0-9_.-]+)\s+"
    rf"(?P<operator>remains\s+below|is\s+below|falls\s+below|"
    rf"fails\s+to\s+exceed|does\s+not\s+exceed|is\s+at\s+most|"
    rf"exceeds|is\s+above|is\s+at\s+least)\s+(?P<threshold>{_NUMBER})",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CompiledFalsificationRule:
    source: str
    field: ComparisonField
    operator: ComparisonOperator
    metric_name: str | None = None
    threshold: float | None = None
    failure_kinds: tuple[str, ...] = ()


def _metric_name(
    raw_name: str | None,
    metrics: tuple[MetricSpec, ...],
) -> str | None:
    if raw_name:
        matches = [
            metric.name
            for metric in metrics
            if metric.name.casefold() == raw_name.casefold()
        ]
        return matches[0] if len(matches) == 1 else None
    promotion = [metric.name for metric in metrics if metric.role == "promotion"]
    if len(promotion) == 1:
        return promotion[0]
    return metrics[0].name if len(metrics) == 1 else None


def _operator(value: str) -> ComparisonOperator:
    normalized = " ".join(value.casefold().split())
    if normalized in {"below", "less than", "remains below", "is below", "falls below"}:
        return "lt"
    if normalized in {
        "at most",
        "no more than",
        "fails to exceed",
        "does not exceed",
        "is at most",
    }:
        return "lte"
    if normalized in {"above", "greater than", "exceeds", "is above"}:
        return "gt"
    return "gte"


def compile_falsification_rule(
    source: str,
    metrics: tuple[MetricSpec, ...] | list[MetricSpec],
) -> CompiledFalsificationRule | None:
    rule = str(source or "").strip()
    typed_metrics = tuple(metrics)
    if not rule or not typed_metrics:
        return None
    normalized = " ".join(rule.casefold().split())
    if (
        "falsif" in normalized
        and ("undeclared file" in normalized or "network connection" in normalized)
    ):
        return CompiledFalsificationRule(
            source=rule,
            field="failure_kind",
            operator="matches",
            failure_kinds=("sandbox_violation",),
        )
    match = _IMPROVEMENT_PATTERN.search(normalized)
    if match is not None:
        metric_name = _metric_name(match.group("metric"), typed_metrics)
        threshold = float(match.group("threshold"))
        if metric_name is None or not math.isfinite(threshold):
            return None
        return CompiledFalsificationRule(
            source=rule,
            field="improvement",
            operator=_operator(match.group("operator")),
            metric_name=metric_name,
            threshold=threshold,
        )
    match = _CANDIDATE_PATTERN.search(normalized)
    if match is None:
        return None
    metric_name = _metric_name(match.group("metric"), typed_metrics)
    threshold = float(match.group("threshold"))
    if metric_name is None or not math.isfinite(threshold):
        return None
    return CompiledFalsificationRule(
        source=rule,
        field="candidate_statistic",
        operator=_operator(match.group("operator")),
        metric_name=metric_name,
        threshold=threshold,
    )


def _compare(value: float, operator: ComparisonOperator, threshold: float) -> bool:
    if operator == "lt":
        return value < threshold
    if operator == "lte":
        return value <= threshold
    if operator == "gt":
        return value > threshold
    if operator == "gte":
        return value >= threshold
    raise ValueError("matches is only valid for failure-kind falsification")


def evaluate_falsification_rule(
    rule: CompiledFalsificationRule | None,
    run: ExperimentRun,
    comparisons: tuple[MetricComparison, ...],
) -> FalsificationResult:
    if rule is None:
        return "inconclusive"
    if rule.field == "failure_kind":
        if run.failure is not None:
            return (
                "falsified"
                if run.failure.kind in rule.failure_kinds
                else "inconclusive"
            )
        return "not_falsified" if run.status == "measured" else "inconclusive"
    comparison = next(
        (
            item
            for item in comparisons
            if item.metric_name == rule.metric_name
        ),
        None,
    )
    if comparison is None or rule.threshold is None:
        return "inconclusive"
    value = (
        comparison.improvement
        if rule.field == "improvement"
        else comparison.candidate_statistic
    )
    return (
        "falsified"
        if _compare(value, rule.operator, rule.threshold)
        else "not_falsified"
    )
