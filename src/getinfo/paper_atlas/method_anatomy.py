from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

from getinfo.paper_atlas.authority import (
    PAPER_METHOD_COMPONENT_TYPES,
    PAPER_NOVELTY_TRANSFORM_ID,
    RepositoryPaperAuthority,
    is_exact_method_source_receipt,
    require_repository_paper_authority,
)
from getinfo.paper_atlas.authority_models import EvidenceAuthorityIntegrityError
from getinfo.paper_atlas.integrity import content_sha256, privacy_allows
from getinfo.paper_atlas.models import (
    PaperAtlasNoveltyDelta,
    _freeze_json_mapping,
    _thaw_json,
)
from getinfo.paper_atlas.relation_support import require_privacy_scope


METHOD_COMPONENT_TYPES = PAPER_METHOD_COMPONENT_TYPES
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
                if item is not None and str(item).strip()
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
    focal_chunk_ids: tuple[str, ...] = ()
    comparison_chunk_ids: tuple[str, ...] = ()
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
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
    authority_authorized: bool | None = None
    authority_receipt_type: Literal[
        "source",
        "governed_transform",
        "generic_derived",
    ] | None = None
    authority_transform_id: str | None = None
    authority_kind: str | None = None
    delta_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def require_comparison_evidence(self) -> Self:
        if self.delta_type == "introduced" and not self.focal_chunk_ids:
            raise ValueError("introduced novelty requires focal chunks")
        if self.delta_type == "removed" and not self.comparison_chunk_ids:
            raise ValueError("removed novelty requires comparison chunks")
        if self.delta_type in {"modified", "combined"} and (
            not self.focal_chunk_ids or not self.comparison_chunk_ids
        ):
            raise ValueError(
                "modified/combined novelty requires both comparison sides"
            )
        authority_fields = (
            self.authority_receipt_id,
            self.authority_issuer_id,
            self.authority_receipt_sha256,
            self.authority_signature_sha256,
            self.authority_authorized,
            self.authority_receipt_type,
            self.authority_transform_id,
            self.authority_kind,
        )
        if any(value is not None for value in authority_fields):
            expected_kind = (
                "unproven_novelty_hypothesis"
                if self.delta_type == "unproven"
                else "novelty_computation"
            )
            if (
                not all(value is not None for value in authority_fields)
                or self.authority_authorized is not True
                or self.authority_receipt_type != "governed_transform"
                or self.authority_transform_id
                != PAPER_NOVELTY_TRANSFORM_ID
                or self.authority_kind != expected_kind
            ):
                raise ValueError(
                    "novelty authority receipt must be an authorized "
                    "governed transform"
                )
        return self

    def to_persisted(
        self,
        *,
        dossier_id: str,
        privacy_scope: str,
    ) -> PaperAtlasNoveltyDelta:
        if not all(
            (
                self.authority_receipt_id,
                self.authority_issuer_id,
                self.authority_receipt_sha256,
                self.authority_signature_sha256,
            )
        ):
            raise ValueError(
                "novelty persistence requires an issuer-bound receipt"
            )
        discovery_method = (
            "author_stated_method_delta"
            if self.basis == "author_stated"
            else (
                "unproven_method_component_comparison"
                if self.delta_type == "unproven"
                else "method_component_comparison"
            )
        )
        return PaperAtlasNoveltyDelta.create(
            id=self.delta_id,
            focal_paper_id=self.focal_paper_id,
            comparison_paper_id=self.comparison_paper_id,
            component_type=self.component_type,
            delta_type=self.delta_type,
            basis=self.basis,
            claim_type=(
                "hypothesis"
                if self.delta_type == "unproven"
                else "computed_relation"
            ),
            confidence=self.confidence,
            explanation=self.explanation,
            dossier_id=dossier_id,
            privacy_scope=require_privacy_scope(privacy_scope),
            evidence_ids=self.evidence_ids,
            focal_chunk_ids=self.focal_chunk_ids,
            comparison_chunk_ids=self.comparison_chunk_ids,
            discovery_method=discovery_method,
            blockers=self.blockers,
            authority_receipt_id=self.authority_receipt_id,
            authority_issuer_id=self.authority_issuer_id,
            authority_receipt_sha256=self.authority_receipt_sha256,
            authority_signature_sha256=self.authority_signature_sha256,
            authority_authorized=self.authority_authorized,
            authority_receipt_type=self.authority_receipt_type,
            authority_transform_id=self.authority_transform_id,
            authority_kind=self.authority_kind,
        )


