from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from getinfo.paper_atlas.authority import RepositoryPaperAuthority
from getinfo.paper_atlas.authority_models import EvidenceAuthorityIntegrityError
from getinfo.paper_atlas.integrity import (
    RELATION_ENDPOINT_INPUT_SCHEMA,
    RELATION_PAIR_ASSERTION_SCHEMA,
    content_sha256,
    privacy_allows,
    relation_endpoint_input_payload,
    relation_pair_assertion_payload,
    relation_source_payload_sha256,
)


def relation_source_blockers(
    authority: RepositoryPaperAuthority | None,
    evidence_ids: tuple[str, ...],
    *,
    dossier_id: str,
    privacy_scope: str,
    source_id: str,
    target_id: str,
    relation: str,
    claim_type: Literal["fact", "computed_relation", "hypothesis"],
    expected_content: Mapping[str, Mapping[str, object]] | None,
    evidence_content: Mapping[str, Mapping[str, object]] | None,
) -> tuple[str, ...]:
    """Verify source receipts and exact per-endpoint computation payloads."""

    if authority is None or authority.repository_backed is not True:
        return ("issuer_bound_relation_receipt_missing",)
    if not evidence_ids:
        return ("relation_evidence_missing",)

    blockers: list[str] = []
    endpoint_coverage: set[str] = set()
    content_coverage: set[str] = set()
    pair_bound = False
    endpoints = {source_id, target_id}
    for evidence_id in evidence_ids:
        try:
            receipt = authority.get_receipt(evidence_id)
        except EvidenceAuthorityIntegrityError:
            blockers.append(f"invalid_authority_receipt:{evidence_id}")
            continue
        if receipt is None:
            blockers.append(f"missing_authority_receipt:{evidence_id}")
            continue
        if receipt.issuer_id != authority.issuer_id:
            blockers.append(f"authority_issuer_mismatch:{evidence_id}")
        if receipt.dossier_id != dossier_id:
            blockers.append(f"cross_dossier_evidence:{evidence_id}")
        if not privacy_allows(receipt.privacy_scope, privacy_scope):
            blockers.append(f"privacy_incompatible_evidence:{evidence_id}")
        if receipt.purpose != "relation":
            blockers.append(f"authority_purpose_mismatch:{evidence_id}")
        if (
            receipt.receipt_type != "source"
            or receipt.extraction_id is None
        ):
            blockers.append(
                f"replayed_relation_source_required:{evidence_id}"
            )
        if receipt.predicate != relation:
            blockers.append(f"predicate_mismatch:{evidence_id}")
        payload = dict(receipt.claim_payload)
        try:
            payload_sha256 = relation_source_payload_sha256(payload)
        except (TypeError, ValueError):
            blockers.append(
                f"authority_relation_payload_invalid:{evidence_id}"
            )
            continue
        if receipt.claim_payload_sha256 != payload_sha256:
            blockers.append(
                f"authority_relation_payload_hash_mismatch:{evidence_id}"
            )
        row = (evidence_content or {}).get(evidence_id)
        consumed_content = row.get("content") if row is not None else None
        consumed_content_sha256 = (
            str(row.get("content_sha256") or "")
            if row is not None
            else ""
        )
        if (
            not isinstance(consumed_content, Mapping)
            or dict(consumed_content) != payload
            or consumed_content_sha256 != content_sha256(payload)
        ):
            blockers.append(
                f"authority_evidence_content_mismatch:{evidence_id}"
            )

        if claim_type == "fact":
            if payload.get("schema") != RELATION_PAIR_ASSERTION_SCHEMA:
                blockers.append(
                    f"factual_relation_payload_invalid:{evidence_id}"
                )
                continue
            canonical_pair = relation_pair_assertion_payload(
                subject_id=payload.get("subject_id"),
                object_id=payload.get("object_id"),
                predicate=payload.get("predicate"),
                observation=payload.get("observation"),
            )
            if (
                canonical_pair["subject_id"] == source_id
                and canonical_pair["object_id"] == target_id
                and canonical_pair["predicate"] == relation
                and receipt.subject_id == source_id
                and receipt.object_id == target_id
            ):
                pair_bound = True
            else:
                blockers.append(
                    f"factual_relation_payload_mismatch:{evidence_id}"
                )
            continue

        if payload.get("schema") != RELATION_ENDPOINT_INPUT_SCHEMA:
            blockers.append(
                f"computation_payload_invalid:{evidence_id}"
            )
            continue
        endpoint_payload = relation_endpoint_input_payload(
            paper_id=payload.get("paper_id"),
            predicate=payload.get("predicate"),
            feature=payload.get("feature"),
            values=payload.get("values"),
        )
        paper_id = endpoint_payload["paper_id"]
        if (
            paper_id not in endpoints
            or endpoint_payload["predicate"] != relation
            or receipt.subject_id != paper_id
            or receipt.object_id != paper_id
        ):
            blockers.append(
                f"computation_subject_mismatch:{evidence_id}"
            )
            continue
        endpoint_coverage.add(paper_id)
        expected = (expected_content or {}).get(paper_id)
        if expected is None or dict(expected) != endpoint_payload:
            blockers.append(
                f"computation_content_mismatch:{evidence_id}:{paper_id}"
            )
            continue
        content_coverage.add(paper_id)

    if claim_type == "fact" and not pair_bound:
        blockers.append("factual_relation_not_claim_bound")
    if claim_type == "computed_relation":
        for endpoint in sorted(endpoints - endpoint_coverage):
            blockers.append(f"computed_relation_endpoint_not_evidenced:{endpoint}")
        if expected_content is None:
            blockers.append("computation_content_contract_missing")
        else:
            for endpoint in sorted(endpoints - content_coverage):
                blockers.append(f"computation_content_mismatch:{endpoint}")
    return tuple(sorted(set(blockers)))


def relation_claim_payload(
    *,
    source_id: str,
    target_id: str,
    relation: str,
    claim_type: str,
    status: str,
    score: float,
    confidence: float,
    evidence_ids: tuple[str, ...],
    discovery_method: str,
    algorithm_version: str,
    inputs: Mapping[str, Any],
    source_node_type: str,
    target_node_type: str,
    blockers: tuple[str, ...],
) -> dict[str, Any]:
    return {
        "source_id": source_id,
        "target_id": target_id,
        "relation": relation,
        "claim_type": claim_type,
        "status": status,
        "score": score,
        "confidence": confidence,
        "evidence_ids": list(evidence_ids),
        "discovery_method": discovery_method,
        "algorithm_version": algorithm_version,
        "inputs": dict(inputs),
        "inputs_sha256": content_sha256(dict(inputs)),
        "source_node_type": source_node_type,
        "target_node_type": target_node_type,
        "blockers": list(blockers),
    }


__all__ = [
    "relation_claim_payload",
    "relation_source_blockers",
]
