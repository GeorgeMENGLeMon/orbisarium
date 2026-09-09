from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from getinfo.dossiers.models import DossierSnapshot
from getinfo.dossiers.repository import DossierRepository
from getinfo.dossiers.sqlite_repository import SQLiteDossierRepository
from getinfo.foresight.actions import ActionAccessClass, ActionBudget
from getinfo.foresight.convergence import ConvergenceBranch
from getinfo.foresight.invocation_gateway import ForesightInvocationGateway
from getinfo.foresight.opportunities import CausalHypothesis
from getinfo.foresight.orchestration_context import (
    canonical_foresight_context_sha256,
    digest,
    snapshot_evidence_ids,
    unique,
)
from getinfo.foresight.orchestration_service import ProductionForesightOrchestrator
from getinfo.foresight.orchestration_types import (
    ActionPlan,
    ConvergencePlan,
    ForecastPlan,
    ForesightOrchestrationRequest,
    OpportunityPlan,
)
from getinfo.foresight.trajectories import CoverageReceipt, TrajectoryObservation
from getinfo.harness.formal_review_executor import FormalReviewModelGateway
from getinfo.harness.capabilities import RoutingPolicy
from getinfo.harness.drivers import ModelRegistry, load_capability_route
from getinfo.harness.invocation_journal import GovernedInvocationJournal


_WINDOWS = (30, 90, 150)
_PUBLIC_CLAIM_TYPES = {"fact", "primary_fact", "measured_fact"}
_AUTO_ACTION_TYPES = {"research", "monitor"}
_AUTO_OPPORTUNITY_TYPES = {"research", "monitoring"}


def _aware(value: dt.datetime, name: str) -> dt.datetime:
    if not isinstance(value, dt.datetime) or value.tzinfo is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(dt.UTC)


def _text(value: object, name: str) -> str:
    result = str(value or "").strip()
    if not result:
        raise ValueError(f"{name} is required")
    return result


def _texts(value: object, name: str) -> tuple[str, ...]:
    if isinstance(value, (str, bytes)) or value is None:
        raw = () if value is None else (value,)
    else:
        try:
            raw = tuple(value)  # type: ignore[arg-type]
        except TypeError:
            raw = (value,)
    result = unique(raw)
    if not result:
        raise ValueError(f"{name} requires at least one item")
    return result


