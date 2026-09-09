from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from itertools import combinations
from typing import Any, Literal, Protocol, cast

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

from getinfo.paper_atlas.authority import (
    RepositoryPaperAuthority,
    require_repository_paper_authority,
)
from getinfo.paper_atlas.authority_models import EvidenceAuthorityIntegrityError
from getinfo.paper_atlas.integrity import relation_endpoint_input_payload
from getinfo.paper_atlas.models import (
    PAPER_RELATION_ENDPOINT_TYPES,
    PaperNodeType,
    PaperRelation,
    _freeze_json_mapping,
    _thaw_json,
)
from getinfo.paper_atlas.relation_authority import (
    relation_claim_payload,
    relation_source_blockers,
)
from getinfo.paper_atlas.relation_support import (
    canonical_content_sha256,
    evidence_index,
    relation_evidence_blockers,
    require_privacy_scope,
)


_EXPLICIT_RELATIONS = {
    "author_stated_follow_up",
    "contradicts",
    "implements",
    "method_dependency",
    "negative_result",
    "replicates",
}
_SYMMETRIC_RELATIONS = {
    "benchmark_disagreement",
    "bibliographic_coupling",
    "co_citation",
    "contradicts",
    "dataset_overlap",
    "benchmark_overlap",
    "method_component_overlap",
    "same_lab",
    "semantic_neighbor",
    "shared_author",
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


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _score(value: object) -> float:
    score = float(value)
    if not math.isfinite(score) or not 0.0 <= score <= 1.0:
        raise ValueError("relation score must be finite and between 0 and 1")
    return score


def _canonical_endpoints(
    source_id: str,
    target_id: str,
    relation: str,
) -> tuple[str, str]:
    if relation in _SYMMETRIC_RELATIONS:
        return tuple(sorted((source_id, target_id)))
    return source_id, target_id


class SemanticSimilarityPort(Protocol):
    def neighbors(
        self,
        focal_id: str,
        corpus: dict[str, object],
    ) -> Sequence[Mapping[str, object]]: ...


class RelationReceipt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: str
    target_id: str
    relation: PaperRelation
    claim_type: Literal["fact", "computed_relation", "hypothesis"]
    status: Literal["accepted", "candidate", "rejected"]
    score: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: tuple[str, ...]
    discovery_method: str
    algorithm_version: str
    inputs: Mapping[str, Any]
    inputs_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_node_type: PaperNodeType
    target_node_type: PaperNodeType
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
    receipt_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    _freeze_inputs = field_validator("inputs", mode="after")(
        _freeze_json_mapping
    )

    @field_serializer("inputs")
    def serialize_inputs(self, value: Mapping[str, Any]) -> dict[str, Any]:
        return _thaw_json(value)

    @model_validator(mode="after")
    def require_authority_for_accepted_receipt(self) -> "RelationReceipt":
        if self.status == "accepted" and not all(
            (
                self.authority_receipt_id,
                self.authority_issuer_id,
                self.authority_receipt_sha256,
                self.authority_signature_sha256,
            )
        ):
            raise ValueError(
                "accepted relation requires an issuer-bound authority receipt"
            )
        return self

    @property
    def relation_id(self) -> str:
        return self.authority_receipt_id or (
            f"paper-relation-{self.receipt_sha256[:24]}"
        )

    def to_paper_edge(self, edge_id: str) -> "PaperEdge":
        if self.status != "accepted":
            raise ValueError("only accepted relation receipts can become edges")
        from getinfo.paper_atlas.models import PaperEdge

        return PaperEdge(
            id=edge_id,
            source_id=self.source_id,
            target_id=self.target_id,
            relation=self.relation,
            claim_type=self.claim_type,
            confidence=self.confidence,
            evidence_ids=self.evidence_ids,
            discovery_method=self.discovery_method,
            relation_receipt_id=self.authority_receipt_id,
            relation_receipt_issuer_id=self.authority_issuer_id,
            relation_receipt_sha256=self.authority_receipt_sha256,
            relation_receipt_signature_sha256=(
                self.authority_signature_sha256
            ),
            relation_score=self.score,
            relation_algorithm_version=self.algorithm_version,
            relation_inputs=_thaw_json(self.inputs),
            relation_inputs_sha256=self.inputs_sha256,
        )


class RelationMiningResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    focal_id: str
    dossier_id: str
    privacy_scope: str
    relations: tuple[RelationReceipt, ...]
    candidates: tuple[RelationReceipt, ...]
    result_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class RelationMiner:
    """Mine inspectable paper relations without promoting semantic guesses to facts."""

    def __init__(
        self,
        *,
        semantic_port: SemanticSimilarityPort | None = None,
        authority: RepositoryPaperAuthority | None = None,
        benchmark_disagreement_threshold: float = 0.10,
        algorithm_version: str = "paper-relations-v2",
    ) -> None:
        self.semantic_port = semantic_port
        self._authority = require_repository_paper_authority(
            authority,
            allow_none=True,
        )
        self.benchmark_disagreement_threshold = _score(
            benchmark_disagreement_threshold
        )
        self.algorithm_version = str(algorithm_version).strip() or "paper-relations-v2"

    @property
    def authority(self) -> RepositoryPaperAuthority | None:
        return require_repository_paper_authority(
            self._authority,
            allow_none=True,
        )

    @staticmethod
    def _evidence_index(
        evidence: object,
    ) -> dict[str, dict[str, object]]:
        return evidence_index(evidence)

    @staticmethod
    def _evidence_blockers(
        evidence_ids: tuple[str, ...],
        evidence: Mapping[str, Mapping[str, object]],
        *,
        dossier_id: str,
        privacy_scope: str,
        source_id: str,
        target_id: str,
        relation: PaperRelation,
        claim_type: Literal["fact", "computed_relation", "hypothesis"],
        expected_content: Mapping[str, Mapping[str, object]] | None,
    ) -> tuple[str, ...]:
        return relation_evidence_blockers(
            evidence_ids,
            evidence,
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
            source_id=source_id,
            target_id=target_id,
            relation=relation,
            claim_type=claim_type,
            symmetric=relation in _SYMMETRIC_RELATIONS,
            expected_content=expected_content,
        )

    def _receipt(
        self,
        *,
        source_id: object,
        target_id: object,
        relation: PaperRelation,
        claim_type: Literal["fact", "computed_relation", "hypothesis"],
        score: float,
        evidence_ids: object,
        discovery_method: str,
        inputs: Mapping[str, object],
        evidence: Mapping[str, Mapping[str, object]] | None = None,
        dossier_id: str = "",
        privacy_scope: str = "restricted",
        extra_blockers: Iterable[str] = (),
        expected_content: Mapping[str, Mapping[str, object]] | None = None,
        source_node_type: PaperNodeType = "paper",
        target_node_type: PaperNodeType = "paper",
    ) -> RelationReceipt:
        source = str(source_id or "").strip()
        target = str(target_id or "").strip()
        if not source or not target:
            raise ValueError("relation endpoints are required")
        if source == target:
            raise ValueError("self relations are not supported")
        source, target = _canonical_endpoints(source, target, relation)
        allowed_source_types, allowed_target_types = PAPER_RELATION_ENDPOINT_TYPES[
            relation
        ]
        if source_node_type not in allowed_source_types:
            raise ValueError(
                f"{relation} does not allow source node type {source_node_type}"
            )
        if target_node_type not in allowed_target_types:
            raise ValueError(
                f"{relation} does not allow target node type {target_node_type}"
            )
        normalized_evidence = _strings(evidence_ids)
        blockers = list(_strings(extra_blockers))
        if evidence is not None:
            blockers.extend(
                self._evidence_blockers(
                    normalized_evidence,
                    evidence,
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
                    source_id=source,
                    target_id=target,
                    relation=relation,
                    claim_type=claim_type,
                    expected_content=expected_content,
                )
            )
        elif not normalized_evidence:
            blockers.append("relation_evidence_missing")
        blockers.extend(
            relation_source_blockers(
                self.authority,
                normalized_evidence,
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
                source_id=source,
                target_id=target,
                relation=relation,
                claim_type=claim_type,
                expected_content=expected_content,
                evidence_content=evidence,
            )
        )
        blockers = sorted(set(blockers))
        status: Literal["accepted", "candidate", "rejected"] = (
            "candidate" if blockers else "accepted"
        )
        confidence = _score(score)
        if blockers:
            confidence = min(confidence, 0.49)
        normalized_inputs = dict(inputs)
        authority_binding: dict[str, str | None] = {
            "authority_receipt_id": None,
            "authority_issuer_id": None,
            "authority_receipt_sha256": None,
            "authority_signature_sha256": None,
        }
        claim_payload = relation_claim_payload(
            source_id=source,
            target_id=target,
            relation=relation,
            claim_type=claim_type,
            status=status,
            score=_score(score),
            confidence=confidence,
            evidence_ids=normalized_evidence,
            discovery_method=discovery_method,
            algorithm_version=self.algorithm_version,
            inputs=normalized_inputs,
            source_node_type=source_node_type,
            target_node_type=target_node_type,
            blockers=tuple(blockers),
        )
        if status == "accepted" and self.authority is not None:
            try:
                if claim_type == "computed_relation":
                    authority_receipt = (
                        self.authority.issue_relation_computation_receipt(
                            dossier_id=dossier_id,
                            privacy_scope=privacy_scope,
                            subject_id=source,
                            object_id=target,
                            predicate=relation,
                            input_receipt_ids=normalized_evidence,
                            claim_payload=claim_payload,
                            algorithm_version=self.algorithm_version,
                        )
                    )
                else:
                    authority_receipt = self.authority.get_receipt(
                        normalized_evidence[0]
                    )
                    if (
                        authority_receipt is None
                        or authority_receipt.receipt_type != "source"
                    ):
                        raise EvidenceAuthorityIntegrityError(
                            "factual relation requires a replayed source receipt"
                        )
            except EvidenceAuthorityIntegrityError as exc:
                blockers = sorted(
                    {
                        *blockers,
                        f"authority_receipt_issue_failed:{type(exc).__name__}",
                    }
                )
                status = "candidate"
                claim_payload["status"] = status
                claim_payload["blockers"] = blockers
            else:
                authority_binding = {
                    "authority_receipt_id": authority_receipt.id,
                    "authority_issuer_id": authority_receipt.issuer_id,
                    "authority_receipt_sha256": (
                        authority_receipt.receipt_sha256
                    ),
                    "authority_signature_sha256": (
                        authority_receipt.signature_sha256
                    ),
                }
        payload = {
            **claim_payload,
            **authority_binding,
        }
        return RelationReceipt(
            **payload,
            receipt_sha256=_digest(payload),
        )

    def bibliographic_coupling(
        self,
        reference_sets: Mapping[str, Iterable[str]],
        *,
        evidence_ids: Mapping[tuple[str, str], Iterable[str]] | None = None,
    ) -> dict[tuple[str, str], RelationReceipt]:
        normalized = {
            str(paper_id): set(_strings(references))
            for paper_id, references in reference_sets.items()
        }
        result: dict[tuple[str, str], RelationReceipt] = {}
        for left, right in combinations(sorted(normalized), 2):
            intersection = normalized[left] & normalized[right]
            union = normalized[left] | normalized[right]
            if not intersection or not union:
                continue
            score = len(intersection) / len(union)
            pair = (left, right)
            result[pair] = self._receipt(
                source_id=left,
                target_id=right,
                relation="bibliographic_coupling",
                claim_type="computed_relation",
                score=score,
                evidence_ids=(evidence_ids or {}).get(pair, ()),
                discovery_method="shared_reference_jaccard",
                inputs={
                    "shared_reference_ids": sorted(intersection),
                    "intersection_count": len(intersection),
                    "union_count": len(union),
                    "equation": "shared_reference_count / reference_union_count",
                },
            )
        return result

    def co_citation(
        self,
        citing_sets: Mapping[str, Iterable[str]],
        *,
        evidence_ids: Mapping[tuple[str, str], Iterable[str]] | None = None,
        source_aliases: Mapping[str, str] | None = None,
    ) -> dict[tuple[str, str], RelationReceipt]:
        aliases = self._collapse_source_aliases({
            str(source_id): str(canonical_id)
            for source_id, canonical_id in (source_aliases or {}).items()
        })
        normalized = {
            str(paper_id): {
                aliases.get(citing_id, citing_id)
                for citing_id in _strings(citing_ids)
            }
            for paper_id, citing_ids in citing_sets.items()
        }
        result: dict[tuple[str, str], RelationReceipt] = {}
        for left, right in combinations(sorted(normalized), 2):
            shared = normalized[left] & normalized[right]
            union = normalized[left] | normalized[right]
            if not shared or not union:
                continue
            score = len(shared) / len(union)
            pair = (left, right)
            result[pair] = self._receipt(
                source_id=left,
                target_id=right,
                relation="co_citation",
                claim_type="computed_relation",
                score=score,
                evidence_ids=(evidence_ids or {}).get(pair, ()),
                discovery_method="normalized_shared_citing_set",
                inputs={
                    "shared_citing_ids": sorted(shared),
                    "shared_citing_count": len(shared),
                    "citing_union_count": len(union),
                    "equation": "shared_citing_count / citing_union_count",
                },
            )
        return result

    @staticmethod
    def _collapse_source_aliases(
        aliases: Mapping[str, str],
    ) -> dict[str, str]:
        normalized = {
            str(source_id).strip(): str(canonical_id).strip()
            for source_id, canonical_id in aliases.items()
            if str(source_id).strip()
            and str(canonical_id).strip()
            and str(source_id).strip() != str(canonical_id).strip()
        }
        collapsed: dict[str, str] = {}
        for source_id in sorted(normalized):
            visited: set[str] = set()
            current = source_id
            while current in normalized:
                if current in visited:
                    raise ValueError("source alias contract contains a cycle")
                visited.add(current)
                current = normalized[current]
            collapsed[source_id] = current
        return collapsed

    def _canonical_source_aliases(
        self,
        citing_sets: Mapping[str, object],
    ) -> dict[str, str]:
        if self.authority is None:
            return {}
        aliases: dict[str, str] = {}
        for source_id in _strings(
            source
            for values in citing_sets.values()
            for source in _strings(values)
        ):
            try:
                receipt = self.authority.get_receipt(source_id)
            except EvidenceAuthorityIntegrityError:
                continue
            if receipt is not None and receipt.canonical_work_id:
                aliases[source_id] = receipt.canonical_work_id
        return aliases

    @staticmethod
    def _relation_evidence(
        corpus: Mapping[str, object],
        relation: str,
        left: str,
        right: str,
    ) -> tuple[str, ...]:
        index = _mapping(corpus.get("relation_evidence"))
        keys = (
            f"{relation}:{left}:{right}",
            f"{relation}:{right}:{left}",
        )
        for key in keys:
            if key in index:
                return _strings(index[key])
        return ()

    @staticmethod
    def _feature_content(
        paper_id: str,
        predicate: str,
        feature: str,
        values: Iterable[object],
    ) -> dict[str, object]:
        return relation_endpoint_input_payload(
            paper_id=paper_id,
            predicate=predicate,
            feature=feature,
            values=list(_strings(values)),
        )

    def _overlap_relations(
        self,
        corpus: Mapping[str, object],
        focal_id: str,
        *,
        key: str,
        relation: str,
        discovery_method: str,
        evidence: Mapping[str, Mapping[str, object]],
        dossier_id: str,
        privacy_scope: str,
    ) -> list[RelationReceipt]:
        groups = _mapping(corpus.get(key))
        resolved_papers = set(_strings(corpus.get("paper_ids")))
        focal_values = set(_strings(groups.get(focal_id)))
        output: list[RelationReceipt] = []
        if not focal_values:
            return output
        for target_id in sorted(
            str(item)
            for item in groups
            if str(item) != focal_id and str(item) in resolved_papers
        ):
            target_values = set(_strings(groups.get(target_id)))
            shared = focal_values & target_values
            union = focal_values | target_values
            if not shared or not union:
                continue
            score = len(shared) / len(union)
            output.append(
                self._receipt(
                    source_id=focal_id,
                    target_id=target_id,
                    relation=relation,
                    claim_type="computed_relation",
                    score=score,
                    evidence_ids=self._relation_evidence(
                        corpus,
                        relation,
                        focal_id,
                        target_id,
                    ),
                    discovery_method=discovery_method,
                    inputs={
                        "feature": key,
                        "shared_values": sorted(shared),
                        "intersection_count": len(shared),
                        "union_count": len(union),
                        "equation": "intersection_count / union_count",
                    },
                    evidence=evidence,
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
                    expected_content={
                        focal_id: self._feature_content(
                            focal_id,
                            relation,
                            key,
                            focal_values,
                        ),
                        target_id: self._feature_content(
                            target_id,
                            relation,
                            key,
                            target_values,
                        ),
                    },
                )
            )
        return output

    def _benchmark_relations(
        self,
        corpus: Mapping[str, object],
        focal_id: str,
        *,
        evidence: Mapping[str, Mapping[str, object]],
        dossier_id: str,
        privacy_scope: str,
    ) -> list[RelationReceipt]:
        rows = corpus.get("benchmark_results")
        if not isinstance(rows, Iterable) or isinstance(rows, (str, bytes)):
            return []
        metric_specs = _mapping(corpus.get("benchmark_metric_specs"))
        by_key: dict[
            tuple[str, str],
            dict[str, list[dict[str, object]]],
        ] = defaultdict(lambda: defaultdict(list))
        for raw in rows:
            if not isinstance(raw, Mapping):
                continue
            paper_id = str(raw.get("paper_id") or "").strip()
            benchmark_id = str(raw.get("benchmark_id") or "").strip()
            metric = str(raw.get("metric") or "").strip()
            if not paper_id or not benchmark_id or not metric:
                continue
            by_key[(benchmark_id, metric)][paper_id].append(dict(raw))
        output: list[RelationReceipt] = []
        resolved_papers = set(_strings(corpus.get("paper_ids")))
        for (benchmark_id, metric), raw_values in sorted(by_key.items()):
            values: dict[str, dict[str, object]] = {}
            conflicts: set[str] = set()
            invalid_blockers: dict[str, set[str]] = defaultdict(set)
            raw_spec = metric_specs.get(f"{benchmark_id}:{metric}")
            if not isinstance(raw_spec, Mapping):
                raw_spec = metric_specs.get(metric)
            spec = dict(raw_spec) if isinstance(raw_spec, Mapping) else {}
            for paper_id, records in sorted(raw_values.items()):
                canonical_records: list[dict[str, object]] = []
                for record in records:
                    try:
                        raw_value = float(record.get("value"))
                    except (TypeError, ValueError):
                        conflicts.add(paper_id)
                        invalid_blockers[paper_id].add(
                            f"benchmark_value_invalid:{benchmark_id}:{metric}"
                        )
                        continue
                    if not math.isfinite(raw_value):
                        conflicts.add(paper_id)
                        invalid_blockers[paper_id].add(
                            f"benchmark_value_invalid:{benchmark_id}:{metric}"
                        )
                        continue
                    unit = str(record.get("unit") or "").strip().casefold()
                    if unit in {"percent", "percentage", "%"}:
                        normalized_value = raw_value / 100.0
                        normalized_unit = "fraction"
                        scale_value = 100.0
                    elif unit in {"fraction", "ratio", "proportion"}:
                        normalized_value = raw_value
                        normalized_unit = "fraction"
                        scale_value = 1.0
                    elif not unit:
                        conflicts.add(paper_id)
                        invalid_blockers[paper_id].add(
                            f"benchmark_unit_missing:{benchmark_id}:{metric}"
                        )
                        continue
                    else:
                        declared_unit = str(spec.get("unit") or "").strip().casefold()
                        if not declared_unit:
                            conflicts.add(paper_id)
                            invalid_blockers[paper_id].add(
                                f"benchmark_metric_spec_missing:{benchmark_id}:{metric}"
                            )
                            continue
                        if declared_unit != unit:
                            conflicts.add(paper_id)
                            invalid_blockers[paper_id].add(
                                f"benchmark_unit_mismatch:{benchmark_id}:{metric}"
                            )
                            continue
                        try:
                            scale_value = float(spec.get("disagreement_scale"))
                        except (TypeError, ValueError):
                            conflicts.add(paper_id)
                            invalid_blockers[paper_id].add(
                                f"benchmark_scale_missing:{benchmark_id}:{metric}"
                            )
                            continue
                        if not math.isfinite(scale_value) or scale_value <= 0:
                            conflicts.add(paper_id)
                            invalid_blockers[paper_id].add(
                                f"benchmark_scale_invalid:{benchmark_id}:{metric}"
                            )
                            continue
                        expected_direction = str(
                            spec.get("direction") or ""
                        ).strip()
                        actual_direction = str(
                            record.get("direction") or ""
                        ).strip()
                        if (
                            not expected_direction
                            or actual_direction != expected_direction
                        ):
                            conflicts.add(paper_id)
                            invalid_blockers[paper_id].add(
                                f"benchmark_direction_mismatch:{benchmark_id}:{metric}"
                            )
                            continue
                        normalized_value = raw_value / scale_value
                        normalized_unit = "normalized"
                    canonical_records.append(
                        {
                            **record,
                            "_raw_value": raw_value,
                            "_normalized_value": normalized_value,
                            "_normalized_unit": normalized_unit,
                            "_disagreement_scale": scale_value,
                        }
                    )
                signatures = {
                    (
                        round(float(item["_normalized_value"]), 12),
                        str(item.get("direction") or ""),
                    )
                    for item in canonical_records
                }
                if len(signatures) != 1:
                    conflicts.add(paper_id)
                    invalid_blockers[paper_id].add(
                        "conflicting_benchmark_records:"
                        f"{benchmark_id}:{metric}:{paper_id}"
                    )
                    continue
                canonical_records.sort(
                    key=lambda item: _canonical_json(
                        {
                            key: value
                            for key, value in item.items()
                            if key != "evidence_ids"
                        }
                    )
                )
                selected = dict(canonical_records[0])
                selected["evidence_ids"] = list(
                    _strings(
                        evidence_id
                        for item in canonical_records
                        for evidence_id in _strings(item.get("evidence_ids"))
                    )
                )
                values[paper_id] = selected

            focal = values.get(focal_id)
            if focal is None and focal_id not in conflicts:
                continue
            target_ids = sorted(
                (
                    set(values)
                    | conflicts
                )
                - {focal_id}
            )
            for target_id in target_ids:
                if target_id not in resolved_papers:
                    continue
                target = values.get(target_id)
                conflict_blockers = tuple(
                    sorted(
                        blocker
                        for paper_id in {
                            focal_id,
                            target_id,
                        }.intersection(conflicts)
                        for blocker in (
                            invalid_blockers.get(paper_id)
                            or {
                                "conflicting_benchmark_records:"
                                f"{benchmark_id}:{metric}:{paper_id}"
                            }
                        )
                    )
                )
                if focal is None or target is None:
                    normalized_difference = 0.0
                    raw_difference = 0.0
                    focal_value = 0.0
                    target_value = 0.0
                    disagreement_scale = 1.0
                    normalized_unit = "unknown"
                else:
                    focal_value = float(focal["_normalized_value"])
                    target_value = float(target["_normalized_value"])
                    normalized_difference = abs(focal_value - target_value)
                    raw_difference = abs(
                        float(focal["_raw_value"])
                        - float(target["_raw_value"])
                    )
                    disagreement_scale = float(
                        focal["_disagreement_scale"]
                    )
                    normalized_unit = str(focal["_normalized_unit"])
                if (
                    not conflict_blockers
                    and normalized_difference
                    < self.benchmark_disagreement_threshold
                ):
                    continue
                evidence_ids = _strings(
                    evidence_id
                    for row in raw_values.get(focal_id, ())
                    for evidence_id in _strings(row.get("evidence_ids"))
                ) + _strings(
                    evidence_id
                    for row in raw_values.get(target_id, ())
                    for evidence_id in _strings(row.get("evidence_ids"))
                )
                focal_value_content = (
                    {
                        key: value
                        for key, value in focal.items()
                        if not key.startswith("_") and key != "evidence_ids"
                    }
                    if focal is not None
                    else {}
                )
                target_value_content = (
                    {
                        key: value
                        for key, value in target.items()
                        if not key.startswith("_") and key != "evidence_ids"
                    }
                    if target is not None
                    else {}
                )
                focal_content = (
                    relation_endpoint_input_payload(
                        paper_id=focal_id,
                        predicate="benchmark_disagreement",
                        feature="benchmark_result",
                        values=[focal_value_content],
                    )
                    if focal_value_content
                    else {}
                )
                target_content = (
                    relation_endpoint_input_payload(
                        paper_id=target_id,
                        predicate="benchmark_disagreement",
                        feature="benchmark_result",
                        values=[target_value_content],
                    )
                    if target_value_content
                    else {}
                )
                output.append(
                    self._receipt(
                        source_id=focal_id,
                        target_id=target_id,
                        relation="benchmark_disagreement",
                        claim_type="computed_relation",
                        score=min(1.0, normalized_difference),
                        evidence_ids=evidence_ids,
                        discovery_method=(
                            "benchmark_metric_difference:"
                            f"{benchmark_id}:{metric}"
                        ),
                        inputs={
                            "benchmark_id": benchmark_id,
                            "metric": metric,
                            "normalized_focal_value": focal_value,
                            "normalized_target_value": target_value,
                            "normalized_absolute_difference": (
                                normalized_difference
                            ),
                            "absolute_difference": raw_difference,
                            "normalized_unit": normalized_unit,
                            "disagreement_scale": disagreement_scale,
                            "equation": (
                                "abs(focal_value - target_value) "
                                "/ disagreement_scale"
                            ),
                            "threshold": self.benchmark_disagreement_threshold,
                        },
                        evidence=evidence,
                        dossier_id=dossier_id,
                        privacy_scope=privacy_scope,
                        expected_content={
                            focal_id: focal_content,
                            target_id: target_content,
                        },
                        extra_blockers=conflict_blockers,
                    )
                )
        return output

    def _explicit_relations(
        self,
        corpus: Mapping[str, object],
        focal_id: str,
        *,
        evidence: Mapping[str, Mapping[str, object]],
        dossier_id: str,
        privacy_scope: str,
    ) -> list[RelationReceipt]:
        output: list[RelationReceipt] = []
        resolved_papers = set(_strings(corpus.get("paper_ids")))
        groups = (
            ("explicit_relations", None, None),
            ("code_relations", "implements", "fact"),
            ("method_dependencies", "method_dependency", "computed_relation"),
        )
        for key, default_relation, default_claim_type in groups:
            rows = corpus.get(key)
            if not isinstance(rows, Iterable) or isinstance(rows, (str, bytes)):
                continue
            for raw in rows:
                if not isinstance(raw, Mapping):
                    continue
                source_id = str(
                    raw.get("source_id") or raw.get("paper_id") or ""
                ).strip()
                target_id = str(
                    raw.get("target_id") or raw.get("repository_id") or ""
                ).strip()
                if focal_id not in {source_id, target_id}:
                    continue
                relation_name = str(
                    raw.get("relation") or default_relation or ""
                ).strip()
                if relation_name not in _EXPLICIT_RELATIONS:
                    continue
                relation = cast(PaperRelation, relation_name)
                blockers: tuple[str, ...] = ()
                if source_id not in resolved_papers:
                    blockers = ("unresolved_source_paper",)
                elif relation != "implements" and target_id not in resolved_papers:
                    blockers = ("unresolved_target_paper",)
                claim_type = default_claim_type or "fact"
                if key == "method_dependencies" and raw.get("explicit") is True:
                    claim_type = "fact"
                components = _strings(raw.get("components"))
                expected_content = (
                    None
                    if claim_type == "fact"
                    else {
                        source_id: self._feature_content(
                            source_id,
                            relation,
                            relation,
                            components,
                        ),
                        target_id: self._feature_content(
                            target_id,
                            relation,
                            relation,
                            components,
                        ),
                    }
                )
                output.append(
                    self._receipt(
                        source_id=source_id,
                        target_id=target_id,
                        relation=relation,
                        claim_type=claim_type,
                        score=float(raw.get("confidence", 1.0)),
                        evidence_ids=raw.get("evidence_ids"),
                        discovery_method=(
                            "explicit_evidence_relation"
                            if claim_type == "fact"
                            else "method_component_dependency"
                        ),
                        inputs={
                            "asserted_relation": relation,
                            "explicit": claim_type == "fact",
                            "components": list(components),
                        },
                        evidence=evidence,
                        dossier_id=dossier_id,
                        privacy_scope=privacy_scope,
                        extra_blockers=blockers,
                        expected_content=expected_content,
                        target_node_type=(
                            "code" if relation == "implements" else "paper"
                        ),
                    )
                )
        return output

    def _semantic_relations(
        self,
        corpus: dict[str, object],
        focal_id: str,
        *,
        evidence: Mapping[str, Mapping[str, object]],
        dossier_id: str,
        privacy_scope: str,
    ) -> list[RelationReceipt]:
        if self.semantic_port is None:
            return []
        output: list[RelationReceipt] = []
        resolved_papers = set(_strings(corpus.get("paper_ids")))
        for raw in self.semantic_port.neighbors(focal_id, corpus):
            target_id = str(raw.get("paper_id") or raw.get("target_id") or "").strip()
            if not target_id or target_id == focal_id:
                continue
            score = _score(raw.get("score", 0.0))
            blockers = (
                ()
                if target_id in resolved_papers
                else ("unresolved_semantic_neighbor",)
            )
            similarity_model = str(
                raw.get("similarity_model") or "injected_port"
            )
            similarity_values = [similarity_model, score]
            output.append(
                self._receipt(
                    source_id=focal_id,
                    target_id=target_id,
                    relation="semantic_neighbor",
                    claim_type="computed_relation",
                    score=score,
                    evidence_ids=raw.get("evidence_ids"),
                    discovery_method="semantic_similarity_port",
                    inputs={
                        "similarity": score,
                        "similarity_model": similarity_model,
                    },
                    evidence=evidence,
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
                    extra_blockers=blockers,
                    expected_content={
                        focal_id: relation_endpoint_input_payload(
                            paper_id=focal_id,
                            predicate="semantic_neighbor",
                            feature="semantic_similarity",
                            values=similarity_values,
                        ),
                        target_id: relation_endpoint_input_payload(
                            paper_id=target_id,
                            predicate="semantic_neighbor",
                            feature="semantic_similarity",
                            values=similarity_values,
                        ),
                    },
                )
            )
        return output

    @staticmethod
    def _deduplicate(
        relations: Iterable[RelationReceipt],
    ) -> tuple[RelationReceipt, ...]:
        by_key: dict[str, RelationReceipt] = {}
        for item in relations:
            by_key.setdefault(item.receipt_sha256, item)
        return tuple(
            sorted(
                by_key.values(),
                key=lambda item: (
                    item.source_id,
                    item.target_id,
                    item.relation,
                    item.claim_type,
                    item.receipt_sha256,
                ),
            )
        )

    def mine(
        self,
        corpus: Mapping[str, object],
        focal_id: str,
    ) -> RelationMiningResult:
        dossier_id = str(corpus.get("dossier_id") or "").strip()
        privacy_scope = str(corpus.get("privacy_scope") or "").strip()
        if not dossier_id or not privacy_scope:
            raise ValueError("corpus requires dossier_id and privacy_scope")
        privacy_scope = require_privacy_scope(privacy_scope)
        paper_ids = set(_strings(corpus.get("paper_ids")))
        if focal_id not in paper_ids:
            raise ValueError("focal paper is not part of the corpus")
        evidence = self._evidence_index(corpus.get("evidence"))
        mutable_corpus = dict(corpus)
        mined: list[RelationReceipt] = []

        references = _mapping(corpus.get("references"))
        if references:
            focal_references = set(_strings(references.get(focal_id)))
            for unresolved_id in sorted(set(map(str, references)) - paper_ids):
                unresolved_references = set(_strings(references.get(unresolved_id)))
                if not focal_references.intersection(unresolved_references):
                    continue
                mined.append(
                    self._receipt(
                        source_id=focal_id,
                        target_id=unresolved_id,
                        relation="bibliographic_coupling",
                        claim_type="computed_relation",
                        score=0.0,
                        evidence_ids=self._relation_evidence(
                            corpus,
                            "bibliographic_coupling",
                            focal_id,
                            unresolved_id,
                        ),
                        discovery_method="shared_reference_jaccard",
                        inputs={
                            "shared_reference_ids": sorted(
                                focal_references.intersection(
                                    unresolved_references
                                )
                            ),
                            "intersection_count": len(
                                focal_references.intersection(
                                    unresolved_references
                                )
                            ),
                            "union_count": len(
                                focal_references.union(unresolved_references)
                            ),
                        },
                        evidence=evidence,
                        dossier_id=dossier_id,
                        privacy_scope=privacy_scope,
                        expected_content={
                            focal_id: self._feature_content(
                                focal_id,
                                "bibliographic_coupling",
                                "references",
                                focal_references,
                            ),
                            unresolved_id: self._feature_content(
                                unresolved_id,
                                "bibliographic_coupling",
                                "references",
                                unresolved_references,
                            ),
                        },
                        extra_blockers=(
                            f"unresolved_reference_paper:{unresolved_id}",
                        ),
                    )
                )
            references = {
                str(paper_id): value
                for paper_id, value in references.items()
                if str(paper_id) in paper_ids
            }
            pair_evidence = {
                pair: self._relation_evidence(
                    corpus,
                    "bibliographic_coupling",
                    pair[0],
                    pair[1],
                )
                for pair in combinations(sorted(str(item) for item in references), 2)
            }
            mined.extend(
                item
                for pair, item in self.bibliographic_coupling(
                    references,
                    evidence_ids=pair_evidence,
                ).items()
                if focal_id in pair
            )

        citing_records = _mapping(corpus.get("citing_records"))
        if citing_records:
            focal_citing = set(_strings(citing_records.get(focal_id)))
            for unresolved_id in sorted(set(map(str, citing_records)) - paper_ids):
                unresolved_citing = set(_strings(citing_records.get(unresolved_id)))
                if not focal_citing.intersection(unresolved_citing):
                    continue
                mined.append(
                    self._receipt(
                        source_id=focal_id,
                        target_id=unresolved_id,
                        relation="co_citation",
                        claim_type="computed_relation",
                        score=0.0,
                        evidence_ids=self._relation_evidence(
                            corpus,
                            "co_citation",
                            focal_id,
                            unresolved_id,
                        ),
                        discovery_method="normalized_shared_citing_set",
                        inputs={
                            "shared_citing_ids": sorted(
                                focal_citing.intersection(unresolved_citing)
                            ),
                            "shared_citing_count": len(
                                focal_citing.intersection(unresolved_citing)
                            ),
                            "citing_union_count": len(
                                focal_citing.union(unresolved_citing)
                            ),
                        },
                        evidence=evidence,
                        dossier_id=dossier_id,
                        privacy_scope=privacy_scope,
                        expected_content={
                            focal_id: self._feature_content(
                                focal_id,
                                "co_citation",
                                "citing_records",
                                focal_citing,
                            ),
                            unresolved_id: self._feature_content(
                                unresolved_id,
                                "co_citation",
                                "citing_records",
                                unresolved_citing,
                            ),
                        },
                        extra_blockers=(
                            f"unresolved_citing_paper:{unresolved_id}",
                        ),
                    )
                )
            citing_records = {
                str(paper_id): value
                for paper_id, value in citing_records.items()
                if str(paper_id) in paper_ids
            }
            pair_evidence = {
                pair: self._relation_evidence(
                    corpus,
                    "co_citation",
                    pair[0],
                    pair[1],
                )
                for pair in combinations(
                    sorted(str(item) for item in citing_records),
                    2,
                )
            }
            mined.extend(
                item
                for pair, item in self.co_citation(
                    citing_records,
                    evidence_ids=pair_evidence,
                    source_aliases=self._collapse_source_aliases(
                        {
                            **{
                                str(source_id): str(canonical_id)
                                for source_id, canonical_id in _mapping(
                                    corpus.get("source_aliases")
                                ).items()
                            },
                            **self._canonical_source_aliases(citing_records),
                        }
                    ),
                ).items()
                if focal_id in pair
            )

        for key, relation, method in (
            ("authors", "shared_author", "shared_author_jaccard"),
            ("labs", "same_lab", "shared_lab_jaccard"),
            ("datasets", "dataset_overlap", "dataset_overlap_jaccard"),
            ("benchmarks", "benchmark_overlap", "benchmark_overlap_jaccard"),
            (
                "method_components",
                "method_component_overlap",
                "method_component_jaccard",
            ),
        ):
            mined.extend(
                self._overlap_relations(
                    corpus,
                    focal_id,
                    key=key,
                    relation=relation,
                    discovery_method=method,
                    evidence=evidence,
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
                )
            )
        mined.extend(
            self._benchmark_relations(
                corpus,
                focal_id,
                evidence=evidence,
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
            )
        )
        mined.extend(
            self._explicit_relations(
                corpus,
                focal_id,
                evidence=evidence,
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
            )
        )
        mined.extend(
            self._semantic_relations(
                mutable_corpus,
                focal_id,
                evidence=evidence,
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
            )
        )

        # Helper operators are context-free; rebind their receipts to corpus evidence here.
        rebound: list[RelationReceipt] = []
        for item in mined:
            if item.discovery_method not in {
                "shared_reference_jaccard",
                "normalized_shared_citing_set",
            } or not {item.source_id, item.target_id}.issubset(paper_ids):
                rebound.append(item)
                continue
            rebound.append(
                # The helper computes only the numerator/denominator. The
                # authoritative corpus binds those inputs to source content.
                self._receipt(
                    source_id=item.source_id,
                    target_id=item.target_id,
                    relation=item.relation,
                    claim_type=item.claim_type,
                    score=item.score,
                    evidence_ids=item.evidence_ids,
                    discovery_method=item.discovery_method,
                    inputs=item.inputs,
                    evidence=evidence,
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
                    expected_content={
                        item.source_id: self._feature_content(
                            item.source_id,
                            item.relation,
                            (
                                "references"
                                if item.relation == "bibliographic_coupling"
                                else "citing_records"
                            ),
                            (
                                references.get(item.source_id, ())
                                if item.relation == "bibliographic_coupling"
                                else citing_records.get(item.source_id, ())
                            ),
                        ),
                        item.target_id: self._feature_content(
                            item.target_id,
                            item.relation,
                            (
                                "references"
                                if item.relation == "bibliographic_coupling"
                                else "citing_records"
                            ),
                            (
                                references.get(item.target_id, ())
                                if item.relation == "bibliographic_coupling"
                                else citing_records.get(item.target_id, ())
                            ),
                        ),
                    },
                )
            )
        ordered = self._deduplicate(rebound)
        accepted = tuple(item for item in ordered if item.status == "accepted")
        candidates = tuple(item for item in ordered if item.status != "accepted")
        payload = {
            "focal_id": focal_id,
            "dossier_id": dossier_id,
            "privacy_scope": privacy_scope,
            "relations": [
                item.model_dump(mode="json")
                for item in accepted
            ],
            "candidates": [
                item.model_dump(mode="json")
                for item in candidates
            ],
        }
        return RelationMiningResult(
            **payload,
            result_sha256=_digest(payload),
        )


__all__ = [
    "RelationMiner",
    "RelationMiningResult",
    "RelationReceipt",
    "SemanticSimilarityPort",
]
