from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections.abc import Iterable, Mapping
from typing import Any, Literal, Protocol, runtime_checkable
from urllib.parse import parse_qs, unquote, urlparse

from pydantic import BaseModel, ConfigDict, Field


PrivacyScope = Literal["public", "internal", "private", "restricted"]
EvidenceReceiptType = Literal[
    "source",
    "governed_transform",
    "generic_derived",
]

PRIVACY_RANK: dict[str, int] = {
    "public": 0,
    "internal": 1,
    "private": 2,
    "restricted": 3,
}

GENERATED_EVIDENCE_KINDS = frozenset(
    {
        "generated",
        "generated_asset",
        "explanatory_asset",
        "generated_image",
        "model_prose",
    }
)

FACTUAL_EVIDENCE_KINDS = frozenset(
    {
        "author_statement",
        "citation_record",
        "code_repository",
        "document_chunk",
        "paper_record",
        "source_document",
    }
)

_MODERN_ARXIV_PATTERN = re.compile(
    r"(?i)^(?P<base>\d{4}\.\d{4,5})(?P<version>v\d+)?$"
)
_LEGACY_ARXIV_PATTERN = re.compile(
    r"(?i)^(?P<base>[a-z][a-z0-9.-]+/\d{7})(?P<version>v\d+)?$"
)
_TRAILING_CITATION_PUNCTUATION = " \t\r\n.,;:)]}"


