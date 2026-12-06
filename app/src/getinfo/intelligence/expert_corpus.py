from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import urllib.parse
from functools import wraps
from pathlib import Path
from typing import Any

from getinfo.collectors.common import fetch_json
from getinfo.collectors.official_sources import (
    collect_page,
    source_text_instruction_boundary,
    validate_fetched_page,
)
from getinfo.harness.research_operators import operator_contract_from_profile
from getinfo.intelligence.expert_lens import DEFAULT_EXPERT_LENS_CONFIG, load_expert_lens_profiles
from getinfo.utils import load_data, utc_now


REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SOURCES_REGISTRY = REPO_ROOT / "config" / "sources-registry.yaml"
_EVIDENCE_ROLES = {"method", "contrasting"}
_PRODUCTION_CONFIDENCE_MIN = 0.7
_ISO_DATE_PATTERN = re.compile(r"(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)")
_CONTRAST_PATTERN = re.compile(
    r"\b(?:limitations?|does\s+not|do\s+not|did\s+not|cannot|can't|failed\s+to|"
    r"no\s+(?:gain|improvement|benefit)|not\s+establish|unresolved|worse\s+than|"
    r"negative\s+results?|difficult\s+to|degradation(?:\s+problem)?|suffers?\s+from|"
    r"falls?\s+short|shortcomings?|bottlenecks?|confined\s+to)\b",
    re.IGNORECASE,
)


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join(json.dumps(part, ensure_ascii=False, sort_keys=True, default=str) for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:size]


def _source_document_type(source: dict[str, Any]) -> str:
    raw = str(source.get("type") or source.get("collector") or source.get("platform") or "source")
    if raw == "google_scholar":
        return "scholar"
    if raw in {"paper_author_watch", "paper_index"}:
        return "paper"
    if raw in {"personal_x", "x"}:
        return "x"
    if raw in {"personal_blog", "rss_or_sitemap"}:
        return "blog"
    if raw in {"github_profile", "github"}:
        return "github"
    if raw in {"official_lab_profile", "lab_profile"}:
        return "official_profile"
    if raw in {"personal_homepage", "web"}:
        return "homepage"
    return raw


def _trust_tier(source: dict[str, Any]) -> str:
    fact_status = str(source.get("fact_status") or "")
    source_role = str(source.get("source_role") or "")
    source_type = str(source.get("type") or "")
    if "commentary" in fact_status or source_type == "personal_x":
        return "commentary"
    if "official" in fact_status or "official" in source_role:
        return "official"
    if "scholar" in fact_status or source_type == "google_scholar":
        return "primary"
    if "person_owned" in fact_status or "personal" in source_role:
        return "direct"
    if "paper" in fact_status:
        return "primary"
    return "candidate"


def _source_evidence_policy(
    profile: dict[str, Any],
    source_id: str,
    source: dict[str, Any],
) -> tuple[tuple[str, ...], float | None, str]:
    profile_policies = profile.get("source_evidence_policy")
    profile_policy = (
        profile_policies.get(source_id)
        if isinstance(profile_policies, dict) and isinstance(profile_policies.get(source_id), dict)
        else {}
    )
    raw_roles = source.get("operator_evidence_roles") or profile_policy.get("roles") or []
    if isinstance(raw_roles, str):
        raw_roles = [raw_roles]
    roles = tuple(
        dict.fromkeys(
            str(value).strip().lower()
            for value in raw_roles
            if str(value).strip().lower() in _EVIDENCE_ROLES
        )
    )
    raw_confidence = source.get("operator_evidence_confidence")
    origin = "source_registry"
    if raw_confidence is None:
        raw_confidence = profile_policy.get("confidence")
        origin = "profile_source_policy"
    confidence: float | None = None
    if raw_confidence is not None and not isinstance(raw_confidence, bool):
        try:
            candidate = float(raw_confidence)
        except (TypeError, ValueError):
            candidate = -1.0
        if 0 <= candidate <= 1:
            confidence = candidate
    return roles, confidence, origin if roles or confidence is not None else "unknown"


def _contrasting_extract(text: str) -> str:
    parts = [
        part.strip()
        for part in re.split(r"(?<=[.!?])\s+|[\r\n]+", text)
        if part.strip()
    ]
    matched = [part for part in parts if _CONTRAST_PATTERN.search(part)]
    return " ".join(matched)[:2400].strip()


def _sources_by_id(path: str | Path = DEFAULT_SOURCES_REGISTRY) -> dict[str, dict[str, Any]]:
    data = load_data(path)
    return {str(source["id"]): source for source in data.get("sources", []) if isinstance(source, dict) and source.get("id")}


def _chunk_text(text: str, *, target_chars: int = 1400) -> list[str]:
    if target_chars <= 0:
        raise ValueError("target_chars must be positive")

    def split_oversized(paragraph: str) -> list[str]:
        parts: list[str] = []
        remaining = paragraph.strip()
        while len(remaining) > target_chars:
            split_at = remaining.rfind(" ", 0, target_chars + 1)
            if split_at <= 0:
                split_at = target_chars
            part = remaining[:split_at].strip()
            if part:
                parts.append(part)
            remaining = remaining[split_at:].strip()
        if remaining:
            parts.append(remaining)
        return parts

    paragraphs = [part.strip() for part in text.split("\n\n") if part.strip()]
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for paragraph in paragraphs:
        if len(paragraph) > target_chars:
            if current:
                chunks.append("\n\n".join(current))
                current = []
                size = 0
            chunks.extend(split_oversized(paragraph))
            continue
        separator_size = 2 if current else 0
        if current and size + separator_size + len(paragraph) > target_chars:
            chunks.append("\n\n".join(current))
            current = []
            size = 0
            separator_size = 0
        current.append(paragraph)
        size += separator_size + len(paragraph)
    if current:
        chunks.append("\n\n".join(current))
    return chunks


def _profile_search_name(profile: dict[str, Any]) -> str:
    public_label = str(profile.get("public_label") or "").strip()
    if public_label:
        for suffix in (" public work", " verified public work"):
            if public_label.lower().endswith(suffix):
                return public_label[: -len(suffix)].strip()
        return public_label
    display_name = str(profile.get("display_name") or profile.get("id") or "").strip()
    return display_name.replace(" Lens", "").replace("lens", "").strip()


def _openalex_work_audit_required(profile: dict[str, Any]) -> bool:
    raw_identity = profile.get("openalex_identity")
    identity = raw_identity if isinstance(raw_identity, dict) else {}
    collision_metadata = (
        "rejected_domains",
        "anchor_work_ids",
        "anchor_titles",
        "anchor_coauthors",
        "topic_terms",
    )
    return identity.get("collision_audit_required") is True or any(
        bool(identity.get(key)) for key in collision_metadata
    )


def _openalex_author_search_url(profile: dict[str, Any], *, max_results: int) -> str:
    raw_identity = profile.get("openalex_identity")
    identity = raw_identity if isinstance(raw_identity, dict) else {}
    author_ids = list(
        dict.fromkeys(
            normalized.upper()
            for value in (
                *(identity.get("openalex_author_ids") or []),
                *(identity.get("verified_openalex_author_ids") or []),
            )
            if (normalized := _normalized_openalex_id(value))
        )
    )
    requested_results = max(1, int(max_results))
    per_page = min(200, requested_results)
    if _openalex_work_audit_required(profile):
        per_page = min(200, max(25, requested_results * 5))
    params: dict[str, Any] = {
        "per-page": per_page,
        "sort": "cited_by_count:desc",
        "mailto": "codex@getinformation.local",
    }
    if author_ids:
        params["filter"] = f"author.id:{'|'.join(author_ids)}"
    else:
        keywords = " ".join(str(item) for item in (profile.get("keywords") or [])[:4])
        search = " ".join(part for part in (_profile_search_name(profile), keywords) if part).strip()
        params["search"] = search or str(profile.get("id") or "artificial intelligence")
    return f"https://api.openalex.org/works?{urllib.parse.urlencode(params)}"


