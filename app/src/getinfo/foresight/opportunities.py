from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

from getinfo.foresight.convergence import ConvergenceSignal, WeakSignal
from getinfo.foresight.trajectories import Trajectory


OPPORTUNITY_TYPES = {
    "research",
    "experiment",
    "build",
    "product",
    "learning",
    "competition",
    "scholarship",
    "developer_benefit",
    "market_finance",
    "market",
    "finance",
    "monitoring",
}


def _required(value: str, name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{name} is required")
    return normalized


def _unique(values: object) -> tuple[str, ...]:
    if not isinstance(values, (list, tuple, set, frozenset)):
        values = () if values in (None, "") else (values,)
    return tuple(sorted({str(value).strip() for value in values if str(value).strip()}))


def _aware(value: dt.datetime, name: str) -> dt.datetime:
    if not isinstance(value, dt.datetime) or value.tzinfo is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(dt.UTC)


def _score(value: float, name: str) -> float:
    normalized = float(value)
    if not math.isfinite(normalized) or not 0 <= normalized <= 1:
        raise ValueError(f"{name} must be between 0 and 1")
    return normalized


@dataclass(frozen=True)
class CausalHypothesis:
    catalyst: str
    mechanism: str
    alternative_explanations: tuple[str, ...]
    counterfactual: str
    observable_discriminators: tuple[str, ...]
    reversal_evidence: tuple[str, ...]

    def __post_init__(self) -> None:
        _required(self.catalyst, "catalyst")
        _required(self.mechanism, "mechanism")
        _required(self.counterfactual, "counterfactual")
        alternatives = _unique(self.alternative_explanations)
        discriminators = _unique(self.observable_discriminators)
        reversal = _unique(self.reversal_evidence)
        if not alternatives or not discriminators or not reversal:
            raise ValueError(
                "causal hypothesis requires alternatives, discriminators, and reversal evidence"
            )
        object.__setattr__(self, "alternative_explanations", alternatives)
        object.__setattr__(self, "observable_discriminators", discriminators)
        object.__setattr__(self, "reversal_evidence", reversal)


@dataclass(frozen=True)
class OpportunityVector:
    opportunity_id: str
    dossier_id: str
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
    evidence_ids: tuple[str, ...]
    source_ids: tuple[str, ...]
    expires_at: dt.datetime
    novelty: float
    independent_convergence: float
    enabling_change_strength: float
    expected_information_gain: float
    tractability: float
    public_confidence: float
    falsifiers: tuple[str, ...]
    causal_hypothesis: CausalHypothesis | None = None

    def __post_init__(self) -> None:
        _required(self.opportunity_id, "opportunity_id")
        _required(self.dossier_id, "dossier_id")
        _required(self.why_now, "why_now")
        if self.opportunity_type not in OPPORTUNITY_TYPES:
            raise ValueError("opportunity_type is invalid")
        enabling = _unique(self.enabling_changes)
        prerequisites = _unique(self.prerequisites)
        evidence_ids = _unique(self.evidence_ids)
        source_ids = _unique(self.source_ids)
        falsifiers = _unique(self.falsifiers)
        if not enabling or not prerequisites:
            raise ValueError("opportunity requires enabling changes and prerequisites")
        if not evidence_ids or not source_ids:
            raise ValueError("opportunity requires public evidence and source identities")
        if not falsifiers:
            raise ValueError("opportunity requires falsifiers")
        for name in (
            "competition",
            "expected_value",
            "cost",
            "reversibility",
            "user_fit",
            "uncertainty",
            "novelty",
            "independent_convergence",
            "enabling_change_strength",
            "expected_information_gain",
            "tractability",
            "public_confidence",
        ):
            object.__setattr__(self, name, _score(getattr(self, name), name))
        if self.expected_value >= 0.7 and self.causal_hypothesis is None:
            raise ValueError("high-value opportunity requires a causal hypothesis")
        if self.causal_hypothesis is not None and not isinstance(
            self.causal_hypothesis, CausalHypothesis
        ):
            raise TypeError("causal_hypothesis must be typed")
        object.__setattr__(self, "enabling_changes", enabling)
        object.__setattr__(self, "prerequisites", prerequisites)
        object.__setattr__(self, "evidence_ids", evidence_ids)
        object.__setattr__(self, "source_ids", source_ids)
        object.__setattr__(self, "falsifiers", falsifiers)
        object.__setattr__(self, "expires_at", _aware(self.expires_at, "expires_at"))

    def is_expired(self, at: dt.datetime) -> bool:
        return self.expires_at <= _aware(at, "ranking time")

    @property
    def public_rank_vector(self) -> tuple[float, ...]:
        """Transparent lexicographic dimensions; this is deliberately not one score."""

        return (
            self.public_confidence,
            self.independent_convergence,
            self.enabling_change_strength,
            self.novelty,
            self.expected_information_gain,
            self.tractability,
            self.expected_value,
            self.reversibility,
            1.0 - self.competition,
            1.0 - self.cost,
            1.0 - self.uncertainty,
        )


@dataclass(frozen=True)
class PersonalPrior:
    opportunity_id: str
    affinity: float
    rationale: str

    def __post_init__(self) -> None:
        _required(self.opportunity_id, "opportunity_id")
        _required(self.rationale, "rationale")
        object.__setattr__(self, "affinity", _score(self.affinity, "personal prior affinity"))


def detect_opportunity(
    *,
    opportunity_id: str,
    dossier_id: str,
    opportunity_type: str,
    why_now: str,
    enabling_changes: tuple[str, ...],
    prerequisites: tuple[str, ...],
    competition: float,
    expected_value: float,
    cost: float,
    reversibility: float,
    user_fit: float,
    uncertainty: float,
    expires_at: dt.datetime,
    novelty: float,
    enabling_change_strength: float,
    expected_information_gain: float,
    tractability: float,
    public_confidence: float,
    falsifiers: tuple[str, ...],
    causal_hypothesis: CausalHypothesis | None,
    trajectory: Trajectory,
    convergence: ConvergenceSignal | None = None,
    weak_signals: tuple[WeakSignal, ...] = (),
    now: dt.datetime,
) -> OpportunityVector:
    """Create an opportunity only from already validated public signal objects."""

    now = _aware(now, "detection time")
    expires_at = _aware(expires_at, "expires_at")
    if expires_at <= now:
        raise ValueError("cannot detect an already expired opportunity")
    if not isinstance(trajectory, Trajectory):
        raise TypeError("opportunity detection requires a typed trajectory")
    if trajectory.dossier_id != dossier_id:
        raise ValueError("trajectory belongs to a different dossier")
    if trajectory.direction == "insufficient_coverage" and opportunity_type != "monitoring":
        raise ValueError("incomplete trajectory coverage can only create a monitoring opportunity")

    evidence_ids = list(trajectory.evidence_ids)
    source_ids = list(trajectory.source_ids)
    convergence_strength = 0.0
    if convergence is not None:
        if not isinstance(convergence, ConvergenceSignal):
            raise TypeError("convergence must be typed")
        if convergence.dossier_id != dossier_id:
            raise ValueError("convergence belongs to a different dossier")
        if convergence.expires_at <= now:
            raise ValueError("expired convergence cannot support an opportunity")
        convergence_strength = convergence.strength
        evidence_ids.extend(convergence.evidence_ids)
        source_ids.extend(convergence.source_ids)

    for signal in weak_signals:
        if not isinstance(signal, WeakSignal):
            raise TypeError("weak signals must be typed")
        if signal.dossier_id != dossier_id:
            raise ValueError("weak signal belongs to a different dossier")
        if signal.promotion_state != "promoted" or signal.expires_at <= now:
            continue
        evidence_ids.extend(signal.evidence_ids)
        source_ids.extend(signal.source_ids)

    return OpportunityVector(
        opportunity_id=opportunity_id,
        dossier_id=dossier_id,
        opportunity_type=opportunity_type,
        why_now=why_now,
        enabling_changes=enabling_changes,
        prerequisites=prerequisites,
        competition=competition,
        expected_value=expected_value,
        cost=cost,
        reversibility=reversibility,
        user_fit=user_fit,
        uncertainty=uncertainty,
        evidence_ids=_unique(evidence_ids),
        source_ids=_unique(source_ids),
        expires_at=expires_at,
        novelty=novelty,
        independent_convergence=convergence_strength,
        enabling_change_strength=enabling_change_strength,
        expected_information_gain=expected_information_gain,
        tractability=tractability,
        public_confidence=public_confidence,
        falsifiers=falsifiers,
        causal_hypothesis=causal_hypothesis,
    )


def rank_opportunities(
    opportunities: tuple[OpportunityVector, ...] | list[OpportunityVector],
    *,
    now: dt.datetime,
    personal_priors: tuple[PersonalPrior, ...] | list[PersonalPrior] = (),
) -> tuple[OpportunityVector, ...]:
    typed = tuple(opportunities)
    if any(not isinstance(item, OpportunityVector) for item in typed):
        raise TypeError("opportunities must be typed")
    priors = tuple(personal_priors)
    if any(not isinstance(item, PersonalPrior) for item in priors):
        raise TypeError("personal priors must be typed")
    prior_by_id: dict[str, float] = {}
    for prior in priors:
        if prior.opportunity_id in prior_by_id:
            raise ValueError("only one personal prior is allowed per opportunity")
        prior_by_id[prior.opportunity_id] = prior.affinity

    active = [item for item in typed if not item.is_expired(now)]
    if priors:
        return tuple(
            sorted(
                active,
                key=lambda item: (
                    (item.user_fit + prior_by_id.get(item.opportunity_id, 0.0)) / 2,
                    item.public_rank_vector,
                    item.opportunity_id,
                ),
                reverse=True,
            )
        )
    return tuple(
        sorted(
            active,
            key=lambda item: (
                item.user_fit,
                item.public_rank_vector,
                item.opportunity_id,
            ),
            reverse=True,
        )
    )


__all__ = [
    "CausalHypothesis",
    "OPPORTUNITY_TYPES",
    "OpportunityVector",
    "PersonalPrior",
    "detect_opportunity",
    "rank_opportunities",
]
