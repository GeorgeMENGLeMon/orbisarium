from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from itertools import combinations
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator

from getinfo.paper_atlas.models import _freeze_json_mapping, _thaw_json
from getinfo.paper_atlas.relation_support import (
    evidence_index,
    relation_evidence_blockers,
    require_privacy_scope,
)


_EXPLICIT_RELATIONS = {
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
    "method_component_overlap",
    "same_lab",
    "semantic_neighbor",
    "shared_author",
    "uses_benchmark",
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
                if str(item).strip()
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
    relation: str
    claim_type: Literal["fact", "computed_relation", "hypothesis"]
    status: Literal["accepted", "candidate", "rejected"]
    score: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: tuple[str, ...]
    discovery_method: str
    algorithm_version: str
    inputs: Mapping[str, Any]
    blockers: tuple[str, ...]
    receipt_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    _freeze_inputs = field_validator("inputs", mode="after")(
        _freeze_json_mapping
    )

    @field_serializer("inputs")
    def serialize_inputs(self, value: Mapping[str, Any]) -> dict[str, Any]:
        return _thaw_json(value)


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
        benchmark_disagreement_threshold: float = 0.10,
        algorithm_version: str = "paper-relations-v1",
    ) -> None:
        self.semantic_port = semantic_port
        self.benchmark_disagreement_threshold = _score(
            benchmark_disagreement_threshold
        )
        self.algorithm_version = str(algorithm_version).strip() or "paper-relations-v1"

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
        relation: str,
        claim_type: Literal["fact", "computed_relation", "hypothesis"],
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
        )

    def _receipt(
        self,
        *,
        source_id: object,
        target_id: object,
        relation: str,
        claim_type: Literal["fact", "computed_relation", "hypothesis"],
        score: float,
        evidence_ids: object,
        discovery_method: str,
        inputs: Mapping[str, object],
        evidence: Mapping[str, Mapping[str, object]] | None = None,
        dossier_id: str = "",
        privacy_scope: str = "restricted",
        extra_blockers: Iterable[str] = (),
    ) -> RelationReceipt:
        source = str(source_id or "").strip()
        target = str(target_id or "").strip()
        if not source or not target:
            raise ValueError("relation endpoints are required")
        if source == target:
            raise ValueError("self relations are not supported")
        source, target = _canonical_endpoints(source, target, relation)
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
                )
            )
        elif not normalized_evidence:
            blockers.append("relation_evidence_missing")
        blockers = sorted(set(blockers))
        status: Literal["accepted", "candidate", "rejected"] = (
            "candidate" if blockers else "accepted"
        )
        confidence = _score(score)
        if blockers:
            confidence = min(confidence, 0.49)
        payload = {
            "source_id": source,
            "target_id": target,
            "relation": relation,
            "claim_type": claim_type,
            "status": status,
            "score": _score(score),
            "confidence": confidence,
            "evidence_ids": list(normalized_evidence),
            "discovery_method": discovery_method,
            "algorithm_version": self.algorithm_version,
            "inputs": dict(inputs),
            "blockers": blockers,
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
    ) -> dict[tuple[str, str], RelationReceipt]:
        normalized = {
            str(paper_id): set(_strings(citing_ids))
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
                        "shared_values": sorted(shared),
                        "intersection_count": len(shared),
                        "union_count": len(union),
                        "equation": "intersection_count / union_count",
                    },
                    evidence=evidence,
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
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
        by_key: dict[tuple[str, str], dict[str, dict[str, object]]] = defaultdict(dict)
        for raw in rows:
            if not isinstance(raw, Mapping):
                continue
            paper_id = str(raw.get("paper_id") or "").strip()
            benchmark_id = str(raw.get("benchmark_id") or "").strip()
            metric = str(raw.get("metric") or "").strip()
            if not paper_id or not benchmark_id or not metric:
                continue
            by_key[(benchmark_id, metric)][paper_id] = dict(raw)
        output: list[RelationReceipt] = []
        resolved_papers = set(_strings(corpus.get("paper_ids")))
        for (benchmark_id, metric), values in sorted(by_key.items()):
            focal = values.get(focal_id)
            if focal is None:
                continue
            focal_value = float(focal.get("value"))
            for target_id, target in sorted(values.items()):
                if target_id == focal_id or target_id not in resolved_papers:
                    continue
                difference = abs(focal_value - float(target.get("value")))
                if difference < self.benchmark_disagreement_threshold:
                    continue
                evidence_ids = _strings(focal.get("evidence_ids")) + _strings(
                    target.get("evidence_ids")
                )
                output.append(
                    self._receipt(
                        source_id=focal_id,
                        target_id=target_id,
                        relation="benchmark_disagreement",
                        claim_type="computed_relation",
                        score=min(1.0, difference),
                        evidence_ids=evidence_ids,
                        discovery_method="benchmark_metric_difference",
                        inputs={
                            "benchmark_id": benchmark_id,
                            "metric": metric,
                            "focal_value": focal_value,
                            "target_value": float(target.get("value")),
                            "absolute_difference": difference,
                            "threshold": self.benchmark_disagreement_threshold,
                        },
                        evidence=evidence,
                        dossier_id=dossier_id,
                        privacy_scope=privacy_scope,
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
                relation = str(
                    raw.get("relation") or default_relation or ""
                ).strip()
                blockers = ()
                if relation not in _EXPLICIT_RELATIONS:
                    blockers = ("unsupported_explicit_relation",)
                elif source_id not in resolved_papers:
                    blockers = ("unresolved_source_paper",)
                elif relation != "implements" and target_id not in resolved_papers:
                    blockers = ("unresolved_target_paper",)
                claim_type = default_claim_type or "fact"
                if key == "method_dependencies" and raw.get("explicit") is True:
                    claim_type = "fact"
                output.append(
                    self._receipt(
                        source_id=source_id,
                        target_id=target_id,
                        relation=relation or "unknown",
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
                            "components": list(
                                _strings(raw.get("components"))
                            ),
                        },
                        evidence=evidence,
                        dossier_id=dossier_id,
                        privacy_scope=privacy_scope,
                        extra_blockers=blockers,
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
                        "similarity_model": str(
                            raw.get("similarity_model") or "injected_port"
                        ),
                    },
                    evidence=evidence,
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
                    extra_blockers=blockers,
                )
            )
        return output

    @staticmethod
    def _deduplicate(
        relations: Iterable[RelationReceipt],
    ) -> tuple[RelationReceipt, ...]:
        by_key: dict[tuple[str, str, str, str], RelationReceipt] = {}
        for item in relations:
            key = (
                item.source_id,
                item.target_id,
                item.relation,
                item.claim_type,
            )
            previous = by_key.get(key)
            if previous is None or (
                item.status == "accepted",
                item.confidence,
                item.receipt_sha256,
            ) > (
                previous.status == "accepted",
                previous.confidence,
                previous.receipt_sha256,
            ):
                by_key[key] = item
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
                ).items()
                if focal_id in pair
            )

        for key, relation, method in (
            ("authors", "shared_author", "shared_author_jaccard"),
            ("labs", "same_lab", "shared_lab_jaccard"),
            ("datasets", "dataset_overlap", "dataset_overlap_jaccard"),
            ("benchmarks", "uses_benchmark", "benchmark_overlap_jaccard"),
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
            }:
                rebound.append(item)
                continue
            rebound.append(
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