def _openalex_work_abstract(work: dict[str, Any], *, limit: int = 1800) -> str:
    index = work.get("abstract_inverted_index")
    if not isinstance(index, dict):
        return ""
    positioned: list[tuple[int, str]] = []
    for token, positions in index.items():
        if not isinstance(positions, list):
            continue
        for position in positions:
            if isinstance(position, int):
                positioned.append((position, str(token)))
    positioned.sort(key=lambda item: item[0])
    text = " ".join(token for _position, token in positioned).strip()
    return text[:limit].strip()


def _openalex_work_authors(work: dict[str, Any]) -> list[str]:
    authors: list[str] = []
    authorships = work.get("authorships")
    if not isinstance(authorships, list):
        return authors
    for authorship in authorships:
        if not isinstance(authorship, dict):
            continue
        author = authorship.get("author")
        if not isinstance(author, dict):
            continue
        name = str(author.get("display_name") or "").strip()
        if name:
            authors.append(name)
    return authors


def _normalized_identity(value: object) -> str:
    return "".join(character for character in str(value or "").casefold() if character.isalnum())


def _normalized_openalex_id(value: object) -> str:
    text = str(value or "").strip().rstrip("/").casefold()
    return text.rsplit("/", 1)[-1]


def _normalized_orcid(value: object) -> str:
    text = str(value or "").strip().rstrip("/").casefold()
    return text.rsplit("/", 1)[-1]


def _openalex_work_identifiers(work: dict[str, Any]) -> set[str]:
    values: list[object] = [work.get("id"), work.get("doi")]
    raw_ids = work.get("ids")
    if isinstance(raw_ids, dict):
        values.extend(raw_ids.values())
    elif isinstance(raw_ids, list):
        values.extend(raw_ids)
    primary_location = work.get("primary_location")
    if isinstance(primary_location, dict):
        values.extend(
            primary_location.get(key) for key in ("landing_page_url", "pdf_url")
        )
    locations = work.get("locations")
    if isinstance(locations, list):
        for location in locations:
            if isinstance(location, dict):
                values.extend(
                    location.get(key) for key in ("landing_page_url", "pdf_url")
                )

    identifiers: set[str] = set()
    for value in values:
        text = urllib.parse.unquote(str(value or "").strip()).casefold()
        if not text:
            continue
        arxiv_match = re.search(
            r"(?:arxiv[\.:/]|/abs/|/pdf/|/html/|10\.48550/arxiv\.)(\d{4}\.\d{4,5})(?:v\d+)?",
            text,
        )
        if arxiv_match:
            identifiers.add(f"arxiv:{arxiv_match.group(1)}")
        openalex_match = re.search(r"(?:openalex\.org/)?(w\d{3,})", text)
        if openalex_match:
            identifiers.add(f"openalex:{openalex_match.group(1)}")
        doi_match = re.search(r"10\.\d{4,9}/[^\s?#]+", text)
        if doi_match:
            normalized_doi = doi_match.group(0).rstrip(".,;)]}")
            identifiers.add(f"doi:{normalized_doi}")
    return identifiers


def _openalex_work_identity_audit(
    profile: dict[str, Any],
    work: dict[str, Any],
) -> dict[str, Any]:
    raw_identity = profile.get("openalex_identity")
    identity = raw_identity if isinstance(raw_identity, dict) else {}
    result_work_ids = _openalex_work_identifiers(work)
    anchor_work_ids: set[str] = set()
    for value in identity.get("anchor_work_ids") or []:
        anchor_work_ids.update(_openalex_work_identifiers({"id": value}))
    matched_work_ids = result_work_ids & anchor_work_ids

    title = _normalized_identity(work.get("title"))
    anchor_titles = {
        _normalized_identity(value)
        for value in identity.get("anchor_titles") or []
        if _normalized_identity(value)
    }
    anchor_title_match = bool(title and title in anchor_titles)

    canonical_names = {
        _normalized_identity(value)
        for value in (
            identity.get("canonical_name"),
            *(identity.get("aliases") or []),
        )
        if _normalized_identity(value)
    }
    author_names = {
        _normalized_identity(value)
        for value in _openalex_work_authors(work)
        if _normalized_identity(value)
    }
    coauthors = author_names - canonical_names
    anchor_coauthors = {
        _normalized_identity(value)
        for value in identity.get("anchor_coauthors") or []
        if _normalized_identity(value)
    }
    matched_coauthors = coauthors & anchor_coauthors

    configured_author_ids = {
        _normalized_openalex_id(value)
        for value in (
            *(identity.get("openalex_author_ids") or []),
            *(identity.get("verified_openalex_author_ids") or []),
        )
        if _normalized_openalex_id(value)
    }
    verified_affiliation_names = {
        _normalized_identity(value.get("name"))
        for value in identity.get("verified_affiliations") or []
        if isinstance(value, dict) and _normalized_identity(value.get("name"))
    }
    author_affiliation_names: set[str] = set()
    authorships = work.get("authorships")
    if isinstance(authorships, list):
        for authorship in authorships:
            if not isinstance(authorship, dict):
                continue
            author = authorship.get("author")
            if not isinstance(author, dict):
                continue
            author_id = _normalized_openalex_id(author.get("id"))
            author_name = _normalized_identity(author.get("display_name"))
            if not (
                (author_id and author_id in configured_author_ids)
                or (author_name and author_name in canonical_names)
            ):
                continue
            institutions = authorship.get("institutions")
            if isinstance(institutions, list):
                author_affiliation_names.update(
                    normalized
                    for institution in institutions
                    if isinstance(institution, dict)
                    and (normalized := _normalized_identity(institution.get("display_name")))
                )
            raw_affiliations = authorship.get("raw_affiliation_strings")
            if isinstance(raw_affiliations, list):
                author_affiliation_names.update(
                    normalized
                    for value in raw_affiliations
                    if (normalized := _normalized_identity(value))
                )
    matched_verified_affiliations = (
        author_affiliation_names & verified_affiliation_names
    )

    searchable_parts = [str(work.get("title") or ""), _openalex_work_abstract(work)]
    for key in ("concepts", "topics"):
        values = work.get(key)
        if isinstance(values, list):
            searchable_parts.extend(
                str(value.get("display_name") or "")
                for value in values
                if isinstance(value, dict)
            )
    searchable_text = re.sub(r"\s+", " ", " ".join(searchable_parts)).casefold()
    matched_topic_terms = {
        str(value).strip().casefold()
        for value in identity.get("topic_terms") or []
        if str(value).strip() and str(value).strip().casefold() in searchable_text
    }

    try:
        source_host = urllib.parse.urlsplit(_openalex_work_url(work)).hostname or ""
    except ValueError:
        source_host = ""
    source_host = source_host.casefold().rstrip(".").removeprefix("www.")
    rejected_domains = {
        str(value).strip().casefold().rstrip(".").removeprefix("www.")
        for value in identity.get("rejected_domains") or []
        if str(value).strip()
    }
    known_collision_domain = any(
        source_host == domain or source_host.endswith(f".{domain}")
        for domain in rejected_domains
    )
    verified = not known_collision_domain and bool(
        matched_work_ids
        or anchor_title_match
        or (matched_coauthors and matched_topic_terms)
        or matched_verified_affiliations
    )
    return {
        "status": "verified" if verified else "rejected",
        "anchor_title_match": anchor_title_match,
        "known_collision_domain": known_collision_domain,
        "result_work_ids": sorted(result_work_ids),
        "matched_anchor_work_ids": sorted(matched_work_ids),
        "matched_anchor_coauthors": sorted(matched_coauthors),
        "matched_topic_terms": sorted(matched_topic_terms),
        "matched_verified_affiliations": sorted(matched_verified_affiliations),
    }