class NoveltyDelta(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    focal_paper_id: str
    comparison_paper_ids: tuple[str, ...]
    dossier_id: str
    privacy_scope: str
    deltas: tuple[NoveltyDeltaItem, ...]
    blockers: tuple[str, ...]
    result_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    def to_persisted(self) -> tuple[PaperAtlasNoveltyDelta, ...]:
        return tuple(
            item.to_persisted(
                dossier_id=self.dossier_id,
                privacy_scope=self.privacy_scope,
            )
            for item in self.deltas
        )


class MethodAnatomyExtractor:
    """Reconstruct only the method components explicitly present in a paper."""

    def __init__(
        self,
        *,
        authority: RepositoryPaperAuthority | None = None,
        algorithm_version: str = "paper-method-anatomy-v2",
    ) -> None:
        trusted = require_repository_paper_authority(
            authority,
            allow_none=True,
        )
        self._authority = trusted
        self.algorithm_version = (
            str(algorithm_version).strip() or "paper-method-anatomy-v2"
        )

    @property
    def authority(self) -> RepositoryPaperAuthority | None:
        return require_repository_paper_authority(
            self._authority,
            allow_none=True,
        )

    @staticmethod
    def _claim_payload(raw: Mapping[str, object]) -> dict[str, object]:
        annotations: dict[str, object] = {}
        for key in (
            "section",
            "author_claim",
            "combines_components",
            "component_parts",
        ):
            values = _strings(raw.get(key))
            if values:
                annotations[key] = (
                    values[0] if len(values) == 1 else list(values)
                )
        return {
            "chunk_id": str(raw.get("id") or "").strip(),
            "paper_id": str(raw.get("paper_id") or "").strip(),
            "component_type": str(
                raw.get("component_type") or raw.get("component") or ""
            ).strip(),
            "chunk_index": int(raw.get("chunk_index", 0)),
            "text": str(raw.get("text") or "").strip(),
            "annotations": annotations,
        }

    def _chunk_blockers(
        self,
        raw: Mapping[str, object],
        *,
        dossier_id: str,
        privacy_scope: str,
    ) -> tuple[str, ...]:
        chunk_id = str(raw.get("id") or "").strip() or "unknown"
        blockers: list[str] = []
        if chunk_id == "unknown":
            blockers.append("missing_chunk_id")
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
        receipt_id = str(
            raw.get("authority_receipt_id")
            or raw.get("evidence_id")
            or raw.get("id")
            or ""
        ).strip()
        if self.authority is None:
            blockers.append(f"repository_authority_missing:{chunk_id}")
            return tuple(blockers)
        try:
            receipt = self.authority.get_receipt(receipt_id)
        except EvidenceAuthorityIntegrityError:
            blockers.append(f"invalid_authority_receipt:{chunk_id}")
            return tuple(blockers)
        if receipt is None:
            blockers.append(f"missing_authority_receipt:{chunk_id}")
            return tuple(blockers)
        if not is_exact_method_source_receipt(
            receipt,
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
            paper_id=str(raw.get("paper_id") or "").strip(),
            chunk_id=chunk_id,
        ):
            blockers.append(
                f"replayed_method_source_required:{chunk_id}"
            )
        if (
            receipt.issuer_id != self.authority.issuer_id
            or receipt.purpose != "method_anatomy"
            or receipt.dossier_id != dossier_id
            or not privacy_allows(receipt.privacy_scope, privacy_scope)
            or receipt.subject_id != str(raw.get("paper_id") or "").strip()
            or receipt.object_id != chunk_id
            or receipt.predicate != "method_component"
        ):
            blockers.append(f"authority_binding_mismatch:{chunk_id}")
        if (
            receipt.claim_payload_sha256
            != content_sha256(self._claim_payload(raw))
        ):
            blockers.append(f"authority_claim_mismatch:{chunk_id}")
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
            row = dict(raw)
            row["_authority_receipt_id"] = str(
                raw.get("authority_receipt_id")
                or raw.get("evidence_id")
                or raw.get("id")
            ).strip()
            grouped[component_type].append(row)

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
            for key in (
                "section",
                "author_claim",
                "combines_components",
                "component_parts",
            ):
                values = _strings(
                    value
                    for row in rows
                    for value in (
                        row.get(key)
                        if isinstance(row.get(key), Iterable)
                        and not isinstance(row.get(key), (str, bytes))
                        else (row.get(key),)
                    )
                )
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
                "evidence_ids": list(
                    _strings(
                        row.get("_authority_receipt_id")
                        for row in rows
                    )
                ),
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
        payload: dict[str, object] = {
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
        authority_binding: dict[str, str | None] = {
            "authority_receipt_id": None,
            "authority_issuer_id": None,
            "authority_receipt_sha256": None,
            "authority_signature_sha256": None,
        }
        if components and not blockers and self.authority is not None:
            try:
                receipt = self.authority.issue_method_anatomy_receipt(
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
                    paper_id=paper,
                    input_receipt_ids=evidence_ids,
                )
                if dict(receipt.claim_payload) != payload:
                    raise EvidenceAuthorityIntegrityError(
                        "method anatomy authority replay mismatch"
                    )
            except EvidenceAuthorityIntegrityError:
                blockers.append("method_anatomy_receipt_issue_failed")
                payload["blockers"] = sorted(set(blockers))
            else:
                authority_binding = {
                    "authority_receipt_id": receipt.id,
                    "authority_issuer_id": receipt.issuer_id,
                    "authority_receipt_sha256": receipt.receipt_sha256,
                    "authority_signature_sha256": receipt.signature_sha256,
                }
        payload.update(authority_binding)
        return MethodAnatomy(
            paper_id=paper,
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
            components=tuple(components),
            missing_components=missing,
            evidence_ids=evidence_ids,
            blockers=tuple(sorted(set(blockers))),
            **authority_binding,
            anatomy_sha256=_digest(payload),
        )


class NoveltyAnalyzer:
    """Compare evidence-backed method components without inventing missing novelty."""

    def __init__(
        self,
        *,
        extractor: MethodAnatomyExtractor | None = None,
        authority: RepositoryPaperAuthority | None = None,
        algorithm_version: str = "paper-novelty-v2",
    ) -> None:
        trusted = require_repository_paper_authority(
            authority,
            allow_none=True,
        )
        self._authority = trusted
        self.extractor = extractor or MethodAnatomyExtractor(
            authority=trusted
        )
        self.algorithm_version = (
            str(algorithm_version).strip() or "paper-novelty-v2"
        )

    @property
    def authority(self) -> RepositoryPaperAuthority | None:
        return require_repository_paper_authority(
            self._authority,
            allow_none=True,
        )

    @staticmethod
    def _component_index(
        anatomy: MethodAnatomy,
    ) -> dict[str, MethodComponent]:
        return {
            item.component_type: item
            for item in anatomy.components
        }

    @staticmethod
    def _annotation_values(
        component: MethodComponent,
        key: str,
    ) -> set[str]:
        value = component.annotations.get(key)
        return set(_strings(value))

    @classmethod
    def _is_combination(
        cls,
        focal: MethodComponent,
        comparison: MethodComponent,
    ) -> bool:
        combined = cls._annotation_values(focal, "combines_components")
        if len(combined) < 2:
            return False
        comparison_parts = cls._annotation_values(
            comparison,
            "component_parts",
        )
        if not comparison_parts:
            comparison_text = set(_normalize_text(comparison.text).split())
            comparison_parts = {
                part
                for part in combined
                if _normalize_text(part) in comparison_text
            }
        return combined.issubset(comparison_parts)

    @staticmethod
    def _basis(component: MethodComponent | None) -> Literal[
        "author_stated",
        "deterministically_computed",
    ]:
        if component is not None and component.annotations.get("author_claim"):
            return "author_stated"
        return "deterministically_computed"

    def compare(
        self,
        focal_id: str,
        neighbor_ids: Iterable[str],
        chunks: Iterable[Mapping[str, object]],
        *,
        dossier_id: str,
        privacy_scope: str,
        neighbor_relation_receipt_ids: Mapping[str, str] | None = None,
    ) -> NoveltyDelta:
        materialized = tuple(dict(item) for item in chunks)
        requested_neighbors = tuple(
            sorted(
                {
                    str(item).strip()
                    for item in neighbor_ids
                    if str(item).strip() and str(item).strip() != focal_id
                }
            )
        )
        known_papers = {
            str(item.get("paper_id") or "").strip()
            for item in materialized
            if str(item.get("paper_id") or "").strip()
        }
        neighbors = tuple(
            item for item in requested_neighbors if item in known_papers
        )
        focal = self.extractor.extract(
            focal_id,
            materialized,
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
        )
        blockers = list(focal.blockers)
        identity_receipts: dict[str, object] = {}
        if self.authority is None:
            blockers.append("repository_authority_missing")
        else:
            for paper_id in (focal_id, *requested_neighbors):
                try:
                    identity_receipt = self.authority.get_identity_receipt(
                        paper_id,
                        dossier_id=dossier_id,
                        privacy_scope=privacy_scope,
                    )
                except Exception:
                    identity_receipt = None
                if identity_receipt is None:
                    blockers.append(
                        f"canonical_identity_missing:{paper_id}"
                    )
                else:
                    identity_receipts[paper_id] = identity_receipt
        blockers.extend(
            f"unresolved_comparison_paper:{item}"
            for item in requested_neighbors
            if item not in known_papers
        )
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
            relation_receipt_id = str(
                (neighbor_relation_receipt_ids or {}).get(neighbor_id) or ""
            ).strip()
            relation_receipt = None
            if self.authority is not None and relation_receipt_id:
                try:
                    candidate_receipt = self.authority.get_receipt(
                        relation_receipt_id
                    )
                except EvidenceAuthorityIntegrityError:
                    candidate_receipt = None
                if (
                    candidate_receipt is not None
                    and candidate_receipt.purpose == "relation"
                    and {
                        candidate_receipt.subject_id,
                        candidate_receipt.object_id,
                    }
                    == {focal_id, neighbor_id}
                ):
                    relation_receipt = candidate_receipt
            if relation_receipt is None:
                blockers.append(
                    f"comparison_relation_receipt_missing:{neighbor_id}"
                )
            for component_type in sorted(
                set(focal_components).union(neighbor_components)
            ):
                focal_component = focal_components.get(component_type)
                comparison = neighbor_components.get(component_type)
                if (
                    focal_component is not None
                    and comparison is not None
                    and _normalize_text(focal_component.text)
                    == _normalize_text(comparison.text)
                ):
                    continue
                item_blockers: list[str] = []
                if focal_component is None:
                    delta_type = "unproven"
                    item_blockers.append("missing_focal_extraction")
                elif comparison is None:
                    delta_type = "unproven"
                    item_blockers.append("missing_comparison_extraction")
                elif self._is_combination(focal_component, comparison):
                    delta_type = "combined"
                else:
                    delta_type = "modified"
                for blocker in (
                    *focal.blockers,
                    *neighbor.blockers,
                ):
                    item_blockers.append(blocker)
                if focal_id not in identity_receipts:
                    item_blockers.append(
                        f"canonical_identity_missing:{focal_id}"
                    )
                if neighbor_id not in identity_receipts:
                    item_blockers.append(
                        f"canonical_identity_missing:{neighbor_id}"
                    )
                if relation_receipt is None:
                    item_blockers.append(
                        "comparison_relation_receipt_missing"
                    )
                if item_blockers and delta_type != "unproven":
                    delta_type = "unproven"
                basis: Literal[
                    "author_stated",
                    "deterministically_computed",
                    "model_inferred",
                ] = (
                    "model_inferred"
                    if delta_type == "unproven"
                    else self._basis(focal_component)
                )
                if (
                    delta_type == "unproven"
                    and focal_component is not None
                    and comparison is None
                ):
                    explanation = (
                        f"The focal paper has an evidence-backed "
                        f"{component_type} component, but absence from "
                        f"{neighbor_id} is unproven."
                    )
                elif (
                    delta_type == "unproven"
                    and focal_component is None
                    and comparison is not None
                ):
                    explanation = (
                        f"{neighbor_id} has an evidence-backed {component_type} "
                        "component, but absence from the focal paper is unproven."
                    )
                elif delta_type == "unproven":
                    explanation = (
                        f"The {component_type} comparison is not proven by "
                        "canonical identity, anatomy, and neighbor receipts."
                    )
                elif delta_type == "combined":
                    explanation = (
                        f"The focal paper composes multiple evidence-backed "
                        f"{component_type} parts that remain separate in "
                        f"{neighbor_id}."
                    )
                else:
                    explanation = (
                        f"The evidence-backed {component_type} implementation "
                        f"differs from {neighbor_id}."
                    )
                focal_chunk_ids = (
                    focal_component.chunk_ids
                    if focal_component is not None
                    else ()
                )
                comparison_chunk_ids = (
                    comparison.chunk_ids
                    if comparison is not None
                    else ()
                )
                focal_evidence_ids = (
                    focal_component.evidence_ids
                    if focal_component is not None
                    else ()
                )
                comparison_evidence_ids = (
                    comparison.evidence_ids
                    if comparison is not None
                    else ()
                )
                source_receipt_ids = _strings(
                    focal_evidence_ids
                    + comparison_evidence_ids
                    + (
                        (focal.authority_receipt_id,)
                        if focal.authority_receipt_id
                        else ()
                    )
                    + (
                        (neighbor.authority_receipt_id,)
                        if neighbor.authority_receipt_id
                        else ()
                    )
                    + (
                        (relation_receipt.id,)
                        if relation_receipt is not None
                        else ()
                    )
                    + tuple(
                        evidence_id
                        for paper_id in (focal_id, neighbor_id)
                        for evidence_id in getattr(
                            identity_receipts.get(paper_id),
                            "evidence_ids",
                            (),
                        )
                    )
                )
                item_blockers = sorted(set(item_blockers))
                payload: dict[str, object] = {
                    "delta_id": (
                        "novelty-delta-"
                        + _digest(
                            [
                                focal_id,
                                neighbor_id,
                                component_type,
                                delta_type,
                                focal_chunk_ids,
                                comparison_chunk_ids,
                            ]
                        )[:20]
                    ),
                    "focal_paper_id": focal_id,
                    "comparison_paper_id": neighbor_id,
                    "component_type": component_type,
                    "delta_type": delta_type,
                    "basis": basis,
                    "explanation": explanation,
                    "focal_chunk_ids": list(focal_chunk_ids),
                    "comparison_chunk_ids": list(comparison_chunk_ids),
                    "evidence_ids": list(source_receipt_ids),
                    "confidence": (
                        0.49
                        if delta_type == "unproven"
                        else (0.9 if basis == "author_stated" else 0.8)
                    ),
                    "blockers": list(item_blockers),
                }
                authority_binding: dict[str, str | None] = {
                    "authority_receipt_id": None,
                    "authority_issuer_id": None,
                    "authority_receipt_sha256": None,
                    "authority_signature_sha256": None,
                }
                if self.authority is not None and source_receipt_ids:
                    try:
                        authority_receipt = (
                            self.authority.issue_novelty_receipt(
                                dossier_id=dossier_id,
                                privacy_scope=privacy_scope,
                                focal_paper_id=focal_id,
                                comparison_paper_id=neighbor_id,
                                component_type=component_type,
                                input_receipt_ids=source_receipt_ids,
                            )
                        )
                        if dict(authority_receipt.claim_payload) != payload:
                            raise EvidenceAuthorityIntegrityError(
                                "novelty authority replay mismatch"
                            )
                    except EvidenceAuthorityIntegrityError:
                        item_blockers = sorted(
                            {
                                *item_blockers,
                                "novelty_receipt_issue_failed",
                            }
                        )
                        payload["blockers"] = item_blockers
                        payload["basis"] = "model_inferred"
                        payload["delta_type"] = "unproven"
                        payload["confidence"] = 0.49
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
                            "authority_authorized": (
                                authority_receipt.authorized
                            ),
                            "authority_receipt_type": (
                                authority_receipt.receipt_type
                            ),
                            "authority_transform_id": (
                                authority_receipt.transform_id
                            ),
                            "authority_kind": authority_receipt.kind,
                        }
                payload.update(authority_binding)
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
