from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Mapping
from urllib.parse import urlsplit

from getinfo.sources.identity import canonicalize_url


_ARXIV_RE = re.compile(r"(?:arxiv:|/abs/|/pdf/)(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
_DOI_RE = re.compile(r"(?:doi\.org/|doi:)?(10\.\d{4,9}/[-._;()/:A-Z0-9]+)", re.I)
_NON_INDEPENDENT_PROVENANCE = {
    "deterministic_fallback",
    "fallback",
    "generated_synthesis",
    "query_stub",
    "task_seed_only",
}
_VERIFIED_IDENTITY_AUTHORITIES = {
    "direct_capture_receipt",
    "source_universe",
    "operator_verified",
    "provider_api_verified",
    "provider_exact_fulltext",
}
_SOURCE_FAMILY_BUCKETS = {
    "paper": "paper",
    "paper_index": "paper",
    "preprint": "paper",
    "code": "code_repository",
    "github": "code_repository",
    "github_repo": "code_repository",
    "code_repository": "code_repository",
    "official": "official_primary",
    "official_blog": "official_primary",
    "official_docs": "official_primary",
    "official_research_blog": "official_primary",
    "research_page": "official_primary",
    "university_lab_news": "official_primary",
}


def _required(value: str, name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{name} is required")
    return normalized


def _unique(values: object) -> tuple[str, ...]:
    if not isinstance(values, (list, tuple, set, frozenset)):
        values = () if values in (None, "") else (values,)
    return tuple(sorted({str(value).strip() for value in values if str(value).strip()}))


def _plain(value: object) -> object:
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    return value


def _freeze(value: object) -> object:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return MappingProxyType({str(key): _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    raise ValueError("raw source metadata must be JSON-compatible")


def _digest(value: object) -> str:
    payload = json.dumps(_plain(value), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _normalize_proposition(value: str) -> str:
    text = re.sub(r"\s+", " ", _required(value, "normalized_proposition")).strip()
    return text


def _non_independent_provenance(value: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]+", "_", str(value or "").lower()).strip("_")
    parts = set(normalized.split("_"))
    return (
        normalized in _NON_INDEPENDENT_PROVENANCE
        or "seed" in parts
        or "fallback" in parts
        or "generated" in parts
        or normalized == "query_stub"
        or {"query", "stub"} <= parts
    )


def _identity_verification(
    result: Mapping[str, object], raw: Mapping[str, object]
) -> Mapping[str, object]:
    candidate = result.get("identity_verification")
    if not isinstance(candidate, Mapping):
        candidate = raw.get("identity_verification")
    return candidate if isinstance(candidate, Mapping) else {}


def _verification_authority_is_trusted(
    authority: str | None,
    *,
    canonical_url: str,
    result: Mapping[str, object],
    raw: Mapping[str, object],
    verification: Mapping[str, object],
) -> bool:
    if authority not in _VERIFIED_IDENTITY_AUTHORITIES:
        return False
    if authority != "provider_exact_fulltext":
        return True

    parsed = urlsplit(canonical_url)
    if (parsed.hostname or "").lower() != "arxiv.org":
        return False
    path_match = re.fullmatch(
        r"/(?:html|pdf)/(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?/?",
        parsed.path,
        flags=re.I,
    )
    declared_match = _ARXIV_RE.search(
        "arxiv:" + str(raw.get("arxiv_id") or raw.get("arxiv") or "")
    )
    return bool(
        path_match
        and declared_match
        and path_match.group(1).lower() == declared_match.group(1).lower()
        and str(result.get("provider") or "") == "direct_source_fetch"
        and str(verification.get("source_family") or "") == "paper_fulltext"
    )


def _source_family_bucket(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", str(value or "").lower()).strip("_")
    return _SOURCE_FAMILY_BUCKETS.get(normalized, normalized or "unknown")


def _identifier(raw: Mapping[str, object], canonical_url: str) -> tuple[str | None, str | None, str | None]:
    raw_arxiv = str(raw.get("arxiv_id") or raw.get("arxiv") or "").strip()
    arxiv_match = _ARXIV_RE.search(f"arxiv:{raw_arxiv}") if raw_arxiv else _ARXIV_RE.search(canonical_url)
    arxiv_id = arxiv_match.group(1).lower() if arxiv_match else None

    raw_doi = str(raw.get("doi") or "").strip()
    doi_match = _DOI_RE.search(raw_doi or canonical_url)
    doi = doi_match.group(1).lower().rstrip(".") if doi_match else None

    upstream = str(
        raw.get("upstream_full_name")
        or raw.get("upstream_repository")
        or raw.get("canonical_repository")
        or ""
    ).strip().lower()
    if not upstream and "github.com" in canonical_url:
        parts = [part for part in urlsplit(canonical_url).path.split("/") if part]
        if len(parts) >= 2:
            upstream = "/".join(parts[:2]).removesuffix(".git").lower()
    return arxiv_id, doi, upstream or None


def _origin_url(raw: Mapping[str, object], fallback: str) -> str:
    for key in (
        "origin_url",
        "original_url",
        "canonical_url",
        "source_canonical_url",
        "article_url",
    ):
        candidate = str(raw.get(key) or "").strip()
        if candidate:
            return canonicalize_url(candidate)
    return fallback


@dataclass(frozen=True)
class CanonicalSourceIdentity:
    source_id: str
    canonical_url: str
    document_id: str | None
    publisher_host: str
    source_family: str
    independence_group: str
    provenance_kind: str
    privacy_scope: str
    capture_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    alias_urls: tuple[str, ...] = ()
    content_hash: str | None = None
    raw: Mapping[str, object] = MappingProxyType({})
    independence_verified: bool = False
    source_family_verified: bool = False
    verification_authority: str | None = None

    def __post_init__(self) -> None:
        for value, name in (
            (self.source_id, "source_id"),
            (self.publisher_host, "publisher_host"),
            (self.source_family, "source_family"),
            (self.independence_group, "independence_group"),
            (self.provenance_kind, "provenance_kind"),
            (self.privacy_scope, "privacy_scope"),
        ):
            _required(value, name)
        canonical = canonicalize_url(self.canonical_url) if self.canonical_url else ""
        if not canonical and not str(self.document_id or "").strip():
            raise ValueError("canonical source identity requires a URL or document ID")
        evidence_ids = _unique(self.evidence_ids)
        if not evidence_ids:
            raise ValueError("canonical source identity requires evidence_ids")
        object.__setattr__(self, "canonical_url", canonical)
        object.__setattr__(self, "capture_ids", _unique(self.capture_ids))
        object.__setattr__(self, "evidence_ids", evidence_ids)
        object.__setattr__(
            self,
            "alias_urls",
            tuple(sorted({canonicalize_url(url) for url in self.alias_urls if str(url).strip()})),
        )
        object.__setattr__(self, "raw", _freeze(self.raw))
        authority = str(self.verification_authority or "").strip() or None
        if self.independence_verified and authority not in _VERIFIED_IDENTITY_AUTHORITIES:
            raise ValueError("verified independence requires a trusted verification authority")
        if self.source_family_verified and not self.independence_verified:
            raise ValueError("verified source family requires verified independence")
        object.__setattr__(self, "verification_authority", authority)

    @property
    def counts_as_independent(self) -> bool:
        return self.independence_verified and not _non_independent_provenance(
            self.provenance_kind
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "source_id": self.source_id,
            "canonical_url": self.canonical_url,
            "document_id": self.document_id,
            "publisher_host": self.publisher_host,
            "source_family": self.source_family,
            "independence_group": self.independence_group,
            "provenance_kind": self.provenance_kind,
            "privacy_scope": self.privacy_scope,
            "capture_ids": list(self.capture_ids),
            "evidence_ids": list(self.evidence_ids),
            "alias_urls": list(self.alias_urls),
            "content_hash": self.content_hash,
            "raw": _plain(self.raw),
            "independence_verified": self.independence_verified,
            "source_family_verified": self.source_family_verified,
            "verification_authority": self.verification_authority,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> "CanonicalSourceIdentity":
        return cls(
            source_id=str(value["source_id"]),
            canonical_url=str(value.get("canonical_url") or ""),
            document_id=str(value["document_id"]) if value.get("document_id") else None,
            publisher_host=str(value["publisher_host"]),
            source_family=str(value["source_family"]),
            independence_group=str(value["independence_group"]),
            provenance_kind=str(value["provenance_kind"]),
            privacy_scope=str(value["privacy_scope"]),
            capture_ids=_unique(value.get("capture_ids")),
            evidence_ids=_unique(value.get("evidence_ids")),
            alias_urls=_unique(value.get("alias_urls")),
            content_hash=str(value["content_hash"]) if value.get("content_hash") else None,
            raw=value.get("raw") if isinstance(value.get("raw"), Mapping) else {},
            independence_verified=bool(value.get("independence_verified")),
            source_family_verified=bool(value.get("source_family_verified")),
            verification_authority=(
                str(value["verification_authority"])
                if value.get("verification_authority")
                else None
            ),
        )


def canonical_source_identity(
    result: Mapping[str, object],
    *,
    alias_groups: Mapping[str, str] | None = None,
) -> CanonicalSourceIdentity:
    raw = result.get("raw") if isinstance(result.get("raw"), Mapping) else {}
    url = str(result.get("canonical_url") or result.get("url") or "").strip()
    document_id = str(
        result.get("document_id") or raw.get("document_id") or raw.get("publication_id") or ""
    ).strip() or None
    canonical_url = canonicalize_url(url) if url else ""
    origin_url = _origin_url(raw, canonical_url)
    arxiv_id, doi, upstream = _identifier(raw, origin_url or canonical_url)
    content_hash = str(
        result.get("content_hash") or raw.get("content_hash") or raw.get("content_sha256") or ""
    ).strip() or None
    verification = _identity_verification(result, raw)
    verification_authority = str(verification.get("authority") or "").strip() or None
    independence_verified = bool(verification.get("verified")) and (
        _verification_authority_is_trusted(
            verification_authority,
            canonical_url=canonical_url,
            result=result,
            raw=raw,
            verification=verification,
        )
    )
    source_family_verified = independence_verified and bool(
        verification.get("source_family_verified")
    )
    explicit_group = str(
        verification.get("independence_group")
        or result.get("independence_group")
        or raw.get("independence_group")
        or ""
    ).strip()
    alias_map = {canonicalize_url(key): value for key, value in (alias_groups or {}).items()}
    if explicit_group:
        independence_group = explicit_group
    elif origin_url in alias_map:
        independence_group = str(alias_map[origin_url])
    elif arxiv_id:
        independence_group = f"paper:arxiv:{arxiv_id}"
    elif doi:
        independence_group = f"paper:doi:{doi}"
    elif upstream:
        independence_group = f"repo:github:{upstream}"
    elif origin_url:
        independence_group = f"url:{origin_url}"
    elif content_hash:
        independence_group = f"content:{content_hash.lower()}"
    elif document_id:
        independence_group = f"document:{document_id.lower()}"
    else:
        raise ValueError("source result does not contain a canonical identity")

    publisher_url = origin_url or canonical_url
    host = urlsplit(publisher_url).hostname or str(result.get("publisher") or "local")
    evidence_id = str(result.get("evidence_id") or raw.get("evidence_id") or "").strip()
    evidence_ids = _unique(result.get("evidence_ids") or raw.get("evidence_ids") or (evidence_id,))
    if not evidence_ids:
        evidence_ids = ("evidence_" + _digest((independence_group, canonical_url))[:20],)
    capture_ids = _unique(result.get("capture_ids") or raw.get("capture_ids") or ())
    source_family = str(
        verification.get("source_family")
        or result.get("source_family")
        or result.get("source_type")
        or "web_document"
    ).strip()
    provenance_kind = str(
        result.get("provenance_kind") or result.get("provider") or raw.get("provider") or "unknown"
    ).strip()
    privacy_scope = str(result.get("privacy_scope") or raw.get("privacy_scope") or "public").strip()
    aliases = _unique(
        [canonical_url, origin_url, *list(result.get("alias_urls") or ()), *list(raw.get("alias_urls") or ())]
    )
    source_id = str(result.get("source_id") or "").strip() or "source_" + _digest(
        (independence_group, canonical_url, evidence_ids)
    )[:20]
    return CanonicalSourceIdentity(
        source_id=source_id,
        canonical_url=canonical_url,
        document_id=document_id,
        publisher_host=host.lower(),
        source_family=source_family,
        independence_group=independence_group,
        provenance_kind=provenance_kind,
        privacy_scope=privacy_scope,
        capture_ids=capture_ids,
        evidence_ids=evidence_ids,
        alias_urls=aliases,
        content_hash=content_hash,
        raw=raw,
        independence_verified=independence_verified,
        source_family_verified=source_family_verified,
        verification_authority=verification_authority,
    )


@dataclass(frozen=True)
class EvidenceClaim:
    claim_id: str
    normalized_proposition: str
    claim_type: str
    supporting_evidence_ids: tuple[str, ...]
    contradicting_evidence_ids: tuple[str, ...]
    confidence: float
    unresolved_gaps: tuple[str, ...]
    bounded_scope: str | None = None
    checked_source_urls: tuple[str, ...] = ()
    bounded_gap_ids: tuple[str, ...] = ()
    exhaustive_within_scope: bool = False

    def __post_init__(self) -> None:
        _required(self.claim_id, "claim_id")
        _required(self.claim_type, "claim_type")
        if not 0 <= self.confidence <= 1:
            raise ValueError("claim confidence must be between 0 and 1")
        supporting = _unique(self.supporting_evidence_ids)
        if not supporting:
            raise ValueError("evidence claim requires supporting evidence")
        object.__setattr__(self, "normalized_proposition", _normalize_proposition(self.normalized_proposition))
        object.__setattr__(self, "supporting_evidence_ids", supporting)
        object.__setattr__(self, "contradicting_evidence_ids", _unique(self.contradicting_evidence_ids))
        object.__setattr__(self, "unresolved_gaps", _unique(self.unresolved_gaps))
        scope = str(self.bounded_scope or "").strip() or None
        checked_urls = tuple(
            sorted(
                {
                    canonicalize_url(url)
                    for url in self.checked_source_urls
                    if str(url).strip()
                }
            )
        )
        bounded_gap_ids = _unique(self.bounded_gap_ids)
        if self.claim_type == "bounded_negative_finding":
            if not scope:
                raise ValueError("bounded negative finding requires a bounded scope")
            if not checked_urls:
                raise ValueError("bounded negative finding requires checked source URLs")
            if not bounded_gap_ids:
                raise ValueError("bounded negative finding requires bounded gap IDs")
            if not self.exhaustive_within_scope:
                raise ValueError(
                    "bounded negative finding must be exhaustive within its declared scope"
                )
        elif scope or checked_urls or bounded_gap_ids or self.exhaustive_within_scope:
            raise ValueError("bounded-negative metadata requires bounded_negative_finding type")
        object.__setattr__(self, "bounded_scope", scope)
        object.__setattr__(self, "checked_source_urls", checked_urls)
        object.__setattr__(self, "bounded_gap_ids", bounded_gap_ids)

    @property
    def supported(self) -> bool:
        return (
            bool(self.supporting_evidence_ids)
            and not self.unresolved_gaps
            and not self.contradicting_evidence_ids
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "claim_id": self.claim_id,
            "normalized_proposition": self.normalized_proposition,
            "claim_type": self.claim_type,
            "supporting_evidence_ids": list(self.supporting_evidence_ids),
            "contradicting_evidence_ids": list(self.contradicting_evidence_ids),
            "confidence": self.confidence,
            "unresolved_gaps": list(self.unresolved_gaps),
            "bounded_scope": self.bounded_scope,
            "checked_source_urls": list(self.checked_source_urls),
            "bounded_gap_ids": list(self.bounded_gap_ids),
            "exhaustive_within_scope": self.exhaustive_within_scope,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> "EvidenceClaim":
        return cls(
            claim_id=str(value["claim_id"]),
            normalized_proposition=str(value["normalized_proposition"]),
            claim_type=str(value["claim_type"]),
            supporting_evidence_ids=_unique(value.get("supporting_evidence_ids")),
            contradicting_evidence_ids=_unique(value.get("contradicting_evidence_ids")),
            confidence=float(value["confidence"]),
            unresolved_gaps=_unique(value.get("unresolved_gaps")),
            bounded_scope=(
                str(value["bounded_scope"]) if value.get("bounded_scope") else None
            ),
            checked_source_urls=_unique(value.get("checked_source_urls")),
            bounded_gap_ids=_unique(value.get("bounded_gap_ids")),
            exhaustive_within_scope=bool(value.get("exhaustive_within_scope")),
        )


@dataclass(frozen=True)
class EvidenceContradiction:
    contradiction_id: str
    proposition: str
    severity: str
    evidence_ids: tuple[str, ...]
    resolved: bool = False

    def __post_init__(self) -> None:
        _required(self.contradiction_id, "contradiction_id")
        _required(self.proposition, "proposition")
        if self.severity not in {"low", "medium", "high", "critical"}:
            raise ValueError("contradiction severity is invalid")
        evidence_ids = _unique(self.evidence_ids)
        if not evidence_ids:
            raise ValueError("contradiction requires evidence_ids")
        object.__setattr__(self, "evidence_ids", evidence_ids)

    def to_dict(self) -> dict[str, object]:
        return {
            "contradiction_id": self.contradiction_id,
            "proposition": self.proposition,
            "severity": self.severity,
            "evidence_ids": list(self.evidence_ids),
            "resolved": self.resolved,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> "EvidenceContradiction":
        return cls(
            contradiction_id=str(value["contradiction_id"]),
            proposition=str(value["proposition"]),
            severity=str(value["severity"]),
            evidence_ids=_unique(value.get("evidence_ids")),
            resolved=bool(value.get("resolved")),
        )


@dataclass(frozen=True)
class EvidenceSet:
    sources: tuple[CanonicalSourceIdentity, ...]
    claims: tuple[EvidenceClaim, ...]
    contradictions: tuple[EvidenceContradiction, ...]
    critical_gaps: tuple[str, ...]
    blackboard_anchor: str
    context_anchor: str

    def __post_init__(self) -> None:
        _required(self.blackboard_anchor, "blackboard_anchor")
        _required(self.context_anchor, "context_anchor")
        sources = tuple(self.sources)
        claims = tuple(self.claims)
        contradictions = tuple(self.contradictions)
        if any(not isinstance(item, CanonicalSourceIdentity) for item in sources):
            raise TypeError("evidence sources must be canonical identities")
        if any(not isinstance(item, EvidenceClaim) for item in claims):
            raise TypeError("evidence claims must be typed")
        if any(not isinstance(item, EvidenceContradiction) for item in contradictions):
            raise TypeError("evidence contradictions must be typed")
        grounded_ids = {evidence_id for source in sources for evidence_id in source.evidence_ids}
        referenced_ids = {
            evidence_id
            for claim in claims
            for evidence_id in (*claim.supporting_evidence_ids, *claim.contradicting_evidence_ids)
        } | {
            evidence_id
            for contradiction in contradictions
            for evidence_id in contradiction.evidence_ids
        }
        missing = sorted(referenced_ids - grounded_ids)
        if missing:
            raise ValueError("claims or contradictions reference ungrounded evidence: " + ",".join(missing))
        object.__setattr__(self, "sources", sources)
        object.__setattr__(self, "claims", claims)
        object.__setattr__(self, "contradictions", contradictions)
        object.__setattr__(self, "critical_gaps", _unique(self.critical_gaps))

    @property
    def evidence_ids(self) -> tuple[str, ...]:
        return _unique([evidence_id for source in self.sources for evidence_id in source.evidence_ids])

    @property
    def independent_source_groups(self) -> tuple[str, ...]:
        return tuple(
            sorted(
                {
                    source.independence_group
                    for source in self.sources
                    if source.counts_as_independent
                }
            )
        )

    @property
    def independent_source_count(self) -> int:
        return len(self.independent_source_groups)

    @property
    def verified_source_families(self) -> tuple[str, ...]:
        return tuple(
            sorted(
                {
                    _source_family_bucket(source.source_family)
                    for source in self.sources
                    if source.counts_as_independent and source.source_family_verified
                }
            )
        )

    @property
    def verified_source_family_count(self) -> int:
        return len(self.verified_source_families)

    @property
    def supported_claim_ids(self) -> tuple[str, ...]:
        return tuple(sorted(claim.claim_id for claim in self.claims if claim.supported))

    @property
    def unresolved_contradiction_ids(self) -> tuple[str, ...]:
        return tuple(sorted(item.contradiction_id for item in self.contradictions if not item.resolved))

    @property
    def has_unresolved_high_contradiction(self) -> bool:
        return any(
            not item.resolved and item.severity in {"high", "critical"}
            for item in self.contradictions
        )

    @property
    def anchor_sha256(self) -> str:
        return _digest(self.to_dict())

    def to_dict(self) -> dict[str, object]:
        return {
            "sources": [source.to_dict() for source in self.sources],
            "claims": [claim.to_dict() for claim in self.claims],
            "contradictions": [item.to_dict() for item in self.contradictions],
            "critical_gaps": list(self.critical_gaps),
            "blackboard_anchor": self.blackboard_anchor,
            "context_anchor": self.context_anchor,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> "EvidenceSet":
        return cls(
            sources=tuple(
                CanonicalSourceIdentity.from_dict(item)
                for item in value.get("sources", ())
                if isinstance(item, Mapping)
            ),
            claims=tuple(
                EvidenceClaim.from_dict(item)
                for item in value.get("claims", ())
                if isinstance(item, Mapping)
            ),
            contradictions=tuple(
                EvidenceContradiction.from_dict(item)
                for item in value.get("contradictions", ())
                if isinstance(item, Mapping)
            ),
            critical_gaps=_unique(value.get("critical_gaps")),
            blackboard_anchor=str(value["blackboard_anchor"]),
            context_anchor=str(value["context_anchor"]),
        )


@dataclass(frozen=True)
class EvidenceGain:
    new_independent_source_groups: tuple[str, ...] = ()
    new_verified_source_families: tuple[str, ...] = ()
    new_supported_claim_ids: tuple[str, ...] = ()
    resolved_critical_gaps: tuple[str, ...] = ()
    new_contradiction_ids: tuple[str, ...] = ()
    duplicate_or_repeated_evidence_count: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "new_independent_source_groups", _unique(self.new_independent_source_groups))
        object.__setattr__(self, "new_verified_source_families", _unique(self.new_verified_source_families))
        object.__setattr__(self, "new_supported_claim_ids", _unique(self.new_supported_claim_ids))
        object.__setattr__(self, "resolved_critical_gaps", _unique(self.resolved_critical_gaps))
        object.__setattr__(self, "new_contradiction_ids", _unique(self.new_contradiction_ids))
        if self.duplicate_or_repeated_evidence_count < 0:
            raise ValueError("duplicate evidence count cannot be negative")

    @property
    def scalar(self) -> int:
        evidence_bearing_change = bool(
            self.new_independent_source_groups
            or self.new_verified_source_families
            or self.new_supported_claim_ids
            or self.new_contradiction_ids
        )
        return (
            len(self.new_independent_source_groups) * 4
            + len(self.new_verified_source_families) * 4
            + len(self.new_supported_claim_ids) * 3
            + (len(self.resolved_critical_gaps) * 5 if evidence_bearing_change else 0)
            + len(self.new_contradiction_ids)
        )

    @property
    def has_progress(self) -> bool:
        return bool(
            self.new_independent_source_groups
            or self.new_verified_source_families
            or self.new_supported_claim_ids
            or self.new_contradiction_ids
        )

    def combine(self, other: "EvidenceGain") -> "EvidenceGain":
        return EvidenceGain(
            self.new_independent_source_groups + other.new_independent_source_groups,
            self.new_verified_source_families + other.new_verified_source_families,
            self.new_supported_claim_ids + other.new_supported_claim_ids,
            self.resolved_critical_gaps + other.resolved_critical_gaps,
            self.new_contradiction_ids + other.new_contradiction_ids,
            self.duplicate_or_repeated_evidence_count
            + other.duplicate_or_repeated_evidence_count,
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "new_independent_source_groups": list(self.new_independent_source_groups),
            "new_verified_source_families": list(self.new_verified_source_families),
            "new_supported_claim_ids": list(self.new_supported_claim_ids),
            "resolved_critical_gaps": list(self.resolved_critical_gaps),
            "new_contradiction_ids": list(self.new_contradiction_ids),
            "duplicate_or_repeated_evidence_count": self.duplicate_or_repeated_evidence_count,
            "scalar": self.scalar,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> "EvidenceGain":
        return cls(
            new_independent_source_groups=_unique(value.get("new_independent_source_groups")),
            new_verified_source_families=_unique(value.get("new_verified_source_families")),
            new_supported_claim_ids=_unique(value.get("new_supported_claim_ids")),
            resolved_critical_gaps=_unique(value.get("resolved_critical_gaps")),
            new_contradiction_ids=_unique(value.get("new_contradiction_ids")),
            duplicate_or_repeated_evidence_count=int(
                value.get("duplicate_or_repeated_evidence_count") or 0
            ),
        )


def merge_evidence_sets(previous: EvidenceSet, update: EvidenceSet) -> EvidenceSet:
    source_by_id = {source.source_id: source for source in previous.sources}
    source_by_id.update({source.source_id: source for source in update.sources})
    claim_by_id = {claim.claim_id: claim for claim in previous.claims}
    claim_by_id.update({claim.claim_id: claim for claim in update.claims})
    contradiction_by_id = {
        item.contradiction_id: item for item in previous.contradictions
    }
    contradiction_by_id.update(
        {item.contradiction_id: item for item in update.contradictions}
    )
    return EvidenceSet(
        sources=tuple(sorted(source_by_id.values(), key=lambda item: item.source_id)),
        claims=tuple(sorted(claim_by_id.values(), key=lambda item: item.claim_id)),
        contradictions=tuple(
            sorted(contradiction_by_id.values(), key=lambda item: item.contradiction_id)
        ),
        critical_gaps=update.critical_gaps,
        blackboard_anchor=update.blackboard_anchor,
        context_anchor=update.context_anchor,
    )


def calculate_evidence_gain(previous: EvidenceSet, current: EvidenceSet) -> EvidenceGain:
    previous_groups = set(previous.independent_source_groups)
    current_groups = set(current.independent_source_groups)
    previous_families = set(previous.verified_source_families)
    current_families = set(current.verified_source_families)
    previous_claims = set(previous.supported_claim_ids)
    current_claims = set(current.supported_claim_ids)
    previous_contradictions = {item.contradiction_id for item in previous.contradictions}
    current_contradictions = {item.contradiction_id for item in current.contradictions}
    new_groups = current_groups - previous_groups
    new_families = current_families - previous_families
    new_claims = current_claims - previous_claims
    new_contradictions = current_contradictions - previous_contradictions
    grounded_change = bool(new_groups or new_families or new_claims or new_contradictions)
    duplicate_count = max(0, len(current.sources) - len(current_groups))
    duplicate_count += len(
        set(previous.evidence_ids) & set(current.evidence_ids)
    )
    return EvidenceGain(
        new_independent_source_groups=tuple(sorted(new_groups)),
        new_verified_source_families=tuple(sorted(new_families)),
        new_supported_claim_ids=tuple(sorted(new_claims)),
        resolved_critical_gaps=tuple(
            sorted(set(previous.critical_gaps) - set(current.critical_gaps))
            if grounded_change
            else ()
        ),
        new_contradiction_ids=tuple(sorted(new_contradictions)),
        duplicate_or_repeated_evidence_count=duplicate_count,
    )
