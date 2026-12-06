from __future__ import annotations

import datetime as dt
import hashlib
import math
from dataclasses import dataclass


_WINDOWS = {30, 90, 150}
_DIRECTIONS = {"accelerating", "steady", "decelerating", "mixed", "insufficient_coverage"}
WORLD_OBSERVATION_PROVENANCE = {
    "code_release",
    "code_repository",
    "company_filing",
    "developer_observation",
    "experiment_result",
    "government_record",
    "lab_announcement",
    "market_data",
    "measured_experiment",
    "official",
    "official_document",
    "official_release",
    "paper",
    "peer_reviewed_paper",
    "people_movement",
    "policy_record",
    "policy_release",
    "primary_paper",
    "primary_research",
    "repository",
    "resource_allocation",
    "world_observation",
}


def _required(value: str, name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{name} is required")
    return normalized


def _unique(values: object) -> tuple[str, ...]:
    if values in (None, ""):
        items: tuple[object, ...] = ()
    elif isinstance(values, (str, bytes)):
        items = (values,)
    else:
        try:
            items = tuple(values)  # type: ignore[arg-type]
        except TypeError:
            items = (values,)
    return tuple(sorted({str(value).strip() for value in items if str(value).strip()}))


def _aware(value: dt.datetime, name: str) -> dt.datetime:
    if not isinstance(value, dt.datetime) or value.tzinfo is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(dt.UTC)


def _score(value: float, name: str) -> float:
    normalized = float(value)
    if not math.isfinite(normalized) or not 0 <= normalized <= 1:
        raise ValueError(f"{name} must be between 0 and 1")
    return normalized


def _normalized_label(value: str, name: str) -> str:
    return "_".join(_required(value, name).lower().replace("-", " ").split())


def _digest(*values: object) -> str:
    payload = "\0".join(str(value) for value in values)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


@dataclass(frozen=True)
class TrajectoryObservation:
    dossier_id: str
    evidence_id: str
    source_id: str
    independence_group: str
    observed_at: dt.datetime
    signal_kind: str
    value: float
    provenance_kind: str
    unit: str = "count"

    def __post_init__(self) -> None:
        for value, name in (
            (self.dossier_id, "dossier_id"),
            (self.evidence_id, "evidence_id"),
            (self.source_id, "source_id"),
            (self.independence_group, "independence_group"),
            (self.signal_kind, "signal_kind"),
            (self.provenance_kind, "provenance_kind"),
        ):
            _required(value, name)
        if not math.isfinite(float(self.value)):
            raise ValueError("observation value must be finite")
        object.__setattr__(self, "observed_at", _aware(self.observed_at, "observed_at"))
        object.__setattr__(self, "signal_kind", _normalized_label(self.signal_kind, "signal_kind"))
        object.__setattr__(self, "unit", _normalized_label(self.unit, "unit"))
        object.__setattr__(self, "value", float(self.value))

    @property
    def is_world_observation(self) -> bool:
        return self.provenance_kind.strip().lower() in WORLD_OBSERVATION_PROVENANCE


@dataclass(frozen=True)
class CoverageReceipt:
    receipt_id: str
    window_days: int
    window_start: dt.datetime
    window_end: dt.datetime
    expected_source_groups: tuple[str, ...]
    observed_source_groups: tuple[str, ...]
    missing_intervals: tuple[tuple[dt.datetime, dt.datetime], ...]
    collection_status: str

    def __post_init__(self) -> None:
        _required(self.receipt_id, "receipt_id")
        if self.window_days not in _WINDOWS:
            raise ValueError("coverage window must be 30, 90, or 150 days")
        start = _aware(self.window_start, "window_start")
        end = _aware(self.window_end, "window_end")
        if start >= end:
            raise ValueError("coverage window_start must precede window_end")
        if end - start != dt.timedelta(days=self.window_days):
            raise ValueError(f"coverage interval must be exactly {self.window_days} days")
        if self.collection_status not in {"complete", "partial", "blocked", "unknown"}:
            raise ValueError("collection_status is invalid")
        expected = _unique(self.expected_source_groups)
        observed = _unique(self.observed_source_groups)
        if not expected:
            raise ValueError("coverage receipt requires expected source groups")
        intervals: list[tuple[dt.datetime, dt.datetime]] = []
        for raw_start, raw_end in self.missing_intervals:
            gap_start = _aware(raw_start, "missing interval start")
            gap_end = _aware(raw_end, "missing interval end")
            if gap_start >= gap_end:
                raise ValueError("missing interval start must precede end")
            if gap_start < start or gap_end > end:
                raise ValueError("missing intervals must remain inside the coverage window")
            intervals.append((gap_start, gap_end))
        intervals.sort()
        if any(previous[1] > current[0] for previous, current in zip(intervals, intervals[1:])):
            raise ValueError("coverage missing intervals cannot overlap")
        if self.collection_status == "complete" and intervals:
            raise ValueError("complete coverage cannot declare gaps")
        if self.collection_status == "complete" and not set(expected) <= set(observed):
            raise ValueError("complete coverage must observe every expected source group")
        object.__setattr__(self, "window_start", start)
        object.__setattr__(self, "window_end", end)
        object.__setattr__(self, "expected_source_groups", expected)
        object.__setattr__(self, "observed_source_groups", observed)
        object.__setattr__(self, "missing_intervals", tuple(intervals))

    @property
    def complete(self) -> bool:
        return (
            self.collection_status == "complete"
            and not self.missing_intervals
            and set(self.expected_source_groups) <= set(self.observed_source_groups)
        )

    @property
    def coverage_ratio(self) -> float:
        matched_groups = set(self.expected_source_groups) & set(self.observed_source_groups)
        source_ratio = len(matched_groups) / len(self.expected_source_groups)
        if self.collection_status == "blocked":
            return 0.0
        if self.collection_status == "unknown":
            return min(source_ratio, 0.25)
        if self.missing_intervals or self.collection_status == "partial":
            return min(source_ratio, 0.7)
        return source_ratio


@dataclass(frozen=True)
class TrajectoryNormalizationContract:
    contract_id: str
    input_series: tuple[tuple[str, str], ...]
    output_signal_kind: str
    output_unit: str
    method: str
    evidence_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        _required(self.contract_id, "contract_id")
        _required(self.method, "normalization method")
        normalized_series = tuple(
            sorted(
                {
                    (
                        _normalized_label(signal_kind, "input signal_kind"),
                        _normalized_label(unit, "input unit"),
                    )
                    for signal_kind, unit in self.input_series
                }
            )
        )
        if len(normalized_series) < 2:
            raise ValueError("normalization contract requires multiple input series")
        evidence_ids = _unique(self.evidence_ids)
        if not evidence_ids:
            raise ValueError("normalization contract requires evidence")
        object.__setattr__(self, "input_series", normalized_series)
        object.__setattr__(
            self,
            "output_signal_kind",
            _normalized_label(self.output_signal_kind, "output signal_kind"),
        )
        object.__setattr__(
            self,
            "output_unit",
            _normalized_label(self.output_unit, "output unit"),
        )
        object.__setattr__(self, "evidence_ids", evidence_ids)


@dataclass(frozen=True)
class ChangePoint:
    time: dt.datetime
    before_state: str
    after_state: str
    evidence_ids: tuple[str, ...]
    source_ids: tuple[str, ...]
    confidence: float
    detection_method: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "time", _aware(self.time, "change point time"))
        before = _required(self.before_state, "before_state")
        after = _required(self.after_state, "after_state")
        if before == after:
            raise ValueError("change point states must differ")
        evidence_ids = _unique(self.evidence_ids)
        source_ids = _unique(self.source_ids)
        if not evidence_ids or not source_ids:
            raise ValueError("change point requires evidence and source identities")
        _required(self.detection_method, "detection_method")
        object.__setattr__(self, "evidence_ids", evidence_ids)
        object.__setattr__(self, "source_ids", source_ids)
        object.__setattr__(self, "confidence", _score(self.confidence, "change point confidence"))


