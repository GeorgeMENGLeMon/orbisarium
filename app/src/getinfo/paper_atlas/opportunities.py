from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from collections.abc import Iterable, Mapping
from typing import Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
)

from getinfo.paper_atlas.models import _freeze_json_mapping, _thaw_json
from getinfo.paper_atlas.relation_support import evidence_index, require_privacy_scope


OPPORTUNITY_SOURCE_KINDS = {
    "benchmark_saturation",
    "contradiction",
    "cross_field_method_transfer",
    "dataset_gap",
    "failed_replication",
    "missing_ablation",
    "uncombined_method_components",
    "untested_scale_regime",
}
_PRIVACY_RANK = {
    "public": 0,
    "internal": 1,
    "private": 2,
    "restricted": 3,
}
_SUPPORTED_EVIDENCE_KINDS = {
    "author_statement",
    "benchmark_record",
    "citation_record",
    "code_repository",
    "document_chunk",
    "paper_record",
    "source_document",
}
_GENERATED_EVIDENCE_KINDS = {
    "generated",
    "generated_asset",
    "explanatory_asset",
    "generated_image",
}


def _canonical_json(value: object) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _text(value: object) -> str:
    return str(value or "").strip()


def _strings(value: object) -> tuple[str, ...]:
    if isinstance(value, (str, bytes)):
        values = (value,)
    elif isinstance(value, Iterable):
        values = tuple(value)
    else:
        values = ()
    return tuple(
        sorted(
            {
                str(item).strip()
                for item in values
                if str(item).strip()
            }
        )
    )


def _mapping(value: object) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _bounded_score(value: object, *, default: float = 1.0) -> float:
    try:
        score = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(score) or not 0.0 <= score <= 1.0:
        return default
    return score


def _parse_expiry(value: object) -> dt.datetime:
    raw = _text(value)
    if not raw:
        return dt.datetime(1970, 1, 1, tzinfo=dt.UTC)
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    parsed = dt.datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        raise ValueError("expiry must be timezone-aware")
    return parsed.astimezone(dt.UTC)


class OpportunityCandidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    opportunity_id: str
    source_kind: str
    claim_type: Literal["hypothesis"] = "hypothesis"
    status: Literal["accepted", "rejected"]
    research_problem_reframe: str
    falsifiable_hypothesis: str
    mechanistic_rationale: str
    minimum_experiment: Mapping[str, Any]
    baseline: str
    candidate: str
    metric: str
    expected_observation: str
    disconfirming_observation: str
    data: str
    code: str
    compute_estimate: str
    evidence_ids: tuple[str, ...]
    uncertainty: float = Field(ge=0.0, le=1.0)
    expires_at: AwareDatetime
    failure_modes: tuple[str, ...]
    stop_rule: str
    blockers: tuple[str, ...]
    opportunity_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    _freeze_experiment = field_validator("minimum_experiment", mode="after")(
        _freeze_json_mapping
    )

    @field_serializer("minimum_experiment")
    def serialize_experiment(self, value: Mapping[str, Any]) -> dict[str, Any]:
        return _thaw_json(value)


class OpportunityMiningResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    accepted: tuple[OpportunityCandidate, ...]
    rejected: tuple[OpportunityCandidate, ...]
    result_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class OpportunityAnalyzer:
    """Compile structural gaps into falsifiable experiment contracts."""

    @staticmethod
    def _evidence_blockers(
        evidence_ids: tuple[str, ...],
        evidence: Iterable[Mapping[str, object]] | None,
        *,
        dossier_id: str | None,
        privacy_scope: str | None,
    ) -> tuple[str, ...]:
        if evidence is None:
            return ("evidence_registry_missing",)
        index = evidence_index(evidence)
        blockers: list[str] = []
        target_scope = require_privacy_scope(privacy_scope or "restricted")
        target_rank = _PRIVACY_RANK[target_scope]
        for evidence_id in evidence_ids:
            row = index.get(evidence_id)
            if row is None:
                blockers.append(f"missing_evidence:{evidence_id}")
                continue
            if dossier_id is not None and _text(row.get("dossier_id")) != dossier_id:
                blockers.append(f"cross_dossier_evidence:{evidence_id}")
            scope = _text(row.get("privacy_scope")) or "restricted"
            if scope not in _PRIVACY_RANK:
                blockers.append(f"unknown_evidence_privacy:{evidence_id}")
            elif _PRIVACY_RANK[scope] > target_rank:
                blockers.append(f"privacy_incompatible_evidence:{evidence_id}")
            kind = _text(row.get("kind")).casefold()
            if kind in _GENERATED_EVIDENCE_KINDS:
                blockers.append(f"generated_evidence:{evidence_id}")
            elif kind not in _SUPPORTED_EVIDENCE_KINDS:
                blockers.append(f"unverified_evidence_kind:{evidence_id}")
            if row.get("authorized") is not True:
                blockers.append(f"authorization_missing:{evidence_id}")
        return tuple(sorted(set(blockers)))

    def normalize_opportunity(
        self,
        raw: Mapping[str, object],
        *,
        evidence: Iterable[Mapping[str, object]] | None = None,
        dossier_id: str | None = None,
        privacy_scope: str | None = None,
        as_of: dt.datetime | None = None,
    ) -> OpportunityCandidate:
        source_kind = _text(raw.get("source_kind"))
        research_problem = _text(raw.get("research_problem_reframe"))
        hypothesis = _text(
            raw.get("falsifiable_hypothesis") or raw.get("hypothesis")
        )
        rationale = _text(raw.get("mechanistic_rationale"))
        experiment = _mapping(raw.get("minimum_experiment"))
        baseline = _text(raw.get("baseline"))
        candidate = _text(raw.get("candidate"))
        metric = _text(raw.get("metric"))
        expected = _text(raw.get("expected_observation"))
        disconfirming = _text(raw.get("disconfirming_observation"))
        data = _text(raw.get("data"))
        code = _text(raw.get("code"))
        compute_estimate = _text(raw.get("compute_estimate"))
        evidence_ids = _strings(raw.get("evidence_ids"))
        failure_modes = _strings(raw.get("failure_modes"))
        stop_rule = _text(raw.get("stop_rule"))
        blockers: list[str] = []

        required_text = (
            ("research_problem_reframe", research_problem),
            ("falsifiable_hypothesis", hypothesis),
            ("mechanistic_rationale", rationale),
            ("baseline", baseline),
            ("candidate", candidate),
            ("metric", metric),
            ("expected_observation", expected),
            ("disconfirming_observation", disconfirming),
            ("data", data),
            ("code", code),
            ("compute_estimate", compute_estimate),
            ("stop_rule", stop_rule),
        )
        for name, value in required_text:
            if not value:
                blockers.append(f"missing_{name}")
        steps = experiment.get("steps")
        if (
            not experiment
            or not isinstance(steps, Iterable)
            or isinstance(steps, (str, bytes))
            or not _strings(steps)
        ):
            blockers.append("missing_minimum_experiment")
        if source_kind not in OPPORTUNITY_SOURCE_KINDS:
            blockers.append("unsupported_opportunity_source")
        if not evidence_ids:
            blockers.append("missing_evidence_ids")
        if not failure_modes:
            blockers.append("missing_failure_modes")
        try:
            expires_at = _parse_expiry(raw.get("expires_at"))
        except (TypeError, ValueError):
            expires_at = dt.datetime(1970, 1, 1, tzinfo=dt.UTC)
            blockers.append("invalid_expiry")
        if as_of is not None:
            if as_of.tzinfo is None:
                raise ValueError("as_of must be timezone-aware")
            as_of = as_of.astimezone(dt.UTC)
        if as_of is not None and expires_at <= as_of:
            blockers.append("expired_opportunity")
        blockers.extend(
            self._evidence_blockers(
                evidence_ids,
                evidence,
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
            )
        )
        blockers = sorted(set(blockers))
        status: Literal["accepted", "rejected"] = (
            "rejected" if blockers else "accepted"
        )
        opportunity_id = _text(raw.get("opportunity_id"))
        if not opportunity_id:
            opportunity_id = "paper-opportunity-" + _digest(
                [source_kind, research_problem, hypothesis]
            )[:20]
        payload = {
            "opportunity_id": opportunity_id,
            "source_kind": source_kind,
            "claim_type": "hypothesis",
            "status": status,
            "research_problem_reframe": research_problem,
            "falsifiable_hypothesis": hypothesis,
            "mechanistic_rationale": rationale,
            "minimum_experiment": experiment,
            "baseline": baseline,
            "candidate": candidate,
            "metric": metric,
            "expected_observation": expected,
            "disconfirming_observation": disconfirming,
            "data": data,
            "code": code,
            "compute_estimate": compute_estimate,
            "evidence_ids": list(evidence_ids),
            "uncertainty": _bounded_score(raw.get("uncertainty"), default=1.0),
            "expires_at": expires_at.isoformat(),
            "failure_modes": list(failure_modes),
            "stop_rule": stop_rule,
            "blockers": blockers,
        }
        return OpportunityCandidate(
            **payload,
            opportunity_sha256=_digest(payload),
        )

    def mine(
        self,
        candidates: Iterable[Mapping[str, object]],
        *,
        evidence: Iterable[Mapping[str, object]] | None = None,
        dossier_id: str | None = None,
        privacy_scope: str | None = None,
        as_of: dt.datetime | None = None,
    ) -> OpportunityMiningResult:
        normalized = [
            self.normalize_opportunity(
                raw,
                evidence=evidence,
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
                as_of=as_of,
            )
            for raw in candidates
        ]
        unique = {
            item.opportunity_sha256: item
            for item in normalized
        }
        ordered = tuple(
            sorted(
                unique.values(),
                key=lambda item: (
                    item.status,
                    item.opportunity_id,
                    item.opportunity_sha256,
                ),
            )
        )
        accepted = tuple(item for item in ordered if item.status == "accepted")
        rejected = tuple(item for item in ordered if item.status == "rejected")
        payload = {
            "accepted": [
                item.model_dump(mode="json")
                for item in accepted
            ],
            "rejected": [
                item.model_dump(mode="json")
                for item in rejected
            ],
        }
        return OpportunityMiningResult(
            accepted=accepted,
            rejected=rejected,
            result_sha256=_digest(payload),
        )


__all__ = [
    "OPPORTUNITY_SOURCE_KINDS",
    "OpportunityAnalyzer",
    "OpportunityCandidate",
    "OpportunityMiningResult",
]