def canonical_json(value: object) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def content_sha256(value: object) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def hmac_sha256(signing_key: bytes, value: object) -> str:
    if not signing_key:
        raise ValueError("signing_key is required")
    return hmac.new(
        signing_key,
        canonical_json(value).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def normalize_privacy_scope(value: object) -> str:
    scope = str(value or "").strip().casefold()
    if scope not in PRIVACY_RANK:
        raise ValueError(f"unknown privacy scope: {value!r}")
    return scope


def privacy_allows(evidence_scope: str, target_scope: str) -> bool:
    return PRIVACY_RANK[evidence_scope] <= PRIVACY_RANK[target_scope]


def required_text(value: object, name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{name} is required")
    return normalized


LINEAGE_SOURCE_ASSERTION_SCHEMA = "paper-lineage-source-assertion.v1"
LINEAGE_SOURCE_RELATIONS = frozenset(
    {
        "author_stated_follow_up",
        "cites",
        "extends",
        "method_dependency",
        "replicates",
    }
)
LINEAGE_SOURCE_DIRECTION_POLICIES = frozenset(
    {
        "author_statement",
        "chronology",
        "citation_direction",
        "method_dependency",
    }
)


def lineage_source_assertion_payload(
    *,
    subject_id: object,
    object_id: object,
    predicate: object,
    direction_policy: object,
    observation: object,
) -> dict[str, str]:
    normalized_predicate = required_text(predicate, "predicate")
    normalized_direction = required_text(
        direction_policy,
        "direction_policy",
    )
    if normalized_predicate not in LINEAGE_SOURCE_RELATIONS:
        raise ValueError(
            f"unsupported lineage source predicate: {normalized_predicate}"
        )
    if normalized_direction not in LINEAGE_SOURCE_DIRECTION_POLICIES:
        raise ValueError(
            "unsupported lineage source direction policy: "
            f"{normalized_direction}"
        )
    permitted_directions = {
        "author_stated_follow_up": {"author_statement", "chronology"},
        "cites": {"citation_direction"},
        "extends": {"author_statement", "chronology"},
        "method_dependency": {"author_statement", "method_dependency"},
        "replicates": {"author_statement", "chronology"},
    }
    if normalized_direction not in permitted_directions[normalized_predicate]:
        raise ValueError(
            "lineage source direction policy does not match predicate"
        )
    return {
        "schema": LINEAGE_SOURCE_ASSERTION_SCHEMA,
        "subject_id": required_text(subject_id, "subject_id"),
        "object_id": required_text(object_id, "object_id"),
        "predicate": normalized_predicate,
        "direction_policy": normalized_direction,
        "observation": required_text(observation, "observation"),
    }


def lineage_source_assertion_sha256(
    payload: Mapping[str, Any],
) -> str:
    if set(payload) != {
        "schema",
        "subject_id",
        "object_id",
        "predicate",
        "direction_policy",
        "observation",
    }:
        raise ValueError("lineage source assertion has an invalid schema")
    if payload.get("schema") != LINEAGE_SOURCE_ASSERTION_SCHEMA:
        raise ValueError("lineage source assertion schema is unsupported")
    canonical_payload = lineage_source_assertion_payload(
        subject_id=payload.get("subject_id"),
        object_id=payload.get("object_id"),
        predicate=payload.get("predicate"),
        direction_policy=payload.get("direction_policy"),
        observation=payload.get("observation"),
    )
    if dict(payload) != canonical_payload:
        raise ValueError("lineage source assertion is not canonical")
    return content_sha256(canonical_payload)


RELATION_PAIR_ASSERTION_SCHEMA = "paper-relation-pair-assertion.v1"
RELATION_ENDPOINT_INPUT_SCHEMA = "paper-relation-endpoint-input.v1"


def relation_pair_assertion_payload(
    *,
    subject_id: object,
    object_id: object,
    predicate: object,
    observation: object,
) -> dict[str, str]:
    return {
        "schema": RELATION_PAIR_ASSERTION_SCHEMA,
        "subject_id": required_text(subject_id, "subject_id"),
        "object_id": required_text(object_id, "object_id"),
        "predicate": required_text(predicate, "predicate"),
        "observation": required_text(observation, "observation"),
    }


def relation_endpoint_input_payload(
    *,
    paper_id: object,
    predicate: object,
    feature: object,
    values: object,
) -> dict[str, Any]:
    if (
        not isinstance(values, list)
        or not values
        or any(value is None for value in values)
    ):
        raise ValueError(
            "relation endpoint input values must be a non-empty list"
        )
    canonical_values = json.loads(canonical_json(values))
    return {
        "schema": RELATION_ENDPOINT_INPUT_SCHEMA,
        "paper_id": required_text(paper_id, "paper_id"),
        "predicate": required_text(predicate, "predicate"),
        "feature": required_text(feature, "feature"),
        "values": canonical_values,
    }


def relation_source_payload_sha256(
    payload: Mapping[str, Any],
) -> str:
    schema = payload.get("schema")
    if schema == RELATION_PAIR_ASSERTION_SCHEMA:
        if set(payload) != {
            "schema",
            "subject_id",
            "object_id",
            "predicate",
            "observation",
        }:
            raise ValueError("relation pair assertion has an invalid schema")
        canonical_payload: dict[str, Any] = (
            relation_pair_assertion_payload(
                subject_id=payload.get("subject_id"),
                object_id=payload.get("object_id"),
                predicate=payload.get("predicate"),
                observation=payload.get("observation"),
            )
        )
    elif schema == RELATION_ENDPOINT_INPUT_SCHEMA:
        if set(payload) != {
            "schema",
            "paper_id",
            "predicate",
            "feature",
            "values",
        }:
            raise ValueError("relation endpoint input has an invalid schema")
        canonical_payload = relation_endpoint_input_payload(
            paper_id=payload.get("paper_id"),
            predicate=payload.get("predicate"),
            feature=payload.get("feature"),
            values=payload.get("values"),
        )
    else:
        raise ValueError("relation source assertion schema is unsupported")
    if dict(payload) != canonical_payload:
        raise ValueError("relation source assertion is not canonical")
    return content_sha256(canonical_payload)


def ordered_strings(value: object) -> tuple[str, ...]:
    if isinstance(value, (str, bytes)):
        values = (value,)
    elif isinstance(value, Iterable):
        values = tuple(value)
    else:
        values = ()
    return tuple(
        dict.fromkeys(
            str(item).strip()
            for item in values
            if str(item).strip()
        )
    )


def normalize_external_identifier(
    kind: str,
    value: object,
) -> tuple[str, str | None]:
    normalized_kind = str(kind or "").strip().casefold()
    raw = str(value or "").strip()
    if not raw:
        raise ValueError(f"{normalized_kind or 'external'} id is required")

    if normalized_kind == "doi":
        parsed = urlparse(raw)
        if parsed.scheme and parsed.netloc:
            raw = unquote(parsed.path.lstrip("/"))
        raw = re.sub(r"(?i)^doi:\s*", "", raw)
        normalized = raw.split("?", 1)[0].split("#", 1)[0]
        normalized = normalized.rstrip(_TRAILING_CITATION_PUNCTUATION).casefold()
        if not normalized.startswith("10.") or "/" not in normalized:
            raise ValueError(f"invalid DOI identifier: {value}")
        return normalized, None

    if normalized_kind == "arxiv":
        parsed = urlparse(raw)
        if parsed.scheme and parsed.netloc:
            path = parsed.path
            path = re.sub(r"(?i)^/(?:abs|pdf)/", "", path)
            raw = path
        raw = re.sub(r"(?i)^arxiv:\s*", "", raw)
        raw = raw.split("?", 1)[0].split("#", 1)[0]
        raw = re.sub(r"(?i)\.pdf$", "", raw).strip("/")
        match = _MODERN_ARXIV_PATTERN.fullmatch(raw)
        if match is None:
            match = _LEGACY_ARXIV_PATTERN.fullmatch(raw)
        if match is None:
            raise ValueError(f"invalid arXiv identifier: {value}")
        base = match.group("base").casefold()
        version = match.group("version")
        return base, base + version.casefold() if version else None

    if normalized_kind == "openreview":
        parsed = urlparse(raw)
        if parsed.scheme and parsed.netloc:
            query_id = parse_qs(parsed.query).get("id", ())
            if query_id:
                raw = query_id[0]
            else:
                raw = parsed.path.rstrip("/").rsplit("/", 1)[-1]
        raw = raw.split("?", 1)[0].split("#", 1)[0]
        raw = raw.rstrip(_TRAILING_CITATION_PUNCTUATION)
        if not raw:
            raise ValueError(f"invalid OpenReview identifier: {value}")
        return raw, None

    if normalized_kind == "openalex":
        parsed = urlparse(raw)
        if parsed.scheme and parsed.netloc:
            raw = parsed.path.rstrip("/").rsplit("/", 1)[-1]
        raw = raw.split("?", 1)[0].split("#", 1)[0]
        normalized = raw.rstrip(_TRAILING_CITATION_PUNCTUATION).upper()
        if not re.fullmatch(r"[A-Z]\d+", normalized):
            raise ValueError(f"invalid OpenAlex identifier: {value}")
        return normalized, None

    return raw, None


class EvidenceReceipt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="allow")

    id: str
    receipt_type: EvidenceReceiptType = "generic_derived"
    transform_id: str | None = None
    issuer_id: str = ""
    issued_at: str = ""
    dossier_id: str
    privacy_scope: PrivacyScope
    kind: str
    authorized: bool
    authorization_scope: str
    purpose: str = ""
    subject_id: str
    object_id: str
    predicate: str
    source_span: str
    extraction_id: str | None = None
    source_evidence_id: str | None = None
    source_document_id: str | None = None
    document_chunk_id: str | None = None
    source_chunk_version_id: str | None = None
    source_content_sha256: str | None = None
    transform_receipt_sha256: str | None = None
    input_receipt_ids: tuple[str, ...] = ()
    claim_payload: Mapping[str, Any] = Field(default_factory=dict)
    claim_payload_sha256: str | None = None
    claim_sha256: str | None = None
    receipt_sha256: str | None = None
    signature_sha256: str | None = None
    canonical_source_id: str | None = None
    canonical_work_id: str | None = None
    direction_policy: Literal["retroactive_method_dependency"] | None = None


@runtime_checkable
class EvidenceAuthorityPort(Protocol):
    issuer_id: str
    repository_backed: bool

    def get_receipt(self, evidence_id: str) -> EvidenceReceipt | None: ...


class InMemoryEvidenceAuthority:
    def __init__(self, receipts: Iterable[Mapping[str, Any]]) -> None:
        indexed: dict[str, EvidenceReceipt] = {}
        for raw in receipts:
            receipt = EvidenceReceipt.model_validate(raw)
            evidence_id = receipt.id.strip()
            if not evidence_id:
                raise ValueError("evidence id is required")
            if evidence_id in indexed:
                raise ValueError(f"duplicate evidence id: {evidence_id}")
            indexed[evidence_id] = receipt.model_copy(update={"id": evidence_id})
        self._receipts = indexed
        self.issuer_id = "in-memory-fixture"
        self.repository_backed = False

    def get_receipt(self, evidence_id: str) -> EvidenceReceipt | None:
        return self._receipts.get(evidence_id)


def evidence_authority(
    value: EvidenceAuthorityPort | Iterable[Mapping[str, Any]] | None,
) -> EvidenceAuthorityPort:
    if value is None:
        return InMemoryEvidenceAuthority(())
    if isinstance(value, EvidenceAuthorityPort):
        return value
    return InMemoryEvidenceAuthority(value)


def receipt_blockers(
    receipt: EvidenceReceipt | None,
    *,
    evidence_id: str,
    dossier_id: str,
    privacy_scope: str,
    authorization_scope: Literal["identity", "lineage"],
    subject_id: str,
    object_id: str,
    predicate: str,
    claim_sha256: str,
) -> tuple[str, ...]:
    if receipt is None:
        return (f"missing_evidence:{evidence_id}",)
    blockers: list[str] = []
    if receipt.dossier_id != dossier_id:
        blockers.append(f"cross_dossier_evidence:{evidence_id}")
    if not privacy_allows(receipt.privacy_scope, privacy_scope):
        blockers.append(f"privacy_incompatible_evidence:{evidence_id}")
    kind = receipt.kind.strip().casefold()
    if kind in GENERATED_EVIDENCE_KINDS:
        blockers.append(f"generated_evidence:{evidence_id}")
    elif kind not in FACTUAL_EVIDENCE_KINDS:
        blockers.append(f"unverified_evidence_kind:{evidence_id}")
    if not receipt.authorized:
        blockers.append(f"unauthorized_evidence:{evidence_id}")
    if (
        receipt.receipt_type != "source"
        or receipt.extraction_id is None
    ):
        blockers.append(f"source_receipt_required:{evidence_id}")
    if receipt.authorization_scope not in {authorization_scope, "both"}:
        blockers.append(f"authorization_scope_mismatch:{evidence_id}")
    if receipt.subject_id != subject_id:
        blockers.append(f"evidence_subject_mismatch:{evidence_id}")
    if receipt.object_id != object_id:
        blockers.append(f"evidence_object_mismatch:{evidence_id}")
    if receipt.predicate != predicate:
        blockers.append(f"evidence_predicate_mismatch:{evidence_id}")
    bound_claim_sha256 = (
        receipt.claim_payload_sha256
        if receipt.claim_payload_sha256
        else receipt.claim_sha256
    )
    if not bound_claim_sha256 or not re.fullmatch(
        r"[a-f0-9]{64}",
        bound_claim_sha256,
    ):
        blockers.append(f"evidence_claim_hash_invalid:{evidence_id}")
    elif not hmac.compare_digest(bound_claim_sha256, claim_sha256):
        blockers.append(f"evidence_claim_mismatch:{evidence_id}")
    if not receipt.source_span.strip():
        blockers.append(f"evidence_source_span_missing:{evidence_id}")
    return tuple(blockers)


__all__ = [
    "EvidenceAuthorityPort",
    "EvidenceReceipt",
    "EvidenceReceiptType",
    "FACTUAL_EVIDENCE_KINDS",
    "GENERATED_EVIDENCE_KINDS",
    "InMemoryEvidenceAuthority",
    "LINEAGE_SOURCE_ASSERTION_SCHEMA",
    "LINEAGE_SOURCE_DIRECTION_POLICIES",
    "LINEAGE_SOURCE_RELATIONS",
    "PRIVACY_RANK",
    "PrivacyScope",
    "RELATION_ENDPOINT_INPUT_SCHEMA",
    "RELATION_PAIR_ASSERTION_SCHEMA",
    "canonical_json",
    "content_sha256",
    "evidence_authority",
    "hmac_sha256",
    "lineage_source_assertion_payload",
    "lineage_source_assertion_sha256",
    "normalize_external_identifier",
    "normalize_privacy_scope",
    "ordered_strings",
    "privacy_allows",
    "relation_endpoint_input_payload",
    "relation_pair_assertion_payload",
    "relation_source_payload_sha256",
    "required_text",
    "receipt_blockers",
]
