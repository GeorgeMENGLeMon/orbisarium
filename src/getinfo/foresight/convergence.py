from __future__ import annotations

import datetime as dt
import hashlib
import math
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Mapping, Protocol, runtime_checkable

from getinfo.foresight.trajectories import WORLD_OBSERVATION_PROVENANCE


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


def _digest(*values: object) -> str:
    payload = "\0".join(str(value) for value in values)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _read(source: object, name: str, default: object = None) -> object:
    if isinstance(source, Mapping):
        return source.get(name, default)
    return getattr(source, name, default)


@runtime_checkable
class IndependenceGroupedSource(Protocol):
    source_id: str
    independence_group: str
    evidence_ids: tuple[str, ...]
    provenance_kind: str

    @property
    def counts_as_independent(self) -> bool: ...


@dataclass(frozen=True)
class ConvergenceBranch:
    actor_id: str
    actor_kind: str
    field: str
    source_id: str
    independence_group: str
    evidence_ids: tuple[str, ...]
    provenance_kind: str
    observed_at: dt.datetime
    counts_as_independent: bool = True

    def __post_init__(self) -> None:
        for value, name in (
            (self.actor_id, "actor_id"),
            (self.actor_kind, "actor_kind"),
            (self.field, "field"),
            (self.source_id, "source_id"),
            (self.independence_group, "independence_group"),
            (self.provenance_kind, "provenance_kind"),
        ):
            _required(value, name)
        evidence_ids = _unique(self.evidence_ids)
        if not evidence_ids:
            raise ValueError("convergence branch requires evidence")
        object.__setattr__(self, "evidence_ids", evidence_ids)
        object.__setattr__(self, "observed_at", _aware(self.observed_at, "observed_at"))

    @property
    def eligible(self) -> bool:
        return (
            self.counts_as_independent
            and self.provenance_kind.lower() in WORLD_OBSERVATION_PROVENANCE
        )

    @classmethod
    def from_source_identity(
        cls,
        source: IndependenceGroupedSource | Mapping[str, object] | object,
        *,
        actor_id: str,
        actor_kind: str,
        field: str,
        observed_at: dt.datetime,
    ) -> "ConvergenceBranch":
        """Consume Task 10 identities by structure, without importing its package."""

        return cls(
            actor_id=actor_id,
            actor_kind=actor_kind,
            field=field,
            source_id=str(_read(source, "source_id") or ""),
            independence_group=str(_read(source, "independence_group") or ""),
            evidence_ids=_unique(_read(source, "evidence_ids", ())),
            provenance_kind=str(_read(source, "provenance_kind", "unknown") or "unknown"),
            observed_at=observed_at,
            counts_as_independent=bool(_read(source, "counts_as_independent", True)),
        )


@dataclass(frozen=True)
class ConvergenceSignal:
    signal_id: str
    dossier_id: str
    labs_or_projects: tuple[str, ...]
    fields: tuple[str, ...]
    shared_bottleneck: str
    direction: str
    evidence_by_branch: Mapping[str, tuple[str, ...]]
    dependence_groups: tuple[str, ...]
    source_ids: tuple[str, ...]
    strength: float
    alternatives: tuple[str, ...]
    expires_at: dt.datetime

    def __post_init__(self) -> None:
        _required(self.signal_id, "signal_id")
        _required(self.dossier_id, "dossier_id")
        _required(self.shared_bottleneck, "shared_bottleneck")
        _required(self.direction, "direction")
        actors = _unique(self.labs_or_projects)
        fields = _unique(self.fields)
        groups = _unique(self.dependence_groups)
        source_ids = _unique(self.source_ids)
        alternatives = _unique(self.alternatives)
        if len(actors) < 2 or len(groups) < 2:
            raise ValueError("convergence requires independent branches")
        if len(groups) != len(actors):
            raise ValueError("each convergence branch needs a distinct dependence group")
        if len(source_ids) != len(actors):
            raise ValueError("each convergence branch needs a distinct source identity")
        if not fields or not alternatives:
            raise ValueError("convergence requires fields, sources, and alternative explanations")
        evidence: dict[str, tuple[str, ...]] = {}
        for actor, values in self.evidence_by_branch.items():
            ids = _unique(values)
            if not ids:
                raise ValueError("each convergence branch requires evidence")
            evidence[_required(actor, "branch actor")] = ids
        if set(evidence) != set(actors):
            raise ValueError("convergence evidence must cover every branch")
        all_evidence = [item for values in evidence.values() for item in values]
        if len(all_evidence) != len(set(all_evidence)):
            raise ValueError("convergence branches cannot share evidence observations")
        object.__setattr__(self, "labs_or_projects", actors)
        object.__setattr__(self, "fields", fields)
        object.__setattr__(self, "dependence_groups", groups)
        object.__setattr__(self, "source_ids", source_ids)
        object.__setattr__(self, "alternatives", alternatives)
        object.__setattr__(self, "evidence_by_branch", MappingProxyType(evidence))
        object.__setattr__(self, "strength", _score(self.strength, "convergence strength"))
        object.__setattr__(self, "expires_at", _aware(self.expires_at, "expires_at"))

    @property
    def evidence_ids(self) -> tuple[str, ...]:
        return _unique(item for values in self.evidence_by_branch.values() for item in values)


