from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from typing import Literal

from getinfo.paper_atlas.integrity import (
    RELATION_ENDPOINT_INPUT_SCHEMA,
    RELATION_PAIR_ASSERTION_SCHEMA,
    relation_endpoint_input_payload,
    relation_pair_assertion_payload,
    relation_source_payload_sha256,
)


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
                if item is not None and str(item).strip()
            }
        )
    )


def require_privacy_scope(value: object) -> str:
    scope = str(value or "").strip()
    if scope not in PRIVACY_RANK:
        raise ValueError(f"unknown privacy_scope: {scope or '<empty>'}")
    return scope


def canonical_content_sha256(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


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
    expected_content: Mapping[str, Mapping[str, object]] | None = None,
) -> tuple[str, ...]:
    if not evidence_ids:
        return ("relation_evidence_missing",)
    target_rank = PRIVACY_RANK[require_privacy_scope(privacy_scope)]
    blockers: list[str] = []
    endpoint_coverage: set[str] = set()
    content_coverage: set[str] = set()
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
        if not predicate:
            blockers.append(f"predicate_missing:{evidence_id}")
            continue
        if predicate != relation:
            blockers.append(f"predicate_mismatch:{evidence_id}")
            continue
        content = row.get("content")
        content_sha256 = str(row.get("content_sha256") or "").strip()
        if not isinstance(content, Mapping):
            blockers.append(f"content_binding_missing:{evidence_id}")
        elif not content_sha256:
            blockers.append(f"content_hash_missing:{evidence_id}")
        elif canonical_content_sha256(content) != content_sha256:
            blockers.append(f"content_hash_mismatch:{evidence_id}")
        else:
            try:
                relation_source_payload_sha256(content)
            except (TypeError, ValueError):
                blockers.append(
                    f"relation_content_schema_invalid:{evidence_id}"
                )
            else:
                if claim_type == "fact":
                    if (
                        content.get("schema")
                        != RELATION_PAIR_ASSERTION_SCHEMA
                    ):
                        blockers.append(
                            f"factual_relation_payload_invalid:{evidence_id}"
                        )
                    else:
                        pair_payload = relation_pair_assertion_payload(
                            subject_id=content.get("subject_id"),
                            object_id=content.get("object_id"),
                            predicate=content.get("predicate"),
                            observation=content.get("observation"),
                        )
                        if (
                            pair_payload["subject_id"] == source_id
                            and pair_payload["object_id"] == target_id
                            and pair_payload["predicate"] == relation
                        ):
                            pair_bound = True
                            endpoint_coverage.update(
                                (source_id, target_id)
                            )
                        else:
                            blockers.append(
                                f"claim_binding_mismatch:{evidence_id}"
                            )
                elif (
                    content.get("schema")
                    != RELATION_ENDPOINT_INPUT_SCHEMA
                ):
                    blockers.append(
                        f"computation_payload_invalid:{evidence_id}"
                    )
                else:
                    endpoint_payload = relation_endpoint_input_payload(
                        paper_id=content.get("paper_id"),
                        predicate=content.get("predicate"),
                        feature=content.get("feature"),
                        values=content.get("values"),
                    )
                    bound_paper_id = endpoint_payload["paper_id"]
                    if (
                        bound_paper_id not in {source_id, target_id}
                        or endpoint_payload["predicate"] != relation
                    ):
                        blockers.append(
                            f"computation_subject_mismatch:{evidence_id}"
                        )
                    else:
                        endpoint_coverage.add(bound_paper_id)
                        expected = (expected_content or {}).get(
                            bound_paper_id
                        )
                        if (
                            expected is not None
                            and dict(expected) == endpoint_payload
                        ):
                            content_coverage.add(bound_paper_id)
                        else:
                            blockers.append(
                                "computation_content_mismatch:"
                                f"{evidence_id}:{bound_paper_id}"
                            )
        subject = str(row.get("subject_id") or "").strip()
        obj = str(row.get("object_id") or "").strip()
        if subject and obj:
            direct = subject == source_id and obj == target_id
            reverse = symmetric and subject == target_id and obj == source_id
            if not (direct or reverse):
                blockers.append(f"claim_binding_mismatch:{evidence_id}")

    if claim_type == "fact" and not pair_bound:
        blockers.append("factual_relation_not_claim_bound")
    elif claim_type == "computed_relation":
        endpoints = {source_id, target_id}
        if endpoint_coverage != endpoints:
            blockers.append("computed_relation_endpoints_not_evidenced")
        if expected_content is None:
            blockers.append("computation_content_contract_missing")
        else:
            for endpoint in sorted(endpoints - content_coverage):
                blockers.append(f"computation_content_mismatch:{endpoint}")
    return tuple(sorted(set(blockers)))


__all__ = [
    "GENERATED_EVIDENCE_KINDS",
    "PRIVACY_RANK",
    "SUPPORTED_EVIDENCE_KINDS",
    "canonical_content_sha256",
    "evidence_index",
    "relation_evidence_blockers",
    "require_privacy_scope",
    "strings",
]
