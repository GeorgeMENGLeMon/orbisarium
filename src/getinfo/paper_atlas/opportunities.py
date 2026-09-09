from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import math
import re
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

from getinfo.paper_atlas.authority import (
    PAPER_OPPORTUNITY_ALGORITHM_VERSION,
    PAPER_OPPORTUNITY_SOURCE_KINDS,
    PAPER_OPPORTUNITY_STRUCTURAL_SOURCE_SCHEMA,
    RepositoryPaperAuthority,
    canonical_opportunity_source_payload,
    canonical_opportunity_structural_input,
    is_exact_opportunity_source_receipt,
    require_repository_paper_authority,
)
from getinfo.paper_atlas.authority_models import EvidenceAuthorityIntegrityError
from getinfo.paper_atlas.integrity import content_sha256, privacy_allows
from getinfo.paper_atlas.models import (
    PaperAtlasOpportunityHypothesis,
    _freeze_json_mapping,
    _thaw_json,
)
from getinfo.paper_atlas.relation_support import require_privacy_scope


OPPORTUNITY_SOURCE_KINDS = set(PAPER_OPPORTUNITY_SOURCE_KINDS)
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
_COMPLEMENTARY_OPERATORS = {
    ">=": "<",
    ">": "<=",
    "<=": ">",
    "<": ">=",
    "==": "!=",
    "!=": "==",
}
_GENERATED_DESIGN_FIELDS = (
    "research_problem_reframe",
    "falsifiable_hypothesis",
    "mechanistic_rationale",
    "minimum_experiment",
    "gap",
    "baseline",
    "candidate",
    "metric",
    "metric_id",
    "mechanism_id",
    "expected_observation",
    "disconfirming_observation",
    "data",
    "code",
    "compute_estimate",
    "uncertainty",
    "expires_at",
    "failure_modes",
    "stop_rule",
    "discovery_method",
)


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


def _identifier(value: object) -> str:
    return "_".join(
        part
        for part in "".join(
            character if character.isalnum() else " "
            for character in _text(value).casefold()
        ).split()
        if part
    )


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
                if item is not None and str(item).strip()
            }
        )
    )


def _mapping(value: object) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _canonical_set_like(value: object) -> list[Any]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        values = (value,) if value not in (None, "") else ()
    else:
        values = tuple(value)
    unique = {
        _canonical_json(item): item
        for item in values
        if item is not None and str(item).strip()
    }
    return [unique[key] for key in sorted(unique)]


def _canonical_experiment(value: object) -> dict[str, Any]:
    experiment = _mapping(value)
    experiment["controls"] = _canonical_set_like(
        experiment.get("controls")
    )
    experiment["seeds"] = _canonical_set_like(experiment.get("seeds"))
    return experiment


def opportunity_source_observation_payload(
    value: Mapping[str, object],
) -> dict[str, object]:
    observation = _text(
        value.get("source_observation") or value.get("observation")
    )
    if not observation:
        raise ValueError("source_observation is required")
    return {
        "schema": "paper-opportunity-source-observation.v2",
        "assertion_type": "source_observation",
        "source_kind": _text(value.get("source_kind")),
        "observation": observation,
    }


def opportunity_structural_source_payload(
    value: Mapping[str, object],
) -> dict[str, object]:
    structural_input = canonical_opportunity_structural_input(
        {
            key: item
            for key, item in dict(value).items()
            if key != "evidence_ids"
        }
    )
    return {
        "schema": PAPER_OPPORTUNITY_STRUCTURAL_SOURCE_SCHEMA,
        "assertion_type": "deterministic_structural_input",
        "source_kind": structural_input["source_kind"],
        "structural_input": structural_input,
    }


def _read_field(value: Mapping[str, object] | object, field: str) -> object:
    if isinstance(value, Mapping):
        return value.get(field)
    return getattr(value, field)


def opportunity_generated_design(
    value: Mapping[str, object] | object,
) -> dict[str, object]:
    generated: dict[str, object] = {}
    for field in _GENERATED_DESIGN_FIELDS:
        item = _read_field(value, field)
        if field == "minimum_experiment":
            item = _thaw_json(item) if isinstance(item, Mapping) else {}
        elif field in {"failure_modes"}:
            item = list(item or ())
        elif field == "expires_at" and isinstance(item, dt.datetime):
            item = item.isoformat()
        generated[field] = item
    return generated