def detect_convergence(
    *,
    dossier_id: str,
    branches: tuple[ConvergenceBranch, ...] | list[ConvergenceBranch],
    shared_bottleneck: str,
    direction: str,
    alternatives: tuple[str, ...],
    expires_at: dt.datetime,
    minimum_independent_branches: int = 3,
) -> ConvergenceSignal | None:
    if minimum_independent_branches < 2:
        raise ValueError("minimum_independent_branches must be at least two")
    typed = tuple(branches)
    if any(not isinstance(item, ConvergenceBranch) for item in typed):
        raise TypeError("convergence branches must be typed")

    selected: list[ConvergenceBranch] = []
    seen_groups: set[str] = set()
    seen_actors: set[str] = set()
    seen_sources: set[str] = set()
    seen_evidence: set[str] = set()
    for branch in sorted(
        (item for item in typed if item.eligible),
        key=lambda item: (item.actor_id, item.independence_group, item.source_id),
    ):
        branch_evidence = set(branch.evidence_ids)
        if (
            branch.independence_group in seen_groups
            or branch.actor_id in seen_actors
            or branch.source_id in seen_sources
            or bool(branch_evidence & seen_evidence)
        ):
            continue
        selected.append(branch)
        seen_groups.add(branch.independence_group)
        seen_actors.add(branch.actor_id)
        seen_sources.add(branch.source_id)
        seen_evidence.update(branch_evidence)
    if len(selected) < minimum_independent_branches:
        return None

    evidence_by_branch = {item.actor_id: item.evidence_ids for item in selected}
    evidence_ids = _unique(value for values in evidence_by_branch.values() for value in values)
    signal_id = "convergence_" + _digest(
        dossier_id,
        shared_bottleneck,
        direction,
        tuple(sorted(seen_groups)),
        evidence_ids,
    )
    return ConvergenceSignal(
        signal_id=signal_id,
        dossier_id=dossier_id,
        labs_or_projects=tuple(item.actor_id for item in selected),
        fields=tuple(item.field for item in selected),
        shared_bottleneck=shared_bottleneck,
        direction=direction,
        evidence_by_branch=evidence_by_branch,
        dependence_groups=tuple(item.independence_group for item in selected),
        source_ids=tuple(item.source_id for item in selected),
        strength=min(1.0, len(selected) / minimum_independent_branches),
        alternatives=alternatives,
        expires_at=expires_at,
    )