@dataclass(frozen=True)
class Trajectory:
    trajectory_id: str
    dossier_id: str
    window_days: int
    signal_kind: str
    unit: str
    normalization_contract_id: str | None
    direction: str
    change_points: tuple[ChangePoint, ...]
    velocity: float
    acceleration: float
    evidence_ids: tuple[str, ...]
    source_ids: tuple[str, ...]
    independence_groups: tuple[str, ...]
    uncertainty: float
    coverage: CoverageReceipt
    as_of: dt.datetime

    def __post_init__(self) -> None:
        _required(self.trajectory_id, "trajectory_id")
        _required(self.dossier_id, "dossier_id")
        if self.window_days not in _WINDOWS:
            raise ValueError("trajectory window must be 30, 90, or 150 days")
        if self.direction not in _DIRECTIONS:
            raise ValueError("trajectory direction is invalid")
        signal_kind = _normalized_label(self.signal_kind, "trajectory signal_kind")
        unit = _normalized_label(self.unit, "trajectory unit")
        normalization_contract_id = (
            _required(self.normalization_contract_id, "normalization_contract_id")
            if self.normalization_contract_id is not None
            else None
        )
        if self.direction == "decelerating" and not self.coverage.complete:
            raise ValueError("deceleration requires complete collection coverage")
        if self.coverage.window_days != self.window_days:
            raise ValueError("trajectory and coverage windows must match")
        as_of = _aware(self.as_of, "as_of")
        if (
            self.coverage.window_start != as_of - dt.timedelta(days=self.window_days)
            or self.coverage.window_end != as_of
        ):
            raise ValueError("trajectory coverage must match its exact interval")
        change_points = tuple(self.change_points)
        if any(not isinstance(item, ChangePoint) for item in change_points):
            raise TypeError("trajectory change points must be typed")
        evidence_ids = _unique(self.evidence_ids)
        source_ids = _unique(self.source_ids)
        groups = _unique(self.independence_groups)
        if len(evidence_ids) < 2 or len(source_ids) < 2 or len(groups) < 2:
            raise ValueError("trajectory requires multiple evidence and source identities")
        if groups != self.coverage.observed_source_groups:
            raise ValueError("trajectory groups must match coverage observations")
        change_evidence = {item for point in change_points for item in point.evidence_ids}
        if not change_evidence <= set(evidence_ids):
            raise ValueError("change point evidence must belong to the trajectory")
        if not math.isfinite(float(self.velocity)) or not math.isfinite(float(self.acceleration)):
            raise ValueError("trajectory velocity and acceleration must be finite")
        object.__setattr__(self, "change_points", change_points)
        object.__setattr__(self, "signal_kind", signal_kind)
        object.__setattr__(self, "unit", unit)
        object.__setattr__(
            self,
            "normalization_contract_id",
            normalization_contract_id,
        )
        object.__setattr__(self, "evidence_ids", evidence_ids)
        object.__setattr__(self, "source_ids", source_ids)
        object.__setattr__(self, "independence_groups", groups)
        object.__setattr__(self, "uncertainty", _score(self.uncertainty, "trajectory uncertainty"))
        object.__setattr__(self, "as_of", as_of)