def opportunity_derivation_claim_payload(
    *,
    algorithm_version: str,
    input_receipt_ids: Iterable[str],
    source_observation_sha256s: Iterable[str],
    generated_design: Mapping[str, object],
    provenance: Mapping[str, object],
) -> dict[str, object]:
    design = dict(generated_design)
    normalized_provenance, replayability = (
        _validated_derivation_provenance(provenance)
    )
    return {
        "schema": "paper-opportunity-derivation.v2",
        "claim_classification": "derived_inference",
        "replayability": replayability,
        "algorithm_version": _text(algorithm_version),
        "input_receipt_ids": list(_strings(input_receipt_ids)),
        "source_observation_sha256s": list(
            _strings(source_observation_sha256s)
        ),
        "provenance": normalized_provenance,
        "generated_design": design,
        "generated_design_sha256": content_sha256(design),
    }


_SHA256_PATTERN = re.compile(r"^[a-f0-9]{64}$")


def _validated_derivation_provenance(
    value: Mapping[str, object],
) -> tuple[dict[str, object], str]:
    provenance = dict(value)
    schema = _text(provenance.get("schema"))
    receipt_sha256 = _text(
        provenance.get("invocation_receipt_sha256")
        or provenance.get("transform_receipt_sha256")
    )
    body = {
        key: item
        for key, item in provenance.items()
        if key
        not in {
            "invocation_receipt_sha256",
            "transform_receipt_sha256",
        }
    }
    if schema == "paper-authenticated-model-invocation-receipt.v2":
        required_text_fields = {
            "authentication_receipt_id",
            "journal_receipt_id",
            "provider",
            "model_id",
            "model_call_id",
        }
        required_hash_fields = {
            "authentication_receipt_sha256",
            "response_sha256",
            "generated_design_sha256",
        }
        if (
            any(
                not _text(provenance.get(key))
                for key in required_text_fields
            )
            or any(
                not _SHA256_PATTERN.fullmatch(
                    _text(provenance.get(key))
                )
                for key in required_hash_fields
            )
            or not _SHA256_PATTERN.fullmatch(receipt_sha256)
            or not hmac.compare_digest(
                receipt_sha256,
                content_sha256(body),
            )
        ):
            raise ValueError(
                "invalid authenticated model invocation provenance"
            )
        return (provenance, "authenticated_not_executable")
    if schema == "paper-model-invocation-receipt.v1":
        required_text_fields = {
            "provider",
            "model_id",
            "invocation_id",
        }
        required_hash_fields = {
            "prompt_sha256",
            "config_sha256",
            "response_sha256",
        }
        if (
            any(not _text(provenance.get(key)) for key in required_text_fields)
            or any(
                not _SHA256_PATTERN.fullmatch(
                    _text(provenance.get(key))
                )
                for key in required_hash_fields
            )
            or not _SHA256_PATTERN.fullmatch(receipt_sha256)
            or not hmac.compare_digest(
                receipt_sha256,
                content_sha256(body),
            )
        ):
            raise ValueError("invalid model invocation provenance receipt")
        return (
            provenance,
            "unauthenticated_external_claim",
        )
    if schema == "paper-deterministic-transform-receipt.v1":
        if (
            not _text(provenance.get("transform_id"))
            or not _SHA256_PATTERN.fullmatch(
                _text(provenance.get("transform_input_sha256"))
            )
            or not _SHA256_PATTERN.fullmatch(
                _text(provenance.get("transform_output_sha256"))
            )
            or not _SHA256_PATTERN.fullmatch(receipt_sha256)
            or content_sha256(provenance.get("transform_input"))
            != provenance.get("transform_input_sha256")
            or not hmac.compare_digest(
                receipt_sha256,
                content_sha256(body),
            )
        ):
            raise ValueError("invalid deterministic transform provenance receipt")
        return (provenance, "deterministic")
    raise ValueError("unsupported opportunity derivation provenance")


