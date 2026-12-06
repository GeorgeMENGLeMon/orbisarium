from __future__ import annotations

import hashlib
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from getinfo.sources.models import IdentityEvidence, ReconciledIdentity, SourceCandidate


_TRACKING_PARAMETERS = {
    "fbclid",
    "gclid",
    "ref",
    "ref_src",
    "s",
    "si",
}

_SINGLE_CANONICAL_EVIDENCE_SOURCE_TYPES = {
    "official_research_blog",
    "official_blog",
    "official_docs",
    "official_changelog",
    "university_lab_news",
    "paper_index",
    "regulator",
    "company_filing",
    "investor_relations",
    "exchange_release",
    "central_bank_release",
    "policy_document",
    "tax_document",
    "investor_letter",
}


def canonicalize_url(url: str) -> str:
    parsed = urlsplit(url.strip())
    scheme = (parsed.scheme or "https").lower()
    hostname = (parsed.hostname or "").lower()
    if hostname in {"twitter.com", "www.twitter.com", "www.x.com"}:
        hostname = "x.com"
    port = parsed.port
    netloc = hostname
    if port and not (scheme == "https" and port == 443) and not (
        scheme == "http" and port == 80
    ):
        netloc = f"{hostname}:{port}"
    path = "/" + "/".join(part for part in parsed.path.split("/") if part)
    if path == "/":
        path = ""
    if hostname == "x.com" and path:
        parts = path.split("/")
        if len(parts) > 1:
            parts[1] = parts[1].lower()
            path = "/".join(parts)
    query = urlencode(
        sorted(
            (key, value)
            for key, value in parse_qsl(parsed.query, keep_blank_values=True)
            if not key.lower().startswith("utm_")
            and key.lower() not in _TRACKING_PARAMETERS
        )
    )
    return urlunsplit((scheme, netloc, path, query, ""))


def reconcile_source_identity(candidate: SourceCandidate) -> ReconciledIdentity:
    canonical_url = canonicalize_url(candidate.canonical_url)
    independent_by_source: dict[str, IdentityEvidence] = {}
    for evidence in candidate.identity_evidence:
        if not (
            evidence.verified
            and evidence.independent
            and evidence.confidence >= 0.75
        ):
            continue
        evidence_source = canonicalize_url(evidence.source_url)
        current = independent_by_source.get(evidence_source)
        if current is None or evidence.confidence > current.confidence:
            independent_by_source[evidence_source] = evidence
    independent_verified = tuple(independent_by_source.values())
    canonical_owner = any(
        evidence.verified
        and evidence.evidence_type
        in {
            "canonical_owner_page",
            "institutional_profile",
            "verified_employer_profile",
            "official_registry",
        }
        for evidence in candidate.identity_evidence
    )
    verified = canonical_owner and (
        len(independent_verified) >= 1
        if candidate.source_type in _SINGLE_CANONICAL_EVIDENCE_SOURCE_TYPES
        else len(independent_verified) >= 2
    )
    identity_key = hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()
    return ReconciledIdentity(
        identity_key=identity_key,
        canonical_url=canonical_url,
        verified=verified,
        independent_evidence_count=len(independent_verified),
        evidence_ids=tuple(evidence.id for evidence in candidate.identity_evidence),
    )