@dataclass(frozen=True)
class WeakSignal:
    signal_id: str
    dossier_id: str
    first_seen_evidence_id: str
    first_seen_at: dt.datetime
    rarity: float
    novelty: float
    diffusion_stage: str
    credible_adopters: tuple[str, ...]
    enabling_conditions: tuple[str, ...]
    counter_signal_evidence_ids: tuple[str, ...]
    promotion_state: str
    evidence_ids: tuple[str, ...]
    source_ids: tuple[str, ...]
    expires_at: dt.datetime
    adopter_evidence_ids: tuple[str, ...] = ()
    enabling_evidence_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _required(self.signal_id, "signal_id")
        _required(self.dossier_id, "dossier_id")
        first_seen = _required(self.first_seen_evidence_id, "first_seen_evidence_id")
        _required(self.diffusion_stage, "diffusion_stage")
        if self.promotion_state not in {"candidate", "promoted", "rejected", "expired"}:
            raise ValueError("weak signal promotion_state is invalid")
        first_seen_at = _aware(self.first_seen_at, "first_seen_at")
        expires_at = _aware(self.expires_at, "expires_at")
        if expires_at <= first_seen_at:
            raise ValueError("weak signal expires_at must follow first_seen_at")
        evidence_ids = _unique(self.evidence_ids)
        source_ids = _unique(self.source_ids)
        adopter_evidence = _unique(self.adopter_evidence_ids)
        enabling_evidence = _unique(self.enabling_evidence_ids)
        credible_adopters = _unique(self.credible_adopters)
        enabling_conditions = _unique(self.enabling_conditions)
        if first_seen not in evidence_ids or not source_ids:
            raise ValueError("weak signal requires grounded first-seen evidence and sources")
        if not set(adopter_evidence + enabling_evidence) <= set(evidence_ids):
            raise ValueError("promotion evidence must belong to the weak signal")
        if self.promotion_state == "promoted" and (
            not credible_adopters
            or not adopter_evidence
            or not enabling_conditions
            or not enabling_evidence
        ):
            raise ValueError("promoted weak signal requires adopter and enabling evidence")
        object.__setattr__(self, "first_seen_at", first_seen_at)
        object.__setattr__(self, "expires_at", expires_at)
        object.__setattr__(self, "rarity", _score(self.rarity, "weak signal rarity"))
        object.__setattr__(self, "novelty", _score(self.novelty, "weak signal novelty"))
        object.__setattr__(self, "credible_adopters", credible_adopters)
        object.__setattr__(self, "enabling_conditions", enabling_conditions)
        object.__setattr__(
            self,
            "counter_signal_evidence_ids",
            _unique(self.counter_signal_evidence_ids),
        )
        object.__setattr__(self, "evidence_ids", evidence_ids)
        object.__setattr__(self, "source_ids", source_ids)
        object.__setattr__(self, "adopter_evidence_ids", adopter_evidence)
        object.__setattr__(self, "enabling_evidence_ids", enabling_evidence)


def promote_weak_signal(
    signal: WeakSignal,
    *,
    credible_adopters: tuple[str, ...] = (),
    adopter_evidence_ids: tuple[str, ...] = (),
    enabling_conditions: tuple[str, ...] = (),
    enabling_evidence_ids: tuple[str, ...] = (),
    source_ids: tuple[str, ...] = (),
    now: dt.datetime,
) -> WeakSignal:
    if not isinstance(signal, WeakSignal):
        raise TypeError("weak signal promotion requires a typed signal")
    now = _aware(now, "promotion time")
    if signal.promotion_state != "candidate":
        raise ValueError("only a candidate weak signal can be promoted")
    if now < signal.first_seen_at:
        raise ValueError("weak signal cannot be promoted before first_seen_at")
    if now >= signal.expires_at:
        raise ValueError("expired weak signal cannot be promoted")
    adopters = _unique((*signal.credible_adopters, *credible_adopters))
    adopter_evidence = _unique((*signal.adopter_evidence_ids, *adopter_evidence_ids))
    conditions = _unique((*signal.enabling_conditions, *enabling_conditions))
    enabling_evidence = _unique((*signal.enabling_evidence_ids, *enabling_evidence_ids))
    if not adopters or not adopter_evidence:
        raise ValueError("weak signal promotion requires credible adopter evidence")
    if not conditions or not enabling_evidence:
        raise ValueError("weak signal promotion requires enabling-condition evidence")
    return replace(
        signal,
        credible_adopters=adopters,
        adopter_evidence_ids=adopter_evidence,
        enabling_conditions=conditions,
        enabling_evidence_ids=enabling_evidence,
        promotion_state="promoted",
        evidence_ids=_unique((*signal.evidence_ids, *adopter_evidence, *enabling_evidence)),
        source_ids=_unique((*signal.source_ids, *source_ids)),
    )


__all__ = [
    "ConvergenceBranch",
    "ConvergenceSignal",
    "IndependenceGroupedSource",
    "WeakSignal",
    "detect_convergence",
    "promote_weak_signal",
]