def _predicate_display(predicate: Mapping[str, object]) -> str:
    return (
        f"{_text(predicate.get('metric_id'))} "
        f"{_text(predicate.get('operator'))} "
        f"{predicate.get('value')} {_text(predicate.get('unit'))} "
        f"for {_text(predicate.get('population'))} "
        f"during {_text(predicate.get('evaluation_window'))}"
    )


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
    dossier_id: str
    privacy_scope: Literal["public", "internal", "private", "restricted"]
    claim_type: Literal["hypothesis"] = "hypothesis"
    status: Literal["accepted", "rejected"]
    research_problem_reframe: str
    falsifiable_hypothesis: str
    mechanistic_rationale: str
    minimum_experiment: Mapping[str, Any]
    gap: str
    baseline: str
    candidate: str
    metric: str
    metric_id: str
    mechanism_id: str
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
    discovery_method: str
    blockers: tuple[str, ...]
    authority_receipt_id: str | None = None
    authority_issuer_id: str | None = None
    authority_receipt_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    authority_signature_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    opportunity_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    _freeze_experiment = field_validator("minimum_experiment", mode="after")(
        _freeze_json_mapping
    )

    @field_serializer("minimum_experiment")
    def serialize_experiment(self, value: Mapping[str, Any]) -> dict[str, Any]:
        return _thaw_json(value)

    def to_persisted(self) -> PaperAtlasOpportunityHypothesis:
        if self.status != "accepted" or self.blockers:
            raise ValueError("rejected or blocked opportunity cannot be persisted")
        if not all(
            (
                self.authority_receipt_id,
                self.authority_issuer_id,
                self.authority_receipt_sha256,
                self.authority_signature_sha256,
            )
        ):
            raise ValueError(
                "opportunity persistence requires an issuer-bound receipt"
            )
        return PaperAtlasOpportunityHypothesis.create(
            id=self.opportunity_id,
            source_kind=self.source_kind,
            claim_type="hypothesis",
            status="accepted",
            dossier_id=self.dossier_id,
            privacy_scope=self.privacy_scope,
            evidence_ids=self.evidence_ids,
            research_problem_reframe=self.research_problem_reframe,
            falsifiable_hypothesis=self.falsifiable_hypothesis,
            mechanistic_rationale=self.mechanistic_rationale,
            minimum_experiment=self.minimum_experiment,
            gap=self.gap,
            baseline=self.baseline,
            candidate=self.candidate,
            metric=self.metric,
            metric_id=self.metric_id,
            mechanism_id=self.mechanism_id,
            expected_observation=self.expected_observation,
            disconfirming_observation=self.disconfirming_observation,
            data=self.data,
            code=self.code,
            compute_estimate=self.compute_estimate,
            uncertainty=self.uncertainty,
            expires_at=self.expires_at,
            failure_modes=self.failure_modes,
            stop_rule=self.stop_rule,
            discovery_method=self.discovery_method,
            authority_receipt_id=self.authority_receipt_id,
            authority_issuer_id=self.authority_issuer_id,
            authority_receipt_sha256=self.authority_receipt_sha256,
            authority_signature_sha256=self.authority_signature_sha256,
        )


class OpportunityMiningResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    accepted: tuple[OpportunityCandidate, ...]
    rejected: tuple[OpportunityCandidate, ...]
    result_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class OpportunityAnalyzer:
    """Compile structural gaps into falsifiable experiment contracts."""

    def __init__(
        self,
        *,
        authority: RepositoryPaperAuthority | None = None,
        algorithm_version: str = "paper-opportunity-v2",
    ) -> None:
        self._authority = require_repository_paper_authority(
            authority,
            allow_none=True,
        )
        self.algorithm_version = (
            str(algorithm_version).strip() or "paper-opportunity-v2"
        )

    @property
    def authority(self) -> RepositoryPaperAuthority | None:
        return require_repository_paper_authority(
            self._authority,
            allow_none=True,
        )

    def _evidence_blockers(
        self,
        evidence_ids: tuple[str, ...],
        *,
        dossier_id: str,
        privacy_scope: str,
        source_kind: str,
    ) -> tuple[str, ...]:
        if self.authority is None:
            return ("repository_authority_missing",)
        blockers: list[str] = []
        for evidence_id in evidence_ids:
            try:
                receipt = self.authority.get_receipt(evidence_id)
            except EvidenceAuthorityIntegrityError:
                blockers.append(f"invalid_authority_receipt:{evidence_id}")
                continue
            if receipt is None:
                blockers.append(f"missing_authority_receipt:{evidence_id}")
                continue
            if not is_exact_opportunity_source_receipt(
                receipt,
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
                source_kind=source_kind,
            ):
                blockers.append(
                    f"replayed_opportunity_source_required:{evidence_id}"
                )
            if receipt.issuer_id != self.authority.issuer_id:
                blockers.append(f"authority_issuer_mismatch:{evidence_id}")
            if receipt.dossier_id != dossier_id:
                blockers.append(f"cross_dossier_evidence:{evidence_id}")
            if not privacy_allows(receipt.privacy_scope, privacy_scope):
                blockers.append(f"privacy_incompatible_evidence:{evidence_id}")
            if receipt.purpose != "opportunity":
                blockers.append(f"authority_purpose_mismatch:{evidence_id}")
            if receipt.predicate != source_kind:
                blockers.append(f"predicate_mismatch:{evidence_id}")
            source_payload = dict(receipt.claim_payload)
            try:
                canonical_source = canonical_opportunity_source_payload(
                    source_payload
                )
            except (TypeError, ValueError):
                blockers.append(
                    f"opportunity_source_observation_invalid:{evidence_id}"
                )
            else:
                if (
                    canonical_source != source_payload
                    or canonical_source.get("source_kind")
                    != source_kind
                ):
                    blockers.append(
                        "opportunity_source_observation_invalid:"
                        f"{evidence_id}"
                    )
        return tuple(sorted(set(blockers)))

    @staticmethod
    def _falsifiability_blockers(
        *,
        experiment: Mapping[str, Any],
        baseline: str,
        candidate: str,
        metric: str,
        metric_id: str,
        mechanism_id: str,
        expected: str,
        disconfirming: str,
    ) -> tuple[str, ...]:
        blockers: list[str] = []
        experiment_metric_id = _text(experiment.get("metric_id"))
        if not metric_id or experiment_metric_id != metric_id:
            blockers.extend(
                (
                    "outcome_predicate_metric_mismatch",
                    "threshold_metric_mismatch",
                )
            )
        predicates = _mapping(experiment.get("outcome_predicates"))
        expected_predicate = _mapping(predicates.get("expected"))
        disconfirming_predicate = _mapping(
            predicates.get("disconfirming")
        )
        predicate_values: list[float] = []
        for predicate in (expected_predicate, disconfirming_predicate):
            try:
                predicate_values.append(float(predicate.get("value")))
            except (TypeError, ValueError):
                predicate_values.append(math.nan)
        if (
            not expected_predicate
            or not disconfirming_predicate
            or not all(math.isfinite(value) for value in predicate_values)
            or not _text(expected_predicate.get("unit"))
            or not _text(disconfirming_predicate.get("unit"))
        ):
            blockers.append("hypothesis_missing_decision_threshold")
        predicate_metric_ids = {
            _text(expected_predicate.get("metric_id")),
            _text(disconfirming_predicate.get("metric_id")),
        }
        if predicate_metric_ids != {metric_id}:
            blockers.append("outcome_predicate_metric_mismatch")
        comparable_fields = (
            "value",
            "unit",
            "population",
            "evaluation_window",
        )
        if any(
            expected_predicate.get(field)
            != disconfirming_predicate.get(field)
            for field in comparable_fields
        ) or not all(
            _text(expected_predicate.get(field))
            for field in ("population", "evaluation_window")
        ):
            blockers.append("outcome_predicates_not_comparable")
        expected_operator = _text(expected_predicate.get("operator"))
        disconfirming_operator = _text(
            disconfirming_predicate.get("operator")
        )
        if (
            _COMPLEMENTARY_OPERATORS.get(expected_operator)
            != disconfirming_operator
        ):
            blockers.append("outcome_rules_not_logical_complements")
        raw_probe = experiment.get("mechanism_probe")
        probe = dict(raw_probe) if isinstance(raw_probe, Mapping) else {}
        mediator_metric_id = _text(probe.get("mediator_metric_id"))
        if not mediator_metric_id:
            blockers.append("mechanism_probe_missing_mediator_metric")
        expected_contrast = _mapping(probe.get("expected_contrast"))
        disconfirming_contrast = _mapping(
            probe.get("disconfirming_contrast")
        )
        contrast_fields_match = all(
            expected_contrast.get(field)
            == disconfirming_contrast.get(field)
            for field in ("value", "unit")
        )
        contrast_operators_match = (
            _COMPLEMENTARY_OPERATORS.get(
                _text(expected_contrast.get("operator"))
            )
            == _text(disconfirming_contrast.get("operator"))
        )
        causal_binding_matches = (
            _text(probe.get("mechanism_id")) == mechanism_id
            and _text(probe.get("treatment")) == candidate
            and _text(probe.get("control")) == baseline
            and _text(probe.get("population"))
            == _text(expected_predicate.get("population"))
            and _text(probe.get("evaluation_window"))
            == _text(expected_predicate.get("evaluation_window"))
        )
        if not causal_binding_matches:
            blockers.append("mechanism_probe_causal_contrast_mismatch")
        if (
            not mechanism_id
            or not mediator_metric_id
            or not expected_contrast
            or not disconfirming_contrast
            or not contrast_fields_match
            or not contrast_operators_match
        ):
            blockers.append("mechanism_probe_not_operational")
        vague_metrics = {
            "better",
            "quality",
            "performance",
            "improvement",
            "score",
        }
        if metric.casefold() in vague_metrics or len(metric.split()) < 2:
            blockers.append("metric_not_operational")
        if baseline.casefold() == candidate.casefold():
            blockers.append("baseline_candidate_not_distinct")
        if expected.casefold() == disconfirming.casefold():
            blockers.append("outcomes_not_discriminative")
        steps = _strings(experiment.get("steps"))
        controls = _strings(experiment.get("controls"))
        seeds = _strings(experiment.get("seeds"))
        protocol = _text(experiment.get("evaluation_protocol"))
        if (
            len(steps) < 3
            or not controls
            or len(seeds) < 3
            or not protocol
            or not predicates
            or not probe
        ):
            blockers.append("minimum_experiment_not_reproducible")
        return tuple(sorted(set(blockers)))

    def normalize_opportunity(
        self,
        raw: Mapping[str, object],
        *,
        evidence: Iterable[Mapping[str, object]] | None,
        dossier_id: str,
        privacy_scope: str,
        as_of: dt.datetime,
        discovery_method: str = "candidate_normalization",
    ) -> OpportunityCandidate:
        dossier_id = _text(dossier_id)
        if not dossier_id:
            raise ValueError("dossier_id is required")
        privacy_scope = require_privacy_scope(privacy_scope)
        if as_of.tzinfo is None:
            raise ValueError("as_of must be timezone-aware")
        as_of = as_of.astimezone(dt.UTC)
        source_kind = _text(raw.get("source_kind"))
        research_problem = _text(raw.get("research_problem_reframe"))
        rationale = _text(raw.get("mechanistic_rationale"))
        experiment = _canonical_experiment(raw.get("minimum_experiment"))
        gap = _text(raw.get("gap"))
        baseline = _text(raw.get("baseline"))
        candidate = _text(raw.get("candidate"))
        metric = _text(raw.get("metric"))
        metric_id = _text(raw.get("metric_id"))
        mechanism_id = _text(raw.get("mechanism_id"))
        predicates = _mapping(experiment.get("outcome_predicates"))
        expected_predicate = _mapping(predicates.get("expected"))
        disconfirming_predicate = _mapping(
            predicates.get("disconfirming")
        )
        expected = (
            _predicate_display(expected_predicate)
            if expected_predicate
            else ""
        )
        disconfirming = (
            _predicate_display(disconfirming_predicate)
            if disconfirming_predicate
            else ""
        )
        hypothesis = (
            f"Relative to {baseline}, {candidate} should satisfy: {expected}."
            if baseline and candidate and expected
            else ""
        )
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
            ("gap", gap),
            ("baseline", baseline),
            ("candidate", candidate),
            ("metric", metric),
            ("metric_id", metric_id),
            ("mechanism_id", mechanism_id),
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
        if expires_at <= as_of:
            blockers.append("expired_opportunity")
        blockers.extend(
            self._falsifiability_blockers(
                experiment=experiment,
                baseline=baseline,
                candidate=candidate,
                metric=metric,
                metric_id=metric_id,
                mechanism_id=mechanism_id,
                expected=expected,
                disconfirming=disconfirming,
            )
        )
        blockers.extend(
            self._evidence_blockers(
                evidence_ids,
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
                source_kind=source_kind,
            )
        )
        generated_design = opportunity_generated_design(
            {
                "research_problem_reframe": research_problem,
                "falsifiable_hypothesis": hypothesis,
                "mechanistic_rationale": rationale,
                "minimum_experiment": experiment,
                "gap": gap,
                "baseline": baseline,
                "candidate": candidate,
                "metric": metric,
                "metric_id": metric_id,
                "mechanism_id": mechanism_id,
                "expected_observation": expected,
                "disconfirming_observation": disconfirming,
                "data": data,
                "code": code,
                "compute_estimate": compute_estimate,
                "uncertainty": _bounded_score(
                    raw.get("uncertainty"),
                    default=1.0,
                ),
                "expires_at": expires_at,
                "failure_modes": failure_modes,
                "stop_rule": stop_rule,
                "discovery_method": discovery_method,
            }
        )
        generation_provenance: dict[str, object] | None = None
        if self.authority is not None:
            raw_provenance = raw.get("generation_provenance")
            if not isinstance(raw_provenance, Mapping):
                blockers.append("generation_provenance_missing")
            else:
                try:
                    generation_provenance, replayability = (
                        _validated_derivation_provenance(raw_provenance)
                    )
                except ValueError:
                    blockers.append("generation_provenance_invalid")
                else:
                    if replayability == "deterministic":
                        try:
                            replayed_design = self.replay_derivation(
                                generation_provenance
                            )
                        except ValueError:
                            blockers.append(
                                "generation_provenance_transform_unregistered_or_invalid"
                            )
                        else:
                            declared_output_sha256 = _text(
                                generation_provenance.get(
                                    "transform_output_sha256"
                                )
                            )
                            if (
                                replayed_design != generated_design
                                or declared_output_sha256
                                != content_sha256(generated_design)
                            ):
                                blockers.append(
                                    "generation_provenance_output_mismatch"
                                )
                    elif (
                        replayability
                        == "unauthenticated_external_claim"
                    ):
                        blockers.append(
                            "generation_provenance_unauthenticated_external_claim"
                        )
                    elif replayability == "authenticated_not_executable":
                        try:
                            self.authority.verify_model_invocation_provenance(
                                generation_provenance,
                                generated_design=generated_design,
                                dossier_id=dossier_id,
                                privacy_scope=privacy_scope,
                                input_receipt_ids=evidence_ids,
                            )
                        except (
                            EvidenceAuthorityIntegrityError,
                            TypeError,
                            ValueError,
                        ):
                            blockers.append(
                                "generation_provenance_authentication_failed"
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
            "dossier_id": dossier_id,
            "privacy_scope": privacy_scope,
            "claim_type": "hypothesis",
            "status": status,
            "research_problem_reframe": research_problem,
            "falsifiable_hypothesis": hypothesis,
            "mechanistic_rationale": rationale,
            "minimum_experiment": experiment,
            "gap": gap,
            "baseline": baseline,
            "candidate": candidate,
            "metric": metric,
            "metric_id": metric_id,
            "mechanism_id": mechanism_id,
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
            "discovery_method": discovery_method,
            "blockers": blockers,
        }
        authority_binding: dict[str, str | None] = {
            "authority_receipt_id": None,
            "authority_issuer_id": None,
            "authority_receipt_sha256": None,
            "authority_signature_sha256": None,
        }
        if status == "accepted" and self.authority is not None:
            try:
                if generation_provenance is None:
                    raise EvidenceAuthorityIntegrityError(
                        "opportunity generation provenance is required"
                    )
                receipt = self.authority.issue_opportunity_receipt(
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
                    opportunity_id=opportunity_id,
                    source_kind=source_kind,
                    input_receipt_ids=evidence_ids,
                    generated_design=generated_design,
                    provenance=generation_provenance,
                )
                if (
                    receipt.claim_payload.get("algorithm_version")
                    != PAPER_OPPORTUNITY_ALGORITHM_VERSION
                ):
                    raise EvidenceAuthorityIntegrityError(
                        "opportunity authority algorithm mismatch"
                    )
            except EvidenceAuthorityIntegrityError:
                blockers = sorted(
                    {*blockers, "opportunity_receipt_issue_failed"}
                )
                payload["status"] = "rejected"
                payload["blockers"] = blockers
            else:
                authority_binding = {
                    "authority_receipt_id": receipt.id,
                    "authority_issuer_id": receipt.issuer_id,
                    "authority_receipt_sha256": receipt.receipt_sha256,
                    "authority_signature_sha256": receipt.signature_sha256,
                }
        payload.update(authority_binding)
        return OpportunityCandidate(
            **payload,
            opportunity_sha256=_digest(payload),
        )

    @staticmethod
    def _compile_structural_signal(
        raw: Mapping[str, object],
    ) -> dict[str, object]:
        source_kind = _text(raw.get("source_kind"))
        subject = _text(raw.get("subject"))
        gap = _text(raw.get("gap"))
        baseline = _text(raw.get("baseline"))
        candidate = _text(raw.get("candidate"))
        metric = _text(raw.get("metric"))
        metric_id = _text(raw.get("metric_id"))
        mechanism_id = _text(raw.get("mechanism_id"))
        threshold = _text(raw.get("decision_threshold"))
        threshold_contract = _mapping(raw.get("threshold"))
        raw_mechanism_probe = _mapping(raw.get("mechanism_probe"))
        data = _text(raw.get("data"))
        code = _text(raw.get("code"))
        compute_estimate = _text(raw.get("compute_estimate"))
        signal_id = _text(raw.get("signal_id"))
        population = data
        evaluation_window = (
            "one registered five-seed paired evaluation run"
        )
        outcome_predicates = _mapping(raw.get("outcome_predicates"))
        if not outcome_predicates and threshold_contract:
            outcome_predicates = {
                "expected": {
                    "metric_id": metric_id,
                    "operator": _text(
                        threshold_contract.get("expected_operator")
                    ),
                    "value": threshold_contract.get("value"),
                    "unit": _text(threshold_contract.get("unit")),
                    "population": population,
                    "evaluation_window": evaluation_window,
                },
                "disconfirming": {
                    "metric_id": metric_id,
                    "operator": _text(
                        threshold_contract.get(
                            "disconfirming_operator"
                        )
                    ),
                    "value": threshold_contract.get("value"),
                    "unit": _text(threshold_contract.get("unit")),
                    "population": population,
                    "evaluation_window": evaluation_window,
                },
            }
        mechanism_probe = raw_mechanism_probe
        if not _text(mechanism_probe.get("mediator_metric_id")):
            mediator = _identifier(
                mechanism_probe.get("measurement")
                or f"{mechanism_id} mediator"
            )
            mechanism_probe = {
                "mechanism_id": mechanism_id,
                "mediator_metric_id": mediator,
                "treatment": candidate,
                "control": baseline,
                "population": population,
                "evaluation_window": evaluation_window,
                "expected_contrast": {
                    "operator": ">",
                    "value": 0,
                    "unit": "normalized_effect",
                },
                "disconfirming_contrast": {
                    "operator": "<=",
                    "value": 0,
                    "unit": "normalized_effect",
                },
            }
        experiment = {
            "steps": [
                f"Freeze the dataset, model, budget and {baseline} baseline.",
                f"Run {baseline} and {candidate} over at least five fixed seeds.",
                f"Evaluate {metric} with the registered decision threshold.",
            ],
            "controls": [
                "same dataset, model checkpoint, decoding budget and seed set",
            ],
            "seeds": [1, 2, 3, 4, 5],
            "evaluation_protocol": (
                "paired comparison with bootstrap confidence interval"
            ),
            "decision_threshold": threshold,
            "metric_id": metric_id,
            "outcome_predicates": outcome_predicates,
            "mechanism_probe": mechanism_probe,
        }
        return {
            "opportunity_id": signal_id or (
                "paper-opportunity-"
                + _digest([source_kind, subject, gap, baseline, candidate])[:20]
            ),
            "source_kind": source_kind,
            "research_problem_reframe": (
                f"How much does {subject} matter when {gap}?"
            ),
            "falsifiable_hypothesis": (
                f"{candidate} improves {metric} over {baseline} by {threshold} "
                "under matched controls."
            ),
            "mechanistic_rationale": (
                f"The structural signal is {source_kind}: {gap}. The candidate "
                "isolates that variable while holding the remaining system fixed."
            ),
            "minimum_experiment": experiment,
            "gap": gap,
            "baseline": baseline,
            "candidate": candidate,
            "metric": metric,
            "metric_id": metric_id,
            "mechanism_id": mechanism_id,
            "expected_observation": (
                f"The candidate exceeds the baseline on {metric} by {threshold}."
            ),
            "disconfirming_observation": (
                f"The candidate gain on {metric} is below {threshold}, reverses, "
                "or disappears under the registered controls."
            ),
            "data": data,
            "code": code,
            "compute_estimate": compute_estimate,
            "evidence_ids": list(_strings(raw.get("evidence_ids"))),
            "uncertainty": _bounded_score(raw.get("uncertainty"), default=0.5),
            "expires_at": _text(raw.get("expires_at")),
            "failure_modes": list(_strings(raw.get("failure_modes"))),
            "stop_rule": (
                f"Stop after the registered seeds; reject when the gain is below "
                f"{threshold} or any leakage control fails."
            ),
        }

    @classmethod
    def _deterministic_structural_provenance(
        cls,
        raw: Mapping[str, object],
        *,
        dossier_id: str,
        privacy_scope: str,
        as_of: dt.datetime,
    ) -> dict[str, object]:
        transform_input = json.loads(_canonical_json(dict(raw)))
        compiled = cls._compile_structural_signal(transform_input)
        preview = cls().normalize_opportunity(
            compiled,
            evidence=None,
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
            as_of=as_of,
            discovery_method="structural_opportunity_compiler",
        )
        generated_design = opportunity_generated_design(preview)
        body: dict[str, object] = {
            "schema": "paper-deterministic-transform-receipt.v1",
            "transform_id": "paper-opportunity-structural-compiler.v1",
            "transform_input": transform_input,
            "transform_input_sha256": content_sha256(transform_input),
            "dossier_id": dossier_id,
            "privacy_scope": privacy_scope,
            "as_of": as_of.astimezone(dt.UTC).isoformat(),
            "transform_output_sha256": content_sha256(generated_design),
        }
        return {
            **body,
            "transform_receipt_sha256": content_sha256(body),
        }

    def _source_bound_structural_input(
        self,
        raw: Mapping[str, object],
        *,
        dossier_id: str,
        privacy_scope: str,
    ) -> dict[str, object]:
        caller_input = dict(raw)
        if self.authority is None:
            return caller_input
        evidence_ids = _strings(caller_input.get("evidence_ids"))
        opportunity_id = _text(caller_input.get("signal_id"))
        source_kind = _text(caller_input.get("source_kind"))
        try:
            declared = canonical_opportunity_structural_input(
                {
                    key: item
                    for key, item in caller_input.items()
                    if key != "evidence_ids"
                }
            )
            replayed = self.authority.replay_opportunity_structural_input(
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
                opportunity_id=opportunity_id,
                source_kind=source_kind,
                input_receipt_ids=evidence_ids,
            )
        except (
            EvidenceAuthorityIntegrityError,
            TypeError,
            ValueError,
        ):
            return caller_input
        replayed_structural = {
            key: item
            for key, item in replayed.items()
            if key != "evidence_ids"
        }
        if replayed_structural != declared:
            return caller_input
        return replayed

    @classmethod
    def replay_derivation(
        cls,
        provenance: Mapping[str, object],
    ) -> dict[str, object]:
        normalized, replayability = _validated_derivation_provenance(
            provenance
        )
        if (
            replayability != "deterministic"
            or normalized.get("transform_id")
            != "paper-opportunity-structural-compiler.v1"
        ):
            raise ValueError(
                "opportunity derivation is not an executable deterministic transform"
            )
        transform_input = normalized.get("transform_input")
        if not isinstance(transform_input, Mapping):
            raise ValueError("deterministic transform input is missing")
        try:
            as_of = dt.datetime.fromisoformat(
                _text(normalized.get("as_of")).replace("Z", "+00:00")
            )
        except ValueError as exc:
            raise ValueError(
                "deterministic transform as_of is invalid"
            ) from exc
        compiled = cls._compile_structural_signal(transform_input)
        preview = cls().normalize_opportunity(
            compiled,
            evidence=None,
            dossier_id=_text(normalized.get("dossier_id")),
            privacy_scope=_text(normalized.get("privacy_scope")),
            as_of=as_of,
            discovery_method="structural_opportunity_compiler",
        )
        generated_design = opportunity_generated_design(preview)
        if content_sha256(generated_design) != normalized.get(
            "transform_output_sha256"
        ):
            raise ValueError(
                "deterministic opportunity derivation did not reproduce its output"
            )
        return generated_design

    def mine(
        self,
        candidates: Iterable[Mapping[str, object]],
        *,
        structural_evidence: Iterable[Mapping[str, object]] = (),
        evidence: Iterable[Mapping[str, object]] | None,
        dossier_id: str,
        privacy_scope: str,
        as_of: dt.datetime,
    ) -> OpportunityMiningResult:
        materialized_evidence = (
            None if evidence is None else tuple(dict(item) for item in evidence)
        )
        explicit_candidates = tuple(dict(item) for item in candidates)
        structural_inputs = tuple(dict(item) for item in structural_evidence)
        source_bound_inputs = tuple(
            self._source_bound_structural_input(
                item,
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
            )
            for item in structural_inputs
        )
        derived_candidates = tuple(
            {
                **self._compile_structural_signal(item),
                "generation_provenance": (
                    self._deterministic_structural_provenance(
                        item,
                        dossier_id=dossier_id,
                        privacy_scope=privacy_scope,
                        as_of=as_of,
                    )
                ),
            }
            for item in source_bound_inputs
        )
        normalized: list[OpportunityCandidate] = []
        tagged_candidates = tuple(
            (item, "candidate_normalization")
            for item in explicit_candidates
        ) + tuple(
            (item, "structural_opportunity_compiler")
            for item in derived_candidates
        )
        for raw, discovery_method in tagged_candidates:
            normalized.append(
                self.normalize_opportunity(
                    raw,
                    evidence=materialized_evidence,
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
                    as_of=as_of,
                    discovery_method=discovery_method,
                )
            )
        unique: dict[str, OpportunityCandidate] = {}
        for item in normalized:
            previous = unique.get(item.opportunity_id)
            if (
                previous is not None
                and previous.opportunity_sha256 != item.opportunity_sha256
            ):
                raise ValueError(
                    "conflicting duplicate opportunity_id: "
                    f"{item.opportunity_id}"
                )
            unique[item.opportunity_id] = item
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
    "opportunity_derivation_claim_payload",
    "opportunity_generated_design",
    "opportunity_source_observation_payload",
    "opportunity_structural_source_payload",
]
