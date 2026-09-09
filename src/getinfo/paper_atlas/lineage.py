from __future__ import annotations

import hashlib
import json
from collections import defaultdict, deque
from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from getinfo.paper_atlas.authority import (
    RepositoryPaperAuthority,
    require_repository_paper_authority,
)
from getinfo.paper_atlas.integrity import (
    EvidenceAuthorityPort,
    content_sha256,
    lineage_source_assertion_payload,
    lineage_source_assertion_sha256,
    normalize_privacy_scope,
    receipt_blockers,
    required_text,
)
from getinfo.paper_atlas.models import PaperEdge, PaperRelation

_LINEAGE_RELATIONS = {
    "author_stated_follow_up",
    "cites",
    "extends",
    "method_dependency",
    "replicates",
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


def lineage_claim_sha256(
    *,
    dossier_id: str,
    privacy_scope: str,
    subject_id: str,
    object_id: str,
    predicate: str,
    source_span: str | None = None,
    direction_policy: str | None = None,
) -> str:
    required_text(dossier_id, "dossier_id")
    normalize_privacy_scope(privacy_scope)
    normalized_predicate = required_text(predicate, "predicate")
    normalized_direction = str(direction_policy or "").strip()
    if normalized_direction == "retroactive_method_dependency":
        normalized_direction = (
            "author_statement"
            if normalized_predicate == "method_dependency"
            else ""
        )
    if not normalized_direction:
        normalized_direction = {
            "author_stated_follow_up": "author_statement",
            "cites": "citation_direction",
            "extends": "chronology",
            "method_dependency": "method_dependency",
            "replicates": "chronology",
        }.get(normalized_predicate, "chronology")
    raw_payload = {
        "schema": "paper-lineage-source-assertion.v1",
        "subject_id": required_text(subject_id, "subject_id"),
        "object_id": required_text(object_id, "object_id"),
        "predicate": normalized_predicate,
        "direction_policy": normalized_direction,
        "observation": required_text(source_span, "source_span"),
    }
    try:
        payload = lineage_source_assertion_payload(
            subject_id=raw_payload["subject_id"],
            object_id=raw_payload["object_id"],
            predicate=raw_payload["predicate"],
            direction_policy=raw_payload["direction_policy"],
            observation=raw_payload["observation"],
        )
    except ValueError:
        return content_sha256(raw_payload)
    return lineage_source_assertion_sha256(payload)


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


class LineageEdge(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    relation_id: str
    source_id: str
    target_id: str
    relation: PaperRelation
    evidence_ids: tuple[str, ...]
    claim_type: Literal["fact"] = "fact"
    discovery_method: str

    def to_paper_edge(self) -> PaperEdge:
        return PaperEdge(
            id=self.relation_id,
            source_id=self.source_id,
            target_id=self.target_id,
            relation=self.relation,
            claim_type=self.claim_type,
            confidence=1.0,
            evidence_ids=self.evidence_ids,
            discovery_method=self.discovery_method,
        )


class LineageCandidateEdge(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    relation_id: str
    source_id: str
    target_id: str
    relation: str
    evidence_ids: tuple[str, ...]
    reasons: tuple[str, ...]


class LineageConflict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["conflicting_lineage"] = "conflicting_lineage"
    paper_ids: tuple[str, ...]
    relation_ids: tuple[str, ...]
    reasons: tuple[str, ...]


class LineagePath(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    paper_id: str
    direction: Literal["ancestor", "descendant"]
    paper_ids: tuple[str, ...]
    relation_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]


class LineageResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    focal_paper_id: str
    dossier_id: str
    privacy_scope: str
    ancestor_ids: tuple[str, ...]
    descendant_ids: tuple[str, ...]
    factual_edges: tuple[LineageEdge, ...]
    candidate_edges: tuple[LineageCandidateEdge, ...]
    conflicts: tuple[LineageConflict, ...]
    paths: tuple[LineagePath, ...]
    result_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class LineageBuilder:
    """Build explicit, evidence-backed paper ancestry without silent repair."""

    @staticmethod
    def _paper_dates(
        papers: Iterable[Mapping[str, Any]],
    ) -> dict[str, date]:
        result: dict[str, date] = {}
        for raw in papers:
            paper_id = str(raw.get("paper_id") or raw.get("id") or "").strip()
            publication_dates_raw = raw.get("publication_dates")
            if (
                isinstance(publication_dates_raw, Iterable)
                and not isinstance(publication_dates_raw, (str, bytes))
            ):
                publication_dates = tuple(
                    sorted(
                        {
                            str(item).strip()
                            for item in publication_dates_raw
                            if str(item).strip()
                        }
                    )
                )
            else:
                publication_date = str(
                    raw.get("publication_date") or ""
                ).strip()
                publication_dates = (
                    (publication_date,)
                    if publication_date
                    else ()
                )
            if not paper_id or not publication_dates:
                continue
            parsed_dates = tuple(
                date.fromisoformat(item)
                for item in publication_dates
            )
            parsed = min(parsed_dates)
            if paper_id in result and result[paper_id] != parsed:
                raise ValueError(
                    f"paper {paper_id} has conflicting publication dates"
                )
            result[paper_id] = parsed
        return result

    @staticmethod
    def _evidence_blockers(
        evidence_ids: tuple[str, ...],
        authority: EvidenceAuthorityPort,
        *,
        dossier_id: str,
        privacy_scope: str,
        source_id: str,
        target_id: str,
        relation: str,
        direction_policy: str | None,
    ) -> tuple[str, ...]:
        blockers: list[str] = []
        if not evidence_ids:
            return ("lineage_evidence_missing",)
        for evidence_id in evidence_ids:
            receipt = authority.get_receipt(evidence_id)
            canonical_claim_sha256 = "0" * 64
            if receipt is not None:
                try:
                    receipt_payload = dict(receipt.claim_payload)
                    canonical_claim_sha256 = (
                        lineage_source_assertion_sha256(
                            receipt_payload
                        )
                    )
                    canonical_payload = (
                        lineage_source_assertion_payload(
                            subject_id=source_id,
                            object_id=target_id,
                            predicate=relation,
                            direction_policy=receipt_payload.get(
                                "direction_policy"
                            ),
                            observation=receipt_payload.get(
                                "observation"
                            ),
                        )
                    )
                except (TypeError, ValueError):
                    blockers.append(
                        f"lineage_claim_payload_invalid:{evidence_id}"
                    )
                else:
                    if canonical_payload != receipt_payload:
                        blockers.append(
                            f"lineage_claim_payload_mismatch:{evidence_id}"
                        )
                    if (
                        direction_policy
                        == "retroactive_method_dependency"
                        and canonical_payload["direction_policy"]
                        != "author_statement"
                    ):
                        blockers.append(
                            f"lineage_direction_policy_mismatch:{evidence_id}"
                        )
            blockers.extend(
                receipt_blockers(
                    receipt,
                    evidence_id=evidence_id,
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
                    authorization_scope="lineage",
                    subject_id=source_id,
                    object_id=target_id,
                    predicate=relation,
                    claim_sha256=canonical_claim_sha256,
                )
            )
        return tuple(dict.fromkeys(blockers))

    @staticmethod
    def _cycle_components(
        nodes: tuple[str, ...],
        edges: tuple[LineageEdge, ...],
    ) -> tuple[tuple[str, ...], ...]:
        adjacency: dict[str, list[str]] = defaultdict(list)
        reverse: dict[str, list[str]] = defaultdict(list)
        for edge in edges:
            adjacency[edge.source_id].append(edge.target_id)
            reverse[edge.target_id].append(edge.source_id)
        for values in adjacency.values():
            values.sort()
        for values in reverse.values():
            values.sort()

        visited: set[str] = set()
        finish_order: list[str] = []
        for start in sorted(nodes):
            if start in visited:
                continue
            visited.add(start)
            stack: list[tuple[str, int]] = [(start, 0)]
            while stack:
                node, next_index = stack[-1]
                neighbors = adjacency.get(node, ())
                if next_index < len(neighbors):
                    neighbor = neighbors[next_index]
                    stack[-1] = (node, next_index + 1)
                    if neighbor not in visited:
                        visited.add(neighbor)
                        stack.append((neighbor, 0))
                    continue
                finish_order.append(node)
                stack.pop()

        components: list[tuple[str, ...]] = []
        assigned: set[str] = set()
        for start in reversed(finish_order):
            if start in assigned:
                continue
            assigned.add(start)
            component: list[str] = []
            stack = [(start, 0)]
            while stack:
                node, next_index = stack[-1]
                if next_index == 0:
                    component.append(node)
                neighbors = reverse.get(node, ())
                if next_index < len(neighbors):
                    neighbor = neighbors[next_index]
                    stack[-1] = (node, next_index + 1)
                    if neighbor not in assigned:
                        assigned.add(neighbor)
                        stack.append((neighbor, 0))
                    continue
                stack.pop()
            if len(component) > 1 or start in adjacency.get(start, []):
                components.append(tuple(sorted(component)))
        return tuple(sorted(components))

    @staticmethod
    def _shortest_paths(
        focal_id: str,
        adjacency: Mapping[str, tuple[tuple[str, LineageEdge], ...]],
        *,
        direction: Literal["ancestor", "descendant"],
    ) -> tuple[LineagePath, ...]:
        queue: deque[tuple[str, tuple[str, ...], tuple[str, ...], tuple[str, ...]]] = deque(
            [(focal_id, (focal_id,), (), ())]
        )
        visited = {focal_id}
        paths: list[LineagePath] = []
        while queue:
            node, paper_path, relation_path, evidence_path = queue.popleft()
            for neighbor, edge in adjacency.get(node, ()):
                if neighbor in visited:
                    continue
                visited.add(neighbor)
                next_papers = (*paper_path, neighbor)
                next_relations = (*relation_path, edge.relation_id)
                next_evidence = tuple(
                    dict.fromkeys((*evidence_path, *edge.evidence_ids))
                )
                paths.append(
                    LineagePath(
                        paper_id=neighbor,
                        direction=direction,
                        paper_ids=next_papers,
                        relation_ids=next_relations,
                        evidence_ids=next_evidence,
                    )
                )
                queue.append(
                    (
                        neighbor,
                        next_papers,
                        next_relations,
                        next_evidence,
                    )
                )
        return tuple(sorted(paths, key=lambda item: item.paper_id))

    def build(
        self,
        focal_paper_id: str,
        papers: Iterable[Mapping[str, Any]],
        relations: Iterable[Mapping[str, Any]],
        evidence: EvidenceAuthorityPort | Iterable[Mapping[str, Any]],
        *,
        dossier_id: str,
        privacy_scope: str,
    ) -> LineageResult:
        focal_id = str(focal_paper_id or "").strip()
        if not focal_id:
            raise ValueError("focal_paper_id is required")
        privacy_scope = normalize_privacy_scope(privacy_scope)
        paper_dates = self._paper_dates(papers)
        if focal_id not in paper_dates:
            raise ValueError("focal paper is missing from lineage records")
        trusted_authority = require_repository_paper_authority(evidence)
        assert isinstance(trusted_authority, RepositoryPaperAuthority)
        authority = trusted_authority
        raw_relations = tuple(relations)
        relation_ids = [
            str(
                raw.get("relation_id")
                or raw.get("id")
                or "relation_" + _digest(dict(raw))[:24]
            ).strip()
            for raw in raw_relations
        ]
        duplicate_relation_ids = sorted(
            relation_id
            for relation_id in set(relation_ids)
            if relation_ids.count(relation_id) > 1
        )
        if duplicate_relation_ids:
            raise ValueError(
                "duplicate relation id: " + ", ".join(duplicate_relation_ids)
            )
        factual: list[LineageEdge] = []
        candidates: list[LineageCandidateEdge] = []
        for relation_id, raw in zip(
            relation_ids,
            raw_relations,
            strict=True,
        ):
            source_id = str(raw.get("source_id") or "").strip()
            target_id = str(raw.get("target_id") or "").strip()
            relation = str(raw.get("relation") or "").strip()
            evidence_ids = _strings(raw.get("evidence_ids"))
            direction_policy = (
                "retroactive_method_dependency"
                if (
                    relation == "method_dependency"
                    and raw.get("direction_status")
                    == "explicit_retroactive_dependency"
                )
                else None
            )
            blockers = list(
                self._evidence_blockers(
                    evidence_ids,
                    authority,
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
                    source_id=source_id,
                    target_id=target_id,
                    relation=relation,
                    direction_policy=direction_policy,
                )
            )
            if source_id not in paper_dates or target_id not in paper_dates:
                blockers.append("lineage_endpoint_missing")
            if relation not in _LINEAGE_RELATIONS:
                blockers.append("unsupported_lineage_relation")
            if source_id == target_id:
                blockers.append("self_lineage_edge")
            if (
                source_id in paper_dates
                and target_id in paper_dates
                and paper_dates[target_id] > paper_dates[source_id]
            ):
                receipts = tuple(
                    authority.get_receipt(evidence_id)
                    for evidence_id in evidence_ids
                )
                retroactive_method_policy = (
                    relation == "method_dependency"
                    and raw.get("direction_status")
                    == "explicit_retroactive_dependency"
                    and bool(receipts)
                    and all(
                        receipt is not None
                        and receipt.direction_policy
                        == "retroactive_method_dependency"
                        and receipt.kind.casefold() == "author_statement"
                        for receipt in receipts
                    )
                )
                if relation == "method_dependency":
                    if not retroactive_method_policy:
                        blockers.append(
                            "retroactive_policy_evidence_missing"
                        )
                else:
                    blockers.append("temporal_direction_violation")
            if blockers:
                candidates.append(
                    LineageCandidateEdge(
                        relation_id=relation_id,
                        source_id=source_id,
                        target_id=target_id,
                        relation=relation,
                        evidence_ids=evidence_ids,
                        reasons=tuple(dict.fromkeys(blockers)),
                    )
                )
                continue
            factual.append(
                LineageEdge(
                    relation_id=relation_id,
                    source_id=source_id,
                    target_id=target_id,
                    relation=relation,
                    evidence_ids=evidence_ids,
                    discovery_method=str(
                        raw.get("discovery_method") or "explicit_relation_record"
                    ),
                )
            )
        factual_tuple = tuple(
            sorted(factual, key=lambda item: item.relation_id)
        )
        semantic_keys: dict[tuple[str, str, str, str], str] = {}
        for edge in factual_tuple:
            semantic_key = (
                edge.source_id,
                edge.target_id,
                edge.relation,
                edge.discovery_method,
            )
            if semantic_key in semantic_keys:
                raise ValueError(
                    "duplicate semantic lineage edge: "
                    f"{semantic_keys[semantic_key]}, {edge.relation_id}"
                )
            semantic_keys[semantic_key] = edge.relation_id
        cycle_components = self._cycle_components(
            tuple(paper_dates),
            factual_tuple,
        )
        conflicts: list[LineageConflict] = []
        for component in cycle_components:
            component_set = set(component)
            relation_ids = tuple(
                edge.relation_id
                for edge in factual_tuple
                if edge.source_id in component_set
                and edge.target_id in component_set
            )
            conflicts.append(
                LineageConflict(
                    paper_ids=component,
                    relation_ids=relation_ids,
                    reasons=("directed_cycle",),
                )
            )

        ancestor_adjacency: dict[
            str,
            tuple[tuple[str, LineageEdge], ...],
        ] = {}
        descendant_lists: dict[str, list[tuple[str, LineageEdge]]] = defaultdict(list)
        ancestor_lists: dict[str, list[tuple[str, LineageEdge]]] = defaultdict(list)
        for edge in factual_tuple:
            ancestor_lists[edge.source_id].append((edge.target_id, edge))
            descendant_lists[edge.target_id].append((edge.source_id, edge))
        for node, values in ancestor_lists.items():
            ancestor_adjacency[node] = tuple(
                sorted(values, key=lambda item: (item[0], item[1].relation_id))
            )
        descendant_adjacency = {
            node: tuple(
                sorted(values, key=lambda item: (item[0], item[1].relation_id))
            )
            for node, values in descendant_lists.items()
        }
        ancestor_paths = self._shortest_paths(
            focal_id,
            ancestor_adjacency,
            direction="ancestor",
        )
        descendant_paths = self._shortest_paths(
            focal_id,
            descendant_adjacency,
            direction="descendant",
        )
        paths = tuple(
            sorted(
                (*ancestor_paths, *descendant_paths),
                key=lambda item: (item.direction, item.paper_id),
            )
        )
        payload = {
            "focal_paper_id": focal_id,
            "dossier_id": dossier_id,
            "privacy_scope": privacy_scope,
            "ancestor_ids": sorted(item.paper_id for item in ancestor_paths),
            "descendant_ids": sorted(item.paper_id for item in descendant_paths),
            "factual_edges": [
                item.model_dump(mode="json")
                for item in factual_tuple
            ],
            "candidate_edges": [
                item.model_dump(mode="json")
                for item in sorted(
                    candidates,
                    key=lambda item: item.relation_id,
                )
            ],
            "conflicts": [
                item.model_dump(mode="json")
                for item in conflicts
            ],
            "paths": [
                item.model_dump(mode="json")
                for item in paths
            ],
        }
        return LineageResult(
            focal_paper_id=focal_id,
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
            ancestor_ids=tuple(payload["ancestor_ids"]),
            descendant_ids=tuple(payload["descendant_ids"]),
            factual_edges=factual_tuple,
            candidate_edges=tuple(
                sorted(candidates, key=lambda item: item.relation_id)
            ),
            conflicts=tuple(conflicts),
            paths=paths,
            result_sha256=_digest(payload),
        )


__all__ = [
    "LineageBuilder",
    "LineageCandidateEdge",
    "LineageConflict",
    "LineageEdge",
    "LineagePath",
    "LineageResult",
    "lineage_claim_sha256",
]
