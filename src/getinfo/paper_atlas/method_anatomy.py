from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator

from getinfo.paper_atlas.models import _freeze_json_mapping, _thaw_json
from getinfo.paper_atlas.relation_support import require_privacy_scope


METHOD_COMPONENT_TYPES = (
    "problem",
    "research_question",
    "assumptions",
    "architecture",
    "objective",
    "data",
    "preprocessing",
    "training_procedure",
    "inference_procedure",
    "evaluation_protocol",
    "reported_results",
    "limitations",
    "failure_modes",
    "code_reproducibility",
)
DELTA_TYPES = (
    "introduced",
    "modified",
    "removed",
    "combined",
    "unproven",
)
DELTA_BASES = (
    "author_stated",
    "deterministically_computed",
    "model_inferred",
)
_PRIVACY_RANK = {
    "public": 0,
    "internal": 1,
    "private": 2,
    "restricted": 3,
}
_SUPPORTED_CHUNK_KINDS = {
    "document_chunk",
    "paper_record",
    "source_document",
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


def _normalize_text(value: object) -> str:
    return " ".join(
        re.sub(r"[^\w]+", " ", str(value or "").casefold()).split()
    )


class MethodComponent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    component_id: str
    paper_id: str
    component_type: str
    text: str
    chunk_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    annotations: Mapping[str, Any]
    component_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    _freeze_annotations = field_validator("annotations", mode="after")(
        _freeze_json_mapping
    )

    @field_serializer("annotations")
    def serialize_annotations(self, value: Mapping[str, Any]) -> dict[str, Any]:
        return _thaw_json(value)


class MethodAnatomy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    paper_id: str
    dossier_id: str
    privacy_scope: str
    components: tuple[MethodComponent, ...]
    missing_components: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    blockers: tuple[str, ...]
    anatomy_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class NoveltyDeltaItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    delta_id: str
    focal_paper_id: str
    comparison_paper_id: str
    component_type: str
    delta_type: Literal[
        "introduced",
        "modified",
        "removed",
        "combined",
        "unproven",
    ]
    basis: Literal[
        "author_stated",
        "deterministically_computed",
        "model_inferred",
    ]
    explanation: str
    focal_chunk_ids: tuple[str, ...] = Field(min_length=1)
    comparison_chunk_ids: tuple[str, ...] = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=2)
    confidence: float = Field(ge=0.0, le=1.0)
    blockers: tuple[str, ...]
    delta_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class NoveltyDelta(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    focal_paper_id: str
    comparison_paper_ids: tuple[str, ...]
    dossier_id: str
    privacy_scope: str
    deltas: tuple[NoveltyDeltaItem, ...]
    blockers: tuple[str, ...]
    result_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class MethodAnatomyExtractor:
    """Reconstruct only the method components explicitly present in a paper."""

    @staticmethod
    def _chunk_blockers(
        raw: Mapping[str, object],
        *,
        dossier_id: str,
        privacy_scope: str,
    ) -> tuple[str, ...]:
        chunk_id = str(raw.get("id") or "").strip() or "unknown"
        blockers: list[str] = []
        if str(raw.get("dossier_id") or "").strip() != dossier_id:
            blockers.append(f"cross_dossier_chunk:{chunk_id}")
        scope = str(raw.get("privacy_scope") or "restricted").strip()
        if scope not in _PRIVACY_RANK:
            blockers.append(f"unknown_chunk_privacy:{chunk_id}")
        elif _PRIVACY_RANK[scope] > _PRIVACY_RANK[privacy_scope]:
            blockers.append(f"privacy_incompatible_chunk:{chunk_id}")
        if str(raw.get("kind") or "").casefold() not in _SUPPORTED_CHUNK_KINDS:
            blockers.append(f"unsupported_chunk_kind:{chunk_id}")
        if raw.get("authorized") is not True:
            blockers.append(f"authorization_missing:{chunk_id}")
        if not str(raw.get("text") or "").strip():
            blockers.append(f"empty_chunk:{chunk_id}")
        return tuple(blockers)

    def extract(
        self,
        paper_id: str,
        chunks: Iterable[Mapping[str, object]],
        *,
        dossier_id: str,
        privacy_scope: str,
    ) -> MethodAnatomy:
        paper = str(paper_id).strip()
        if not paper:
            raise ValueError("paper_id is required")
        privacy_scope = require_privacy_scope(privacy_scope)
        grouped: dict[str, list[Mapping[str, object]]] = defaultdict(list)
        blockers: list[str] = []
        seen_chunk_ids: set[str] = set()
        for raw in chunks:
            chunk_id = str(raw.get("id") or "").strip()
            if chunk_id and chunk_id in seen_chunk_ids:
                raise ValueError(f"duplicate chunk id: {chunk_id}")
            if chunk_id:
                seen_chunk_ids.add(chunk_id)
            if str(raw.get("paper_id") or "").strip() != paper:
                continue
            chunk_blockers = self._chunk_blockers(
                raw,
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
            )
            if chunk_blockers:
                blockers.extend(chunk_blockers)
                continue
            component_type = str(
                raw.get("component_type") or raw.get("component") or ""
            ).strip()
            if component_type not in METHOD_COMPONENT_TYPES:
                blockers.append(
                    f"unsupported_component_type:{str(raw.get('id') or 'unknown')}"
                )
                continue
            grouped[component_type].append(raw)

        components: list[MethodComponent] = []
        for component_type, rows in sorted(grouped.items()):
            rows = sorted(
                rows,
                key=lambda row: (
                    int(row.get("chunk_index", 0)),
                    str(row.get("id") or ""),
                ),
            )
            chunk_ids = _strings(row.get("id") for row in rows)
            text = "\n\n".join(
                str(row.get("text") or "").strip()
                for row in rows
                if str(row.get("text") or "").strip()
            )
            annotations: dict[str, Any] = {}
            for key in ("basis", "delta_type", "section", "author_claim"):
                values = _strings(row.get(key) for row in rows)
                if values:
                    annotations[key] = values[0] if len(values) == 1 else list(values)
            payload = {
                "component_id": (
                    f"method-component-{_digest([paper, component_type, chunk_ids])[:20]}"
                ),
                "paper_id": paper,
                "component_type": component_type,
                "text": text,
                "chunk_ids": list(chunk_ids),
                "evidence_ids": list(chunk_ids),
                "annotations": annotations,
            }
            components.append(
                MethodComponent(
                    **payload,
                    component_sha256=_digest(payload),
                )
            )
        missing = tuple(
            component_type
            for component_type in METHOD_COMPONENT_TYPES
            if component_type not in grouped
        )
        evidence_ids = _strings(
            evidence_id
            for component in components
            for evidence_id in component.evidence_ids
        )
        payload = {
            "paper_id": paper,
            "dossier_id": dossier_id,
            "privacy_scope": privacy_scope,
            "components": [
                item.model_dump(mode="json")
                for item in components
            ],
            "missing_components": list(missing),
            "evidence_ids": list(evidence_ids),
            "blockers": sorted(set(blockers)),
        }
        return MethodAnatomy(
            paper_id=paper,
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
            components=tuple(components),
            missing_components=missing,
            evidence_ids=evidence_ids,
            blockers=tuple(sorted(set(blockers))),
            anatomy_sha256=_digest(payload),
        )


class NoveltyAnalyzer:
    """Compare evidence-backed method components without inventing missing novelty."""

    def __init__(
        self,
        *,
        extractor: MethodAnatomyExtractor | None = None,
    ) -> None:
        self.extractor = extractor or MethodAnatomyExtractor()

    @staticmethod
    def _component_index(
        anatomy: MethodAnatomy,
    ) -> dict[str, MethodComponent]:
        return {
            item.component_type: item
            for item in anatomy.components
        }

    @staticmethod
    def _classification(
        focal: MethodComponent,
    ) -> tuple[str, str, tuple[str, ...]]:
        delta_type = str(focal.annotations.get("delta_type") or "").strip()
        basis = str(focal.annotations.get("basis") or "").strip()
        blockers: list[str] = []
        if delta_type not in DELTA_TYPES:
            delta_type = "unproven"
            blockers.append("novelty_not_explicitly_supported")
        if basis not in DELTA_BASES:
            basis = "deterministically_computed"
        if basis == "model_inferred" and delta_type != "unproven":
            blockers.append("model_inference_requires_independent_confirmation")
            delta_type = "unproven"
        if delta_type != "unproven" and basis != "author_stated":
            blockers.append("non_author_novelty_requires_review")
        return delta_type, basis, tuple(blockers)

    def compare(
        self,
        focal_id: str,
        neighbor_ids: Iterable[str],
        chunks: Iterable[Mapping[str, object]],
        *,
        dossier_id: str,
        privacy_scope: str,
    ) -> NoveltyDelta:
        materialized = tuple(dict(item) for item in chunks)
        neighbors = tuple(
            sorted(
                {
                    str(item).strip()
                    for item in neighbor_ids
                    if str(item).strip() and str(item).strip() != focal_id
                }
            )
        )
        focal = self.extractor.extract(
            focal_id,
            materialized,
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
        )
        blockers = list(focal.blockers)
        focal_components = self._component_index(focal)
        deltas: list[NoveltyDeltaItem] = []
        for neighbor_id in neighbors:
            neighbor = self.extractor.extract(
                neighbor_id,
                materialized,
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
            )
            blockers.extend(neighbor.blockers)
            neighbor_components = self._component_index(neighbor)
            for component_type in sorted(
                set(focal_components).intersection(neighbor_components)
            ):
                focal_component = focal_components[component_type]
                comparison = neighbor_components[component_type]
                if _normalize_text(focal_component.text) == _normalize_text(
                    comparison.text
                ):
                    continue
                delta_type, basis, item_blockers = self._classification(
                    focal_component
                )
                explanation = (
                    f"The focal {component_type} differs from {neighbor_id}; "
                    "the delta remains unproven until explicit support is bound."
                    if delta_type == "unproven"
                    else (
                        f"The focal paper {delta_type} the {component_type} "
                        f"relative to {neighbor_id}."
                    )
                )
                payload = {
                    "delta_id": (
                        "novelty-delta-"
                        + _digest(
                            [
                                focal_id,
                                neighbor_id,
                                component_type,
                                delta_type,
                                focal_component.chunk_ids,
                                comparison.chunk_ids,
                            ]
                        )[:20]
                    ),
                    "focal_paper_id": focal_id,
                    "comparison_paper_id": neighbor_id,
                    "component_type": component_type,
                    "delta_type": delta_type,
                    "basis": basis,
                    "explanation": explanation,
                    "focal_chunk_ids": list(focal_component.chunk_ids),
                    "comparison_chunk_ids": list(comparison.chunk_ids),
                    "evidence_ids": list(
                        _strings(
                            focal_component.evidence_ids
                            + comparison.evidence_ids
                        )
                    ),
                    "confidence": (
                        0.85
                        if delta_type != "unproven" and not item_blockers
                        else 0.35
                    ),
                    "blockers": list(item_blockers),
                }
                deltas.append(
                    NoveltyDeltaItem(
                        **payload,
                        delta_sha256=_digest(payload),
                    )
                )
        deltas = sorted(
            deltas,
            key=lambda item: (
                item.comparison_paper_id,
                item.component_type,
                item.delta_type,
                item.delta_id,
            ),
        )
        payload = {
            "focal_paper_id": focal_id,
            "comparison_paper_ids": list(neighbors),
            "dossier_id": dossier_id,
            "privacy_scope": privacy_scope,
            "deltas": [
                item.model_dump(mode="json")
                for item in deltas
            ],
            "blockers": sorted(set(blockers)),
        }
        return NoveltyDelta(
            focal_paper_id=focal_id,
            comparison_paper_ids=neighbors,
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
            deltas=tuple(deltas),
            blockers=tuple(sorted(set(blockers))),
            result_sha256=_digest(payload),
        )


__all__ = [
    "DELTA_BASES",
    "DELTA_TYPES",
    "METHOD_COMPONENT_TYPES",
    "MethodAnatomy",
    "MethodAnatomyExtractor",
    "MethodComponent",
    "NoveltyAnalyzer",
    "NoveltyDelta",
    "NoveltyDeltaItem",
]
