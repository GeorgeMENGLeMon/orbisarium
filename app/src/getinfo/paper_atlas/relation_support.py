from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Literal


PRIVACY_RANK = {
    "public": 0,
    "internal": 1,
    "private": 2,
    "restricted": 3,
}
GENERATED_EVIDENCE_KINDS = {
    "generated",
    "generated_asset",
    "explanatory_asset",
    "generated_image",
}
SUPPORTED_EVIDENCE_KINDS = {
    "author_statement",
    "benchmark_record",
    "citation_record",
    "code_repository",
    "document_chunk",
    "paper_record",
    "source_document",
}


def strings(value: object) -> tuple[str, ...]:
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


def require_privacy_scope(value: object) -> str:
    scope = str(value or "").strip()
    if scope not in PRIVACY_RANK:
        raise ValueError(f"unknown privacy_scope: {scope or '<empty>'}")
    return scope


def evidence_index(
    evidence: object,
) -> dict[str, dict[str, object]]:
    if not isinstance(evidence, Iterable) or isinstance(evidence, (str, bytes)):
        return {}
    index: dict[str, dict[str, object]] = {}
    for raw in evidence:
        if not isinstance(raw, Mapping):
            continue
        evidence_id = str(raw.get("id") or "").strip()
        if not evidence_id:
            continue
        if evidence_id in index:
            raise ValueError(f"duplicate evidence id: {evidence_id}")
        index[evidence_id] = dict(raw)
    return index


def relation_evidence_blockers(
    evidence_ids: tuple[str, ...],
    evidence: Mapping[str, Mapping[str, object]],
    *,
    dossier_id: str,
    privacy_scope: str,
    source_id: str,
    target_id: str,
    relation: str,
    claim_type: Literal["fact", "computed_relation", "hypothesis"],
    symmetric: bool,
) -> tuple[str, ...]:
    if not evidence_ids:
        return ("relation_evidence_missing",)
    target_rank = PRIVACY_RANK[require_privacy_scope(privacy_scope)]
    blockers: list[str] = []
    endpoint_coverage: set[str] = set()
    pair_bound = False
    for evidence_id in evidence_ids:
        row = evidence.get(evidence_id)
        if row is None:
            blockers.append(f"missing_evidence:{evidence_id}")
            continue
        if str(row.get("dossier_id") or "").strip() != dossier_id:
            blockers.append(f"cross_dossier_evidence:{evidence_id}")
        scope = str(row.get("privacy_scope") or "").strip()
        if scope not in PRIVACY_RANK:
            blockers.append(f"unknown_evidence_privacy:{evidence_id}")
        elif PRIVACY_RANK[scope] > target_rank:
            blockers.append(f"privacy_incompatible_evidence:{evidence_id}")
        kind = str(row.get("kind") or "").strip().casefold()
        if kind in GENERATED_EVIDENCE_KINDS:
            blockers.append(f"generated_evidence:{evidence_id}")
        elif kind not in SUPPORTED_EVIDENCE_KINDS:
            blockers.append(f"unverified_evidence_kind:{evidence_id}")
        if row.get("authorized") is not True:
            blockers.append(f"authorization_missing:{evidence_id}")

        predicate = str(
            row.get("predicate") or row.get("relation") or ""
        ).strip()
        if predicate and predicate != relation:
            blockers.append(f"predicate_mismatch:{evidence_id}")
            continue
        subject = str(row.get("subject_id") or "").strip()
        obj = str(row.get("object_id") or "").strip()
        entity_ids = set(
            strings(row.get("paper_ids") or row.get("entity_ids"))
        )
        paper_id = str(row.get("paper_id") or "").strip()
        if paper_id:
            entity_ids.add(paper_id)
        endpoint_coverage.update(
            item for item in entity_ids if item in {source_id, target_id}
        )
        if {source_id, target_id}.issubset(entity_ids):
            pair_bound = True
        if subject and obj:
            direct = subject == source_id and obj == target_id
            reverse = symmetric and subject == target_id and obj == source_id
            if direct or reverse:
                endpoint_coverage.update((source_id, target_id))
                pair_bound = True
            else:
                blockers.append(f"claim_binding_mismatch:{evidence_id}")

    if claim_type == "fact" and not pair_bound:
        blockers.append("factual_relation_not_claim_bound")
    elif claim_type == "computed_relation" and endpoint_coverage != {
        source_id,
        target_id,
    }:
        blockers.append("computed_relation_endpoints_not_evidenced")
    return tuple(sorted(set(blockers)))


__all__ = [
    "GENERATED_EVIDENCE_KINDS",
    "PRIVACY_RANK",
    "SUPPORTED_EVIDENCE_KINDS",
    "evidence_index",
    "relation_evidence_blockers",
    "require_privacy_scope",
    "strings",
]