def build_trajectory(
    *,
    dossier_id: str,
    observations: tuple[TrajectoryObservation, ...] | list[TrajectoryObservation],
    coverage: CoverageReceipt,
    window_days: int = 30,
    as_of: dt.datetime | None = None,
    detection_method: str = "independent_piecewise_delta",
    normalization_contract: TrajectoryNormalizationContract | None = None,
) -> Trajectory:
    dossier_id = _required(dossier_id, "dossier_id")
    if window_days not in _WINDOWS:
        raise ValueError("trajectory window must be 30, 90, or 150 days")
    if coverage.window_days != window_days:
        raise ValueError("trajectory and coverage windows must match")
    as_of = _aware(as_of or coverage.window_end, "as_of")
    window_start = as_of - dt.timedelta(days=window_days)
    if coverage.window_start != window_start or coverage.window_end != as_of:
        raise ValueError("coverage receipt must match the exact trajectory interval")
    typed = tuple(observations)
    if any(not isinstance(item, TrajectoryObservation) for item in typed):
        raise TypeError("trajectory observations must be typed")
    if any(item.dossier_id != dossier_id for item in typed):
        raise ValueError("trajectory observations must belong to one dossier")
    if normalization_contract is not None and not isinstance(
        normalization_contract,
        TrajectoryNormalizationContract,
    ):
        raise TypeError("trajectory normalization_contract must be typed")
    usable = tuple(
        sorted(
            (
                item
                for item in typed
                if item.is_world_observation and window_start <= item.observed_at <= as_of
            ),
            key=lambda item: (item.observed_at, item.evidence_id),
        )
    )
    if len(usable) < 2:
        raise ValueError("trajectory requires at least two world observations")
    series = {(item.signal_kind, item.unit) for item in usable}
    if normalization_contract is None and len(series) != 1:
        raise ValueError(
            "trajectory observations require one signal_kind and normalized unit "
            "or an explicit normalization contract"
        )
    if normalization_contract is not None:
        if series != set(normalization_contract.input_series):
            raise ValueError("normalization contract must exactly cover observed series")
        signal_kind = normalization_contract.output_signal_kind
        unit = normalization_contract.output_unit
        normalization_contract_id = normalization_contract.contract_id
    else:
        signal_kind, unit = next(iter(series))
        normalization_contract_id = None
    if len({item.observed_at for item in usable}) < 2:
        raise ValueError("trajectory requires at least two distinct timestamps")
    groups = _unique(item.independence_group for item in usable)
    if len(groups) < 2:
        raise ValueError("trajectory requires at least two independent source groups")
    if groups != coverage.observed_source_groups:
        raise ValueError("coverage observed source groups must derive from usable observations")

    first = usable[0]
    last = usable[-1]
    elapsed_days = max((last.observed_at - first.observed_at).total_seconds() / 86400, 1e-9)
    velocity = (last.value - first.value) / elapsed_days
    if len(usable) >= 3:
        midpoint = usable[len(usable) // 2]
        first_days = max((midpoint.observed_at - first.observed_at).total_seconds() / 86400, 1e-9)
        last_days = max((last.observed_at - midpoint.observed_at).total_seconds() / 86400, 1e-9)
        acceleration = ((last.value - midpoint.value) / last_days) - (
            (midpoint.value - first.value) / first_days
        )
    else:
        acceleration = 0.0

    delta = last.value - first.value
    if math.isclose(delta, 0.0, abs_tol=1e-12):
        direction = "steady"
    elif delta > 0:
        direction = "accelerating"
    elif coverage.complete:
        direction = "decelerating"
    else:
        direction = "insufficient_coverage"

    adjacent = list(zip(usable, usable[1:], strict=False))
    before, after = max(adjacent, key=lambda pair: abs(pair[1].value - pair[0].value))
    change_points: tuple[ChangePoint, ...] = ()
    if not math.isclose(before.value, after.value, abs_tol=1e-12):
        change_points = (
            ChangePoint(
                time=after.observed_at,
                before_state=f"{signal_kind}:{before.value:g}",
                after_state=f"{signal_kind}:{after.value:g}",
                evidence_ids=(before.evidence_id, after.evidence_id),
                source_ids=(before.source_id, after.source_id),
                confidence=min(1.0, 0.5 + 0.5 * coverage.coverage_ratio),
                detection_method=detection_method,
            ),
        )

    uncertainty = min(1.0, max(0.05, 1.0 - 0.9 * coverage.coverage_ratio))
    evidence_ids = _unique(item.evidence_id for item in usable)
    if normalization_contract is not None:
        evidence_ids = _unique((*evidence_ids, *normalization_contract.evidence_ids))
    source_ids = _unique(item.source_id for item in usable)
    return Trajectory(
        trajectory_id="trajectory_"
        + _digest(
            dossier_id,
            window_days,
            as_of.isoformat(),
            signal_kind,
            unit,
            normalization_contract_id,
            evidence_ids,
        ),
        dossier_id=dossier_id,
        window_days=window_days,
        signal_kind=signal_kind,
        unit=unit,
        normalization_contract_id=normalization_contract_id,
        direction=direction,
        change_points=change_points,
        velocity=velocity,
        acceleration=acceleration,
        evidence_ids=evidence_ids,
        source_ids=source_ids,
        independence_groups=groups,
        uncertainty=uncertainty,
        coverage=coverage,
        as_of=as_of,
    )


__all__ = [
    "ChangePoint",
    "CoverageReceipt",
    "Trajectory",
    "TrajectoryNormalizationContract",
    "TrajectoryObservation",
    "WORLD_OBSERVATION_PROVENANCE",
    "build_trajectory",
]