def _score(value: object, name: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a score") from exc
    if not math.isfinite(result) or not 0 <= result <= 1:
        raise ValueError(f"{name} must be between 0 and 1")
    return result


def _integer(
    value: object,
    name: str,
    *,
    minimum: int,
    maximum: int,
) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an integer")
    try:
        numeric = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if not math.isfinite(numeric) or not numeric.is_integer():
        raise ValueError(f"{name} must be an integer")
    result = int(numeric)
    if not minimum <= result <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return result


def _mapping(value: object, name: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{name} must be an object")
    return value


def _parse_time(value: object) -> dt.datetime | None:
    text = str(value or "").strip().replace("Z", "+00:00")
    if not text:
        return None
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(dt.UTC)


def _evidence_observed_at(item: Mapping[str, object]) -> dt.datetime | None:
    raw = item.get("raw")
    raw = raw if isinstance(raw, Mapping) else {}
    source = raw.get("snapshot_source")
    source = source if isinstance(source, Mapping) else {}
    document = source.get("document_provenance")
    document = document if isinstance(document, Mapping) else {}
    for value in (
        raw.get("observed_at"),
        raw.get("published_at"),
        document.get("observed_at"),
        source.get("observed_at"),
        item.get("added_at"),
    ):
        if parsed := _parse_time(value):
            return parsed
    return None


def _horizon_days(value: object, *, now: dt.datetime) -> int | None:
    text = str(value or "").strip()
    match = re.fullmatch(r"\s*(\d+)\s*(?:days?|day|天)\s*", text, re.I)
    if match:
        days = int(match.group(1))
        return days if 1 <= days <= 365 else None
    parsed = _parse_time(text)
    if parsed is None or parsed <= now:
        return None
    days = math.ceil((parsed - now).total_seconds() / 86_400)
    return days if 1 <= days <= 365 else None


def _candidate_rows(connection: Any, *, limit: int) -> list[Mapping[str, object]]:
    cursor = connection.execute(
        """
        SELECT id, status, priority, evidence_json
        FROM candidate_items
        WHERE candidate_type='foresight_forecast'
          AND status IN ('candidate', 'shortlisted')
        ORDER BY CASE priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 ELSE 2 END,
                 first_seen_at ASC, id ASC
        LIMIT ?
        """,
        (limit,),
    )
    columns = [str(item[0]) for item in cursor.description or ()]
    return [
        dict(zip(columns, row, strict=False))
        for row in cursor.fetchall()
    ]


def _snapshot_evidence(snapshot: DossierSnapshot) -> dict[str, Mapping[str, object]]:
    raw = snapshot.snapshot.get("evidence")
    if not isinstance(raw, list):
        return {}
    return {
        str(item.get("evidence_id") or ""): item
        for item in raw
        if isinstance(item, Mapping) and str(item.get("evidence_id") or "").strip()
    }


def _snapshot_hypotheses(
    snapshot: DossierSnapshot,
) -> dict[str, Mapping[str, object]]:
    raw = snapshot.snapshot.get("hypotheses")
    if not isinstance(raw, list):
        return {}
    return {
        str(item.get("id") or ""): item
        for item in raw
        if isinstance(item, Mapping) and str(item.get("id") or "").strip()
    }


@dataclass(frozen=True)
class _SelectedEvidence:
    evidence_id: str
    source_id: str
    actor_id: str
    actor_kind: str
    owner_id: str
    independence_group: str
    canonical_work_id: str
    provenance_kind: str
    observed_at: dt.datetime
    confidence: float
    source_document_id: str
    document_chunk_id: str
    source_url: str
    source_type: str
    excerpt: str


@dataclass(frozen=True)
class _PreparedCandidate:
    row_id: str
    payload: dict[str, object]
    snapshot: DossierSnapshot
    hypothesis: Mapping[str, object]
    selected: tuple[_SelectedEvidence, ...]
    window_days: int
    context_id: str
    plan_context_receipt_sha256: str
    final_context_receipt_sha256: str
    author_candidate: dict[str, object]
    context_payload: dict[str, object]


@dataclass(frozen=True)
class _PreparationFailure:
    status: str
    blockers: tuple[str, ...]


class ForesightCandidatePromoter:
    """Bridge ranked forecast candidates into the governed foresight runtime."""

    def __init__(
        self,
        *,
        repository: DossierRepository,
        plan_gateway: FormalReviewModelGateway,
        orchestrator: ProductionForesightOrchestrator,
        clock: Callable[[], dt.datetime] | None = None,
    ) -> None:
        self.repository = repository
        self.plan_gateway = plan_gateway
        self.orchestrator = orchestrator
        self._clock = clock or (lambda: dt.datetime.now(dt.UTC))

    @staticmethod
    def _chunk_excerpt(
        connection: Any,
        evidence: Mapping[str, object],
    ) -> str:
        document_id = str(evidence.get("source_document_id") or "").strip()
        chunk_id = str(evidence.get("document_chunk_id") or "").strip()
        if not document_id or not chunk_id:
            raise ValueError("foresight evidence requires a document chunk")
        raw = evidence.get("raw")
        raw = raw if isinstance(raw, Mapping) else {}
        source = raw.get("snapshot_source")
        source = source if isinstance(source, Mapping) else {}
        fingerprints = source.get("chunk_fingerprints")
        if not isinstance(fingerprints, list):
            raise ValueError("snapshot chunk fingerprints are missing")
        expected = next(
            (
                str(item.get("sha256") or "")
                for item in fingerprints
                if isinstance(item, Mapping)
                and str(item.get("id") or "") == chunk_id
            ),
            "",
        )
        cursor = connection.execute(
            """
            SELECT text FROM document_chunks
            WHERE id=? AND document_id=?
            """,
            (chunk_id, document_id),
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError("snapshot document chunk is unavailable")
        text = str(row[0] or "")
        if not expected or hashlib.sha256(text.encode("utf-8")).hexdigest() != expected:
            raise ValueError("snapshot document chunk integrity mismatch")
        return text[:8_000]

    def _select_evidence(
        self,
        connection: Any,
        *,
        snapshot: DossierSnapshot,
        evidence_ids: tuple[str, ...],
        now: dt.datetime,
    ) -> tuple[tuple[_SelectedEvidence, ...], int] | _PreparationFailure:
        frozen = _snapshot_evidence(snapshot)
        candidates: list[_SelectedEvidence] = []
        for evidence_id in evidence_ids:
            item = frozen.get(evidence_id)
            if item is None:
                continue
            if str(item.get("privacy_scope") or "") != "public":
                continue
            if str(item.get("claim_type") or "").lower() not in _PUBLIC_CLAIM_TYPES:
                continue
            document_id = str(item.get("source_document_id") or "").strip()
            chunk_id = str(item.get("document_chunk_id") or "").strip()
            identity = (
                self.repository.canonical_source_identity_for_document(document_id)
                if document_id
                else None
            )
            observed_at = _evidence_observed_at(item)
            if (
                identity is None
                or not identity.counts_as_independent
                or observed_at is None
                or observed_at > now
                or observed_at < now - dt.timedelta(days=max(_WINDOWS))
            ):
                continue
            raw = item.get("raw")
            raw = raw if isinstance(raw, Mapping) else {}
            source = raw.get("snapshot_source")
            source = source if isinstance(source, Mapping) else {}
            try:
                excerpt = self._chunk_excerpt(connection, item)
            except ValueError:
                continue
            candidates.append(
                _SelectedEvidence(
                    evidence_id=evidence_id,
                    source_id=identity.source_id,
                    actor_id=identity.actor_id,
                    actor_kind=identity.actor_kind,
                    owner_id=identity.owner_id,
                    independence_group=identity.independence_group,
                    canonical_work_id=identity.canonical_work_id,
                    provenance_kind=identity.provenance_kind,
                    observed_at=observed_at,
                    confidence=_score(item.get("confidence"), "evidence confidence"),
                    source_document_id=document_id,
                    document_chunk_id=chunk_id,
                    source_url=str(source.get("source_url") or ""),
                    source_type=str(source.get("source_type") or ""),
                    excerpt=excerpt,
                )
            )
        selected: list[_SelectedEvidence] = []
        seen_sources: set[str] = set()
        seen_actors: set[str] = set()
        seen_owners: set[str] = set()
        seen_works: set[str] = set()
        seen_groups: set[str] = set()
        for item in sorted(
            candidates,
            key=lambda value: (value.observed_at, value.evidence_id),
        ):
            if (
                item.source_id in seen_sources
                or item.actor_id in seen_actors
                or item.owner_id in seen_owners
                or item.canonical_work_id in seen_works
                or item.independence_group in seen_groups
            ):
                continue
            selected.append(item)
            seen_sources.add(item.source_id)
            seen_actors.add(item.actor_id)
            seen_owners.add(item.owner_id)
            seen_works.add(item.canonical_work_id)
            seen_groups.add(item.independence_group)
        if len(selected) < 3:
            return _PreparationFailure(
                "deferred_insufficient_convergence",
                ("minimum_three_independent_public_sources_required",),
            )
        if len({item.observed_at for item in selected}) < 2:
            return _PreparationFailure(
                "deferred_insufficient_trajectory",
                ("minimum_two_distinct_observation_times_required",),
            )
        oldest_age = max((now - item.observed_at).days for item in selected)
        window_days = next(
            (window for window in _WINDOWS if oldest_age <= window),
            max(_WINDOWS),
        )
        selected = [
            item
            for item in selected
            if item.observed_at >= now - dt.timedelta(days=window_days)
        ]
        if len(selected) < 3:
            return _PreparationFailure(
                "deferred_insufficient_convergence",
                ("minimum_three_independent_public_sources_required",),
            )
        return tuple(selected), window_days

    def _prepare(
        self,
        connection: Any,
        row: Mapping[str, object],
        *,
        now: dt.datetime,
    ) -> _PreparedCandidate | _PreparationFailure:
        try:
            payload = json.loads(str(row.get("evidence_json") or ""))
        except (TypeError, ValueError, json.JSONDecodeError):
            return _PreparationFailure(
                "failed_quality_gate",
                ("foresight_candidate_json_invalid",),
            )
        if (
            not isinstance(payload, dict)
            or payload.get("schema") != "foresight.forecast_candidate.v1"
        ):
            return _PreparationFailure(
                "failed_quality_gate",
                ("foresight_candidate_schema_invalid",),
            )
        dossier_id = str(payload.get("dossier_id") or "").strip()
        hypothesis_id = str(payload.get("hypothesis_id") or "").strip()
        if not dossier_id or not hypothesis_id:
            return _PreparationFailure(
                "blocked_missing_evidence",
                ("foresight_candidate_hypothesis_binding_missing",),
            )
        snapshot = self.repository.latest_snapshot(dossier_id)
        if snapshot is None:
            return _PreparationFailure(
                "blocked_missing_evidence",
                ("canonical_snapshot_missing",),
            )
        hypothesis = _snapshot_hypotheses(snapshot).get(hypothesis_id)
        if hypothesis is None:
            return _PreparationFailure(
                "deferred_stale_snapshot",
                ("foresight_candidate_hypothesis_not_in_snapshot",),
            )
        evidence_ids = unique(
            (
                *(payload.get("claim_local_evidence_ids") or ()),
                *(hypothesis.get("evidence_ids") or ()),
            )
        )
        if not evidence_ids or not set(evidence_ids).issubset(
            snapshot_evidence_ids(snapshot)
        ):
            return _PreparationFailure(
                "blocked_missing_evidence",
                ("foresight_candidate_evidence_not_bound_to_snapshot",),
            )
        selection = self._select_evidence(
            connection,
            snapshot=snapshot,
            evidence_ids=evidence_ids,
            now=now,
        )
        if isinstance(selection, _PreparationFailure):
            return selection
        selected, window_days = selection
        selected_ids = tuple(item.evidence_id for item in selected)
        context_id = "foresight_candidate_" + digest(
            {
                "candidate_id": row.get("id"),
                "snapshot_id": snapshot.id,
                "evidence_ids": selected_ids,
            }
        )[:24]
        context_payload = {
            "schema": "foresight.plan_author_context.v1",
            "candidate": payload,
            "dossier": snapshot.snapshot.get("dossier"),
            "hypothesis": hypothesis,
            "coverage": {
                "window_days": window_days,
                "collection_status": "partial",
                "selected_public_independent_sources": len(selected),
            },
            "evidence": [
                {
                    "evidence_id": item.evidence_id,
                    "actor_id": item.actor_id,
                    "actor_kind": item.actor_kind,
                    "source_id": item.source_id,
                    "independence_group": item.independence_group,
                    "provenance_kind": item.provenance_kind,
                    "observed_at": item.observed_at.isoformat(),
                    "confidence": item.confidence,
                    "source_url": item.source_url,
                    "source_type": item.source_type,
                    "excerpt": item.excerpt,
                }
                for item in selected
            ],
        }
        author_candidate = {
            "schema": "foresight.plan_author_candidate.v1",
            "candidate_id": str(row.get("id") or ""),
            "candidate": payload,
            "snapshot_id": snapshot.id,
            "snapshot_sha256": snapshot.content_sha256,
            "evidence_ids": list(selected_ids),
        }
        return _PreparedCandidate(
            row_id=str(row.get("id") or ""),
            payload=payload,
            snapshot=snapshot,
            hypothesis=hypothesis,
            selected=selected,
            window_days=window_days,
            context_id=context_id,
            plan_context_receipt_sha256=digest(context_payload),
            final_context_receipt_sha256=canonical_foresight_context_sha256(
                dossier_id=dossier_id,
                snapshot_id=snapshot.id,
                snapshot_sha256=snapshot.content_sha256,
                context_id=context_id,
                evidence_ids=selected_ids,
            ),
            author_candidate=author_candidate,
            context_payload=context_payload,
        )

    @staticmethod
    def _plan_schema() -> dict[str, object]:
        score = {"type": "number", "minimum": 0, "maximum": 1}
        text_array = {
            "type": "array",
            "minItems": 1,
            "items": {"type": "string"},
        }
        return {
            "type": "object",
            "required": [
                "candidate_sha256",
                "shared_bottleneck",
                "direction",
                "alternatives",
                "forecast_horizon_days",
                "opportunity",
                "forecast",
                "action",
            ],
            "properties": {
                "candidate_sha256": {"type": "string"},
                "shared_bottleneck": {"type": "string"},
                "direction": {"type": "string"},
                "alternatives": text_array,
                "forecast_horizon_days": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 365,
                },
                "opportunity": {
                    "type": "object",
                    "required": [
                        "opportunity_type",
                        "why_now",
                        "enabling_changes",
                        "prerequisites",
                        "competition",
                        "expected_value",
                        "cost",
                        "reversibility",
                        "user_fit",
                        "uncertainty",
                        "novelty",
                        "enabling_change_strength",
                        "expected_information_gain",
                        "tractability",
                        "public_confidence",
                        "causal_hypothesis",
                    ],
                    "properties": {
                        "opportunity_type": {
                            "type": "string",
                            "enum": sorted(_AUTO_OPPORTUNITY_TYPES),
                        },
                        "why_now": {"type": "string"},
                        "enabling_changes": text_array,
                        "prerequisites": text_array,
                        "competition": score,
                        "expected_value": score,
                        "cost": score,
                        "reversibility": score,
                        "user_fit": score,
                        "uncertainty": score,
                        "novelty": score,
                        "enabling_change_strength": score,
                        "expected_information_gain": score,
                        "tractability": score,
                        "public_confidence": score,
                        "causal_hypothesis": {"type": "object"},
                    },
                },
                "forecast": {"type": "object"},
                "action": {"type": "object"},
            },
        }

    def _request_from_plan(
        self,
        prepared: _PreparedCandidate,
        output: Mapping[str, object],
        *,
        now: dt.datetime,
    ) -> ForesightOrchestrationRequest:
        expected_candidate_sha256 = digest(prepared.author_candidate)
        if str(output.get("candidate_sha256") or "") != expected_candidate_sha256:
            raise ValueError("plan author candidate binding mismatch")
        candidate_horizon_days = _horizon_days(
            prepared.payload.get("horizon"),
            now=now,
        )
        plan_horizon_days = _integer(
            output.get("forecast_horizon_days"),
            "forecast_horizon_days",
            minimum=1,
            maximum=365,
        )
        if (
            candidate_horizon_days is not None
            and candidate_horizon_days != plan_horizon_days
        ):
            raise ValueError("plan author changed the candidate horizon")
        horizon = now + dt.timedelta(days=plan_horizon_days)
        selected_ids = tuple(item.evidence_id for item in prepared.selected)
        observations = tuple(
            TrajectoryObservation(
                dossier_id=str(prepared.payload["dossier_id"]),
                evidence_id=item.evidence_id,
                source_id=item.source_id,
                independence_group=item.independence_group,
                observed_at=item.observed_at,
                signal_kind="independent_evidence_emergence",
                value=float(index),
                provenance_kind=item.provenance_kind,
                unit="count",
            )
            for index, item in enumerate(prepared.selected, start=1)
        )
        field = (
            str(prepared.payload.get("topic_id") or "frontier_research")
            .strip()
            .replace(" ", "_")
        )
        branches = tuple(
            ConvergenceBranch(
                actor_id=item.actor_id,
                actor_kind=item.actor_kind,
                field=field,
                source_id=item.source_id,
                independence_group=item.independence_group,
                evidence_ids=(item.evidence_id,),
                provenance_kind=item.provenance_kind,
                observed_at=item.observed_at,
            )
            for item in prepared.selected
        )
        groups = tuple(item.independence_group for item in prepared.selected)
        opportunity = _mapping(output.get("opportunity"), "opportunity")
        opportunity_type = _text(
            opportunity.get("opportunity_type"),
            "opportunity_type",
        )
        if opportunity_type not in _AUTO_OPPORTUNITY_TYPES:
            raise ValueError("opportunity_type is not allowed for automatic promotion")
        causal = _mapping(
            opportunity.get("causal_hypothesis"),
            "causal_hypothesis",
        )
        forecast = _mapping(output.get("forecast"), "forecast")
        action = _mapping(output.get("action"), "action")
        action_type = _text(action.get("action_type"), "action_type")
        if action_type not in _AUTO_ACTION_TYPES:
            raise ValueError("action_type is not allowed for automatic promotion")
        details = _mapping(action.get("details"), "action details")
        average_confidence = sum(item.confidence for item in prepared.selected) / len(
            prepared.selected
        )
        probability = _score(prepared.payload.get("probability"), "probability")
        return ForesightOrchestrationRequest(
            dossier_id=str(prepared.payload["dossier_id"]),
            snapshot_id=prepared.snapshot.id,
            snapshot_sha256=prepared.snapshot.content_sha256,
            context_id=prepared.context_id,
            context_receipt_sha256=prepared.final_context_receipt_sha256,
            observations=observations,
            coverage=CoverageReceipt(
                receipt_id="coverage_" + digest(
                    {
                        "snapshot_id": prepared.snapshot.id,
                        "evidence_ids": selected_ids,
                        "window_days": prepared.window_days,
                    }
                )[:24],
                window_days=prepared.window_days,
                window_start=now - dt.timedelta(days=prepared.window_days),
                window_end=now,
                expected_source_groups=groups,
                observed_source_groups=groups,
                missing_intervals=(),
                collection_status="partial",
            ),
            convergence=ConvergencePlan(
                branches=branches,
                shared_bottleneck=_text(
                    output.get("shared_bottleneck"),
                    "shared_bottleneck",
                ),
                direction=_text(output.get("direction"), "direction"),
                alternatives=_texts(output.get("alternatives"), "alternatives"),
                expires_at=horizon,
            ),
            opportunity=OpportunityPlan(
                opportunity_type=opportunity_type,
                why_now=_text(opportunity.get("why_now"), "why_now"),
                enabling_changes=_texts(
                    opportunity.get("enabling_changes"),
                    "enabling_changes",
                ),
                prerequisites=_texts(
                    opportunity.get("prerequisites"),
                    "prerequisites",
                ),
                competition=_score(opportunity.get("competition"), "competition"),
                expected_value=_score(
                    opportunity.get("expected_value"),
                    "expected_value",
                ),
                cost=_score(opportunity.get("cost"), "cost"),
                reversibility=_score(
                    opportunity.get("reversibility"),
                    "reversibility",
                ),
                user_fit=_score(opportunity.get("user_fit"), "user_fit"),
                uncertainty=_score(opportunity.get("uncertainty"), "uncertainty"),
                expires_at=horizon,
                novelty=_score(opportunity.get("novelty"), "novelty"),
                enabling_change_strength=_score(
                    opportunity.get("enabling_change_strength"),
                    "enabling_change_strength",
                ),
                expected_information_gain=_score(
                    opportunity.get("expected_information_gain"),
                    "expected_information_gain",
                ),
                tractability=_score(
                    opportunity.get("tractability"),
                    "tractability",
                ),
                public_confidence=min(
                    average_confidence,
                    _score(
                        opportunity.get("public_confidence"),
                        "public_confidence",
                    ),
                ),
                falsifiers=_texts(
                    prepared.payload.get("falsifiers"),
                    "candidate falsifiers",
                ),
                causal_hypothesis=CausalHypothesis(
                    catalyst=_text(causal.get("catalyst"), "causal catalyst"),
                    mechanism=_text(causal.get("mechanism"), "causal mechanism"),
                    alternative_explanations=_texts(
                        causal.get("alternative_explanations"),
                        "causal alternative_explanations",
                    ),
                    counterfactual=_text(
                        causal.get("counterfactual"),
                        "causal counterfactual",
                    ),
                    observable_discriminators=_texts(
                        causal.get("observable_discriminators"),
                        "causal observable_discriminators",
                    ),
                    reversal_evidence=_texts(
                        causal.get("reversal_evidence"),
                        "causal reversal_evidence",
                    ),
                ),
            ),
            forecast=ForecastPlan(
                hypothesis_id=str(prepared.hypothesis["id"]),
                domain=_text(forecast.get("domain"), "forecast domain"),
                statement=_text(
                    prepared.payload.get("statement"),
                    "candidate statement",
                ),
                probability=probability,
                horizon=horizon,
                confirmation_triggers=_texts(
                    prepared.payload.get("confirmation_triggers"),
                    "candidate confirmation_triggers",
                ),
                falsifiers=_texts(
                    prepared.payload.get("falsifiers"),
                    "candidate falsifiers",
                ),
                resolution_rule=_text(
                    forecast.get("resolution_rule"),
                    "forecast resolution_rule",
                ),
                reference_class=_text(
                    forecast.get("reference_class"),
                    "forecast reference_class",
                ),
                base_rate=_score(forecast.get("base_rate"), "forecast base_rate"),
                evidence_quality=average_confidence,
            ),
            action=ActionPlan(
                action_type=action_type,
                objective=_text(action.get("objective"), "action objective"),
                budget=ActionBudget(
                    max_minutes=_integer(
                        action.get("max_minutes"),
                        "action max_minutes",
                        minimum=1,
                        maximum=240,
                    ),
                    max_cost_usd=0.0,
                    max_external_calls=_integer(
                        action.get("max_external_calls"),
                        "action max_external_calls",
                        minimum=0,
                        maximum=8,
                    ),
                ),
                success_criteria=_texts(
                    action.get("success_criteria"),
                    "action success_criteria",
                ),
                failure_criteria=_texts(
                    action.get("failure_criteria"),
                    "action failure_criteria",
                ),
                details=dict(details),
                privacy_scope="public",
                access_class=ActionAccessClass.PUBLIC_OPEN,
                priority=str(action.get("priority") or "p1"),
            ),
            now=now,
        )

    @staticmethod
    def _record_attempt(
        connection: Any,
        *,
        row_id: str,
        payload: Mapping[str, object],
        status: str,
        blockers: tuple[str, ...],
        evidence_ids: tuple[str, ...] = (),
        forecast_id: str = "",
        action_id: str = "",
        now: dt.datetime,
    ) -> None:
        updated = dict(payload)
        updated["_foresight_promotion"] = {
            "status": status,
            "blockers": list(blockers),
            "evidence_ids": list(evidence_ids),
            "forecast_id": forecast_id,
            "action_id": action_id,
            "attempted_at": now.isoformat(),
        }
        candidate_status = "accepted" if status == "completed_validated" else "candidate"
        connection.execute(
            """
            UPDATE candidate_items
            SET status=?, evidence_json=?, last_seen_at=?
            WHERE id=?
            """,
            (
                candidate_status,
                json.dumps(
                    updated,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                now.isoformat(),
                row_id,
            ),
        )
        connection.commit()

    def promote_pending(
        self,
        connection: Any,
        *,
        limit: int = 20,
    ) -> dict[str, object]:
        if limit < 1:
            raise ValueError("foresight promotion limit must be positive")
        now = _aware(self._clock(), "foresight promotion clock")
        rows = _candidate_rows(connection, limit=limit)
        promoted = deferred = blocked = failed = 0
        for row in rows:
            prepared = self._prepare(connection, row, now=now)
            if isinstance(prepared, _PreparationFailure):
                payload = json.loads(str(row.get("evidence_json") or "{}"))
                self._record_attempt(
                    connection,
                    row_id=str(row["id"]),
                    payload=payload if isinstance(payload, dict) else {},
                    status=prepared.status,
                    blockers=prepared.blockers,
                    now=now,
                )
                if prepared.status.startswith("deferred"):
                    deferred += 1
                elif prepared.status.startswith("blocked"):
                    blocked += 1
                else:
                    failed += 1
                continue
            plan = self.plan_gateway.invoke(
                stage="foresight_plan_author",
                dossier_id=str(prepared.payload["dossier_id"]),
                snapshot_id=prepared.snapshot.id,
                snapshot_sha256=prepared.snapshot.content_sha256,
                context_id=prepared.context_id,
                context_receipt_sha256=prepared.plan_context_receipt_sha256,
                evidence_ids=tuple(item.evidence_id for item in prepared.selected),
                allowed_evidence_ids=snapshot_evidence_ids(prepared.snapshot),
                candidate=prepared.author_candidate,
                context_payload=prepared.context_payload,
                instructions=(
                    "Author a bounded, falsifiable foresight plan from only the "
                    "provided snapshot-bound public evidence. Supply causal "
                    "alternatives, a base-rate forecast contract, and one low-risk "
                    "public research or monitoring action. Do not return source or "
                    "evidence identity bindings; the deterministic kernel owns them."
                ),
                output_schema=self._plan_schema(),
                context_created_at=now,
                require_critic_pass=False,
            )
            if plan.status != "completed_validated" or plan.output is None:
                self._record_attempt(
                    connection,
                    row_id=prepared.row_id,
                    payload=prepared.payload,
                    status=plan.status,
                    blockers=plan.blockers,
                    evidence_ids=tuple(
                        item.evidence_id for item in prepared.selected
                    ),
                    now=now,
                )
                if plan.status.startswith("deferred"):
                    deferred += 1
                elif plan.status.startswith("blocked"):
                    blocked += 1
                else:
                    failed += 1
                continue
            try:
                request = self._request_from_plan(prepared, plan.output, now=now)
            except (KeyError, TypeError, ValueError) as exc:
                blockers = (
                    f"foresight_plan_validation_failed:{type(exc).__name__}:{exc}",
                )
                self._record_attempt(
                    connection,
                    row_id=prepared.row_id,
                    payload=prepared.payload,
                    status="failed_quality_gate",
                    blockers=blockers,
                    evidence_ids=tuple(
                        item.evidence_id for item in prepared.selected
                    ),
                    now=now,
                )
                failed += 1
                continue
            result = self.orchestrator.run(request)
            self._record_attempt(
                connection,
                row_id=prepared.row_id,
                payload=prepared.payload,
                status=result.status,
                blockers=result.blockers,
                evidence_ids=tuple(
                    item.evidence_id for item in prepared.selected
                ),
                forecast_id=result.forecast.forecast_id if result.forecast else "",
                action_id=result.action.action_id if result.action else "",
                now=now,
            )
            if result.status == "completed_validated":
                promoted += 1
            elif result.status.startswith("deferred"):
                deferred += 1
            elif result.status.startswith("blocked"):
                blocked += 1
            else:
                failed += 1
        return {
            "status": "pass",
            "candidate_count": len(rows),
            "promoted_count": promoted,
            "deferred_count": deferred,
            "blocked_count": blocked,
            "failed_count": failed,
        }


def promote_foresight_candidates(
    connection: Any,
    *,
    artifact_dir: Path,
    config_path: Path,
    integrity_key: bytes,
    dry_run: bool,
    limit: int = 20,
    env: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Production entrypoint used by contracts and local replay capsules."""

    pending_count = int(
        connection.execute(
            """
            SELECT COUNT(*) FROM candidate_items
            WHERE candidate_type='foresight_forecast'
              AND status IN ('candidate', 'shortlisted')
            """
        ).fetchone()[0]
    )
    if dry_run:
        return {
            "status": "planned",
            "candidate_count": min(pending_count, limit),
            "promoted_count": 0,
            "deferred_count": 0,
            "blocked_count": 0,
            "failed_count": 0,
        }
    if pending_count == 0:
        return {
            "status": "no_candidates",
            "candidate_count": 0,
            "promoted_count": 0,
            "deferred_count": 0,
            "blocked_count": 0,
            "failed_count": 0,
        }
    if not isinstance(integrity_key, bytes) or len(integrity_key) < 32:
        return {
            "status": "blocked_unverified_invocation",
            "candidate_count": min(pending_count, limit),
            "promoted_count": 0,
            "deferred_count": 0,
            "blocked_count": min(pending_count, limit),
            "failed_count": 0,
            "blockers": ["harness_integrity_key_missing_or_too_short"],
        }
    requirements = load_capability_route(config_path, "basic_json")
    registry = ModelRegistry.from_config(
        config_path,
        env=env,
        agent_id="foresight_plan_author",
    )
    routing_policy = RoutingPolicy(
        preferred_providers=("cpa_chatgpt", "codex"),
        allow_configured_health=True,
        allow_escalation=False,
        allow_unknown_cost=True,
    )
    governance_dir = artifact_dir / "foresight" / "governance"
    journal = GovernedInvocationJournal(
        governance_dir / "invocations.jsonl",
        integrity_key,
    )
    plan_gateway = FormalReviewModelGateway(
        model_registry=registry,
        invocation_journal=journal,
        requirements=requirements,
        routing_policy=routing_policy,
        timeout_seconds=300.0,
    )
    critic_gateway = ForesightInvocationGateway(
        model_registry=registry,
        invocation_journal=journal,
        requirements=requirements,
        routing_policy=routing_policy,
        timeout_seconds=300.0,
    )
    repository = SQLiteDossierRepository(connection)
    return ForesightCandidatePromoter(
        repository=repository,
        plan_gateway=plan_gateway,
        orchestrator=ProductionForesightOrchestrator(
            repository,
            critic_gateway,
        ),
    ).promote_pending(connection, limit=limit)


__all__ = [
    "ForesightCandidatePromoter",
    "promote_foresight_candidates",
]
