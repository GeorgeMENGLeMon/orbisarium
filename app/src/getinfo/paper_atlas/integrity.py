from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any, Literal, Protocol, runtime_checkable
from urllib.parse import parse_qs, unquote, urlparse

from pydantic import BaseModel, ConfigDict


PrivacyScope = Literal["public", "internal", "private", "restricted"]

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
    dossier_id: str
    privacy_scope: PrivacyScope
    kind: str
    authorized: bool
    authorization_scope: Literal["identity", "lineage", "both"]
    subject_id: str
    object_id: str
    predicate: str
    source_span: str
    direction_policy: Literal["retroactive_method_dependency"] | None = None


@runtime_checkable
class EvidenceAuthorityPort(Protocol):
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
    if receipt.authorization_scope not in {authorization_scope, "both"}:
        blockers.append(f"authorization_scope_mismatch:{evidence_id}")
    if receipt.subject_id != subject_id:
        blockers.append(f"evidence_subject_mismatch:{evidence_id}")
    if receipt.object_id != object_id:
        blockers.append(f"evidence_object_mismatch:{evidence_id}")
    if receipt.predicate != predicate:
        blockers.append(f"evidence_predicate_mismatch:{evidence_id}")
    if not receipt.source_span.strip():
        blockers.append(f"evidence_source_span_missing:{evidence_id}")
    return tuple(blockers)


__all__ = [
    "EvidenceAuthorityPort",
    "EvidenceReceipt",
    "FACTUAL_EVIDENCE_KINDS",
    "GENERATED_EVIDENCE_KINDS",
    "InMemoryEvidenceAuthority",
    "PRIVACY_RANK",
    "PrivacyScope",
    "evidence_authority",
    "normalize_external_identifier",
    "normalize_privacy_scope",
    "ordered_strings",
    "privacy_allows",
    "required_text",
    "receipt_blockers",
]