def _verify_openalex_work_author(
    profile: dict[str, Any],
    work: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    raw_identity = profile.get("openalex_identity")
    identity = raw_identity if isinstance(raw_identity, dict) else {}
    names = {
        _normalized_identity(value)
        for value in (
            identity.get("canonical_name") or _profile_search_name(profile),
            *(identity.get("aliases") or []),
        )
        if _normalized_identity(value)
    }
    verified_configured_ids = {
        _normalized_openalex_id(value)
        for value in identity.get("verified_openalex_author_ids") or []
        if _normalized_openalex_id(value)
    }
    configured_ids = verified_configured_ids | {
        _normalized_openalex_id(value)
        for value in identity.get("openalex_author_ids") or []
        if _normalized_openalex_id(value)
    }
    verified_configured_orcids = {
        _normalized_orcid(value)
        for value in identity.get("verified_orcids") or []
        if _normalized_orcid(value)
    }
    configured_orcids = verified_configured_orcids | {
        _normalized_orcid(value)
        for value in identity.get("orcids") or []
        if _normalized_orcid(value)
    }
    authorships = work.get("authorships")
    if not isinstance(authorships, list):
        return "rejected_author_mismatch", {"matched_by": "none"}

    def with_work_audit(
        identity_status: str,
        receipt: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        if not _openalex_work_audit_required(profile):
            return identity_status, receipt
        audit = _openalex_work_identity_audit(profile, work)
        audited_receipt = {**receipt, "work_identity_audit": audit}
        if audit["status"] != "verified":
            return "rejected_work_identity_collision", audited_receipt
        return identity_status, audited_receipt

    name_match = False
    for authorship in authorships:
        author = authorship.get("author") if isinstance(authorship, dict) else None
        if not isinstance(author, dict):
            continue
        author_id = _normalized_openalex_id(author.get("id"))
        author_orcid = _normalized_orcid(author.get("orcid"))
        author_name = _normalized_identity(author.get("display_name"))
        if configured_ids and author_id in configured_ids:
            receipt = {
                "matched_by": "openalex_author_id",
                "author_id": author.get("id"),
            }
            if author_id in verified_configured_ids:
                return "verified", {
                    **receipt,
                    "identifier_trust": "verified_profile_identifier",
                }
            return with_work_audit(
                "verified",
                receipt,
            )
        if configured_orcids and author_orcid in configured_orcids:
            receipt = {"matched_by": "orcid", "orcid": author.get("orcid")}
            if author_orcid in verified_configured_orcids:
                return "verified", {
                    **receipt,
                    "identifier_trust": "verified_profile_identifier",
                }
            return with_work_audit(
                "verified",
                receipt,
            )
        if author_name and author_name in names:
            name_match = True
    if name_match:
        return with_work_audit(
            "unverified_name_only",
            {"matched_by": "normalized_name"},
        )
    return "rejected_author_mismatch", {"matched_by": "none"}


def _openalex_work_url(work: dict[str, Any]) -> str:
    primary_location = work.get("primary_location") if isinstance(work.get("primary_location"), dict) else {}
    for key in ("landing_page_url", "pdf_url"):
        value = str(primary_location.get(key) or "").strip()
        if value.startswith(("http://", "https://")):
            return value
    value = str(work.get("id") or "").strip()
    return value if value.startswith(("http://", "https://")) else ""


def build_expert_corpus_seed(
    *,
    profiles: list[dict[str, Any]] | None = None,
    sources_by_id: dict[str, dict[str, Any]] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Build repo-local expert corpus seed documents from verified registries.

    This is not a substitute for full corpus collection. It is the first
    inspectable layer that lets the depth loop distinguish "we have verified
    source handles" from "we have no corpus at all".
    """

    profiles = profiles if profiles is not None else load_expert_lens_profiles(DEFAULT_EXPERT_LENS_CONFIG)
    sources_by_id = sources_by_id if sources_by_id is not None else _sources_by_id()
    documents: list[dict[str, Any]] = []
    signatures: list[dict[str, Any]] = []
    for profile in profiles:
        lens_id = str(profile["id"])
        source_person_id = str(profile.get("source_person_id") or "")
        for evidence_id in profile.get("evidence_ids") or []:
            source = sources_by_id.get(str(evidence_id), {})
            evidence_roles, evidence_confidence, evidence_policy_origin = _source_evidence_policy(
                profile,
                str(evidence_id),
                source,
            )
            source_url = source.get("url")
            document_type = _source_document_type(source)
            document = {
                "id": f"expert_doc_{_digest(lens_id, evidence_id, source_url, document_type)}",
                "document_id": f"expert_doc_{_digest(lens_id, evidence_id, source_url, document_type)}",
                "lens_id": lens_id,
                "lens_ids": [lens_id],
                "source_person_id": source_person_id,
                "source_id": evidence_id,
                "evidence_id": evidence_id,
                "source_url": source_url,
                "document_type": document_type,
                "trust_tier": _trust_tier(source),
                "corpus_role": "profile_discovery_seed",
                "method_evidence_eligible": False,
                "primary_source": False,
                "valid_from": None,
                "valid_to": None,
                "method_signal": "",
                "negative_evidence": False,
                "evidence_role": "discovery",
                "operator_evidence_roles": list(evidence_roles),
                "operator_evidence_confidence": evidence_confidence,
                "evidence_policy_origin": evidence_policy_origin,
                "title": source.get("name") or evidence_id,
                "abstract_or_summary": (
                    f"Registry seed for {profile.get('display_name') or lens_id}: "
                    f"{source.get('name') or evidence_id}. This seed proves source existence; "
                    "full corpus text still requires collection."
                ),
                "text": " ".join(
                    [
                        str(profile.get("research_school") or ""),
                        " ".join(str(item) for item in profile.get("method_priors") or []),
                        " ".join(str(item) for item in profile.get("long_horizon_questions") or []),
                        " ".join(str(item) for item in profile.get("required_output_focus") or []),
                    ]
                ),
                "instruction_boundary": source_text_instruction_boundary(),
                "citation_metadata": {
                    "platform": source.get("platform"),
                    "collector": source.get("collector"),
                    "source_role": source.get("source_role"),
                    "fact_status": source.get("fact_status"),
                },
                "provenance": {
                    "registry_source_id": evidence_id,
                    "profile_seed": True,
                },
                "raw": {"profile_id": lens_id, "source": source},
            }
            documents.append(document)
        method_priors = [str(item) for item in profile.get("method_priors") or []]
        long_questions = [str(item) for item in profile.get("long_horizon_questions") or []]
        transfer_patterns = [str(item) for item in profile.get("transfer_patterns") or []] or ["direct_transfer"]
        for index, method_pattern in enumerate(method_priors):
            transfer_pattern = transfer_patterns[index % len(transfer_patterns)]
            signature = {
                "id": f"expert_sig_{_digest(lens_id, method_pattern, transfer_pattern)}",
                "signature_id": f"expert_sig_{_digest(lens_id, method_pattern, transfer_pattern)}",
                "lens_id": lens_id,
                "source_person_id": source_person_id,
                "evidence_ids": list(profile.get("evidence_ids") or []),
                "long_term_problem": long_questions[index % len(long_questions)] if long_questions else str(profile.get("lens_summary") or ""),
                "method_pattern": method_pattern,
                "evaluation_preference": ", ".join(str(item) for item in profile.get("required_output_focus") or []),
                "favored_failure_mode": "The lens fails if it produces generic commentary instead of a falsifiable research object.",
                "anti_pattern": "Do not impersonate the source person or treat commentary as fact.",
                "transfer_pattern": transfer_pattern,
                "corpus_role": "profile_discovery_seed",
                "method_evidence_eligible": False,
                "signature_json": {
                    "research_school": profile.get("research_school"),
                    "task_rubric": profile.get("task_rubric"),
                    "typical_outputs": profile.get("typical_outputs"),
                },
            }
            signatures.append(signature)
    return {"expert_corpus_documents": documents, "expert_idea_signatures": signatures}


def _round_robin_lens_documents(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Spread a bounded fetch budget across lenses before taking second sources."""

    buckets: dict[str, list[dict[str, Any]]] = {}
    for document in documents:
        lens_id = str(document.get("lens_id") or "").strip()
        buckets.setdefault(lens_id, []).append(document)
    ordered: list[dict[str, Any]] = []
    while any(buckets.values()):
        for bucket in buckets.values():
            if bucket:
                ordered.append(bucket.pop(0))
    return ordered


def collect_expert_corpus_documents(
    *,
    profiles: list[dict[str, Any]] | None = None,
    sources_by_id: dict[str, dict[str, Any]] | None = None,
    artifact_dir: Path,
    max_sources: int = 24,
    fetch_page: Any = collect_page,
    include_commentary: bool = False,
) -> dict[str, Any]:
    """Collect public expert-corpus pages into inspectable document records.

    This collector gathers metadata and extracted excerpts for corpus grounding.
    It does not claim to have built the full expert corpus. The depth evaluator
    still requires enough source types, chunks, loop history, and live traces.
    """

    seed = build_expert_corpus_seed(profiles=profiles, sources_by_id=sources_by_id)
    fetched_documents: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    html_dir = artifact_dir / "expert-corpus-html"
    asset_dir = artifact_dir / "expert-corpus-assets"
    html_dir.mkdir(parents=True, exist_ok=True)
    asset_dir.mkdir(parents=True, exist_ok=True)
    fetched = 0
    for document in _round_robin_lens_documents(seed["expert_corpus_documents"]):
        source_url = str(document.get("source_url") or "").strip()
        trust_tier = str(document.get("trust_tier") or "")
        if not source_url:
            failures.append({"source_id": document.get("source_id"), "status": "skipped_missing_url"})
            continue
        if trust_tier == "commentary" and not include_commentary:
            failures.append({"source_id": document.get("source_id"), "status": "skipped_commentary"})
            continue
        if fetched >= max_sources:
            break
        try:
            page = fetch_page(
                source_url,
                html_dir=html_dir,
                asset_dir=asset_dir,
                stem=str(document["id"]),
            )
        except Exception as exc:
            failures.append(
                {
                    "source_id": document.get("source_id"),
                    "source_url": source_url,
                    "status": "failed",
                    "error_type": exc.__class__.__name__,
                    "error": str(exc)[:300],
                }
            )
            continue
        fetch_validation = validate_fetched_page(source_url, page)
        if fetch_validation["status"] != "pass":
            rejection_reasons = [
                str(reason)
                for reason in fetch_validation.get("reasons") or []
                if str(reason).strip()
            ]
            failures.append(
                {
                    "source_id": document.get("source_id"),
                    "source_url": source_url,
                    "final_url": page.get("url") or page.get("final_url") or source_url,
                    "status": rejection_reasons[0] if rejection_reasons else "blocked_evidence_gate",
                    "reasons": rejection_reasons,
                    "status_code": fetch_validation.get("status_code"),
                    "requested_host": fetch_validation["requested_host"],
                    "final_host": fetch_validation["final_host"],
                    "fetch_method": page.get("fetch_method"),
                    "error": str(page.get("error") or "")[:300] or None,
                    "fetch_validation": fetch_validation,
                }
            )
            continue
        body_text = str(page.get("body_text") or "").strip()
        text = body_text or "\n\n".join(
            part.strip()
            for part in (page.get("summary"), page.get("excerpt"))
            if isinstance(part, str) and part.strip()
        )
        if not text.strip():
            failures.append({"source_id": document.get("source_id"), "source_url": source_url, "status": "empty_extracted_text"})
            continue
        roles = tuple(str(value) for value in document.get("operator_evidence_roles") or [])
        confidence = document.get("operator_evidence_confidence")
        trusted = trust_tier in {"primary", "official", "direct"}
        method_eligible = trusted and "method" in roles and confidence is not None
        instruction_boundary = source_text_instruction_boundary()
        body_text_is_full = page.get("body_text_is_full") is True
        body_text_completeness = str(page.get("body_text_completeness") or "").strip()
        if not body_text_completeness:
            body_text_completeness = (
                "full" if body_text_is_full else "partial" if body_text else "none"
            )
        enriched = {
            **document,
            "title": page.get("title") or document.get("title"),
            "source_url": page.get("url") or source_url,
            "abstract_or_summary": page.get("summary") or document.get("abstract_or_summary"),
            "text": text,
            "instruction_boundary": instruction_boundary,
            "text_chunk_ref": page.get("html_path"),
            "corpus_role": "collected_public_work",
            "method_evidence_eligible": method_eligible,
            "primary_source": trusted,
            "valid_from": page.get("published_at") or utc_now()[:10],
            "valid_to": None,
            "method_signal": str(
                page.get("excerpt")
                or (body_text[:2400] if body_text else "")
                or page.get("summary")
                or ""
            ).strip(),
            "negative_evidence": False,
            "evidence_role": "method" if method_eligible else "unclassified",
            "confidence": confidence if method_eligible else None,
            "provenance": {
                "source_url": page.get("url") or source_url,
                "fetch_method": page.get("fetch_method"),
                "profile_seed": False,
                "fetch_validation": fetch_validation,
                "instruction_boundary": instruction_boundary,
            },
            "raw": {
                **(document.get("raw") if isinstance(document.get("raw"), dict) else {}),
                "runtime_collection": {
                    "fetch_method": page.get("fetch_method"),
                    "html_path": page.get("html_path"),
                    "published_at": page.get("published_at"),
                    "image_path": page.get("image_path"),
                    "full_body_text": bool(body_text) and body_text_is_full,
                    "body_text_completeness": body_text_completeness,
                    "instruction_boundary": dict(instruction_boundary),
                    "error": page.get("error"),
                },
            },
        }
        fetched_documents.append(enriched)
        contrasting_text = _contrasting_extract(text) if "contrasting" in roles else ""
        if trust_tier in {"primary", "official", "direct"} and confidence is not None and contrasting_text:
            contrast_id = f"expert_doc_{_digest(document['id'], 'contrasting', contrasting_text)}"
            fetched_documents.append(
                {
                    **enriched,
                    "id": contrast_id,
                    "document_id": contrast_id,
                    "document_type": "contrast_extract",
                    "abstract_or_summary": contrasting_text,
                    "text": contrasting_text,
                    "method_signal": contrasting_text,
                    "method_evidence_eligible": True,
                    "negative_evidence": True,
                    "evidence_role": "contrasting",
                    "confidence": confidence,
                    "provenance": {
                        **enriched["provenance"],
                        "contrast_extract": "exact_fetched_text",
                        "parent_document_id": str(enriched["document_id"]),
                        "parent_document_type": str(enriched["document_type"]),
                    },
                }
            )
        fetched += 1
    merged_by_id = {str(document["id"]): document for document in seed["expert_corpus_documents"]}
    for document in fetched_documents:
        merged_by_id[str(document["id"])] = document
    if fetched == 0:
        status = "blocked"
    elif failures:
        status = "partial"
    else:
        status = "pass"
    return {
        "status": status,
        "seed_document_count": len(seed["expert_corpus_documents"]),
        "fetched_document_count": fetched,
        "failure_count": len(failures),
        "expert_corpus_documents": list(merged_by_id.values()),
        "expert_idea_signatures": seed["expert_idea_signatures"],
        "failures": failures,
    }


def expand_expert_corpus_with_openalex_papers(
    seed: dict[str, list[dict[str, Any]]],
    *,
    profiles: list[dict[str, Any]] | None = None,
    fetch_json: Any = fetch_json,
    max_papers_per_lens: int = 5,
) -> dict[str, Any]:
    """Add public paper-corpus documents for each expert lens.

    This is a corpus expansion layer, not a truth shortcut. It records paper
    provenance as OpenAlex-derived `publication` documents so the lens system
    can retrieve concrete paper evidence rather than relying on persona labels.
    """

    profiles = profiles if profiles is not None else load_expert_lens_profiles(DEFAULT_EXPERT_LENS_CONFIG)
    docs_by_id = {
        str(document["id"]): dict(document)
        for document in (seed.get("expert_corpus_documents") or [])
        if isinstance(document, dict) and document.get("id")
    }
    failures: list[dict[str, Any]] = []
    added = 0
    for profile in profiles:
        lens_id = str(profile.get("id") or "")
        if not lens_id:
            continue
        openalex_roles, openalex_confidence, openalex_policy_origin = _source_evidence_policy(
            profile,
            "openalex",
            {},
        )
        url = _openalex_author_search_url(profile, max_results=max_papers_per_lens)
        try:
            payload = fetch_json(url)
        except Exception as exc:
            failures.append(
                {
                    "lens_id": lens_id,
                    "status": "failed_openalex_fetch",
                    "url": url,
                    "error_type": exc.__class__.__name__,
                    "error": str(exc)[:300],
                }
            )
            continue
        works = payload.get("results") if isinstance(payload, dict) else []
        if not isinstance(works, list):
            failures.append({"lens_id": lens_id, "status": "invalid_openalex_payload", "url": url})
            continue
        accepted_for_lens = 0
        for work in works:
            if accepted_for_lens >= max_papers_per_lens:
                break
            if not isinstance(work, dict):
                continue
            title = str(work.get("title") or "").strip()
            source_url = _openalex_work_url(work)
            if not title or not source_url:
                continue
            primary_location = work.get("primary_location") if isinstance(work.get("primary_location"), dict) else {}
            source = primary_location.get("source") if isinstance(primary_location.get("source"), dict) else {}
            authors = _openalex_work_authors(work)
            identity_status, identity_receipt = _verify_openalex_work_author(profile, work)
            if identity_status.startswith("rejected_"):
                failures.append(
                    {
                        "lens_id": lens_id,
                        "status": identity_status,
                        "openalex_id": work.get("id"),
                        "title": title,
                        "url": source_url,
                        "author_identity_receipt": identity_receipt,
                    }
                )
                continue
            abstract = _openalex_work_abstract(work)
            document_id = f"expert_pub_doc_{_digest(lens_id, work.get('id') or source_url, title)}"
            text_parts = [
                title,
                abstract,
                "Authors: " + ", ".join(authors) if authors else "",
            ]
            method_eligible = (
                identity_status == "verified"
                and "method" in openalex_roles
                and openalex_confidence is not None
            )
            document = {
                "id": document_id,
                "document_id": document_id,
                "lens_id": lens_id,
                "lens_ids": [lens_id],
                "source_person_id": profile.get("source_person_id"),
                "source_id": f"openalex:{work.get('id') or source_url}",
                "evidence_id": f"openalex:{work.get('id') or source_url}",
                "source_url": source_url,
                "document_type": "publication",
                "trust_tier": "primary",
                "corpus_role": (
                    "verified_public_work"
                    if identity_status == "verified"
                    else "probation_unverified_author"
                ),
                "method_evidence_eligible": method_eligible,
                "primary_source": True,
                "valid_from": work.get("publication_date"),
                "valid_to": None,
                "method_signal": abstract or title,
                "negative_evidence": False,
                "evidence_role": "method" if method_eligible else "unclassified",
                "confidence": openalex_confidence if method_eligible else None,
                "title": title,
                "abstract_or_summary": abstract or title,
                "text": "\n\n".join(part for part in text_parts if part),
                "instruction_boundary": source_text_instruction_boundary(),
                "citation_metadata": {
                    "openalex_id": work.get("id"),
                    "publication_date": work.get("publication_date"),
                    "cited_by_count": work.get("cited_by_count"),
                    "venue": source.get("display_name"),
                    "doi": work.get("doi"),
                    "pdf_url": primary_location.get("pdf_url"),
                    "search_url": url,
                },
                "metadata": {
                    "author_identity_status": identity_status,
                    "author_identity_receipt": identity_receipt,
                },
                "provenance": {
                    "openalex_id": work.get("id"),
                    "search_url": url,
                    "profile_seed": False,
                    "evidence_policy_origin": openalex_policy_origin,
                    "author_identity_status": identity_status,
                },
                "discovery_metadata": {
                    "research_school": profile.get("research_school"),
                    "method_priors": list(profile.get("method_priors") or []),
                },
                "raw": {"profile_id": lens_id, "openalex_work": work},
            }
            if document_id not in docs_by_id:
                added += 1
            docs_by_id[document_id] = document
            accepted_for_lens += 1
    return {
        "status": "pass" if not failures else "partial",
        "openalex_paper_count": added,
        "expert_corpus_documents": list(docs_by_id.values()),
        "expert_idea_signatures": list(seed.get("expert_idea_signatures") or []),
        "failures": failures,
    }


def build_source_chunks_from_expert_corpus(
    documents: list[dict[str, Any]],
    *,
    max_chunks: int = 80,
    target_chars: int = 1400,
) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    for document in documents:
        text = str(document.get("text") or document.get("abstract_or_summary") or "").strip()
        if not text:
            continue
        existing_chunk_id = str(document.get("chunk_id") or "").strip()
        text_chunks = [text] if existing_chunk_id else _chunk_text(text, target_chars=target_chars)
        raw_instruction_boundary = document.get("instruction_boundary")
        instruction_boundary = (
            dict(raw_instruction_boundary)
            if isinstance(raw_instruction_boundary, dict)
            else source_text_instruction_boundary()
        )
        for index, chunk in enumerate(text_chunks):
            chunks.append(
                {
                    "chunk_id": existing_chunk_id
                    or f"expert_chunk_{_digest(document.get('id') or document.get('document_id'), index, chunk)}",
                    "document_id": document.get("id") or document.get("document_id"),
                    "source_url": document.get("source_url"),
                    "evidence_id": document.get("evidence_id") or document.get("source_id"),
                    "title": document.get("title"),
                    "text": chunk,
                    "source_type": document.get("document_type"),
                    "source_kind": document.get("source_kind") or document.get("document_type"),
                    "trust_tier": document.get("trust_tier"),
                    "lens_id": document.get("lens_id"),
                    "lens_ids": list(document.get("lens_ids") or []),
                    "corpus_role": document.get("corpus_role") or "unclassified",
                    "method_evidence_eligible": document.get("method_evidence_eligible") is True,
                    "primary_source": bool(document.get("primary_source", False)),
                    "valid_from": document.get("valid_from"),
                    "valid_to": document.get("valid_to"),
                    "method_signal": document.get("method_signal") or chunk,
                    "negative_evidence": bool(document.get("negative_evidence", False)),
                    "evidence_role": document.get("evidence_role") or "unclassified",
                    "confidence": document.get("confidence"),
                    "instruction_boundary": dict(instruction_boundary),
                    "provenance": dict(document.get("provenance") or {}),
                }
            )
            if len(chunks) >= max_chunks:
                return chunks
    return chunks


_GENERIC_OPERATOR_TOKENS = {
    "a",
    "an",
    "and",
    "or",
    "the",
    "to",
    "of",
    "with",
    "test",
    "plan",
    "path",
    "map",
    "output",
}


def _lens_ids_for_document(document: dict[str, Any]) -> set[str]:
    lens_ids = {
        str(value)
        for value in document.get("lens_ids", [])
        if value is not None and str(value).strip()
    }
    lens_id = str(document.get("lens_id") or "").strip()
    if lens_id:
        lens_ids.add(lens_id)
    return lens_ids


def _operator_tokens(value: object) -> set[str]:
    raw = str(value or "").replace("-", "_")
    tokens = {
        token
        for token in re.findall(r"[a-zA-Z0-9]+", raw.lower())
        if len(token) >= 3 and token not in _GENERIC_OPERATOR_TOKENS
    }
    return tokens


def _document_text(document: dict[str, Any]) -> str:
    parts = [
        document.get("title"),
        document.get("abstract_or_summary"),
        document.get("text"),
        document.get("document_type"),
        document.get("trust_tier"),
        document.get("source_url"),
    ]
    citation = document.get("citation_metadata")
    if isinstance(citation, dict):
        parts.append(json.dumps(citation, ensure_ascii=False, sort_keys=True))
    return "\n".join(str(part) for part in parts if part)


def _signature_text(signature: dict[str, Any]) -> str:
    parts = [
        signature.get("long_term_problem"),
        signature.get("method_pattern"),
        signature.get("evaluation_preference"),
        signature.get("favored_failure_mode"),
        signature.get("anti_pattern"),
        signature.get("transfer_pattern"),
    ]
    payload = signature.get("signature_json")
    if isinstance(payload, dict):
        parts.append(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return "\n".join(str(part) for part in parts if part)


def audit_expert_operator_coverage(
    *,
    profiles: list[dict[str, Any]] | None = None,
    expert_corpus_documents: list[dict[str, Any]] | None = None,
    expert_idea_signatures: list[dict[str, Any]] | None = None,
    min_documents_per_lens: int = 3,
    min_primary_documents_per_lens: int = 1,
    min_source_types_per_lens: int = 2,
    min_signatures_per_lens: int = 1,
    min_operator_coverage: float = 0.5,
) -> dict[str, Any]:
    """Audit whether each expert lens has enough corpus to drive its operator.

    This is a deterministic readiness gate for Expert Lens RAG. It answers a
    narrower question than the AI critic: before asking a model to reason from a
    lens, do we have enough source evidence, idea signatures, and method words
    to keep that lens from collapsing into generic persona prompting?
    """

    profiles = profiles if profiles is not None else load_expert_lens_profiles(DEFAULT_EXPERT_LENS_CONFIG)
    documents = expert_corpus_documents if expert_corpus_documents is not None else build_expert_corpus_seed(profiles=profiles)["expert_corpus_documents"]
    signatures = expert_idea_signatures if expert_idea_signatures is not None else build_expert_corpus_seed(profiles=profiles)["expert_idea_signatures"]
    docs_by_lens: dict[str, list[dict[str, Any]]] = {}
    for document in documents:
        if not isinstance(document, dict):
            continue
        for lens_id in _lens_ids_for_document(document):
            docs_by_lens.setdefault(lens_id, []).append(document)
    sigs_by_lens: dict[str, list[dict[str, Any]]] = {}
    for signature in signatures:
        if not isinstance(signature, dict):
            continue
        lens_id = str(signature.get("lens_id") or "").strip()
        if lens_id:
            sigs_by_lens.setdefault(lens_id, []).append(signature)

    lens_coverages: list[dict[str, Any]] = []
    for profile in profiles:
        lens_id = str(profile.get("id") or "").strip()
        lens_docs = docs_by_lens.get(lens_id, [])
        lens_sigs = sigs_by_lens.get(lens_id, [])
        seed_docs = [
            document
            for document in lens_docs
            if str(document.get("corpus_role") or "") == "profile_discovery_seed"
        ]
        eligible_docs = [
            document
            for document in lens_docs
            if str(document.get("corpus_role") or "") != "profile_discovery_seed"
            and document.get("method_evidence_eligible") is True
        ]
        confident_docs = [
            document
            for document in eligible_docs
            if isinstance(document.get("confidence"), (int, float))
            and not isinstance(document.get("confidence"), bool)
            and float(document["confidence"]) >= _PRODUCTION_CONFIDENCE_MIN
        ]
        eligible_sigs = [
            signature
            for signature in lens_sigs
            if str(signature.get("corpus_role") or "") != "profile_discovery_seed"
            and signature.get("method_evidence_eligible") is True
        ]
        source_types = sorted(
            {
                str(document.get("document_type") or document.get("source_type") or "unknown")
                for document in confident_docs
            }
        )
        discovery_source_types = sorted(
            {
                str(document.get("document_type") or document.get("source_type") or "unknown")
                for document in lens_docs
            }
        )
        trust_tiers = sorted({str(document.get("trust_tier") or "unknown") for document in confident_docs})
        discovery_trust_tiers = sorted(
            {str(document.get("trust_tier") or "unknown") for document in lens_docs}
        )
        primary_docs = [
            document
            for document in confident_docs
            if bool(document.get("primary_source"))
            or str(document.get("trust_tier") or "").lower() in {"primary", "official"}
        ]
        commentary_docs = [
            document for document in confident_docs if str(document.get("trust_tier") or "").lower() == "commentary"
        ]
        discovery_primary_docs = [
            document
            for document in lens_docs
            if str(document.get("trust_tier") or "").lower() in {"primary", "official", "direct"}
        ]
        discovery_commentary_docs = [
            document
            for document in lens_docs
            if str(document.get("trust_tier") or "").lower() == "commentary"
        ]
        evidence_text = "\n".join(
            [
                *[_document_text(document) for document in confident_docs],
                *[_signature_text(signature) for signature in eligible_sigs],
            ]
        ).lower()
        evidence_tokens = _operator_tokens(evidence_text)
        discovery_text = "\n".join(
            [
                json.dumps(
                    {
                        "research_school": profile.get("research_school"),
                        "method_priors": profile.get("method_priors"),
                        "long_horizon_questions": profile.get("long_horizon_questions"),
                        "required_output_focus": profile.get("required_output_focus"),
                        "transfer_patterns": profile.get("transfer_patterns"),
                        "task_rubric": profile.get("task_rubric"),
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                *[_document_text(document) for document in lens_docs],
                *[_signature_text(signature) for signature in lens_sigs],
            ]
        ).lower()
        discovery_tokens = _operator_tokens(discovery_text)
        try:
            operator_contract = operator_contract_from_profile(profile)
        except ValueError:
            operator_contract = {
                "operator_id": None,
                "research_object": None,
                "must_generate": [],
            }
        must_generate = list(operator_contract.get("must_generate") or [])
        def coverage(tokens_to_check: set[str]) -> tuple[float, list[dict[str, Any]]]:
            items: list[dict[str, Any]] = []
            covered_count = 0
            for item in must_generate:
                tokens = _operator_tokens(item)
                matched = sorted(tokens & tokens_to_check)
                covered = bool(matched)
                if covered:
                    covered_count += 1
                items.append(
                    {
                        "item": item,
                        "tokens": sorted(tokens),
                        "matchedTokens": matched,
                        "status": "covered" if covered else "missing",
                    }
                )
            score = covered_count / len(must_generate) if must_generate else 0.0
            return score, items

        operator_coverage, operator_items = coverage(evidence_tokens)
        discovery_operator_coverage, discovery_operator_items = coverage(discovery_tokens)
        checks = {
            "has_production_method_evidence": bool(confident_docs),
            "has_known_evidence_confidence": bool(confident_docs),
            "has_min_documents": len(confident_docs) >= min_documents_per_lens,
            "has_primary_document": len(primary_docs) >= min_primary_documents_per_lens,
            "has_source_type_diversity": len(source_types) >= min_source_types_per_lens,
            "has_idea_signature": len(eligible_sigs) >= min_signatures_per_lens,
            "has_negative_or_contrasting_evidence": any(
                bool(document.get("negative_evidence")) for document in confident_docs
            ),
            "not_commentary_only": bool(confident_docs) and len(commentary_docs) < len(confident_docs),
            "has_operator_contract": bool(operator_contract.get("operator_id")),
            "operator_coverage_passed": operator_coverage >= min_operator_coverage,
        }
        discovery_checks = {
            "has_min_documents": len(lens_docs) >= min_documents_per_lens,
            "has_primary_document": len(discovery_primary_docs) >= min_primary_documents_per_lens,
            "has_source_type_diversity": len(discovery_source_types) >= min_source_types_per_lens,
            "has_idea_signature": len(lens_sigs) >= min_signatures_per_lens,
            "not_commentary_only": bool(lens_docs)
            and len(discovery_commentary_docs) < len(lens_docs),
            "has_operator_contract": bool(operator_contract.get("operator_id")),
            "operator_coverage_passed": discovery_operator_coverage >= min_operator_coverage,
        }
        lens_coverages.append(
            {
                "lensId": lens_id,
                "status": "pass" if all(discovery_checks.values()) else "fail",
                "productionReadinessStatus": "pass" if all(checks.values()) else "fail",
                "documentCount": len(lens_docs),
                "seedOnlyDocumentCount": len(seed_docs),
                "evidenceEligibleDocumentCount": len(eligible_docs),
                "confidenceKnownDocumentCount": len(confident_docs),
                "primaryDocumentCount": len(discovery_primary_docs),
                "productionPrimaryDocumentCount": len(primary_docs),
                "commentaryDocumentCount": len(discovery_commentary_docs),
                "productionCommentaryDocumentCount": len(commentary_docs),
                "sourceTypes": discovery_source_types,
                "productionSourceTypes": source_types,
                "trustTiers": discovery_trust_tiers,
                "productionTrustTiers": trust_tiers,
                "ideaSignatureCount": len(lens_sigs),
                "evidenceEligibleIdeaSignatureCount": len(eligible_sigs),
                "operatorId": operator_contract.get("operator_id"),
                "operatorResearchObject": operator_contract.get("research_object"),
                "operatorCoverage": round(discovery_operator_coverage, 4),
                "operatorItems": discovery_operator_items,
                "productionOperatorCoverage": round(operator_coverage, 4),
                "productionOperatorItems": operator_items,
                "discoveryChecks": discovery_checks,
                "checks": checks,
            }
        )

    failed = [item for item in lens_coverages if item["status"] != "pass"]
    production_failed = [
        item for item in lens_coverages if item["productionReadinessStatus"] != "pass"
    ]
    return {
        "schemaVersion": 1,
        "status": "pass" if not failed else "fail",
        "productionReadinessStatus": "pass" if not production_failed else "fail",
        "summary": {
            "profileCount": len(profiles),
            "lensPassCount": len(lens_coverages) - len(failed),
            "lensFailCount": len(failed),
            "productionReadyCount": len(lens_coverages) - len(production_failed),
            "productionNotReadyCount": len(production_failed),
            "documentCount": len(documents),
            "ideaSignatureCount": len(signatures),
            "minDocumentsPerLens": min_documents_per_lens,
            "minPrimaryDocumentsPerLens": min_primary_documents_per_lens,
            "minSourceTypesPerLens": min_source_types_per_lens,
            "minSignaturesPerLens": min_signatures_per_lens,
            "minOperatorCoverage": min_operator_coverage,
        },
        "lensCoverage": lens_coverages,
        "failedLensIds": [item["lensId"] for item in failed],
        "productionNotReadyLensIds": [item["lensId"] for item in production_failed],
    }


def _row_dict(row: sqlite3.Row | tuple[Any, ...], columns: list[str]) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return dict(row)
    return {column: row[index] for index, column in enumerate(columns)}


def _json_dict(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _json_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _text_from_ref(path: str | None, *, limit: int = 12000) -> str:
    if not path:
        return ""
    try:
        ref = Path(path)
        if not ref.exists() or not ref.is_file():
            return ""
        return ref.read_text(encoding="utf-8", errors="ignore")[:limit].strip()
    except OSError:
        return ""


def _evidence_valid_from(
    document: dict[str, Any],
    *,
    created_at: object,
    updated_at: object,
) -> tuple[str | None, str | None]:
    """Return a dated evidence boundary without pretending ingestion is publication.

    Explicit publication metadata wins. The runtime observation date is only a
    final fallback so a fetched corpus record remains temporally auditable even
    when the upstream page does not expose a publication date.
    """

    explicit = str(document.get("valid_from") or "").strip()
    if explicit:
        return explicit, "explicit_valid_from"

    citation = document.get("citation_metadata")
    metadata = document.get("metadata")
    provenance = document.get("provenance")
    candidates = (
        ("published_at", document.get("published_at")),
        ("publication_date", document.get("publication_date")),
        ("date", document.get("date")),
        (
            "citation_metadata.publication_date",
            citation.get("publication_date") if isinstance(citation, dict) else None,
        ),
        (
            "citation_metadata.published_at",
            citation.get("published_at") if isinstance(citation, dict) else None,
        ),
        (
            "metadata.publication_date",
            metadata.get("publication_date") if isinstance(metadata, dict) else None,
        ),
        (
            "metadata.published_at",
            metadata.get("published_at") if isinstance(metadata, dict) else None,
        ),
        (
            "provenance.published_at",
            provenance.get("published_at") if isinstance(provenance, dict) else None,
        ),
        ("runtime_created_at", created_at),
        ("runtime_updated_at", updated_at),
    )
    for basis, value in candidates:
        match = _ISO_DATE_PATTERN.search(str(value or ""))
        if match:
            return match.group(1), basis
    return None, None


def load_expert_corpus_from_db(
    conn: sqlite3.Connection,
    *,
    fallback_to_seed: bool = True,
    max_documents: int = 240,
    max_signatures: int = 160,
) -> dict[str, Any]:
    """Load the runtime expert corpus that has already been synced into SQLite.

    The expert-lens loop should prefer corpus documents collected or expanded by
    the pipeline over static profile prompts. When the DB has no corpus yet, the
    seed remains a useful bootstrap fallback so dynamic runs do not silently lose
    all lens context.
    """

    doc_cur = conn.execute(
        """
        SELECT id, lens_id, source_person_id, source_id, source_url, document_type, trust_tier,
               title, abstract_or_summary, text_chunk_ref, citation_metadata_json, raw_json,
               created_at, updated_at
        FROM expert_corpus_documents
        ORDER BY
          CASE trust_tier
            WHEN 'primary' THEN 0
            WHEN 'official' THEN 1
            WHEN 'direct' THEN 2
            WHEN 'candidate' THEN 3
            WHEN 'commentary' THEN 4
            ELSE 5
          END,
          updated_at DESC
        LIMIT ?
        """,
        (max_documents,),
    )
    doc_columns = [column[0] for column in doc_cur.description or []]
    documents: list[dict[str, Any]] = []
    for row in doc_cur.fetchall():
        fields = _row_dict(row, doc_columns)
        raw = _json_dict(fields.get("raw_json"))
        document = dict(raw) if raw else {}
        document.update(
            {
                "id": fields.get("id"),
                "document_id": fields.get("id"),
                "lens_id": fields.get("lens_id"),
                "lens_ids": [fields.get("lens_id")] if fields.get("lens_id") else [],
                "source_person_id": fields.get("source_person_id"),
                "source_id": fields.get("source_id"),
                "evidence_id": fields.get("source_id"),
                "source_url": fields.get("source_url"),
                "document_type": fields.get("document_type"),
                "trust_tier": fields.get("trust_tier"),
                "title": fields.get("title"),
                "abstract_or_summary": fields.get("abstract_or_summary"),
                "text_chunk_ref": fields.get("text_chunk_ref"),
                "citation_metadata": _json_dict(fields.get("citation_metadata_json")),
            }
        )
        if not str(document.get("text") or "").strip():
            document["text"] = _text_from_ref(fields.get("text_chunk_ref")) or str(fields.get("abstract_or_summary") or "")
        valid_from, valid_from_basis = _evidence_valid_from(
            document,
            created_at=fields.get("created_at"),
            updated_at=fields.get("updated_at"),
        )
        if not str(document.get("valid_from") or "").strip() and valid_from:
            document["valid_from"] = valid_from
        document["_runtime_corpus"] = {
            "source": "sqlite",
            "created_at": fields.get("created_at"),
            "updated_at": fields.get("updated_at"),
            "valid_from_basis": valid_from_basis,
        }
        documents.append(document)

    sig_cur = conn.execute(
        """
        SELECT id, lens_id, source_person_id, evidence_ids_json, long_term_problem, method_pattern,
               evaluation_preference, favored_failure_mode, anti_pattern, transfer_pattern,
               signature_json, created_at, updated_at
        FROM expert_idea_signatures
        ORDER BY updated_at DESC
        LIMIT ?
        """,
        (max_signatures,),
    )
    sig_columns = [column[0] for column in sig_cur.description or []]
    signatures: list[dict[str, Any]] = []
    for row in sig_cur.fetchall():
        fields = _row_dict(row, sig_columns)
        signature_json = _json_dict(fields.get("signature_json"))
        signature = {
            "id": fields.get("id"),
            "signature_id": fields.get("id"),
            "lens_id": fields.get("lens_id"),
            "source_person_id": fields.get("source_person_id"),
            "evidence_ids": _json_list(fields.get("evidence_ids_json")),
            "long_term_problem": fields.get("long_term_problem"),
            "method_pattern": fields.get("method_pattern"),
            "evaluation_preference": fields.get("evaluation_preference"),
            "favored_failure_mode": fields.get("favored_failure_mode"),
            "anti_pattern": fields.get("anti_pattern"),
            "transfer_pattern": fields.get("transfer_pattern"),
            "signature_json": signature_json,
            "corpus_role": signature_json.get("corpus_role") or "unclassified",
            "method_evidence_eligible": signature_json.get("method_evidence_eligible") is True,
            "confidence": signature_json.get("confidence"),
            "negative_evidence": bool(signature_json.get("negative_evidence", False)),
            "_runtime_corpus": {
                "source": "sqlite",
                "created_at": fields.get("created_at"),
                "updated_at": fields.get("updated_at"),
            },
        }
        signatures.append(signature)

    if (documents or signatures) or not fallback_to_seed:
        return {
            "expert_corpus_documents": documents,
            "expert_idea_signatures": signatures,
            "expert_corpus_source": "sqlite",
            "expert_corpus_document_count": len(documents),
            "expert_idea_signature_count": len(signatures),
        }

    seed = build_expert_corpus_seed()
    return {
        **seed,
        "expert_corpus_source": "seed_fallback",
        "expert_corpus_document_count": len(seed.get("expert_corpus_documents") or []),
        "expert_idea_signature_count": len(seed.get("expert_idea_signatures") or []),
    }


def _atomic_expert_corpus_sync(func: Any) -> Any:
    @wraps(func)
    def wrapped(conn: sqlite3.Connection, *args: Any, **kwargs: Any) -> Any:
        savepoint = "expert_corpus_sync"
        conn.execute(f"SAVEPOINT {savepoint}")
        try:
            result = func(conn, *args, **kwargs)
        except BaseException:
            conn.execute(f"ROLLBACK TO {savepoint}")
            conn.execute(f"RELEASE {savepoint}")
            raise
        conn.execute(f"RELEASE {savepoint}")
        conn.commit()
        return result

    return wrapped


@_atomic_expert_corpus_sync
def sync_expert_corpus_seed(conn: sqlite3.Connection, seed: dict[str, list[dict[str, Any]]]) -> dict[str, int]:
    now = utc_now()
    doc_count = 0
    sig_count = 0
    for document in seed.get("expert_corpus_documents") or []:
        existing_document = None
        if document.get("source_id") is not None and document.get("source_url") is not None:
            existing_document = conn.execute(
                """
                SELECT id
                FROM expert_corpus_documents
                WHERE lens_id=? AND source_id=? AND source_url=? AND document_type=?
                LIMIT 1
                """,
                (
                    document["lens_id"],
                    document.get("source_id"),
                    document.get("source_url"),
                    document["document_type"],
                ),
            ).fetchone()
        document_id = (
            str(existing_document[0])
            if existing_document is not None
            else str(document["id"])
        )
        persisted_document = {
            **document,
            "id": document_id,
            "document_id": document_id,
        }
        conn.execute(
            """
            INSERT INTO expert_corpus_documents
              (id, lens_id, source_person_id, source_id, source_url, document_type, trust_tier,
               title, abstract_or_summary, text_chunk_ref, citation_metadata_json, raw_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              lens_id = excluded.lens_id,
              source_person_id = excluded.source_person_id,
              source_id = excluded.source_id,
              source_url = excluded.source_url,
              document_type = excluded.document_type,
              trust_tier = excluded.trust_tier,
              title = excluded.title,
              abstract_or_summary = excluded.abstract_or_summary,
              text_chunk_ref = excluded.text_chunk_ref,
              citation_metadata_json = excluded.citation_metadata_json,
              raw_json = excluded.raw_json,
              updated_at = excluded.updated_at
            """,
            (
                persisted_document["id"],
                persisted_document["lens_id"],
                persisted_document["source_person_id"],
                persisted_document.get("source_id"),
                persisted_document.get("source_url"),
                persisted_document["document_type"],
                persisted_document["trust_tier"],
                persisted_document["title"],
                persisted_document["abstract_or_summary"],
                persisted_document.get("text_chunk_ref"),
                json.dumps(persisted_document.get("citation_metadata") or {}, ensure_ascii=False, sort_keys=True),
                json.dumps(persisted_document, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        doc_count += 1
    for signature in seed.get("expert_idea_signatures") or []:
        existing_signature = conn.execute(
            """
            SELECT id
            FROM expert_idea_signatures
            WHERE lens_id=? AND method_pattern=? AND transfer_pattern IS ?
            LIMIT 1
            """,
            (
                signature["lens_id"],
                signature["method_pattern"],
                signature.get("transfer_pattern"),
            ),
        ).fetchone()
        signature_id = (
            str(existing_signature[0])
            if existing_signature is not None
            else str(signature["id"])
        )
        conn.execute(
            """
            INSERT INTO expert_idea_signatures
              (id, lens_id, source_person_id, evidence_ids_json, long_term_problem, method_pattern,
               evaluation_preference, favored_failure_mode, anti_pattern, transfer_pattern,
               signature_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              evidence_ids_json = excluded.evidence_ids_json,
              long_term_problem = excluded.long_term_problem,
              evaluation_preference = excluded.evaluation_preference,
              favored_failure_mode = excluded.favored_failure_mode,
              anti_pattern = excluded.anti_pattern,
              signature_json = excluded.signature_json,
              updated_at = excluded.updated_at
            """,
            (
                signature_id,
                signature["lens_id"],
                signature["source_person_id"],
                json.dumps(signature.get("evidence_ids") or [], ensure_ascii=False, sort_keys=True),
                signature["long_term_problem"],
                signature["method_pattern"],
                signature.get("evaluation_preference"),
                signature.get("favored_failure_mode"),
                signature.get("anti_pattern"),
                signature.get("transfer_pattern"),
                json.dumps(signature.get("signature_json") or {}, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        sig_count += 1
    return {"expert_corpus_documents": doc_count, "expert_idea_signatures": sig_count}
