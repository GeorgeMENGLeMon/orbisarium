from __future__ import annotations

import base64
import datetime as dt
import hashlib
import io
import json
import os
import re
import ssl
import sqlite3
import subprocess
import tarfile
import time
import urllib.error
import urllib.parse
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from getinfo.collectors.common import (
    ensure_runtime_source,
    fetch_json,
    fetch_public_url_bytes,
    fetch_public_url_text,
    fetch_url_bytes,
    fetch_url_text,
    fetch_xml,
    insert_raw_normalized_event,
    strip_html,
    trim_text,
)
from getinfo.intelligence.ai_agents import run_ai_json_agent
from getinfo.intelligence.agent_systems_retrieval import build_agent_systems_branch_pack
from getinfo.intelligence.document_grounding import ensure_source_documents
from getinfo.intelligence.expert_corpus_graph import project_expert_corpus_graph
from getinfo.intelligence.exploration_policy import (
    load_exploration_depth_policy,
    resolve_exploration_depth_budget,
)
from getinfo.intelligence.exploration_scheduler import task_execution_sort_key
from getinfo.harness.blackboard import ResearchBlackboard
from getinfo.harness.capabilities import (
    CapabilityRequirements,
    CostEstimate,
    ModelCapabilities,
    ModelRequest,
    ModelResponse,
    ProviderHealth,
    ProviderUsage,
    RoutingPolicy,
)
from getinfo.harness.contracts import (
    ContextBudget,
    ExecutionPermit,
    Observation,
    TaskNode,
    ToolCallRequest,
    ToolCallResult,
)
from getinfo.harness.drivers import ModelRegistry
from getinfo.harness.orchestrator import (
    GatewayBudgetExceeded,
    GatewayPolicyError,
    GovernedExecutionGateway,
    WorkerProgram,
)
from getinfo.investigation import (
    CanonicalSourceIdentity,
    EvidenceClaim,
    EvidenceContradiction,
    EvidenceSet,
    GovernedStageReceipt,
    InvestigationContract,
    InvestigationChildRequest,
    InvestigationLoop,
    InvestigationRoundOutcome,
    InvestigationSynthesisOutcome,
    canonical_source_identity,
    load_verified_investigation_journal,
    stage_failure_status,
)
from getinfo.runtime.env import load_runtime_env_files
from getinfo.sources.identity import canonicalize_url
from getinfo.utils import append_jsonl, utc_now, write_json

ARXIV_API = "https://export.arxiv.org/api/query"
OPENALEX_API = "https://api.openalex.org/works"
BRAVE_API = "https://api.search.brave.com/res/v1/web/search"
BING_RSS_API = "https://www.bing.com/search"

READABLE_EVIDENCE_SOURCE_TYPES = frozenset(
    {
        "official_document",
        "paper_fulltext",
        "source_document",
        "source_fulltext",
        "github_repo",
        "repository_history",
        "issue_tracker",
    }
)
HN_API = "https://hn.algolia.com/api/v1/search"
GITHUB_REPO_SEARCH_API = "https://api.github.com/search/repositories"
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}
FOLLOWUP_QUERY_PHRASE = "follow-up evidence code papers contradictions"
PRIVATE_SOURCE_TASK_TYPES = {
    "zhihu_private_item_deep_research",
    "zhihu_private_content_deep_research",
    "x_private_item_deep_research",
    "x_private_content_deep_research",
}
_BOUNDED_NEGATIVE_TASK_TYPES = {
    "benchmark_protocol_backfill",
    "dataset_provenance_search",
    "mechanism_ablation_search",
    "official_results_search",
    "paper_lineage_backfill",
    "paper_lineage_search",
    "reproduction_or_experiment_probe",
    "reproduction_probe",
    "source_repository_reread",
}
_EXPERT_PROFILE_OR_DISCOVERY_TYPES = {
    "github_profile",
    "google_scholar",
    "linkedin_profile",
    "official_lab_profile",
    "paper_author_watch",
    "personal_homepage",
    "personal_x",
    "x",
}


def _effective_allow_noncritical_gaps(task_json: Mapping[str, Any]) -> bool:
    """Apply current completion policy to persisted exploration contracts.

    Atomic evidence tasks may outlive the release that created them.  Their
    purpose is to capture one bounded evidence product, so low/medium source
    inconsistencies should remain visible without invalidating the capture.
    Material high/critical contradictions are still enforced by the typed
    investigation completion gate.
    """

    return (
        str(task_json.get("contract_version") or "") == "atomic_exploration_v1"
        or bool(task_json.get("allow_noncritical_gaps", False))
    )


def _is_task_progress_contradiction(raw: Mapping[str, Any]) -> bool:
    scope = str(raw.get("contradiction_scope") or "").strip().lower()
    if scope in {"task_progress", "acceptance_process", "critic_disagreement"}:
        return True
    text = " ".join(
        str(raw.get(key) or "").casefold()
        for key in ("claim", "proposition", "counterpoint", "counterclaim")
    )
    readiness_markers = (
        "deterministic critique",
        "deterministic gate",
        "atomic acceptance",
        "task converged",
    )
    # A deterministic/task-readiness observation is orchestration feedback,
    # never a conflict between grounded source claims.  It may become a
    # blocking acceptance gap, but must not enter the evidence contradiction
    # ledger where it would incorrectly stop synthesis.
    return any(marker in text for marker in readiness_markers)


_EXPERT_ITEM_LEVEL_METHOD_TYPES = {
    "blog_post",
    "github_repo",
    "lab_publication",
    "paper",
    "paper_index",
    "person_article",
    "research_article",
    "talk_transcript",
    "video_transcript",
}


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def _loads(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _allows_bounded_negative_findings(task: dict[str, Any]) -> bool:
    payload = _loads(str(task.get("task_json") or ""))
    if "allow_bounded_negative_findings" in payload:
        return bool(payload.get("allow_bounded_negative_findings"))
    return str(task.get("task_type") or "") in _BOUNDED_NEGATIVE_TASK_TYPES


def _normalize_generated_query(raw_query: str, *, max_length: int = 360) -> str:
    """Keep generated follow-up queries from accumulating boilerplate loops."""

    query = re.sub(r"\s+", " ", str(raw_query or "")).strip()
    if not query:
        return ""
    phrase_pattern = re.compile(
        r"(?:\s*\bfollow-up evidence code papers contradictions\b)+",
        flags=re.IGNORECASE,
    )
    query = phrase_pattern.sub(f" {FOLLOWUP_QUERY_PHRASE}", query).strip()
    tokens = query.split()
    deduped: list[str] = []
    for token in tokens:
        if len(deduped) >= 2 and deduped[-1].lower() == token.lower() == deduped[-2].lower():
            continue
        deduped.append(token)
    query = " ".join(deduped)
    return trim_text(query, max_length)


def _compact_provider_query(raw_query: str, *, task: dict[str, Any] | None = None, max_length: int = 180) -> str:
    """Turn long private/source text into a provider-safe search query.

    Exploration tasks may originate from full article titles or extracted
    heading lists. Search APIs need a concise title/entity query, not an entire
    document outline.
    """

    payload = _loads(str((task or {}).get("task_json") or "")) if task else {}
    candidates = [
        raw_query,
        payload.get("source_title"),
        payload.get("title"),
        payload.get("query"),
    ]
    query = next((str(item).strip() for item in candidates if str(item or "").strip()), "")
    query = re.sub(r"https?://\S+", " ", query)
    query = re.sub(r"[\n\r\t]+", " ", query)
    query = re.sub(r"\s+", " ", query).strip()
    if not query:
        return ""
    split_markers = (
        " 总结 ",
        " 附",
        " Reference",
        " reference",
        " 目录",
        " Table of Contents",
        " 连续批处理",
        " Paged Attention",
    )
    for marker in split_markers:
        if marker in query and len(query) > max_length:
            query = query.split(marker, 1)[0].strip()
    if len(query) > max_length:
        query = re.split(r"\s+\d+[.、]\s*", query, maxsplit=1)[0].strip()
    if len(query) > max_length:
        tokens = query.split()
        if len(tokens) <= 1:
            query = query[:max_length].rstrip()
        else:
            compact: list[str] = []
            for token in tokens:
                candidate = " ".join([*compact, token])
                if len(candidate) > max_length:
                    break
                compact.append(token)
            query = " ".join(compact) or query[:max_length].rstrip()
    return _normalize_generated_query(query, max_length=max_length)


def _query_for_provider(provider_name: str, query: str) -> str:
    """Translate a research question into the provider's native query shape.

    Web search operators are useful to Brave/Bing but are invalid or noisy when
    forwarded verbatim to repository and scholarly APIs. Exact identifiers are
    intentionally preferred because they produce auditable captures instead of
    another fuzzy search result.
    """

    normalized = _normalize_generated_query(query, max_length=240)
    if provider_name == "github_repos":
        explicit_repo = re.search(
            r"(?:site:|https?://)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)",
            normalized,
            re.I,
        )
        if explicit_repo:
            owner = explicit_repo.group(1)
            repo = explicit_repo.group(2).removesuffix(".git")
            return f"https://github.com/{owner}/{repo}"
        normalized = re.sub(r"\bsite:github\.com\b", " ", normalized, flags=re.I)
        normalized = re.sub(r"https?://github\.com/?", " ", normalized, flags=re.I)
    elif provider_name == "arxiv_api":
        arxiv_id = re.search(
            r"(?:arxiv(?:\.org/(?:abs|pdf|html)/|\s*[:#]?\s*)?)(\d{4}\.\d{4,5})(?:v\d+)?",
            normalized,
            re.I,
        )
        if arxiv_id:
            return f"id:{arxiv_id.group(1)}"
        normalized = re.sub(r"\bsite:arxiv\.org\b", " ", normalized, flags=re.I)
        normalized = re.sub(r"https?://arxiv\.org/?", " ", normalized, flags=re.I)
    elif provider_name == "openalex":
        normalized = re.sub(r"\bsite:(?:arxiv\.org|openalex\.org)\b", " ", normalized, flags=re.I)

    normalized = re.sub(r"\s+", " ", normalized).strip()
    return _normalize_generated_query(normalized, max_length=180)


_DISCOVERY_QUERY_STOPWORDS = {
    "about",
    "after",
    "against",
    "agent",
    "agents",
    "and",
    "benchmark",
    "code",
    "evidence",
    "for",
    "from",
    "implementation",
    "official",
    "paper",
    "research",
    "results",
    "site",
    "the",
    "with",
}


def _prefilter_provider_results(
    provider_name: str,
    query: str,
    results: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Reject obvious Bing RSS scope drift before it reaches model context/storage.

    Bing's keyless RSS endpoint is useful as a last-resort discovery route but
    occasionally returns unrelated or unsafe pages. This conservative gate is
    intentionally limited to Bing and only activates when the query contains
    enough discriminative terms or an explicit site constraint.
    """

    if provider_name != "bing_rss" or not results:
        return list(results), []
    site_hosts = {
        match.lower().rstrip(".")
        for match in re.findall(r"\bsite:([A-Za-z0-9.-]+)", query, flags=re.I)
    }
    terms = {
        token.lower()
        for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,}", query)
        if token.lower() not in _DISCOVERY_QUERY_STOPWORDS
        and not token.lower().startswith(("http", "www"))
        and ".com" not in token.lower()
        and ".org" not in token.lower()
        and ".ai" not in token.lower()
    }
    if not site_hosts and len(terms) < 2:
        return list(results), []
    minimum_hits = 1 if len(terms) < 4 else 2
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for result in results:
        url = str(result.get("url") or "").strip()
        host = (urllib.parse.urlsplit(url).hostname or "").lower().rstrip(".")
        if site_hosts:
            host_match = any(host == target or host.endswith(f".{target}") for target in site_hosts)
            if host_match:
                accepted.append(result)
            else:
                rejected.append(result)
            continue
        searchable = " ".join(
            str(result.get(key) or "")
            for key in ("title", "summary", "url")
        ).lower()
        hits = sum(1 for term in terms if term in searchable)
        (accepted if hits >= minimum_hits else rejected).append(result)
    return accepted, rejected


def _continuation_query_for(task_query: str) -> str:
    query = _normalize_generated_query(task_query, max_length=300)
    if not query:
        return FOLLOWUP_QUERY_PHRASE
    if FOLLOWUP_QUERY_PHRASE in query.lower():
        return _normalize_generated_query(query)
    return _normalize_generated_query(f"{query} {FOLLOWUP_QUERY_PHRASE}")


def _prioritize_follow_up_queries(
    queries: list[str],
    *,
    task_type: str,
    max_follow_up_queries: int,
) -> list[str]:
    """Keep task-specific research gaps ahead of generic continuation queries."""

    deduped = list(dict.fromkeys(query for query in queries if str(query).strip()))
    if task_type == "person_article_backfill":
        priority_phrases = (
            "original article author homepage",
            "github implementation demo code",
            "arxiv openalex paper method lineage",
            "arxiv paper method lineage",
            "discussion reaction hacker news expert commentary",
            "experiment prototype benchmark workflow build opportunity",
        )

        def score(query: str) -> tuple[int, str]:
            lowered = query.lower()
            for idx, phrase in enumerate(priority_phrases):
                if phrase in lowered:
                    return (idx, query)
            return (len(priority_phrases), query)

        deduped = sorted(deduped, key=score)
    return deduped[:max_follow_up_queries]


def _gap_link_follow_up_queries(
    *,
    task: dict[str, Any],
    evidence: list[dict[str, Any]],
    gaps: list[str],
    limit: int,
) -> list[str]:
    """Compile semantic evidence gaps into exact linked-document reads."""

    if limit < 1 or not gaps:
        return []
    candidates: dict[str, str] = {}
    for result in evidence:
        raw = result.get("raw") if isinstance(result.get("raw"), dict) else {}
        text = "\n".join(
            str(value or "")
            for value in (
                raw.get("body"),
                raw.get("document_text"),
                raw.get("text"),
                result.get("summary"),
            )
            if str(value or "").strip()
        )
        for match in re.finditer(
            r"\[([^\]]+)\]\((https?://[^\s)<>]+)\)",
            text,
            flags=re.I,
        ):
            label = " ".join(match.group(1).split())
            url = match.group(2).rstrip(".,;:")
            candidates.setdefault(url, label)
    if not candidates:
        return []

    stopwords = _DISCOVERY_QUERY_STOPWORDS | {
        "missing",
        "retrieved",
        "evidence",
        "page",
        "pages",
        "current",
        "requested",
        "detailed",
        "official",
        "support",
        "unsupported",
    }
    scored: list[tuple[int, str, str]] = []
    for gap in gaps:
        normalized_gap = " ".join(
            re.findall(r"[A-Za-z0-9]+", gap.casefold())
        )
        gap_terms = {
            token.casefold()
            for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,}", gap)
            if token.casefold() not in stopwords
        }
        for url, label in candidates.items():
            searchable = f"{label} {urllib.parse.unquote(url)}".casefold()
            hits = sum(1 for token in gap_terms if token in searchable)
            normalized_label = " ".join(
                re.findall(r"[A-Za-z0-9]+", label.casefold())
            )
            explicit_label_bonus = (
                4
                if normalized_label and normalized_label in normalized_gap
                else 0
            )
            score = hits + explicit_label_bonus
            if score:
                scored.append((score, url, gap))
    if not scored:
        return []
    scored.sort(key=lambda item: (-item[0], item[1], item[2]))
    queries: list[str] = []
    used_urls: set[str] = set()
    for _score, url, gap in scored:
        if url in used_urls:
            continue
        used_urls.add(url)
        queries.append(
            _normalize_generated_query(
                f"{url} Resolve this exact evidence gap: {gap}",
                max_length=500,
            )
        )
        if len(queries) >= limit:
            break
    return queries


def _dict_rows(cursor: sqlite3.Cursor) -> list[dict[str, Any]]:
    columns = [str(item[0]) for item in (cursor.description or [])]
    rows = cursor.fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        if isinstance(row, sqlite3.Row):
            out.append(dict(row))
        else:
            out.append(dict(zip(columns, row)))
    return out


def _result(
    *,
    provider: str,
    title: str,
    url: str,
    summary: str,
    source_type: str,
    raw: dict[str, Any] | None = None,
    published_at: str | None = None,
    score_hint: float = 0.5,
) -> dict[str, Any]:
    return {
        "provider": provider,
        "title": trim_text(title, 280),
        "url": url,
        "summary": trim_text(summary, 900),
        "source_type": source_type,
        "raw": raw or {},
        "published_at": published_at,
        "score_hint": score_hint,
    }


def _sample_analysis_text(text: str, *, limit: int) -> str:
    clean = str(text or "").strip()
    if len(clean) <= limit:
        return clean
    separator = "\n\n[... middle excerpt ...]\n\n"
    tail_separator = "\n\n[... final excerpt ...]\n\n"
    usable = max(300, limit - len(separator) - len(tail_separator))
    segment = max(100, usable // 3)
    middle_start = max(0, (len(clean) // 2) - (segment // 2))
    sampled = "".join(
        (
            clean[:segment],
            separator,
            clean[middle_start : middle_start + segment],
            tail_separator,
            clean[-segment:],
        )
    )
    return sampled[:limit]


def _analysis_evidence_pack_items(
    evidence: list[dict[str, Any]],
    *,
    limit: int = 20,
    total_chars: int = 100_000,
    per_item_chars: int = 12_000,
) -> list[dict[str, Any]]:
    """Build a bounded model context that actually includes captured source text."""

    indexed = list(enumerate(evidence))

    def priority(entry: tuple[int, dict[str, Any]]) -> tuple[int, int]:
        index, item = entry
        source_type = str(item.get("source_type") or "")
        provider = str(item.get("provider") or "")
        is_direct_document = (
            provider == "direct_source_fetch"
            and source_type in READABLE_EVIDENCE_SOURCE_TYPES
        )
        return (0 if is_direct_document else 1, index)

    remaining = max(0, int(total_chars))
    packed: list[dict[str, Any]] = []
    for _, item in sorted(indexed, key=priority)[: max(0, int(limit))]:
        if remaining <= 0:
            break
        raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
        body = str(raw.get("body") or raw.get("document_text") or item.get("summary") or "")
        item_limit = min(max(300, int(per_item_chars)), remaining)
        excerpt = _sample_analysis_text(body, limit=item_limit)
        immutable_provenance = {
            key: raw.get(key)
            for key in (
                "repository",
                "path",
                "immutable_source_url",
                "repository_commit_sha",
                "git_blob_sha",
                "source_bytes_sha256",
                "captured_at",
            )
            if raw.get(key)
        }
        if immutable_provenance:
            immutable_provenance["line_count"] = len(body.splitlines())
        packed_item = {
            "provider": item.get("provider"),
            "title": item.get("title"),
            "url": item.get("url"),
            "summary": item.get("summary"),
            "content_excerpt": excerpt,
            "source_type": item.get("source_type"),
            "content_char_count": len(body),
            "content_truncated_for_context": len(body) > len(excerpt),
        }
        if immutable_provenance:
            packed_item["immutable_provenance"] = immutable_provenance
        packed.append(packed_item)
        remaining -= len(excerpt)
    return packed


def _source_platform_from_url(url: str, provider: str) -> str:
    host = urllib.parse.urlparse(url).netloc.lower()
    if "github.com" in host:
        return "github"
    if "arxiv.org" in host:
        return "arxiv"
    if "openalex.org" in host:
        return "openalex"
    if "news.ycombinator.com" in host or "ycombinator.com" in host:
        return "hn"
    if host.endswith("x.com") or host.endswith("twitter.com"):
        return "x"
    if provider:
        return provider
    return "web"


def _source_name_from_result(result: dict[str, Any]) -> str:
    url = str(result.get("url") or "")
    host = urllib.parse.urlparse(url).netloc
    if host:
        return host.removeprefix("www.")
    return trim_text(str(result.get("title") or result.get("provider") or "Discovered source"), 120)


def _materialize_discovered_source(
    conn: sqlite3.Connection,
    *,
    task: dict[str, Any],
    result: dict[str, Any],
    normalized_id: str,
) -> str | None:
    task_type = str(task.get("task_type") or "")
    spec = _task_spec(task)
    routes = spec.get("output_routes") if isinstance(spec.get("output_routes"), list) else []
    should_materialize = (
        task_type in {"source_universe_gap_expansion", "source_universe_search", "opportunity_search", "deadline_opportunity_monitor"}
        or "source_discovery" in routes
    )
    url = str(result.get("url") or "")
    if not should_materialize or not url or url.startswith("getinfo://"):
        return None
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.lower().removeprefix("www.")
    if not host:
        return None
    source_type = str(result.get("source_type") or "web_search")
    provider = str(result.get("provider") or "")
    source_id = f"src_discovered_{_digest(host, source_type)}"
    now = utc_now()
    raw = {
        "generated_by": "deep_research_source_discovery",
        "source_url": url,
        "host": host,
        "provider": provider,
        "source_type": source_type,
        "title": result.get("title"),
        "task_id": task.get("id"),
        "task_type": task_type,
        "topic_id": task.get("topic_id"),
        "normalized_event_id": normalized_id,
        "routes": routes,
        "discovery_status": "candidate",
    }
    conn.execute(
        """
        INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
        VALUES (?, ?, ?, ?, 'candidate', 2, NULL, 'deep_research_source_discovery', ?)
        ON CONFLICT(id) DO UPDATE SET
          name=excluded.name,
          type=excluded.type,
          platform=excluded.platform,
          status=CASE
            WHEN sources.status = 'active' THEN sources.status
            WHEN sources.status = 'probation' THEN sources.status
            ELSE excluded.status
          END,
          tier=COALESCE(sources.tier, excluded.tier),
          collector=COALESCE(sources.collector, excluded.collector),
          raw_json=excluded.raw_json
        """,
        (
            source_id,
            _source_name_from_result(result),
            source_type,
            _source_platform_from_url(url, provider),
            json.dumps(raw, ensure_ascii=False, sort_keys=True),
        ),
    )
    conn.execute(
        """
        INSERT INTO source_health (source_id, updated_at)
        VALUES (?, ?)
        ON CONFLICT(source_id) DO NOTHING
        """,
        (source_id, now),
    )
    return source_id


def _brave_search(query: str, *, max_results: int = 5) -> list[dict[str, Any]]:
    load_runtime_env_files()
    token = os.environ.get("BRAVE_SEARCH_API_KEY") or os.environ.get("BRAVE_API_KEY")
    if not token:
        return []
    url = f"{BRAVE_API}?{urllib.parse.urlencode({'q': query, 'count': max_results, 'freshness': 'pm'})}"
    payload = fetch_json(url, timeout=6.0, headers={"X-Subscription-Token": token})
    web = payload.get("web") if isinstance(payload.get("web"), dict) else {}
    results = web.get("results") if isinstance(web.get("results"), list) else []
    out: list[dict[str, Any]] = []
    for item in results[:max_results]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        url_value = str(item.get("url") or "").strip()
        if not title or not url_value:
            continue
        out.append(
            _result(
                provider="brave_web",
                title=title,
                url=url_value,
                summary=strip_html(str(item.get("description") or title)),
                source_type="web_search",
                raw=item,
                score_hint=0.68,
            )
        )
    return out


def _bing_rss_search(query: str, *, max_results: int = 5) -> list[dict[str, Any]]:
    """Use Bing's public RSS result representation as a no-key discovery fallback."""

    url = f"{BING_RSS_API}?{urllib.parse.urlencode({'format': 'rss', 'q': query})}"
    root = fetch_xml(url, timeout=8.0)
    out: list[dict[str, Any]] = []
    for item in root.findall("./channel/item")[:max_results]:
        title = " ".join(str(item.findtext("title") or "").split())
        url_value = str(item.findtext("link") or "").strip()
        description = strip_html(str(item.findtext("description") or title))
        published_at = str(item.findtext("pubDate") or "").strip()
        if not title or not url_value:
            continue
        out.append(
            _result(
                provider="bing_rss",
                title=title,
                url=url_value,
                summary=description,
                source_type="web_search",
                raw={
                    "query": query,
                    "discovery_only": True,
                    "published_at": published_at,
                },
                published_at=published_at,
                score_hint=0.58,
            )
        )
    return out


def _hn_search(query: str, *, max_results: int = 5) -> list[dict[str, Any]]:
    url = f"{HN_API}?{urllib.parse.urlencode({'query': query, 'tags': 'story', 'hitsPerPage': max_results})}"
    payload = fetch_json(url, timeout=6.0)
    hits = payload.get("hits") if isinstance(payload.get("hits"), list) else []
    out: list[dict[str, Any]] = []
    for hit in hits[:max_results]:
        if not isinstance(hit, dict):
            continue
        title = str(hit.get("title") or hit.get("story_title") or "").strip()
        if not title:
            continue
        url_value = str(hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID')}").strip()
        out.append(
            _result(
                provider="hn_algolia",
                title=title,
                url=url_value,
                summary=strip_html(str(hit.get("_highlightResult", {}).get("title", {}).get("value") or title)),
                source_type="community_search",
                raw=hit,
                published_at=str(hit.get("created_at") or ""),
                score_hint=0.52,
            )
        )
    return out


def _github_fetch_json(url: str, *, headers: dict[str, str], timeout: float) -> Any:
    # Retry policy is centralized in `_retry_exact_source_call` so one 429
    # cannot multiply into nested rapid-fire requests.
    return fetch_json(url, timeout=timeout, headers=headers)


_GITHUB_DOCUMENT_SUFFIXES = (
    "md",
    "mdx",
    "rst",
    "txt",
    "json",
    "yaml",
    "yml",
    "toml",
    "py",
    "sh",
    "cu",
    "cuh",
    "c",
    "cc",
    "cpp",
    "h",
    "hpp",
    "pdf",
)


def _extract_pdf_document(data: bytes, *, max_pages: int = 80) -> str:
    """Extract page-addressable text from a PDF evidence document."""

    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    parts: list[str] = []
    for index, page in enumerate(reader.pages[:max_pages], start=1):
        text = str(page.extract_text() or "").strip()
        if text:
            parts.append(f"[Page {index}]\n{text}")
    return re.sub(r"\n{3,}", "\n\n", "\n\n".join(parts)).strip()


def _decode_exact_github_document(data: bytes, *, path: str) -> tuple[str, str, int]:
    if path.lower().endswith(".pdf"):
        body = _extract_pdf_document(data)
        if not body:
            raise ValueError("GitHub PDF had no extractable text")
        return body, "application/pdf", len(data)
    return data.decode("utf-8", errors="replace"), "text/plain", len(data)


def _github_document_targets(query: str) -> tuple[str, str, list[str]] | None:
    repo_match = re.search(
        r"(?:site:|https?://)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)",
        query,
        re.I,
    )
    if not repo_match:
        return None
    owner = repo_match.group(1)
    repo = repo_match.group(2).removesuffix(".git")
    suffixes = "|".join(_GITHUB_DOCUMENT_SUFFIXES)
    paths = re.findall(
        rf"(?<![A-Za-z0-9_.-])([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\.(?:{suffixes}))\b",
        query,
        flags=re.I,
    )
    clean_paths = [
        path
        for path in dict.fromkeys(item.strip("/.,:;()[]{}") for item in paths)
        if path and not path.lower().endswith("github.com")
    ]
    return owner, repo, clean_paths


def _task_declared_evidence_text(task: dict[str, Any]) -> str:
    """Expose persisted evidence targets to deterministic exact-source routes."""

    payload = _loads(str(task.get("task_json") or ""))
    values: list[str] = []
    for source in (task, payload):
        for key in ("evidence_targets", "required_evidence"):
            value = source.get(key)
            if isinstance(value, list):
                values.extend(str(item).strip() for item in value if str(item).strip())
            elif isinstance(value, str) and value.strip():
                values.append(value.strip())
    acceptance = payload.get("atomic_acceptance")
    if isinstance(acceptance, dict):
        tokens = acceptance.get("required_target_tokens")
        if isinstance(tokens, list):
            values.extend(str(item).strip() for item in tokens if str(item).strip())
    return " ".join(dict.fromkeys(values))


def _github_repository_from_task(
    task: dict[str, Any],
    query: str,
) -> tuple[str, str] | None:
    text = f"{task.get('query') or ''} {query} {_task_declared_evidence_text(task)}"
    match = re.search(
        r"(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)",
        text,
        flags=re.I,
    )
    if not match:
        return None
    return match.group(1), match.group(2).removesuffix(".git")


def _github_api_headers() -> dict[str, str]:
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _github_history_paths(task: dict[str, Any], query: str) -> list[str]:
    target = _github_document_targets(
        f"{task.get('query') or ''} {query} {_task_declared_evidence_text(task)}"
    )
    return list(target[2]) if target else []


def _hydrate_github_repository_history(
    task: dict[str, Any],
    query: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    task_type = str(task.get("task_type") or "")
    if task_type not in {"repository_history", "repository_history_audit"}:
        return [], []
    cached = task.get("_github_repository_history_cache")
    if isinstance(cached, dict):
        return list(cached.get("results") or []), list(cached.get("attempts") or [])

    repository = _github_repository_from_task(task, query)
    paths = _github_history_paths(task, query)
    if repository is None or not paths:
        return [], []
    owner, repo = repository
    repo_key = f"{owner}/{repo}"
    api_root = f"https://api.github.com/repos/{owner}/{repo}"
    headers = _github_api_headers()
    commits: dict[str, dict[str, Any]] = {}
    retries = 0
    history_truncated = False
    try:
        scoped_paths = paths[:6]
        history_truncated = len(paths) > len(scoped_paths)
        for path in scoped_paths:
            for page in range(1, 4):
                url = (
                    f"{api_root}/commits?path={urllib.parse.quote(path, safe='/')}"
                    f"&per_page=100&page={page}"
                )
                rows, retry_count = _retry_exact_source_call(
                    lambda url=url: _github_fetch_json(
                        url,
                        headers=headers,
                        timeout=12.0,
                    )
                )
                retries += retry_count
                if not isinstance(rows, list):
                    raise ValueError("GitHub commit history response was not a list")
                for row in rows:
                    if not isinstance(row, dict) or not str(row.get("sha") or ""):
                        continue
                    sha = str(row["sha"])
                    entry = commits.setdefault(
                        sha,
                        {
                            "sha": sha,
                            "html_url": str(row.get("html_url") or ""),
                            "message": str(row.get("commit", {}).get("message") or ""),
                            "author_name": str(
                                row.get("commit", {}).get("author", {}).get("name")
                                or ""
                            ),
                            "author_date": str(
                                row.get("commit", {}).get("author", {}).get("date")
                                or ""
                            ),
                            "paths": [],
                            "files": [],
                        },
                    )
                    if path not in entry["paths"]:
                        entry["paths"].append(path)
                if len(rows) < 100:
                    break
                if page == 3:
                    history_truncated = True

        detail_entries = list(commits.items())[:30]
        history_truncated = history_truncated or len(commits) > len(detail_entries)
        for sha, entry in detail_entries:
            detail_url = f"{api_root}/commits/{sha}"
            detail, retry_count = _retry_exact_source_call(
                lambda detail_url=detail_url: _github_fetch_json(
                    detail_url,
                    headers=headers,
                    timeout=12.0,
                )
            )
            retries += retry_count
            if not isinstance(detail, dict):
                continue
            target_paths = set(entry["paths"])
            entry["files"] = [
                {
                    "filename": str(item.get("filename") or ""),
                    "previous_filename": str(item.get("previous_filename") or ""),
                    "status": str(item.get("status") or ""),
                    "additions": item.get("additions"),
                    "deletions": item.get("deletions"),
                    "patch": str(item.get("patch") or ""),
                }
                for item in detail.get("files", [])
                if isinstance(item, dict)
                and (
                    str(item.get("filename") or "") in target_paths
                    or str(item.get("previous_filename") or "") in target_paths
                )
            ]
        ordered = sorted(
            commits.values(),
            key=lambda item: (str(item.get("author_date") or ""), str(item["sha"])),
        )
        if not ordered:
            results = []
            attempts = [
                {
                    "provider": "direct_source_fetch",
                    "status": "missing",
                    "route": "github_repository_history",
                    "repository": repo_key,
                    "paths": paths,
                    "retry_count": retries,
                    "count": 0,
                    "commit_count": 0,
                    "error": "no_commits_for_declared_paths",
                }
            ]
            task["_github_repository_history_cache"] = {
                "results": results,
                "attempts": attempts,
            }
            return results, attempts
        lines = [f"# Repository history: {repo_key}", ""]
        for entry in ordered:
            lines.extend(
                [
                    f"## {entry['author_date']} {entry['sha']}",
                    f"- Author: {entry['author_name']}",
                    f"- Message: {entry['message']}",
                    f"- URL: {entry['html_url']}",
                ]
            )
            for file_info in entry["files"]:
                lines.extend(
                    [
                        f"### {file_info['filename']}",
                        f"- Status: {file_info['status']}",
                        "```diff",
                        file_info["patch"] or "[diff patch not returned by GitHub]",
                        "```",
                    ]
                )
            lines.append("")
        body = "\n".join(lines).strip()
        identity = {
            "authority": "provider_api_verified",
            "verified": not history_truncated,
            "independence_group": f"repo:github:{repo_key.lower()}",
            "source_family": "repository_history",
            "source_family_verified": not history_truncated,
        }
        result = _result(
            provider="direct_source_fetch",
            title=f"{repo_key} commit history",
            url=f"https://github.com/{repo_key}/commits",
            summary=body,
            source_type="repository_history",
            raw={
                "body": body,
                "repository": repo_key,
                "paths": paths,
                "commits": ordered,
                "commit_count": len(ordered),
                "history_truncated": history_truncated,
                "identity_verification": identity,
            },
            score_hint=0.98,
        )
        attempts = [
            {
                "provider": "direct_source_fetch",
                "status": "degraded" if history_truncated else "pass",
                "route": "github_repository_history",
                "repository": repo_key,
                "paths": paths,
                "retry_count": retries,
                "count": 1,
                "commit_count": len(ordered),
                "history_truncated": history_truncated,
                "char_count": len(body),
            }
        ]
        results = [result]
    except Exception as exc:  # pragma: no cover - network/source dependent
        results = []
        attempts = [
            {
                "provider": "direct_source_fetch",
                "status": "error",
                "route": "github_repository_history",
                "repository": repo_key,
                "paths": paths,
                "error": str(exc),
            }
        ]
    task["_github_repository_history_cache"] = {
        "results": results,
        "attempts": attempts,
    }
    return results, attempts


def _hydrate_github_issue_tracker(
    task: dict[str, Any],
    query: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    task_type = str(task.get("task_type") or "")
    if task_type not in {"issue_tracker_search", "issue_tracker_audit"}:
        return [], []
    cached = task.get("_github_issue_tracker_cache")
    if isinstance(cached, dict):
        return list(cached.get("results") or []), list(cached.get("attempts") or [])

    repository = _github_repository_from_task(task, query)
    if repository is None:
        return [], []
    owner, repo = repository
    repo_key = f"{owner}/{repo}"
    api_root = f"https://api.github.com/repos/{owner}/{repo}"
    headers = _github_api_headers()
    state = "all" if task_type == "issue_tracker_audit" or "all-state" in query.casefold() else "open"
    try:
        metadata, metadata_retries = _retry_exact_source_call(
            lambda: _github_fetch_json(api_root, headers=headers, timeout=12.0)
        )
        rows: list[dict[str, Any]] = []
        issue_retries = 0
        issue_ledger_truncated = False
        for page in range(1, 6):
            issue_url = f"{api_root}/issues?state={state}&per_page=100&page={page}"
            page_rows, retry_count = _retry_exact_source_call(
                lambda issue_url=issue_url: _github_fetch_json(
                    issue_url,
                    headers=headers,
                    timeout=12.0,
                )
            )
            issue_retries += retry_count
            if not isinstance(page_rows, list):
                raise ValueError("GitHub issue tracker response was not a list")
            rows.extend(item for item in page_rows if isinstance(item, dict))
            if len(page_rows) < 100:
                break
            if page == 5:
                issue_ledger_truncated = True
        if not isinstance(metadata, dict):
            raise ValueError("GitHub issue tracker response had an unexpected shape")
        issues = []
        for row in rows:
            if not isinstance(row, dict) or row.get("pull_request"):
                continue
            user = row.get("user") if isinstance(row.get("user"), dict) else {}
            issues.append(
                {
                    "issue_number": row.get("number"),
                    "title": str(row.get("title") or ""),
                    "state": str(row.get("state") or ""),
                    "created_at": str(row.get("created_at") or ""),
                    "closed_at": row.get("closed_at"),
                    "labels": [
                        str(label.get("name") or "")
                        for label in row.get("labels", [])
                        if isinstance(label, dict) and str(label.get("name") or "")
                    ],
                    "author_login": str(user.get("login") or ""),
                    "author_url": str(user.get("html_url") or ""),
                    "source_url": str(row.get("html_url") or ""),
                    "body": str(row.get("body") or ""),
                }
            )
        captured_at = utc_now()
        lines = [
            f"# GitHub issue tracker: {repo_key}",
            "",
            f"- Captured at: {captured_at}",
            f"- Requested state: {state}",
            f"- Issues enabled: {bool(metadata.get('has_issues'))}",
            f"- GitHub open_issues_count (includes pull requests): {metadata.get('open_issues_count')}",
            f"- Collected issue rows after excluding pull requests: {len(issues)}",
            f"- Ledger truncated: {issue_ledger_truncated}",
            "- Comments and timeline events included: false",
            "",
        ]
        for issue in issues:
            lines.extend(
                [
                    f"## #{issue['issue_number']} {issue['title']}",
                    f"- State: {issue['state']}",
                    f"- Created: {issue['created_at']}",
                    f"- Closed: {issue['closed_at']}",
                    f"- Author: {issue['author_login']} ({issue['author_url']})",
                    f"- Labels: {', '.join(issue['labels'])}",
                    f"- URL: {issue['source_url']}",
                    "",
                    issue["body"] or "[empty issue body]",
                    "",
                ]
            )
        body = "\n".join(lines).strip()
        identity = {
            "authority": "provider_api_verified",
            "verified": not issue_ledger_truncated,
            "independence_group": f"repo:github:{repo_key.lower()}",
            "source_family": "issue_tracker",
            "source_family_verified": not issue_ledger_truncated,
        }
        result = _result(
            provider="direct_source_fetch",
            title=f"{repo_key} {state} issue ledger",
            url=f"https://github.com/{repo_key}/issues",
            summary=body,
            source_type="issue_tracker",
            raw={
                "body": body,
                "repository": repo_key,
                "requested_state": state,
                "captured_at": captured_at,
                "issues_enabled": bool(metadata.get("has_issues")),
                "github_open_issues_count": metadata.get("open_issues_count"),
                "issue_count": len(issues),
                "ledger_truncated": issue_ledger_truncated,
                "includes_comments": False,
                "issues": issues,
                "identity_verification": identity,
            },
            score_hint=0.98,
        )
        results = [result]
        attempts = [
            {
                "provider": "direct_source_fetch",
                "status": "degraded" if issue_ledger_truncated else "pass",
                "route": "github_issue_tracker",
                "repository": repo_key,
                "requested_state": state,
                "retry_count": metadata_retries + issue_retries,
                "count": 1,
                "issue_count": len(issues),
                "ledger_truncated": issue_ledger_truncated,
                "char_count": len(body),
            }
        ]
    except Exception as exc:  # pragma: no cover - network/source dependent
        results = []
        attempts = [
            {
                "provider": "direct_source_fetch",
                "status": "error",
                "route": "github_issue_tracker",
                "repository": repo_key,
                "requested_state": state,
                "error": str(exc),
            }
        ]
    task["_github_issue_tracker_cache"] = {"results": results, "attempts": attempts}
    return results, attempts


def _declared_github_repositories(task: dict[str, Any]) -> list[tuple[str, str]]:
    repositories: list[tuple[str, str]] = []
    for match in re.finditer(
        r"https?://(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)",
        _task_declared_evidence_text(task),
        flags=re.I,
    ):
        repository = (match.group(1), match.group(2).removesuffix(".git"))
        if repository not in repositories:
            repositories.append(repository)
    return repositories


_GITHUB_REPOSITORY_SNAPSHOT_TASK_TYPES = {
    "benchmark_methodology_audit",
    "dataset_provenance_audit",
    "deployment_evidence_audit",
    "leaderboard_results_audit",
    "mechanism_analysis",
    "mechanism_and_reproduction_context",
    "reproduction_or_experiment_probe",
    "reproduction_probe",
}


def _repository_snapshot_terms(task: dict[str, Any]) -> set[str]:
    terms = {
        token.casefold()
        for token in re.findall(
            r"[A-Za-z][A-Za-z0-9_.-]{2,}",
            f"{task.get('task_type') or ''} {task.get('query') or ''}",
        )
        if token.casefold()
        not in {
            "and",
            "audit",
            "exactly",
            "into",
            "map",
            "one",
            "produce",
            "repository",
            "the",
            "with",
        }
    }
    task_type = str(task.get("task_type") or "")
    if "deployment" in task_type:
        terms.update({"apply", "adapter", "deploy", "integration", "runtime"})
    if "benchmark" in task_type or "leaderboard" in task_type:
        terms.update(
            {
                "baseline",
                "benchmark",
                "correctness",
                "evaluator",
                "leaderboard",
                "metric",
                "timing",
                "trace",
                "workload",
            }
        )
    if "dataset" in task_type:
        terms.update({"dataset", "manifest", "schema", "trace", "workload"})
    if "reproduction" in task_type:
        terms.update(
            {
                "docker",
                "environment",
                "example",
                "install",
                "requirements",
                "setup",
                "test",
                "verify",
            }
        )
    return terms


def _select_repository_snapshot_paths(
    tree: list[dict[str, Any]],
    *,
    terms: set[str],
    limit: int = 12,
) -> list[dict[str, Any]]:
    supported_suffixes = {f".{suffix}" for suffix in _GITHUB_DOCUMENT_SUFFIXES if suffix != "pdf"}
    scored: list[tuple[int, str, dict[str, Any]]] = []
    for item in tree:
        if not isinstance(item, dict) or str(item.get("type") or "") != "blob":
            continue
        path = str(item.get("path") or "").strip()
        lowered = path.casefold()
        if not path or any(
            part in lowered
            for part in ("node_modules/", "vendor/", "third_party/", ".min.js")
        ):
            continue
        basename = Path(path).name.casefold()
        suffix = Path(path).suffix.casefold()
        if suffix not in supported_suffixes and basename not in {
            "dockerfile",
            "makefile",
            "requirements.txt",
        }:
            continue
        size = int(item.get("size") or 0)
        if size > 400_000:
            continue
        score = sum(3 for term in terms if term in lowered)
        if basename in {
            "dockerfile",
            "makefile",
            "pyproject.toml",
            "requirements.txt",
            "setup.py",
        }:
            score += 2
        if basename.startswith("readme.") or basename == "readme":
            score += 3
        if lowered.startswith(("docs/", "examples/", "tests/", "test/")):
            score += 1
        if score > 0:
            scored.append((score, path, item))
    return [item for _score, _path, item in sorted(scored, key=lambda row: (-row[0], row[1]))[:limit]]


def _hydrate_declared_github_repositories(
    task: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    task_type = str(task.get("task_type") or "")
    if task_type in {
        "issue_tracker_search",
        "issue_tracker_audit",
        "repository_history",
        "repository_history_audit",
    }:
        return [], []
    if _github_history_paths(task, str(task.get("query") or "")):
        return [], []
    repositories = _declared_github_repositories(task)
    if not repositories:
        return [], []

    cached = task.get("_declared_github_repository_cache")
    entries = dict(cached.get("entries") or {}) if isinstance(cached, dict) else {}
    headers = _github_api_headers()
    results: list[dict[str, Any]] = []
    attempts: list[dict[str, Any]] = []
    for owner, repo in repositories[:12]:
        repo_key = f"{owner}/{repo}"
        if repo_key in entries:
            entry = entries[repo_key]
            if isinstance(entry, dict):
                if isinstance(entry.get("result"), dict):
                    results.append(dict(entry["result"]))
                if isinstance(entry.get("attempt"), dict):
                    attempts.append({**entry["attempt"], "cache_hit": True})
                continue
        api_url = f"https://api.github.com/repos/{owner}/{repo}"
        try:
            metadata, metadata_retries = _retry_exact_source_call(
                lambda api_url=api_url: _github_fetch_json(
                    api_url,
                    headers=headers,
                    timeout=12.0,
                )
            )
            if not isinstance(metadata, dict):
                raise ValueError("GitHub repository response was not an object")
            readme_text = ""
            readme_url = ""
            readme_error = ""
            readme_retries = 0
            try:
                readme, readme_retries = _retry_exact_source_call(
                    lambda api_url=api_url: _github_fetch_json(
                        f"{api_url}/readme",
                        headers=headers,
                        timeout=12.0,
                    )
                )
                if isinstance(readme, dict):
                    encoded = str(readme.get("content") or "")
                    if encoded and str(readme.get("encoding") or "").lower() == "base64":
                        readme_text = base64.b64decode(
                            encoded,
                            validate=False,
                        ).decode("utf-8", errors="replace")
                    readme_url = str(readme.get("html_url") or "")
            except Exception as exc:  # pragma: no cover - source dependent
                readme_error = str(exc)
            canonical_url = str(metadata.get("html_url") or "").strip() or (
                f"https://github.com/{repo_key}"
            )
            metadata_block = {
                key: metadata.get(key)
                for key in (
                    "full_name",
                    "description",
                    "default_branch",
                    "created_at",
                    "updated_at",
                    "pushed_at",
                    "archived",
                    "fork",
                    "open_issues_count",
                    "language",
                    "license",
                )
                if metadata.get(key) is not None
            }
            revision = ""
            tree_sha = ""
            tree_truncated = False
            selected_files: list[dict[str, Any]] = []
            inspection_error = ""
            inspection_retries = 0
            if task_type in _GITHUB_REPOSITORY_SNAPSHOT_TASK_TYPES:
                try:
                    branch = str(metadata.get("default_branch") or "HEAD")
                    revision_payload, retry_count = _retry_exact_source_call(
                        lambda api_url=api_url, branch=branch: _github_fetch_json(
                            f"{api_url}/commits/{urllib.parse.quote(branch, safe='')}",
                            headers=headers,
                            timeout=12.0,
                        )
                    )
                    inspection_retries += retry_count
                    if isinstance(revision_payload, dict):
                        revision = str(revision_payload.get("sha") or "")
                    if not revision:
                        raise ValueError("GitHub repository revision was unavailable")
                    tree_payload, retry_count = _retry_exact_source_call(
                        lambda api_url=api_url, revision=revision: _github_fetch_json(
                            f"{api_url}/git/trees/{revision}?recursive=1",
                            headers=headers,
                            timeout=15.0,
                        )
                    )
                    inspection_retries += retry_count
                    if not isinstance(tree_payload, dict) or not isinstance(
                        tree_payload.get("tree"),
                        list,
                    ):
                        raise ValueError("GitHub repository tree was unavailable")
                    tree_sha = str(tree_payload.get("sha") or "")
                    tree_truncated = bool(tree_payload.get("truncated"))
                    selected = _select_repository_snapshot_paths(
                        tree_payload["tree"],
                        terms=_repository_snapshot_terms(task),
                    )
                    remaining_chars = 180_000
                    for item in selected:
                        path = str(item.get("path") or "")
                        raw_url = (
                            f"https://raw.githubusercontent.com/{owner}/{repo}/"
                            f"{revision}/{urllib.parse.quote(path, safe='/')}"
                        )
                        source_bytes, retry_count = _retry_exact_source_call(
                            lambda raw_url=raw_url: fetch_public_url_bytes(
                                raw_url,
                                timeout=12.0,
                                max_bytes=2 * 1024 * 1024,
                            )
                        )
                        inspection_retries += retry_count
                        source_hash = hashlib.sha256(source_bytes).hexdigest()
                        source_text = source_bytes.decode("utf-8", errors="replace")
                        source_text = str(source_text or "").strip()
                        if not source_text:
                            continue
                        source_text = source_text[: min(50_000, remaining_chars)]
                        remaining_chars -= len(source_text)
                        selected_files.append(
                            {
                                "path": path,
                                "size": item.get("size"),
                                "raw_url": raw_url,
                                "content_sha256": source_hash,
                                "body": source_text,
                            }
                        )
                        if remaining_chars <= 0:
                            break
                except Exception as exc:  # pragma: no cover - source dependent
                    inspection_error = str(exc)
            snapshot_required = task_type in _GITHUB_REPOSITORY_SNAPSHOT_TASK_TYPES
            if snapshot_required:
                pinned_readme = next(
                    (
                        item
                        for item in selected_files
                        if Path(str(item.get("path") or "")).name.casefold().startswith(
                            "readme"
                        )
                    ),
                    None,
                )
                if pinned_readme is not None:
                    readme_text = str(pinned_readme.get("body") or "")
                    readme_url = str(pinned_readme.get("raw_url") or "")
                else:
                    readme_text = ""
                    readme_url = ""
                    readme_error = "; ".join(
                        item
                        for item in (readme_error, "pinned_readme_unavailable")
                        if item
                    )
            snapshot_complete = bool(
                not snapshot_required
                or (
                    revision
                    and tree_sha
                    and selected_files
                    and not tree_truncated
                    and not inspection_error
                )
            )
            body = "\n".join(
                [
                    f"# Repository: {repo_key}",
                    "",
                    "## Repository metadata",
                    "```json",
                    json.dumps(metadata_block, ensure_ascii=False, indent=2, sort_keys=True),
                    "```",
                    "",
                    "## README",
                    readme_text.strip() or "[README unavailable]",
                    *(
                        [
                            "",
                            "## Pinned repository evidence",
                            f"- Commit: {revision}",
                            f"- Tree: {tree_sha}",
                            f"- Tree truncated: {tree_truncated}",
                            *[
                                "\n".join(
                                    [
                                        "",
                                        f"### {file_info['path']}",
                                        f"Source: {file_info['raw_url']}",
                                        "```text",
                                        file_info["body"],
                                        "```",
                                    ]
                                )
                                for file_info in selected_files
                            ],
                        ]
                        if revision
                        else []
                    ),
                ]
            ).strip()
            identity = {
                "authority": "provider_api_verified",
                "verified": snapshot_complete,
                "independence_group": f"repo:github:{repo_key.lower()}",
                "source_family": "github_repo",
                "source_family_verified": snapshot_complete,
            }
            result = _result(
                provider="direct_source_fetch",
                title=repo_key,
                url=canonical_url,
                summary=body,
                source_type="github_repo",
                raw={
                    "body": body,
                    "readme_text": readme_text,
                    "readme_url": readme_url,
                    "readme_error": readme_error,
                    "repository": repo_key,
                    "revision": revision,
                    "tree_sha": tree_sha,
                    "tree_truncated": tree_truncated,
                    "selected_files": selected_files,
                    "inspection_error": inspection_error,
                    "metadata": metadata_block,
                    "identity_verification": identity,
                },
                published_at=str(metadata.get("pushed_at") or metadata.get("updated_at") or ""),
                score_hint=0.97,
            )
            attempt = {
                "provider": "direct_source_fetch",
                "status": "pass" if snapshot_complete else "degraded",
                "route": "github_declared_repository",
                "repository": repo_key,
                "url": canonical_url,
                "retry_count": metadata_retries + readme_retries + inspection_retries,
                "readme_available": bool(readme_text.strip()),
                "readme_error": readme_error,
                "repository_revision": revision,
                "repository_snapshot_file_count": len(selected_files),
                "repository_snapshot_error": inspection_error,
                "repository_snapshot_complete": snapshot_complete,
                "count": 1,
                "char_count": len(body),
            }
            results.append(result)
            attempts.append(attempt)
            entries[repo_key] = {"result": result, "attempt": attempt}
        except Exception as exc:  # pragma: no cover - network/source dependent
            attempts.append(
                {
                    "provider": "direct_source_fetch",
                    "status": "error",
                    "route": "github_declared_repository",
                    "repository": repo_key,
                    "url": api_url,
                    "error": str(exc),
                }
            )
    task["_declared_github_repository_cache"] = {"entries": entries}
    return results, attempts


def _run_reproduction_prerequisite(command: list[str]) -> dict[str, Any]:
    started_at = utc_now()
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
        exit_code = int(completed.returncode)
        stdout = str(completed.stdout or "")[:20_000]
        stderr = str(completed.stderr or "")[:20_000]
    except FileNotFoundError as exc:
        exit_code = 127
        stdout = ""
        stderr = str(exc)
    except subprocess.TimeoutExpired as exc:
        exit_code = 124
        stdout = str(exc.stdout or "")[:20_000]
        stderr = str(exc.stderr or "")[:20_000] or "command timed out"
    return {
        "command": command,
        "exit_code": exit_code,
        "stdout": stdout,
        "stderr": stderr,
        "started_at": started_at,
        "finished_at": utc_now(),
    }


def _extract_documented_example_command(readme_text: str) -> str:
    for match in re.finditer(
        r"```(?:bash|sh|shell|console)\s*\n(.*?)```",
        str(readme_text or ""),
        flags=re.I | re.S,
    ):
        for line in match.group(1).splitlines():
            candidate = line.strip().removeprefix("$ ").strip()
            if candidate and not candidate.startswith("#"):
                return candidate
    return ""


def _hydrate_reproduction_environment_probe(
    task: dict[str, Any],
    repository_results: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if str(task.get("task_type") or "") not in {
        "reproduction_probe",
        "reproduction_or_experiment_probe",
    }:
        return [], []
    if not repository_results:
        return [], []
    cached = task.get("_reproduction_environment_probe_cache")
    if isinstance(cached, dict):
        return list(cached.get("results") or []), list(cached.get("attempts") or [])

    repository = repository_results[0]
    raw = repository.get("raw") if isinstance(repository.get("raw"), dict) else {}
    repository_url = str(repository.get("url") or "")
    repo_key = str(raw.get("repository") or repository.get("title") or "")
    revision = str(raw.get("revision") or "")
    readme_text = str(raw.get("readme_text") or "")
    documented_command = _extract_documented_example_command(readme_text)
    commands = [
        [
            "nvidia-smi",
            "--query-gpu=name,driver_version",
            "--format=csv,noheader",
        ],
        ["nvcc", "--version"],
    ]
    checks: list[dict[str, Any]] = []
    for command in commands:
        check = dict(_run_reproduction_prerequisite(command))
        stdout = str(check.pop("stdout", ""))
        stderr = str(check.pop("stderr", ""))
        check.update(
            {
                "stdout_preview": stdout[:2000],
                "stderr_preview": stderr[:2000],
                "stdout_sha256": hashlib.sha256(stdout.encode("utf-8")).hexdigest(),
                "stderr_sha256": hashlib.sha256(stderr.encode("utf-8")).hexdigest(),
            }
        )
        checks.append(check)
    environment_ready = all(int(item.get("exit_code") or 0) == 0 for item in checks)
    status = "not_executed" if environment_ready else "environment_unavailable"
    captured_at = utc_now()
    body = "\n".join(
        [
            f"# Reproduction environment record: {repo_key}",
            "",
            f"- Status: {status}",
            f"- Captured at: {captured_at}",
            f"- Repository revision: {revision or '[unavailable]'}",
            f"- Documented minimal command: {documented_command or '[not found]'}",
            "- Performance claims: none",
            "",
            "## Prerequisite checks",
            "```json",
            json.dumps(checks, ensure_ascii=False, indent=2, sort_keys=True),
            "```",
            "",
            (
                "The documented example was not executed because a required GPU/CUDA "
                "prerequisite was unavailable. No substitute workload or performance "
                "result was inferred."
                if status == "environment_unavailable"
                else "Hardware prerequisites passed; execution remains delegated to the "
                "sandboxed experiment runner. No performance result is claimed here."
            ),
        ]
    )
    identity = {
        "authority": "local_execution_receipt",
        "verified": True,
        "independence_group": f"environment:{repo_key.casefold()}",
        "source_family": "environment_receipt",
        # This authenticates the environment observation, not a completed
        # scientific reproduction or an independently verified source family.
        "source_family_verified": False,
    }
    result = _result(
        provider="direct_source_fetch",
        title=f"{repo_key} reproduction environment record",
        url=repository_url,
        summary=body,
        source_type="environment_receipt",
        raw={
            "body": body,
            "status": status,
            "captured_at": captured_at,
            "repository": repo_key,
            "repository_revision": revision,
            "documented_example_command": documented_command,
            "prerequisite_checks": checks,
            "performance_claims": [],
            "identity_verification": identity,
        },
        score_hint=0.35,
    )
    attempt = {
        "provider": "local_execution_receipt",
        "status": "deferred" if environment_ready else "blocked",
        "route": "reproduction_environment_probe",
        "repository": repo_key,
        "repository_revision": revision,
        "result_status": status,
        "check_count": len(checks),
        "count": 1,
        "char_count": len(body),
    }
    results = [result]
    attempts = [attempt]
    task["_reproduction_environment_probe_cache"] = {
        "results": results,
        "attempts": attempts,
    }
    return results, attempts


def _hydrate_task_exact_source_targets(
    task: dict[str, Any],
    query: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Read named source files directly instead of treating paths as search terms."""

    cached = task.get("_exact_source_target_cache")
    entries = dict(cached.get("entries") or {}) if isinstance(cached, dict) else {}

    original_query = str(task.get("query") or "")
    declared_targets = _task_declared_evidence_text(task)
    target = _github_document_targets(f"{original_query} {query} {declared_targets}")
    if target is None:
        return [], []
    owner, repo, paths = target
    if not paths:
        return [], []
    declared_repositories = _declared_github_repositories(task)
    if len(declared_repositories) > 1:
        return [], [
            {
                "provider": "direct_source_fetch",
                "status": "missing",
                "route": "github_exact_document",
                "error": "ambiguous_repository_path_binding",
                "repositories": [
                    f"{declared_owner}/{declared_repo}"
                    for declared_owner, declared_repo in declared_repositories
                ],
                "paths": paths,
            }
        ]

    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    results: list[dict[str, Any]] = []
    attempts: list[dict[str, Any]] = []
    repo_key = f"{owner}/{repo}"
    for path in paths[:12]:
        entry_key = f"{repo_key.casefold()}:{path}"
        cached_entry = entries.get(entry_key)
        if isinstance(cached_entry, dict):
            cached_result = cached_entry.get("result")
            cached_attempt = cached_entry.get("attempt")
            if isinstance(cached_result, dict) and isinstance(cached_attempt, dict):
                results.append(dict(cached_result))
                attempts.append({**cached_attempt, "cache_hit": True})
                continue
        api_url = (
            f"https://api.github.com/repos/{urllib.parse.quote(owner, safe='')}/"
            f"{urllib.parse.quote(repo, safe='')}/contents/{urllib.parse.quote(path, safe='/')}"
        )
        try:
            payload, retry_count = _retry_exact_source_call(
                lambda api_url=api_url: _github_fetch_json(
                    api_url,
                    headers=headers,
                    timeout=10.0,
                )
            )
            if not isinstance(payload, dict):
                raise ValueError("GitHub contents response was not an object")
            encoded = str(payload.get("content") or "")
            body = ""
            content_type = "text/plain"
            binary_bytes = 0
            source_bytes = b""
            if encoded and str(payload.get("encoding") or "").lower() == "base64":
                source_bytes = base64.b64decode(encoded, validate=False)
                body, content_type, binary_bytes = _decode_exact_github_document(
                    source_bytes,
                    path=path,
                )
            elif payload.get("download_url"):
                source_bytes, extra_retries = _retry_exact_source_call(
                    lambda: fetch_public_url_bytes(
                        str(payload["download_url"]),
                        timeout=10.0,
                        max_bytes=32 * 1024 * 1024,
                    )
                )
                if path.lower().endswith(".pdf"):
                    body, content_type, binary_bytes = _decode_exact_github_document(
                        source_bytes,
                        path=path,
                    )
                else:
                    body = source_bytes.decode("utf-8", errors="replace")
                    binary_bytes = len(source_bytes)
                retry_count += extra_retries
            body = body.strip()
            if len(body) > 120_000:
                body = body[:120_000].rstrip() + "\n\n[truncated at 120000 characters]"
            if not body.strip():
                raise ValueError("GitHub source document was empty")
            html_url = str(payload.get("html_url") or "").strip() or (
                f"https://github.com/{owner}/{repo}/blob/HEAD/{path}"
            )
            blob_sha = str(payload.get("sha") or "").strip()
            source_sha256 = hashlib.sha256(source_bytes).hexdigest() if source_bytes else ""
            captured_at = utc_now()
            immutable_source_url = (
                f"https://api.github.com/repos/{owner}/{repo}/git/blobs/{blob_sha}"
                if blob_sha
                else ""
            )
            immutable = bool(blob_sha and source_sha256)
            identity = {
                "authority": "provider_api_verified",
                "verified": immutable,
                "independence_group": f"repo:github:{repo_key.lower()}",
                "source_family": "github_source_document",
                "source_family_verified": immutable,
            }
            result = _result(
                    provider="direct_source_fetch",
                    title=f"{repo_key}: {path}",
                    url=html_url,
                    summary=body,
                    source_type="source_document",
                    raw={
                        "body": body,
                        "path": path,
                        "repository": repo_key,
                        "api_url": api_url,
                        "immutable_source_url": immutable_source_url,
                        "git_blob_sha": blob_sha,
                        "source_bytes_sha256": source_sha256,
                        "captured_at": captured_at,
                        "content_type": content_type,
                        "binary_bytes": binary_bytes,
                        "identity_verification": identity,
                    },
                    score_hint=0.96,
                )
            attempt = {
                    "provider": "direct_source_fetch",
                    "status": "pass" if immutable else "degraded",
                    "route": (
                        "github_exact_pdf_document"
                        if content_type == "application/pdf"
                        else "github_exact_document"
                    ),
                    "repository": repo_key,
                    "path": path,
                    "url": html_url,
                    "retry_count": retry_count,
                    "count": 1,
                    "char_count": len(body),
                    "git_blob_sha": blob_sha,
                    "source_bytes_sha256": source_sha256,
                }
            results.append(result)
            attempts.append(attempt)
            entries[entry_key] = {"result": result, "attempt": attempt}
        except Exception as exc:  # pragma: no cover - network/source dependent
            api_error = str(exc)
            fallback_errors: list[str] = []
            for git_ref in ("HEAD", "main", "master"):
                raw_url = (
                    f"https://raw.githubusercontent.com/{owner}/{repo}/"
                    f"{git_ref}/{path}"
                )
                try:
                    source_bytes, retry_count = _retry_exact_source_call(
                        lambda raw_url=raw_url: fetch_public_url_bytes(
                            raw_url,
                            timeout=10.0,
                            max_bytes=32 * 1024 * 1024,
                        )
                    )
                    if path.lower().endswith(".pdf"):
                        body, content_type, binary_bytes = _decode_exact_github_document(
                            source_bytes,
                            path=path,
                        )
                    else:
                        body = source_bytes.decode("utf-8", errors="replace")
                        content_type = "text/plain"
                        binary_bytes = len(source_bytes)
                    body = str(body or "").strip()
                    if not body:
                        raise ValueError("GitHub raw source document was empty")
                    if len(body) > 120_000:
                        body = body[:120_000].rstrip() + (
                            "\n\n[truncated at 120000 characters]"
                        )
                    html_url = f"https://github.com/{owner}/{repo}/blob/{git_ref}/{path}"
                    identity = {
                        "authority": "provider_raw_url_verified",
                        "verified": False,
                        "independence_group": f"repo:github:{repo_key.lower()}",
                        "source_family": "github_source_document",
                        "source_family_verified": False,
                    }
                    source_sha256 = hashlib.sha256(source_bytes).hexdigest()
                    result = _result(
                            provider="direct_source_fetch",
                            title=f"{repo_key}: {path}",
                            url=html_url,
                            summary=body,
                            source_type="source_document",
                            raw={
                                "body": body,
                                "path": path,
                                "repository": repo_key,
                                "api_url": api_url,
                                "api_error": api_error,
                                "raw_url": raw_url,
                                "git_ref": git_ref,
                                "source_bytes_sha256": source_sha256,
                                "captured_at": utc_now(),
                                "fetch_route": (
                                    "github_raw_pdf_document_fallback"
                                    if content_type == "application/pdf"
                                    else "github_raw_document_fallback"
                                ),
                                "content_type": content_type,
                                "binary_bytes": binary_bytes,
                                "identity_verification": identity,
                            },
                            score_hint=0.95,
                        )
                    attempt = {
                            "provider": "direct_source_fetch",
                            "status": "degraded",
                            "route": (
                                "github_raw_pdf_document_fallback"
                                if content_type == "application/pdf"
                                else "github_raw_document_fallback"
                            ),
                            "repository": repo_key,
                            "path": path,
                            "url": raw_url,
                            "api_error": api_error,
                            "retry_count": retry_count,
                            "count": 1,
                            "char_count": len(body),
                            "source_bytes_sha256": source_sha256,
                        }
                    results.append(result)
                    attempts.append(attempt)
                    entries[entry_key] = {"result": result, "attempt": attempt}
                    break
                except Exception as fallback_exc:
                    fallback_errors.append(f"{git_ref}: {fallback_exc}")
            else:
                attempts.append(
                    {
                        "provider": "direct_source_fetch",
                        "status": "error",
                        "route": "github_exact_document",
                        "repository": repo_key,
                        "path": path,
                        "url": api_url,
                        "error": api_error,
                        "fallback_errors": fallback_errors,
                    }
                )
    task["_exact_source_target_cache"] = {"entries": entries}
    return results, attempts


def _hydrate_task_exact_arxiv_fulltexts(
    task: dict[str, Any],
    query: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    cached = task.get("_exact_arxiv_fulltext_cache")
    entries = dict(cached.get("entries") or {}) if isinstance(cached, dict) else {}

    combined_query = (
        f"{task.get('query') or ''} {query} {_task_declared_evidence_text(task)}"
    )
    arxiv_ids = list(
        dict.fromkeys(
            match.group(1)
            for match in re.finditer(
                r"(?:arxiv(?:\.org/(?:abs|pdf|html)/|\s*[:#]?\s*)?)"
                r"(\d{4}\.\d{4,5}(?:v\d+)?)",
                combined_query,
                flags=re.I,
            )
        )
    )
    if not arxiv_ids:
        return [], []

    # Import locally so the exploration router can reuse the exact same
    # HTML/PDF extraction behavior as the publication grounding stage.
    from getinfo.intelligence.document_grounding import _fetch_publication_text

    results: list[dict[str, Any]] = []
    attempts: list[dict[str, Any]] = []
    for arxiv_id in arxiv_ids[:4]:
        cached_entry = entries.get(arxiv_id.casefold())
        if isinstance(cached_entry, dict):
            cached_result = cached_entry.get("result")
            cached_attempt = cached_entry.get("attempt")
            if isinstance(cached_result, dict) and isinstance(cached_attempt, dict):
                results.append(dict(cached_result))
                attempts.append({**cached_attempt, "cache_hit": True})
                continue
        routes = (
            ("arxiv_html_fulltext", f"https://arxiv.org/html/{arxiv_id}"),
            ("arxiv_pdf_fulltext", f"https://arxiv.org/pdf/{arxiv_id}"),
        )
        errors: list[str] = []
        for method, url in routes:
            try:
                (body, metadata), retry_count = _retry_exact_source_call(
                    lambda method=method, url=url: _fetch_publication_text(method, url)
                )
                body = str(body or "").strip()
                if len(body) < 1000:
                    errors.append(f"{method}: extracted {len(body)} characters")
                    continue
                if len(body) > 180_000:
                    body = body[:180_000].rstrip() + "\n\n[truncated at 180000 characters]"
                identity = {
                    "authority": "provider_exact_fulltext",
                    "verified": True,
                    "independence_group": (
                        "paper:arxiv:" + re.sub(r"v\d+$", "", arxiv_id, flags=re.I)
                    ),
                    "source_family": "paper_fulltext",
                    "source_family_verified": True,
                }
                result = _result(
                        provider="direct_source_fetch",
                        title=f"arXiv {arxiv_id} full text",
                        url=url,
                        summary=body,
                        source_type="paper_fulltext",
                        raw={
                            "body": body,
                            "arxiv_id": arxiv_id,
                            "extraction_method": method,
                            "extraction_metadata": metadata,
                            "identity_verification": identity,
                        },
                        score_hint=0.98,
                    )
                attempt = {
                        "provider": "direct_source_fetch",
                        "status": "pass",
                        "route": "arxiv_exact_fulltext",
                        "method": method,
                        "arxiv_id": arxiv_id,
                        "url": url,
                        "retry_count": retry_count,
                        "count": 1,
                        "char_count": len(body),
                    }
                results.append(result)
                attempts.append(attempt)
                entries[arxiv_id.casefold()] = {"result": result, "attempt": attempt}
                break
            except Exception as exc:  # pragma: no cover - network/source dependent
                errors.append(f"{method}: {exc}")
        else:
            attempts.append(
                {
                    "provider": "direct_source_fetch",
                    "status": "error",
                    "route": "arxiv_exact_fulltext",
                    "arxiv_id": arxiv_id,
                    "error": "; ".join(errors),
                }
            )
    task["_exact_arxiv_fulltext_cache"] = {"entries": entries}
    return results, attempts


def _exact_web_document_urls(task: dict[str, Any], query: str) -> list[str]:
    suffixes = "|".join(_GITHUB_DOCUMENT_SUFFIXES)
    urls: list[str] = []
    for text, declared_target in (
        (str(query or ""), False),
        (str(task.get("query") or ""), False),
        (_task_declared_evidence_text(task), True),
    ):
        for match in re.finditer(r"https?://[^\s<>()\[\]\"']+", text, flags=re.I):
            url = match.group(0).rstrip(".,;:")
            parsed = urllib.parse.urlsplit(url)
            host = (parsed.hostname or "").casefold()
            if host == "github.com" or host.endswith(".github.com"):
                continue
            if host.endswith("arxiv.org"):
                continue
            private_platform = host.endswith(
                ("zhihu.com", "x.com", "twitter.com")
            )
            declared_page_allowed = declared_target and not private_platform
            if declared_page_allowed or re.search(
                rf"\.(?:{suffixes})$",
                parsed.path,
                flags=re.I,
            ):
                urls.append(url)
        for site_match in re.finditer(
            r"\bsite:([A-Za-z0-9.-]+)(/[^\s]*)?",
            text,
            flags=re.I,
        ):
            host = site_match.group(1).casefold()
            if host == "github.com" or host.endswith(".github.com"):
                continue
            base_path = str(site_match.group(2) or "").strip("/")
            path = ""
            if re.search(rf"\.(?:{suffixes})$", base_path, flags=re.I):
                path = base_path
            else:
                trailing = text[site_match.end() :]
                filename = re.search(
                    rf"(?<![A-Za-z0-9_.-])([A-Za-z0-9_.-]+\.(?:{suffixes}))\b",
                    trailing,
                    flags=re.I,
                )
                if filename:
                    path = "/".join(
                        part for part in (base_path, filename.group(1)) if part
                    )
            if path:
                urls.append(f"https://{host}/{path}")
    return list(dict.fromkeys(urls))


def _hydrate_task_exact_web_documents(
    task: dict[str, Any],
    query: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    targets = _exact_web_document_urls(task, query)
    if not targets:
        return [], []

    cached = task.get("_exact_web_document_cache")
    entries = (
        dict(cached.get("entries") or {})
        if isinstance(cached, dict)
        else {}
    )
    results: list[dict[str, Any]] = []
    attempts: list[dict[str, Any]] = []
    for url in targets:
        cached_entry = entries.get(url)
        if isinstance(cached_entry, dict):
            cached_result = cached_entry.get("result")
            cached_attempt = cached_entry.get("attempt")
            if isinstance(cached_result, dict) and isinstance(cached_attempt, dict):
                results.append(dict(cached_result))
                attempts.append({**cached_attempt, "cache_hit": True})
                continue
        parsed = urllib.parse.urlsplit(url)
        host = (parsed.hostname or "").casefold()
        path = parsed.path.strip("/")
        try:
            body, retry_count = _retry_exact_source_call(
                lambda url=url: fetch_public_url_text(
                    url,
                    timeout=12.0,
                )
            )
            body = str(body or "").strip()
            if re.search(r"(?is)<(?:html|body|main)\b", body):
                body = _direct_source_text(body)
            if len(body) < 120:
                raise ValueError(f"exact web document contained only {len(body)} characters")
            if len(body) > 120_000:
                body = body[:120_000].rstrip() + "\n\n[truncated at 120000 characters]"
            identity = {
                "authority": "provider_exact_url",
                "verified": True,
                "independence_group": f"host:{host}",
                "source_family": f"web_document:{host}",
                "source_family_verified": True,
            }
            result = _result(
                provider="direct_source_fetch",
                title=f"{host}/{path}",
                url=url,
                summary=body,
                source_type="source_document",
                raw={
                    "body": body,
                    "path": path,
                    "host": host,
                    "identity_verification": identity,
                },
                score_hint=0.94,
            )
            attempt = {
                "provider": "direct_source_fetch",
                "status": "pass",
                "route": "exact_web_document",
                "host": host,
                "path": path,
                "url": url,
                "retry_count": retry_count,
                "count": 1,
                "char_count": len(body),
            }
            results.append(result)
            attempts.append(attempt)
            entries[url] = {"result": result, "attempt": attempt}
        except Exception as exc:  # pragma: no cover - network/source dependent
            attempts.append(
                {
                    "provider": "direct_source_fetch",
                    "status": "error",
                    "route": "exact_web_document",
                    "host": host,
                    "path": path,
                    "url": url,
                    "error": str(exc),
                }
            )
    task["_exact_web_document_cache"] = {"entries": entries}
    return results, attempts


def _github_search(query: str, *, max_results: int = 5) -> list[dict[str, Any]]:
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    explicit_repo = re.search(
        r"(?:site:|https?://)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)",
        query,
        re.I,
    )
    readme_text = ""
    if explicit_repo:
        owner = explicit_repo.group(1)
        repo = explicit_repo.group(2).removesuffix(".git")
        api_url = (
            "https://api.github.com/repos/"
            f"{urllib.parse.quote(owner, safe='')}/{urllib.parse.quote(repo, safe='')}"
        )
        payload, _metadata_retry_count = _retry_exact_source_call(
            lambda: _github_fetch_json(api_url, timeout=8.0, headers=headers)
        )
        items = [payload] if isinstance(payload, dict) else []
        try:
            readme, _readme_retry_count = _retry_exact_source_call(
                lambda: _github_fetch_json(
                    f"{api_url}/readme", timeout=8.0, headers=headers
                )
            )
            encoded = str(readme.get("content") or "") if isinstance(readme, dict) else ""
            if encoded and str(readme.get("encoding") or "").lower() == "base64":
                readme_text = base64.b64decode(encoded, validate=False).decode("utf-8", errors="replace")
        except Exception:
            readme_text = ""
    else:
        url = f"{GITHUB_REPO_SEARCH_API}?{urllib.parse.urlencode({'q': query, 'sort': 'updated', 'order': 'desc', 'per_page': max_results})}"
        payload, _search_retry_count = _retry_exact_source_call(
            lambda: _github_fetch_json(url, timeout=6.0, headers=headers)
        )
        items = payload.get("items") if isinstance(payload.get("items"), list) else []
    out: list[dict[str, Any]] = []
    for item in items[:max_results]:
        if not isinstance(item, dict):
            continue
        name = str(item.get("full_name") or item.get("name") or "").strip()
        url_value = str(item.get("html_url") or "").strip()
        if not name or not url_value:
            continue
        raw = dict(item)
        raw["identity_verification"] = {
            "authority": "provider_api_verified",
            "verified": True,
            "independence_group": f"repo:github:{name.lower()}",
            "source_family": "github_repo",
            "source_family_verified": True,
        }
        if readme_text:
            raw["readme_text"] = readme_text
        out.append(
            _result(
                provider="github_repos",
                title=name,
                url=url_value,
                summary=readme_text or str(item.get("description") or name),
                source_type="github_repo",
                raw=raw,
                published_at=str(item.get("updated_at") or ""),
                score_hint=0.62,
            )
        )
    return out


def _parse_arxiv_atom(query: str, *, max_results: int = 5) -> list[dict[str, Any]]:
    exact_id = re.fullmatch(r"id:([A-Za-z0-9./-]+)", query.strip(), re.I)
    if exact_id:
        params = {"id_list": exact_id.group(1), "max_results": max_results}
    else:
        search_query = query
        if not re.search(r"\b(cat|ti|abs|au):", query):
            search_query = f"all:{query}"
        params = {
            "search_query": search_query,
            "sortBy": "lastUpdatedDate",
            "sortOrder": "descending",
            "max_results": max_results,
        }
    url = f"{ARXIV_API}?{urllib.parse.urlencode(params)}"
    root = fetch_xml(url, timeout=6.0)
    out: list[dict[str, Any]] = []
    for entry in root.findall("atom:entry", ATOM_NS)[:max_results]:
        title = " ".join((entry.findtext("atom:title", default="", namespaces=ATOM_NS) or "").split())
        entry_id = (entry.findtext("atom:id", default="", namespaces=ATOM_NS) or "").strip()
        summary = " ".join((entry.findtext("atom:summary", default="", namespaces=ATOM_NS) or "").split())
        published = (entry.findtext("atom:published", default="", namespaces=ATOM_NS) or "").strip()
        authors = [
            " ".join((author.findtext("atom:name", default="", namespaces=ATOM_NS) or "").split())
            for author in entry.findall("atom:author", ATOM_NS)
        ]
        authors = [author for author in authors if author]
        if title and entry_id:
            out.append(
                _result(
                    provider="arxiv_api",
                    title=title,
                    url=entry_id,
                    summary=summary,
                    source_type="paper_index",
                    raw={
                        "query": query,
                        "authors": authors,
                        "identity_verification": {
                            "authority": "provider_api_verified",
                            "verified": True,
                            "independence_group": (
                                "paper:arxiv:"
                                + re.sub(
                                    r"v\d+$",
                                    "",
                                    entry_id.rstrip("/").rsplit("/", 1)[-1],
                                    flags=re.I,
                                )
                            ),
                            "source_family": "paper_index",
                            "source_family_verified": True,
                        },
                    },
                    published_at=published,
                    score_hint=0.74,
                )
            )
    return out


def _openalex_search(query: str, *, max_results: int = 5) -> list[dict[str, Any]]:
    url = f"{OPENALEX_API}?{urllib.parse.urlencode({'search': query, 'per-page': max_results, 'sort': 'publication_date:desc', 'mailto': 'codex@getinformation.local'})}"
    payload = fetch_json(url, timeout=6.0)
    results = payload.get("results") if isinstance(payload.get("results"), list) else []
    out: list[dict[str, Any]] = []
    for work in results[:max_results]:
        if not isinstance(work, dict):
            continue
        title = str(work.get("title") or work.get("display_name") or "").strip()
        if not title:
            continue
        location = work.get("primary_location") if isinstance(work.get("primary_location"), dict) else {}
        url_value = str(location.get("landing_page_url") or work.get("id") or "").strip()
        raw = dict(work)
        raw["identity_verification"] = {
            "authority": "provider_api_verified",
            "verified": True,
            "independence_group": f"paper:openalex:{str(work.get('id') or url_value).rstrip('/').rsplit('/', 1)[-1].lower()}",
            "source_family": "paper_index",
            "source_family_verified": True,
        }
        out.append(
            _result(
                provider="openalex",
                title=title,
                url=url_value,
                summary=title,
                source_type="paper_index",
                raw=raw,
                published_at=str(work.get("publication_date") or ""),
                score_hint=0.7,
            )
        )
    return out


PROVIDERS = {
    "brave_web": _brave_search,
    "bing_rss": _bing_rss_search,
    "hn_algolia": _hn_search,
    "github_repos": _github_search,
    "arxiv_api": _parse_arxiv_atom,
    "openalex": _openalex_search,
}


def _task_spec(task: dict[str, Any]) -> dict[str, Any]:
    payload = _loads(str(task.get("task_json") or ""))
    spec = payload.get("research_task_spec") if isinstance(payload.get("research_task_spec"), dict) else {}
    return spec


def _evaluate_atomic_acceptance(
    task: dict[str, Any],
    evidence: list[dict[str, Any]],
) -> dict[str, Any]:
    payload = _loads(str(task.get("task_json") or ""))
    acceptance = payload.get("atomic_acceptance")
    applicable = payload.get("contract_version") == "atomic_exploration_v1" or isinstance(acceptance, dict)
    if not applicable:
        return {
            "applicable": False,
            "satisfied": False,
            "blocking_gaps": [],
            "matched_targets": [],
            "missing_targets": [],
            "readable_document_count": 0,
            "distinct_url_count": 0,
        }
    acceptance = dict(acceptance) if isinstance(acceptance, dict) else {}
    required_targets = [
        str(item).strip()
        for item in acceptance.get("required_target_tokens", ())
        if isinstance(acceptance.get("required_target_tokens"), list) and str(item).strip()
    ]
    minimum_target_matches = int(
        acceptance.get("minimum_target_matches")
        if acceptance.get("minimum_target_matches") is not None
        else len(required_targets)
    )
    minimum_document_chars = max(1, int(acceptance.get("minimum_document_chars") or 120))
    minimum_distinct_urls = max(1, int(acceptance.get("minimum_distinct_urls") or 1))
    readable: list[tuple[str, str]] = []
    readable_source_types = READABLE_EVIDENCE_SOURCE_TYPES
    for item in evidence:
        envelope_raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
        legacy_result = (
            envelope_raw.get("legacy_result")
            if isinstance(envelope_raw.get("legacy_result"), dict)
            else None
        )
        material = legacy_result or item
        raw = material.get("raw") if isinstance(material.get("raw"), dict) else {}
        source_type = str(material.get("source_type") or "").casefold()
        provider = str(material.get("provider") or "").casefold()
        grounded_chunk = provider == "dossier_topic_chunks" and bool(
            raw.get("document_id")
            or raw.get("chunk_id")
            or item.get("document_id")
        )
        body_value = raw.get("body") or raw.get("document_text") or raw.get("readme_text")
        if (
            not body_value
            and (source_type in readable_source_types or grounded_chunk)
            and not raw.get("discovery_only")
        ):
            body_value = material.get("summary")
        body = str(body_value or "").strip()
        if len(body) < minimum_document_chars:
            continue
        identity = " ".join(
            str(value or "")
            for value in (
                material.get("title") or item.get("title"),
                material.get("url") or item.get("canonical_url") or item.get("url"),
                raw.get("raw_url"),
                raw.get("api_url"),
                raw.get("source_url"),
                raw.get("path"),
                json.dumps(raw.get("paths") or [], ensure_ascii=False),
                raw.get("arxiv_id"),
            )
        ).casefold()
        readable.append(
            (
                identity,
                str(
                    material.get("url")
                    or item.get("canonical_url")
                    or item.get("url")
                    or ""
                ).strip(),
            )
        )
    matched_targets = [
        target
        for target in required_targets
        if any(target.casefold() in identity for identity, _url in readable)
    ]
    missing_targets = [target for target in required_targets if target not in matched_targets]
    distinct_urls = {url for _identity, url in readable if url}
    blocking_gaps = [f"missing_atomic_target:{target.casefold()}" for target in missing_targets]
    if len(matched_targets) < minimum_target_matches:
        blocking_gaps.append(f"atomic_target_count:{len(matched_targets)}/{minimum_target_matches}")
    if len(distinct_urls) < minimum_distinct_urls:
        blocking_gaps.append(f"atomic_distinct_urls:{len(distinct_urls)}/{minimum_distinct_urls}")
    return {
        "applicable": True,
        "satisfied": not blocking_gaps,
        "blocking_gaps": blocking_gaps,
        "matched_targets": matched_targets,
        "missing_targets": missing_targets,
        "readable_document_count": len(readable),
        "distinct_url_count": len(distinct_urls),
        "minimum_document_chars": minimum_document_chars,
        "minimum_target_matches": minimum_target_matches,
        "minimum_distinct_urls": minimum_distinct_urls,
    }


def _providers_for_task(task_type: str, query: str, task: dict[str, Any] | None = None) -> list[str]:
    lowered = f"{task_type} {query}".lower()
    providers: list[str] = []
    if task is not None:
        payload = _loads(str(task.get("task_json") or ""))
        top_level_hints = payload.get("provider_hints") if isinstance(payload.get("provider_hints"), list) else []
        providers.extend(str(item) for item in top_level_hints if str(item) in PROVIDERS)
        spec = _task_spec(task)
        hints = spec.get("provider_hints") if isinstance(spec.get("provider_hints"), list) else []
        providers.extend(str(item) for item in hints if str(item) in PROVIDERS)
    if task_type == "expert_corpus_backfill":
        payload = _loads(str((task or {}).get("task_json") or ""))
        source_records = payload.get("source_records")
        has_registered_sources = isinstance(source_records, list) and any(
            isinstance(item, dict) and str(item.get("url") or "").strip()
            for item in source_records
        )
        discovery_providers = {
            "brave_web",
            "bing_rss",
            "github_repos",
            "hn_algolia",
        }
        if not has_registered_sources:
            discovery_providers.update({"arxiv_api", "openalex"})
        selected = [provider for provider in providers if provider in discovery_providers]
        selected.extend(
            ["brave_web", "bing_rss", "github_repos", "hn_algolia"]
        )
        return list(dict.fromkeys(selected))
    if task_type in {"source_document_backfill"}:
        providers.extend(["brave_web", "hn_algolia"])
    if task_type in {"paper_lineage_backfill", "paper_lineage_search", "paper_fulltext_backfill"}:
        providers.extend(["arxiv_api", "openalex", "github_repos", "brave_web"])
    if task_type in {"people_graph_backfill"}:
        providers.extend(["brave_web", "github_repos", "arxiv_api", "openalex", "hn_algolia"])
    if task_type in {"finance_policy_backfill"}:
        providers.extend(["brave_web", "hn_algolia"])
    if task_type in {
        "record_insight_repair",
        "research_invention_repair",
        "experiment_blueprint_repair",
        "method_transfer_repair",
        "forecast_watchpoint_repair",
    }:
        providers.extend(["arxiv_api", "openalex", "github_repos", "brave_web", "hn_algolia"])
    if any(token in lowered for token in ("paper", "citation", "prior work", "lineage", "arxiv", "openalex")):
        providers.extend(["arxiv_api", "openalex"])
    if any(token in lowered for token in ("person_article", "essay", "blog", "original article", "researcher article")):
        providers.extend(["brave_web", "github_repos", "arxiv_api", "openalex", "hn_algolia"])
    if any(token in lowered for token in ("repo", "github", "implementation", "code", "reproduction", "baseline")):
        providers.append("github_repos")
    if any(token in lowered for token in ("deadline", "application", "grant", "scholarship", "fellowship", "competition", "hackathon", "credits", "student")):
        providers.extend(["brave_web", "hn_algolia", "github_repos"])
    if any(token in lowered for token in ("community", "hacker news", "discussion", "commentary")):
        providers.append("hn_algolia")
    providers.extend(["brave_web", "bing_rss", "hn_algolia"])
    return list(dict.fromkeys(providers))


def _expert_document_type(result: dict[str, Any]) -> str:
    source_type = str(result.get("source_type") or "").lower()
    provider = str(result.get("provider") or "").lower()
    if "paper" in source_type or provider in {"arxiv_api", "openalex"}:
        return "paper"
    if "github" in source_type or provider == "github_repos":
        return "code_profile"
    if "community" in source_type or provider in {"hn_algolia"}:
        return "commentary_channel"
    if "web" in source_type:
        return "web_profile"
    return source_type or "source_profile"


def _expert_trust_tier(result: dict[str, Any]) -> str:
    document_type = _expert_document_type(result)
    provider = str(result.get("provider") or "").lower()
    if document_type in {"paper", "code_profile"}:
        return "primary"
    if provider in {"brave_web", "bing_rss"}:
        return "secondary"
    if document_type == "commentary_channel":
        return "commentary"
    return "supporting"


def _signature_method_pattern(result: dict[str, Any]) -> str:
    provider = str(result.get("provider") or "").lower()
    source_type = str(result.get("source_type") or "").lower()
    if provider == "github_repos" or "github" in source_type:
        return "implementation and reproducibility path"
    if provider in {"arxiv_api", "openalex"} or "paper" in source_type:
        return "paper lineage and citation-grounded method analysis"
    text = f"{result.get('title') or ''} {result.get('summary') or ''}".lower()
    patterns = [
        ("benchmark", "benchmark and evaluation design"),
        ("ablation", "ablation and representation diagnosis"),
        ("agent", "agent trajectory and tool-use workflow"),
        ("world model", "world-model prediction and planning"),
        ("reinforcement", "experience, search, and reward loop"),
        ("github", "implementation and reproducibility path"),
        ("dataset", "dataset and measurement construction"),
        ("proof", "formal reasoning and verifier loop"),
    ]
    for token, pattern in patterns:
        if token in text:
            return pattern
    return "expert corpus evidence backfill"


_EXPERT_CONTRAST_PATTERN = re.compile(
    r"\b(?:limitations?|does\s+not|do\s+not|did\s+not|cannot|can't|failed\s+to|"
    r"no\s+(?:gain|improvement|benefit)|not\s+establish|unresolved|worse\s+than|"
    r"negative\s+results?|difficult\s+to|degradation(?:\s+problem)?|suffers?\s+from|"
    r"falls?\s+short|shortcomings?|bottlenecks?|confined\s+to)\b",
    re.IGNORECASE,
)


def _normalized_person_identity(value: object) -> str:
    return "".join(character for character in str(value or "").casefold() if character.isalnum())


def _expert_result_text(result: dict[str, Any]) -> str:
    raw = result.get("raw") if isinstance(result.get("raw"), dict) else {}
    candidates = [
        raw.get("readme_text"),
        raw.get("abstract"),
        raw.get("body"),
        raw.get("text"),
        result.get("summary"),
        result.get("title"),
    ]
    parts: list[str] = []
    for value in candidates:
        text = str(value or "").strip()
        if text and text not in parts:
            parts.append(text)
    return "\n\n".join(parts).strip()


def _expert_contrasting_excerpt(text: str) -> str:
    parts = [
        part.strip()
        for part in re.split(r"(?<=[.!?])\s+|[\r\n]+", text)
        if part.strip()
    ]
    return " ".join(part for part in parts if _EXPERT_CONTRAST_PATTERN.search(part))[:2400]


def _github_owner_from_result(result: dict[str, Any]) -> str:
    raw = result.get("raw") if isinstance(result.get("raw"), dict) else {}
    owner = raw.get("owner") if isinstance(raw.get("owner"), dict) else {}
    login = str(owner.get("login") or raw.get("owner_login") or "").strip()
    if login:
        return login.casefold()
    parsed = urllib.parse.urlparse(str(result.get("url") or ""))
    if parsed.netloc.casefold().endswith("github.com"):
        parts = [part for part in parsed.path.split("/") if part]
        if parts:
            return parts[0].casefold()
    return ""


def _author_names_from_result(result: dict[str, Any]) -> set[str]:
    raw = result.get("raw") if isinstance(result.get("raw"), dict) else {}
    names: set[str] = set()
    raw_authors = raw.get("authors")
    if isinstance(raw_authors, list):
        for author in raw_authors:
            if isinstance(author, dict):
                value = author.get("name") or author.get("display_name")
            else:
                value = author
            normalized = _normalized_person_identity(value)
            if normalized:
                names.add(normalized)
    authorships = raw.get("authorships")
    if isinstance(authorships, list):
        for authorship in authorships:
            author = authorship.get("author") if isinstance(authorship, dict) else None
            if not isinstance(author, dict):
                continue
            normalized = _normalized_person_identity(author.get("display_name"))
            if normalized:
                names.add(normalized)
    return names


def _expert_source_url_match(
    result_url: str,
    source_records: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if not result_url:
        return None
    candidate = canonicalize_url(result_url)
    candidate_parts = urllib.parse.urlparse(candidate)
    for source in source_records:
        source_url = str(source.get("url") or "").strip()
        if not source_url:
            continue
        expected = canonicalize_url(source_url)
        if candidate == expected:
            return source
        expected_parts = urllib.parse.urlparse(expected)
        if (
            str(source.get("type") or "").casefold() == "github_repo"
            and expected_parts.netloc.casefold().endswith("github.com")
            and candidate_parts.netloc.casefold().endswith("github.com")
            and candidate_parts.path.rstrip("/").casefold().startswith(
                expected_parts.path.rstrip("/").casefold() + "/"
            )
        ):
            return source
    return None


def _expert_result_work_ids(result: dict[str, Any]) -> set[str]:
    raw = result.get("raw") if isinstance(result.get("raw"), dict) else {}
    values: list[object] = [result.get("url"), raw.get("id"), raw.get("doi")]
    raw_ids = raw.get("ids")
    if isinstance(raw_ids, dict):
        values.extend(raw_ids.values())
    elif isinstance(raw_ids, list):
        values.extend(raw_ids)
    identifiers: set[str] = set()
    for value in values:
        text = str(value or "").strip().casefold()
        if not text:
            continue
        arxiv_match = re.search(r"(?:arxiv[\.:/]|/abs/|/pdf/|/html/)(\d{4}\.\d{4,5})", text)
        if arxiv_match:
            identifiers.add(f"arxiv:{arxiv_match.group(1)}")
        openalex_match = re.search(r"(?:openalex\.org/)?(w\d{5,})", text)
        if openalex_match:
            identifiers.add(f"openalex:{openalex_match.group(1)}")
        doi_match = re.search(r"10\.\d{4,9}/[^\s?#]+", text)
        if doi_match:
            identifiers.add(f"doi:{doi_match.group(0).rstrip('/')}")
    return identifiers


def _normalized_work_title(value: object) -> str:
    return "".join(
        character for character in str(value or "").casefold() if character.isalnum()
    )


def _expert_work_identity_signals(
    result: dict[str, Any],
    person_identity: dict[str, Any],
    *,
    matched_source: dict[str, Any] | None,
    author_names: set[str],
) -> dict[str, Any]:
    result_ids = _expert_result_work_ids(result)
    anchor_ids = {
        str(value).strip().casefold()
        for value in person_identity.get("anchor_work_ids", [])
        if str(value).strip()
    }
    title = _normalized_work_title(result.get("title"))
    anchor_titles = {
        _normalized_work_title(value)
        for value in person_identity.get("anchor_titles", [])
        if _normalized_work_title(value)
    }
    canonical_names = {
        _normalized_person_identity(value)
        for value in [
            person_identity.get("canonical_name"),
            *(person_identity.get("aliases") or []),
        ]
        if _normalized_person_identity(value)
    }
    anchor_coauthors = {
        _normalized_person_identity(value)
        for value in person_identity.get("anchor_coauthors", [])
        if _normalized_person_identity(value)
    }
    coauthors = author_names - canonical_names
    searchable_text = " ".join(
        str(value or "").casefold()
        for value in (result.get("title"), result.get("summary"))
    )
    topic_terms = {
        str(value).strip().casefold()
        for value in person_identity.get("topic_terms", [])
        if str(value).strip()
    }
    domain = urllib.parse.urlparse(str(result.get("url") or "")).netloc.casefold()
    domain = domain.removeprefix("www.")
    rejected_domains = {
        str(value).strip().casefold().removeprefix("www.")
        for value in person_identity.get("rejected_domains", [])
        if str(value).strip()
    }
    collision_domain = any(
        domain == rejected or domain.endswith(f".{rejected}")
        for rejected in rejected_domains
    )
    return {
        "anchor_id_match": bool(result_ids & anchor_ids),
        "anchor_title_match": bool(title and title in anchor_titles),
        "anchor_coauthor_match": bool(coauthors & anchor_coauthors),
        "topic_match": any(term in searchable_text for term in topic_terms),
        "registry_source_match": matched_source is not None,
        "known_collision_domain": collision_domain,
        "result_work_ids": sorted(result_ids),
        "matched_anchor_work_ids": sorted(result_ids & anchor_ids),
        "matched_anchor_coauthors": sorted(coauthors & anchor_coauthors),
    }


def _expert_result_qualification(
    result: dict[str, Any],
    task_json: dict[str, Any],
) -> dict[str, Any]:
    source_records = [
        dict(item)
        for item in task_json.get("source_records", [])
        if isinstance(item, dict)
    ]
    person_identity = (
        task_json.get("person_identity")
        if isinstance(task_json.get("person_identity"), dict)
        else {}
    )
    canonical_name = _normalized_person_identity(person_identity.get("canonical_name"))
    aliases = {
        _normalized_person_identity(value)
        for value in [person_identity.get("canonical_name"), *(person_identity.get("aliases") or [])]
        if _normalized_person_identity(value)
    }
    github_handles = {
        str(value).casefold()
        for value in person_identity.get("github_handles", [])
        if str(value).strip()
    }
    matched_source = _expert_source_url_match(str(result.get("url") or ""), source_records)
    owner = _github_owner_from_result(result)
    author_names = _author_names_from_result(result)
    work_identity_signals = _expert_work_identity_signals(
        result,
        person_identity,
        matched_source=matched_source,
        author_names=author_names,
    )
    text_identity = _normalized_person_identity(
        f"{result.get('title') or ''} {result.get('summary') or ''}"
    )

    matched_by = "none"
    identity_strength = "none"
    if matched_source is not None:
        matched_by = "registry_source_url"
        identity_strength = "verified"
    elif owner and owner in github_handles:
        matched_by = "github_owner"
        identity_strength = "verified"
    elif aliases & author_names:
        matched_by = "provider_author"
        identity_strength = "verified"
    elif canonical_name and canonical_name in text_identity:
        matched_by = "text_name_only"
        identity_strength = "probable"

    provider = str(result.get("provider") or "").casefold()
    rejection_reasons: list[str] = []
    if work_identity_signals["known_collision_domain"]:
        rejection_reasons.append("known_identity_collision_domain")
    if provider == "openalex" and not (
        work_identity_signals["anchor_id_match"]
        or work_identity_signals["anchor_title_match"]
        or (
            work_identity_signals["anchor_coauthor_match"]
            and work_identity_signals["topic_match"]
        )
    ):
        rejection_reasons.append("openalex_work_level_identity_mismatch")
    if rejection_reasons:
        identity_gate_status = "quarantined"
        identity_strength = "rejected"
        matched_by = "identity_collision_guard"
    elif identity_strength == "verified":
        identity_gate_status = "verified"
    elif identity_strength == "probable":
        identity_gate_status = "probation"
    else:
        identity_gate_status = "unverified"

    try:
        canonical_identity = canonical_source_identity(result)
        provider_verified = bool(
            canonical_identity.independence_verified
            and canonical_identity.source_family_verified
        )
        verification_authority = canonical_identity.verification_authority
    except (TypeError, ValueError):
        provider_verified = False
        verification_authority = None

    source_type = str(
        (matched_source or {}).get("type") or result.get("source_type") or ""
    ).casefold()
    trust_tier = _expert_trust_tier(result)
    if matched_source is not None:
        if source_type in {"personal_x", "x"}:
            trust_tier = "commentary"
        elif source_type in {"paper_index", "github_profile", "github_repo"}:
            trust_tier = "primary"
        else:
            trust_tier = "direct"
    is_commentary = trust_tier == "commentary" or "commentary" in source_type
    matched_source_is_item_level = matched_source is None or (
        source_type in _EXPERT_ITEM_LEVEL_METHOD_TYPES
        and source_type not in _EXPERT_PROFILE_OR_DISCOVERY_TYPES
    )
    method_eligible = (
        identity_gate_status == "verified"
        and not is_commentary
        and matched_source_is_item_level
        and (provider_verified or matched_source is not None)
    )
    source_confidence = (matched_source or {}).get("operator_evidence_confidence")
    try:
        confidence = float(source_confidence) if source_confidence is not None else 0.9
    except (TypeError, ValueError):
        confidence = 0.9
    if not method_eligible:
        confidence = 0.55 if identity_strength == "probable" else 0.0
    if identity_gate_status == "quarantined":
        corpus_role = "identity_collision_quarantine"
    elif method_eligible:
        corpus_role = "verified_public_work"
    elif identity_strength == "verified" and matched_source is not None:
        corpus_role = "profile_or_discovery_evidence"
    else:
        corpus_role = "probation_unverified_source"
    return {
        "method_evidence_eligible": method_eligible,
        "corpus_role": corpus_role,
        "primary_source": method_eligible and trust_tier in {"primary", "direct", "official"},
        "trust_tier": trust_tier,
        "confidence": round(confidence, 4),
        "identity_strength": identity_strength,
        "identity_gate_status": identity_gate_status,
        "identity_rejection_reasons": rejection_reasons,
        "work_level_identity_signals": work_identity_signals,
        "matched_by": matched_by,
        "matched_source_id": (matched_source or {}).get("id"),
        "provider_identity_verified": provider_verified,
        "verification_authority": verification_authority,
        "github_owner": owner or None,
        "author_names": sorted(author_names),
    }


def _persist_expert_corpus_backfill(
    conn: sqlite3.Connection,
    *,
    task: dict[str, Any],
    task_json: dict[str, Any],
    evidence: list[dict[str, Any]],
) -> dict[str, Any]:
    if str(task.get("task_type") or "") != "expert_corpus_backfill":
        return {"document_count": 0, "signature_count": 0}
    lens_id = str(task_json.get("lens_id") or "").strip()
    if not lens_id:
        return {"document_count": 0, "signature_count": 0, "reason": "missing_lens_id"}
    source_person_id = str(task_json.get("source_person_id") or "").strip()
    source_ids = [str(item) for item in task_json.get("source_ids", []) if str(item)] if isinstance(task_json.get("source_ids"), list) else []
    now = utc_now()
    doc_ids: list[str] = []
    signature_ids: list[str] = []
    for result in evidence:
        url = str(result.get("url") or "").strip()
        title = trim_text(str(result.get("title") or task.get("query") or "Expert corpus backfill"), 500)
        summary = trim_text(str(result.get("summary") or title), 2400)
        if not url and not title:
            continue
        document_type = _expert_document_type(result)
        qualification = _expert_result_qualification(result, task_json)
        full_text = _expert_result_text(result)
        contrasting_excerpt = _expert_contrasting_excerpt(full_text)
        result_raw = result.get("raw") if isinstance(result.get("raw"), dict) else {}
        source_record = (
            result_raw.get("source_record")
            if isinstance(result_raw.get("source_record"), dict)
            else {}
        )
        document_source_id = str(
            qualification.get("matched_source_id")
            or source_record.get("id")
            or result.get("provider")
            or "src_deep_research_agent"
        )
        existing_documents = _dict_rows(
            conn.execute(
                """
                SELECT id, raw_json
                FROM expert_corpus_documents
                WHERE lens_id=? AND source_id=? AND source_url=? AND document_type=?
                LIMIT 1
                """,
                (lens_id, document_source_id, url, document_type),
            )
        )
        existing_document = existing_documents[0] if existing_documents else None
        existing_raw = (
            _loads(str(existing_document["raw_json"] or "{}"))
            if existing_document is not None
            else {}
        )
        doc_id = (
            str(existing_document["id"])
            if existing_document is not None
            else f"expert_doc_backfill_{_digest(lens_id, document_source_id, url or title, document_type)}"
        )
        document_dir = Path(str(task.get("_artifact_dir") or ".")) / "expert-corpus-documents"
        document_dir.mkdir(parents=True, exist_ok=True)
        text_path = document_dir / f"{doc_id}.md"
        text_path.write_text(
            "\n".join(
                [
                    f"# {title}",
                    "",
                    url,
                    "",
                    full_text or summary,
                    "",
                ]
            ),
            encoding="utf-8",
        )
        prior_generated_by = str(existing_raw.get("generated_by") or "")
        upgraded_from_registry_seed = bool(
            existing_raw.get("upgraded_from_registry_seed")
            or (existing_raw and prior_generated_by != "expert_corpus_backfill")
        )
        prior_registry_record = (
            existing_raw.get("prior_registry_record")
            if prior_generated_by == "expert_corpus_backfill"
            else existing_raw
        )
        raw_payload = {
            "generated_by": "expert_corpus_backfill",
            "upgraded_from_registry_seed": upgraded_from_registry_seed,
            "prior_registry_record": prior_registry_record or None,
            "exploration_task_id": task.get("id"),
            "topic_id": task.get("topic_id"),
            "provider": result.get("provider"),
            "source_ids": source_ids,
            "result": result,
            **qualification,
            "negative_evidence": bool(contrasting_excerpt),
            "contrasting_excerpt": contrasting_excerpt,
            "evidence_role": "method" if qualification["method_evidence_eligible"] else "unclassified",
            "method_signal": trim_text(full_text or summary, 2400),
            "provenance": {
                "source_url": url,
                "provider": result.get("provider"),
                "exploration_task_id": task.get("id"),
                "identity_receipt": qualification,
            },
        }
        conn.execute(
            """
            INSERT INTO expert_corpus_documents
              (id, lens_id, source_person_id, source_id, source_url, document_type,
               trust_tier, title, abstract_or_summary, text_chunk_ref,
               citation_metadata_json, raw_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              source_url=excluded.source_url,
              document_type=excluded.document_type,
              trust_tier=excluded.trust_tier,
              title=excluded.title,
              abstract_or_summary=excluded.abstract_or_summary,
              text_chunk_ref=excluded.text_chunk_ref,
              citation_metadata_json=excluded.citation_metadata_json,
              raw_json=excluded.raw_json,
              updated_at=excluded.updated_at
            """,
            (
                doc_id,
                lens_id,
                source_person_id,
                document_source_id,
                url,
                document_type,
                qualification["trust_tier"],
                title,
                summary,
                str(text_path),
                json.dumps(
                    {
                        "provider": result.get("provider"),
                        "published_at": result.get("published_at"),
                        "source_type": result.get("source_type"),
                        "url": url,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                json.dumps(raw_payload, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        if doc_id not in doc_ids:
            doc_ids.append(doc_id)
        if not qualification["method_evidence_eligible"]:
            continue
        method_pattern = _signature_method_pattern(result)
        transfer_pattern = f"{method_pattern} -> GetInformation research invention workflow"
        signature_id = f"expert_signature_backfill_{_digest(lens_id, method_pattern, url or title)}"
        conn.execute(
            """
            INSERT INTO expert_idea_signatures
              (id, lens_id, source_person_id, evidence_ids_json, long_term_problem,
               method_pattern, evaluation_preference, favored_failure_mode, anti_pattern,
               transfer_pattern, signature_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(lens_id, method_pattern, transfer_pattern) DO UPDATE SET
              evidence_ids_json=excluded.evidence_ids_json,
              long_term_problem=excluded.long_term_problem,
              evaluation_preference=excluded.evaluation_preference,
              transfer_pattern=excluded.transfer_pattern,
              signature_json=excluded.signature_json,
              updated_at=excluded.updated_at
            """,
            (
                signature_id,
                lens_id,
                source_person_id,
                json.dumps([doc_id], ensure_ascii=False),
                f"How does {title} change the research lens for evidence-backed invention?",
                method_pattern,
                "Prefer falsifiable experiment blueprints, concrete metrics, and cross-source evidence.",
                "unsupported lens claim without retrieved corpus evidence",
                "persona prompting without corpus retrieval",
                transfer_pattern,
                json.dumps(
                    {
                        "generated_by": "expert_corpus_backfill",
                        "document_id": doc_id,
                        "provider": result.get("provider"),
                        "source_url": url,
                        "summary": summary,
                        "corpus_role": "verified_public_work",
                        "method_evidence_eligible": True,
                        "confidence": qualification["confidence"],
                        "negative_evidence": bool(contrasting_excerpt),
                        "identity_receipt": qualification,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                now,
                now,
            ),
        )
        signature_ids.append(signature_id)
    return {"document_count": len(doc_ids), "signature_count": len(signature_ids), "document_ids": doc_ids[:20], "signature_ids": signature_ids[:20]}


def _task_topic_ids(task: dict[str, Any]) -> list[str]:
    topic_id = str(task.get("topic_id") or "").strip()
    return [topic_id] if topic_id else ["topic_research_workflow"]


def _load_source_document_results(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    query: str = "",
    limit: int = 6,
    include_private: bool = False,
    run_id: str | None = None,
) -> list[dict[str, Any]]:
    """Retrieve diverse, query-relevant chunks from the current dossier topic."""

    privacy_filter = "" if include_private else "AND te.privacy_level = 'public'"
    receipt_run_filter = ""
    query_params: list[Any] = []
    if str(run_id or "").strip():
        receipt_run_filter = "AND json_extract(receipt.raw_json, '$.run_id') = ?"
        query_params.append(str(run_id).strip())
    query_params.extend((topic_id, max(40, int(limit) * 12)))
    rows = _dict_rows(
        conn.execute(
            f"""
            SELECT te.source_id, te.strength, te.layer, te.privacy_level,
                   sd.id AS document_id, sd.title, sd.source_url, sd.source_type,
                   dc.id AS chunk_id, dc.text, dc.chunk_index,
                   s.type AS governed_source_type, s.status AS source_status,
                   scr.id AS capture_receipt_id,
                   scr.content_sha256 AS capture_content_sha256,
                   scr.captured_at AS capture_captured_at,
                   scr.method AS capture_method
            FROM topic_evidence te
            JOIN source_documents sd
              ON sd.normalized_event_id = te.ref_id OR sd.source_url = te.evidence_url
            JOIN document_chunks dc ON dc.document_id = sd.id
            LEFT JOIN sources s ON s.id = te.source_id
            LEFT JOIN source_capture_receipts_v2 scr
              ON scr.id = (
                SELECT receipt.id
                FROM source_capture_receipts_v2 receipt
                WHERE receipt.source_id = te.source_id
                  AND receipt.success = 1
                  AND receipt.error_type IS NULL
                  AND receipt.body_bytes > 0
                  AND receipt.content_sha256 IS NOT NULL
                  AND (receipt.status_code IS NULL
                       OR (receipt.status_code >= 200 AND receipt.status_code < 400))
                  {receipt_run_filter}
                ORDER BY receipt.captured_at DESC, receipt.id DESC
                LIMIT 1
              )
            WHERE te.topic_id = ?
              {privacy_filter}
            ORDER BY te.strength DESC, sd.id ASC, dc.chunk_index ASC
            LIMIT ?
            """,
            tuple(query_params),
        )
    )
    terms = {
        token
        for token in re.findall(r"[a-z0-9][a-z0-9_.+-]{2,}", query.lower())
        if token
        not in {
            "and",
            "the",
            "for",
            "with",
            "from",
            "this",
            "that",
            "official",
            "research",
            "evidence",
            "full",
            "text",
        }
    }

    def relevance(row: dict[str, Any]) -> tuple[float, float, int]:
        title = str(row.get("title") or "").lower()
        text = str(row.get("text") or "").lower()
        title_hits = sum(1 for term in terms if term in title)
        body_hits = sum(1 for term in terms if term in text)
        return (
            float(title_hits * 5 + body_hits * 1.5),
            float(row.get("strength") or 0.0),
            -int(row.get("chunk_index") or 0),
        )

    ranked = sorted(rows, key=relevance, reverse=True)
    selected: list[dict[str, Any]] = []
    selected_chunks: set[str] = set()
    selected_sources: set[str] = set()
    for diverse_only in (True, False):
        for row in ranked:
            chunk_id = str(row.get("chunk_id") or "")
            source_key = str(
                row.get("source_id")
                or row.get("source_url")
                or row.get("document_id")
            )
            if chunk_id in selected_chunks:
                continue
            if diverse_only and source_key in selected_sources:
                continue
            selected.append(row)
            selected_chunks.add(chunk_id)
            selected_sources.add(source_key)
            if len(selected) >= max(1, int(limit)):
                break
        if len(selected) >= max(1, int(limit)):
            break

    results: list[dict[str, Any]] = []
    for row in selected:
        source_id = str(row.get("source_id") or "").strip()
        operator_verified = bool(
            source_id and str(row.get("source_status") or "").strip() == "active"
        )
        capture_verified = bool(
            source_id
            and str(row.get("capture_receipt_id") or "").strip()
            and len(str(row.get("capture_content_sha256") or "")) == 64
        )
        source_url = str(
            row.get("source_url")
            or f"getinfo://source-document/{row.get('document_id')}/{row.get('chunk_index')}"
        )
        source_family = str(
            row.get("governed_source_type") or row.get("source_type") or "source_document"
        )
        independence_group = (
            f"source:{source_id}"
            if source_id
            else f"document:{row.get('document_id')}"
        )
        result = _result(
            provider="dossier_topic_chunks",
            title=str(row.get("title") or "Source document reread"),
            url=source_url,
            summary=str(row.get("text") or ""),
            source_type=source_family,
            raw={
                "document_id": row.get("document_id"),
                "chunk_id": row.get("chunk_id"),
                "chunk_index": row.get("chunk_index"),
                "privacy_level": row.get("privacy_level"),
                "identity_verification": {
                    "authority": (
                        "operator_verified"
                        if operator_verified
                        else (
                            "direct_capture_receipt"
                            if capture_verified
                            else "stored_source_document"
                        )
                    ),
                    "verified": operator_verified or capture_verified,
                    "independence_group": independence_group,
                    "source_family": source_family,
                    "source_family_verified": operator_verified or capture_verified,
                    "capture_receipt_id": row.get("capture_receipt_id"),
                    "capture_content_sha256": row.get("capture_content_sha256"),
                    "capture_captured_at": row.get("capture_captured_at"),
                    "capture_method": row.get("capture_method"),
                },
            },
            score_hint=0.88,
        )
        if source_id:
            result["source_id"] = source_id
        results.append(result)
    return results


def _direct_source_text(html: str, *, max_chars: int = 2_000_000) -> str:
    cleaned = re.sub(r"(?is)<(?:script|style|svg|nav|header|footer)\b[^>]*>.*?</(?:script|style|svg|nav|header|footer)>", " ", html)
    return trim_text(strip_html(cleaned), max(1, int(max_chars)))


def _retry_exact_source_call(
    call: Callable[[], Any],
    *,
    max_attempts: int = 3,
    base_delay_seconds: float = 0.35,
) -> tuple[Any, int]:
    """Retry transient exact-source reads without retrying deterministic 4xx failures."""

    retry_count = 0
    for attempt in range(max(1, int(max_attempts))):
        delay_seconds = base_delay_seconds * (2**attempt)
        try:
            return call(), retry_count
        except urllib.error.HTTPError as exc:
            retryable = exc.code == 429 or exc.code >= 500
            if not retryable or attempt + 1 >= max_attempts:
                raise
            retry_after = str(exc.headers.get("Retry-After") or "").strip()
            if retry_after:
                try:
                    delay_seconds = max(delay_seconds, float(retry_after))
                except ValueError:
                    pass
            reset_at = str(exc.headers.get("X-RateLimit-Reset") or "").strip()
            if reset_at:
                try:
                    delay_seconds = max(delay_seconds, float(reset_at) - time.time())
                except ValueError:
                    pass
        except (urllib.error.URLError, TimeoutError, ssl.SSLError, OSError):
            if attempt + 1 >= max_attempts:
                raise
        retry_count += 1
        time.sleep(max(0.0, min(delay_seconds, 30.0)))
    raise AssertionError("exact source retry loop exhausted")


def _registered_local_capture(
    source: dict[str, Any],
) -> tuple[str, dict[str, Any]] | None:
    configured_path = str(source.get("local_capture_path") or "").strip()
    expected_sha256 = str(source.get("local_capture_sha256") or "").strip().lower()
    if not configured_path or len(expected_sha256) != 64:
        return None
    path = Path(configured_path).expanduser()
    if not path.is_absolute():
        path = Path(__file__).resolve().parents[3] / path
    if not path.is_file():
        return None
    archive_bytes = path.read_bytes()
    archive_sha256 = hashlib.sha256(archive_bytes).hexdigest()
    if archive_sha256 != expected_sha256:
        return None
    member_name = str(source.get("local_capture_member") or "").strip()
    if tarfile.is_tarfile(path):
        if not member_name:
            return None
        with tarfile.open(path, "r:*") as archive:
            try:
                member = archive.getmember(member_name)
            except KeyError:
                return None
            if not member.isfile() or member.size > 5_000_000:
                return None
            extracted = archive.extractfile(member)
            if extracted is None:
                return None
            content = extracted.read(5_000_001)
    else:
        if member_name or len(archive_bytes) > 5_000_000:
            return None
        content = archive_bytes
    if len(content) > 5_000_000:
        return None
    body = trim_text(content.decode("utf-8", errors="replace"), 30_000)
    if len(body) < 180:
        return None
    return body, {
        "path": configured_path,
        "member": member_name or None,
        "sha256": archive_sha256,
        "content_sha256": hashlib.sha256(content).hexdigest(),
        "verified": True,
    }


def _hydrate_expert_source_records(
    task: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if str(task.get("task_type") or "") not in {
        "expert_corpus_backfill",
        "agent_systems_branch_backfill",
    }:
        return [], []
    cached = task.get("_expert_direct_source_cache")
    if isinstance(cached, dict):
        return list(cached.get("results") or []), list(cached.get("attempts") or [])

    payload = _loads(str(task.get("task_json") or ""))
    source_records = [
        dict(item)
        for item in payload.get("source_records", [])
        if isinstance(item, dict) and str(item.get("url") or "").strip()
    ]
    results: list[dict[str, Any]] = []
    attempts: list[dict[str, Any]] = []
    for source in source_records:
        url = str(source.get("url") or "").strip()
        source_type = str(source.get("type") or "web_document")
        source_id = str(source.get("id") or _digest(url))
        if (
            source_type in _EXPERT_PROFILE_OR_DISCOVERY_TYPES
            and source.get("hydrate_as_document") is not True
        ):
            attempts.append(
                {
                    "provider": "direct_source_fetch",
                    "source_id": source_id,
                    "url": url,
                    "status": "skipped_discovery_only_source",
                }
            )
            continue
        try:
            arxiv_match = re.search(r"arxiv\.org/(?:abs|pdf|html)/(\d{4}\.\d{4,5})(?:v\d+)?", url, re.I)
            if arxiv_match:
                arxiv_id = arxiv_match.group(1)
                exact_results, retry_count = _retry_exact_source_call(
                    lambda: _parse_arxiv_atom(f"id:{arxiv_id}", max_results=2)
                )
                exact = next(
                    (
                        item
                        for item in exact_results
                        if arxiv_id in str(item.get("url") or "")
                    ),
                    exact_results[0] if exact_results else None,
                )
                if exact is not None:
                    raw = dict(exact.get("raw") or {})
                    authors = [str(item) for item in raw.get("authors", []) if str(item)]
                    metadata_body = "\n\n".join(
                        part
                        for part in (
                            str(exact.get("title") or source.get("name") or ""),
                            f"Authors: {', '.join(authors)}" if authors else "",
                            str(exact.get("summary") or ""),
                        )
                        if part
                    )
                    fulltext_url = f"https://arxiv.org/html/{arxiv_id}"
                    fulltext = ""
                    fulltext_status = "unavailable"
                    fulltext_error: str | None = None
                    fulltext_retry_count = 0
                    try:
                        fulltext_html, fulltext_retry_count = _retry_exact_source_call(
                            lambda: fetch_url_text(fulltext_url, timeout=15.0)
                        )
                        fulltext = _direct_source_text(str(fulltext_html))
                        fulltext_status = "pass" if len(fulltext) >= 300 else "low_information"
                    except Exception as exc:  # pragma: no cover - network/source dependent
                        fulltext_error = str(exc)
                        fulltext_status = "error"
                    if fulltext_status != "pass":
                        fulltext = ""
                    body = "\n\n".join(part for part in (metadata_body, fulltext) if part)
                    raw.update(
                        {
                            "body": body,
                            "source_record": source,
                            "fulltext_url": fulltext_url,
                            "fulltext_status": fulltext_status,
                            "fulltext_error": fulltext_error,
                        }
                    )
                    results.append(
                        _result(
                            provider="direct_source_fetch",
                            title=str(exact.get("title") or source.get("name") or arxiv_id),
                            url=url,
                            summary=body,
                            source_type=source_type,
                            raw=raw,
                            published_at=str(exact.get("published_at") or ""),
                            score_hint=0.94,
                        )
                    )
                    attempts.append(
                        {
                            "provider": "direct_source_fetch",
                            "source_id": source_id,
                            "url": url,
                            "status": "pass",
                            "route": (
                                "arxiv_exact_fulltext"
                                if fulltext_status == "pass"
                                else "arxiv_exact_abstract_fallback"
                            ),
                            "retry_count": retry_count + fulltext_retry_count,
                            "fulltext_status": fulltext_status,
                            "fulltext_url": fulltext_url,
                            "fulltext_error": fulltext_error,
                            "count": 1,
                            "char_count": len(body),
                        }
                    )
                    continue
            github_match = re.fullmatch(
                r"https?://(?:www\.)?github\.com/([^/?#]+)/([^/?#]+?)/?",
                url,
                re.I,
            )
            if source_type == "github_repo" and github_match:
                owner = github_match.group(1)
                repo = github_match.group(2).removesuffix(".git")
                readme_url = f"https://raw.githubusercontent.com/{owner}/{repo}/HEAD/README.md"
                local_capture = _registered_local_capture(source)
                if local_capture is not None:
                    body, capture_metadata = local_capture
                    title = str(source.get("name") or source.get("title") or f"{owner}/{repo}")
                    results.append(
                        _result(
                            provider="direct_source_fetch",
                            title=title,
                            url=url,
                            summary=body,
                            source_type=source_type,
                            raw={
                                "body": body,
                                "readme_text": body,
                                "owner_login": owner,
                                "source_record": source,
                                "local_capture": capture_metadata,
                                "identity_verification": {
                                    "authority": "hash_verified_local_capture",
                                    "verified": True,
                                    "independence_group": f"registry:{source_id}",
                                    "source_family": source_type,
                                    "source_family_verified": True,
                                    "capture_content_sha256": capture_metadata["content_sha256"],
                                },
                            },
                            score_hint=0.94,
                        )
                    )
                    attempts.append(
                        {
                            "provider": "direct_source_fetch",
                            "source_id": source_id,
                            "url": url,
                            "status": "pass",
                            "route": "registered_local_capture",
                            "resolved_url": readme_url,
                            "archive_sha256": capture_metadata["sha256"],
                            "content_sha256": capture_metadata["content_sha256"],
                            "count": 1,
                            "char_count": len(body),
                        }
                    )
                    continue
                try:
                    readme, retry_count = _retry_exact_source_call(
                        lambda: fetch_url_text(readme_url, timeout=10.0)
                    )
                    body = trim_text(readme, 30_000)
                except Exception as exc:  # pragma: no cover - network/source dependent
                    attempts.append(
                        {
                            "provider": "direct_source_fetch",
                            "source_id": source_id,
                            "url": readme_url,
                            "status": "fallback",
                            "route": "github_raw_readme",
                            "error": str(exc),
                        }
                    )
                    body = ""
                if len(body) >= 180:
                    title = str(source.get("name") or source.get("title") or f"{owner}/{repo}")
                    results.append(
                        _result(
                            provider="direct_source_fetch",
                            title=title,
                            url=url,
                            summary=body,
                            source_type=source_type,
                            raw={
                                "body": body,
                                "readme_text": body,
                                "owner_login": owner,
                                "source_record": source,
                                "identity_verification": {
                                    "authority": "operator_verified",
                                    "verified": True,
                                    "independence_group": f"registry:{source_id}",
                                    "source_family": source_type,
                                    "source_family_verified": True,
                                },
                            },
                            score_hint=0.94,
                        )
                    )
                    attempts.append(
                        {
                            "provider": "direct_source_fetch",
                            "source_id": source_id,
                            "url": url,
                            "status": "pass",
                            "route": "github_raw_readme",
                            "retry_count": retry_count,
                            "resolved_url": readme_url,
                            "count": 1,
                            "char_count": len(body),
                        }
                    )
                    continue
            if urllib.parse.urlparse(url).path.casefold().endswith(".pdf"):
                pdf_bytes, retry_count = _retry_exact_source_call(
                    lambda: fetch_public_url_bytes(
                        url,
                        timeout=20.0,
                        max_bytes=32 * 1024 * 1024,
                    )
                )
                max_pages = max(1, min(int(source.get("pdf_max_pages") or 400), 500))
                body = trim_text(
                    _extract_pdf_document(bytes(pdf_bytes), max_pages=max_pages),
                    500_000,
                )
                if len(body) < 180:
                    attempts.append(
                        {
                            "provider": "direct_source_fetch",
                            "source_id": source_id,
                            "url": url,
                            "status": "low_information",
                            "route": "registered_pdf_fulltext",
                            "retry_count": retry_count,
                            "byte_count": len(pdf_bytes),
                            "char_count": len(body),
                        }
                    )
                    continue
                title = str(
                    source.get("name")
                    or source.get("title")
                    or Path(urllib.parse.urlparse(url).path).name
                )
                content_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
                results.append(
                    _result(
                        provider="direct_source_fetch",
                        title=title,
                        url=url,
                        summary=body,
                        source_type=source_type,
                        raw={
                            "body": body,
                            "source_record": source,
                            "fulltext_status": "pass",
                            "content_sha256": content_sha256,
                            "byte_count": len(pdf_bytes),
                            "page_marker_count": body.count("[Page "),
                            "identity_verification": {
                                "authority": "operator_verified",
                                "verified": True,
                                "independence_group": f"registry:{source_id}",
                                "source_family": source_type,
                                "source_family_verified": True,
                            },
                        },
                        score_hint=0.96,
                    )
                )
                attempts.append(
                    {
                        "provider": "direct_source_fetch",
                        "source_id": source_id,
                        "url": url,
                        "status": "pass",
                        "route": "registered_pdf_fulltext",
                        "retry_count": retry_count,
                        "content_sha256": content_sha256,
                        "byte_count": len(pdf_bytes),
                        "char_count": len(body),
                        "page_marker_count": body.count("[Page "),
                    }
                )
                continue
            html, retry_count = _retry_exact_source_call(
                lambda: fetch_url_text(url, timeout=10.0)
            )
            body = _direct_source_text(html)
            if len(body) < 180:
                attempts.append(
                    {
                        "provider": "direct_source_fetch",
                        "source_id": source_id,
                        "url": url,
                        "status": "low_information",
                        "char_count": len(body),
                    }
                )
                continue
            title = str(source.get("name") or source.get("title") or urllib.parse.urlparse(url).netloc)
            results.append(
                _result(
                    provider="direct_source_fetch",
                    title=title,
                    url=url,
                    summary=body,
                    source_type=source_type,
                    raw={
                        "body": body,
                        "source_record": source,
                        "identity_verification": {
                            "authority": "operator_verified",
                            "verified": True,
                            "independence_group": f"registry:{source_id}",
                            "source_family": source_type,
                            "source_family_verified": True,
                        },
                    },
                    score_hint=0.9,
                )
            )
            attempts.append(
                {
                    "provider": "direct_source_fetch",
                    "source_id": source_id,
                    "url": url,
                    "status": "pass",
                    "retry_count": retry_count,
                    "count": 1,
                    "char_count": len(body),
                }
            )
        except Exception as exc:  # pragma: no cover - network/source dependent
            attempts.append(
                {
                    "provider": "direct_source_fetch",
                    "source_id": source_id,
                    "url": url,
                    "status": "error",
                    "error": str(exc),
                }
            )
    task["_expert_direct_source_cache"] = {"results": results, "attempts": attempts}
    return list(results), list(attempts)


def hydrate_registered_expert_corpus(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    origin_run_id: str | None = None,
    lens_ids: tuple[str, ...] | None = None,
    limit: int = 8,
) -> dict[str, Any]:
    """Hydrate exact expert source records without invoking a reasoning model."""

    rows = _dict_rows(
        conn.execute(
            """
            SELECT *
            FROM exploration_tasks
            WHERE task_type='expert_corpus_backfill'
            ORDER BY
              CASE priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 WHEN 'p2' THEN 2 ELSE 3 END,
              created_at ASC,
              id ASC
            """
        )
    )
    requested_lenses = {str(item) for item in (lens_ids or ()) if str(item).strip()}
    selected: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for row in rows:
        payload = _loads(str(row.get("task_json") or ""))
        if str(payload.get("generated_by") or "") != "expert_corpus.activate":
            continue
        if origin_run_id and str(payload.get("origin_run_id") or "") != origin_run_id:
            continue
        if requested_lenses and str(payload.get("lens_id") or "") not in requested_lenses:
            continue
        selected.append((dict(row), payload))
        if len(selected) >= max(1, int(limit)):
            break

    artifact_dir.mkdir(parents=True, exist_ok=True)
    task_results: list[dict[str, Any]] = []
    document_count = 0
    signature_count = 0
    normalized_event_count = 0
    for task_index, (task, task_json) in enumerate(selected):
        task["_artifact_dir"] = str(artifact_dir)
        results, attempts = _hydrate_expert_source_records(task)
        normalized_ids: list[str] = []
        for result in results:
            _, normalized_id = _insert_result_evidence(
                conn,
                run_id=run_id,
                task=task,
                result=result,
                round_index=-(task_index + 1),
            )
            normalized_ids.append(normalized_id)
        persisted = _persist_expert_corpus_backfill(
            conn,
            task=task,
            task_json=task_json,
            evidence=results,
        )
        task_document_count = int(persisted.get("document_count") or 0)
        task_signature_count = int(persisted.get("signature_count") or 0)
        task_status = "completed" if task_document_count > 0 else "blocked"
        conn.execute(
            "UPDATE exploration_tasks SET status=?, updated_at=? WHERE id=?",
            (task_status, utc_now(), task["id"]),
        )
        document_count += task_document_count
        signature_count += task_signature_count
        normalized_event_count += len(normalized_ids)
        task_results.append(
            {
                "taskId": task["id"],
                "lensId": task_json.get("lens_id"),
                "status": task_status,
                "resultCount": len(results),
                "documentCount": task_document_count,
                "signatureCount": task_signature_count,
                "normalizedEventIds": normalized_ids,
                "attempts": attempts,
            }
        )
    artifact_rows = _dict_rows(
        conn.execute(
            """
            SELECT id
            FROM artifacts
            WHERE run_id=? AND artifact_type='exploration_source_markdown'
            ORDER BY created_at ASC, id ASC
            """,
            (run_id,),
        )
    )
    artifact_ids = tuple(str(row["id"]) for row in artifact_rows)
    grounding = (
        ensure_source_documents(
            conn,
            run_id=run_id,
            artifact_dir=artifact_dir,
            max_documents=max(1, len(artifact_ids)),
            artifact_ids=artifact_ids,
        )
        if artifact_ids
        else {
            "document_count": 0,
            "chunk_count": 0,
            "usable_chunk_count": 0,
            "low_information_chunk_count": 0,
        }
    )
    projection_lens_ids = sorted(
        {
            str(task_json.get("lens_id") or "")
            for _, task_json in selected
            if str(task_json.get("lens_id") or "")
        }
    )
    graph_projections = [
        project_expert_corpus_graph(
            conn,
            lens_id=lens_id,
            artifact_dir=(
                artifact_dir
                if len(projection_lens_ids) == 1
                else artifact_dir / "expert-corpus-graphs" / lens_id
            ),
        )
        for lens_id in projection_lens_ids
    ]
    if len(graph_projections) == 1:
        graph_projection: dict[str, Any] = graph_projections[0]
    else:
        graph_projection = {
            "schemaVersion": 1,
            "status": (
                "pass"
                if graph_projections
                and all(item.get("status") == "pass" for item in graph_projections)
                else "blocked"
            ),
            "lensCount": len(graph_projections),
            "trustedDocumentCount": sum(
                int(item.get("trustedDocumentCount") or 0)
                for item in graph_projections
            ),
            "workEntityCount": sum(
                int(item.get("workEntityCount") or 0) for item in graph_projections
            ),
            "edgeCount": sum(
                int(item.get("edgeCount") or 0) for item in graph_projections
            ),
            "projections": graph_projections,
        }
    if "agent_trajectory_react_lens" in projection_lens_ids:
        agent_systems_branch_pack = build_agent_systems_branch_pack(
            conn,
            lens_id="agent_trajectory_react_lens",
            ontology_path=(
                Path(__file__).resolve().parents[3]
                / "config"
                / "agent-systems-ontology.yaml"
            ),
            artifact_dir=artifact_dir,
            queue_gap_tasks=True,
        )
    else:
        agent_systems_branch_pack = {
            "schemaVersion": 1,
            "status": "not_applicable",
            "reason": "agent_trajectory_react_lens_not_selected",
        }
    conn.commit()

    status = "pass" if selected and document_count > 0 else "blocked"
    artifact_path = artifact_dir / "registered-expert-corpus-hydration.json"
    result = {
        "schemaVersion": 1,
        "status": status,
        "runId": run_id,
        "originRunId": origin_run_id,
        "requestedLensIds": sorted(requested_lenses),
        "taskCount": len(selected),
        "documentCount": document_count,
        "signatureCount": signature_count,
        "normalizedEventCount": normalized_event_count,
        "sourceDocumentCount": int(grounding.get("document_count") or 0),
        "documentChunkCount": int(grounding.get("chunk_count") or 0),
        "usableDocumentChunkCount": int(grounding.get("usable_chunk_count") or 0),
        "lowInformationDocumentChunkCount": int(
            grounding.get("low_information_chunk_count") or 0
        ),
        "graphProjection": graph_projection,
        "agentSystemsBranchPack": agent_systems_branch_pack,
        "aiCallCount": 0,
        "taskResults": task_results,
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result


def hydrate_agent_systems_branch_gaps(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    ontology_path: str | Path,
    lens_id: str = "agent_trajectory_react_lens",
    limit: int = 8,
) -> dict[str, Any]:
    """Hydrate curated domain sources for unresolved Agent Systems branches."""

    rows = _dict_rows(
        conn.execute(
            """
            SELECT *
            FROM exploration_tasks
            WHERE task_type='agent_systems_branch_backfill'
              AND status IN ('queued', 'running')
            ORDER BY
              CASE priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 ELSE 2 END,
              created_at ASC,
              id ASC
            """
        )
    )[: max(1, int(limit))]
    artifact_dir.mkdir(parents=True, exist_ok=True)
    completed_count = 0
    blocked_count = 0
    normalized_event_count = 0
    task_results: list[dict[str, Any]] = []
    for task_index, task in enumerate(rows):
        task = dict(task)
        task["_artifact_dir"] = str(artifact_dir)
        results, attempts = _hydrate_expert_source_records(task)
        normalized_ids: list[str] = []
        for result in results:
            _, normalized_id = _insert_result_evidence(
                conn,
                run_id=run_id,
                task=task,
                result=result,
                round_index=-(task_index + 1),
            )
            normalized_ids.append(normalized_id)
        task_status = "completed" if normalized_ids else "blocked"
        conn.execute(
            "UPDATE exploration_tasks SET status=?, updated_at=? WHERE id=?",
            (task_status, utc_now(), task["id"]),
        )
        completed_count += int(task_status == "completed")
        blocked_count += int(task_status == "blocked")
        normalized_event_count += len(normalized_ids)
        task_payload = _loads(str(task.get("task_json") or ""))
        task_results.append(
            {
                "taskId": task["id"],
                "branchId": task_payload.get("ontology_branch_id"),
                "status": task_status,
                "resultCount": len(results),
                "normalizedEventIds": normalized_ids,
                "attempts": attempts,
            }
        )

    artifact_rows = _dict_rows(
        conn.execute(
            """
            SELECT id
            FROM artifacts
            WHERE run_id=? AND artifact_type='exploration_source_markdown'
            ORDER BY created_at ASC, id ASC
            """,
            (run_id,),
        )
    )
    artifact_ids = tuple(str(row["id"]) for row in artifact_rows)
    grounding = (
        ensure_source_documents(
            conn,
            run_id=run_id,
            artifact_dir=artifact_dir,
            max_documents=max(1, len(artifact_ids)),
            artifact_ids=artifact_ids,
        )
        if artifact_ids
        else {
            "document_count": 0,
            "chunk_count": 0,
            "usable_chunk_count": 0,
            "low_information_chunk_count": 0,
        }
    )
    branch_pack = build_agent_systems_branch_pack(
        conn,
        lens_id=lens_id,
        ontology_path=ontology_path,
        artifact_dir=artifact_dir,
        queue_gap_tasks=False,
    )
    conn.commit()

    coverage_passed = str(branch_pack.get("status") or "") == "pass"
    if completed_count == len(rows) and coverage_passed:
        status = "pass"
    elif completed_count or coverage_passed:
        status = "partial"
    else:
        status = "blocked"
    artifact_path = artifact_dir / "agent-systems-gap-hydration.json"
    result = {
        "schemaVersion": 1,
        "status": status,
        "runId": run_id,
        "taskCount": len(rows),
        "completedTaskCount": completed_count,
        "blockedTaskCount": blocked_count,
        "normalizedEventCount": normalized_event_count,
        "sourceDocumentCount": int(grounding.get("document_count") or 0),
        "documentChunkCount": int(grounding.get("chunk_count") or 0),
        "usableDocumentChunkCount": int(grounding.get("usable_chunk_count") or 0),
        "lowInformationDocumentChunkCount": int(
            grounding.get("low_information_chunk_count") or 0
        ),
        "agentSystemsBranchPack": branch_pack,
        "aiCallCount": 0,
        "taskResults": task_results,
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result


def _collect_round_results(
    query: str,
    *,
    task: dict[str, Any],
    conn: sqlite3.Connection,
    max_results_per_provider: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    provider_query = _compact_provider_query(query, task=task)
    provider_names = _providers_for_task(str(task["task_type"]), provider_query or query, task=task)
    results: list[dict[str, Any]] = []
    attempts: list[dict[str, Any]] = []
    web_results, web_attempts = _hydrate_task_exact_web_documents(task, query)
    if web_attempts:
        attempts.extend(web_attempts)
    if web_results:
        results.extend(web_results)
    paper_results, paper_attempts = _hydrate_task_exact_arxiv_fulltexts(task, query)
    if paper_attempts:
        attempts.extend(paper_attempts)
    if paper_results:
        results.extend(paper_results)
    repo_results, repo_attempts = _hydrate_declared_github_repositories(task)
    if repo_attempts:
        attempts.extend(repo_attempts)
    if repo_results:
        results.extend(repo_results)
    reproduction_results, reproduction_attempts = _hydrate_reproduction_environment_probe(
        task,
        repo_results,
    )
    if reproduction_attempts:
        attempts.extend(reproduction_attempts)
    if reproduction_results:
        results.extend(reproduction_results)
    history_results, history_attempts = _hydrate_github_repository_history(task, query)
    if history_attempts:
        attempts.extend(history_attempts)
    if history_results:
        results.extend(history_results)
    issue_results, issue_attempts = _hydrate_github_issue_tracker(task, query)
    if issue_attempts:
        attempts.extend(issue_attempts)
    if issue_results:
        results.extend(issue_results)
    exact_results, exact_attempts = _hydrate_task_exact_source_targets(task, query)
    if exact_attempts:
        attempts.extend(exact_attempts)
    if exact_results:
        results.extend(exact_results)
    direct_results, direct_attempts = _hydrate_expert_source_records(task)
    if direct_attempts:
        attempts.extend(direct_attempts)
    if direct_results:
        results.extend(direct_results)
    seed_results = _task_seed_results(task)
    if seed_results:
        attempts.append({"provider": "task_seed", "status": "pass", "count": len(seed_results)})
        results.extend(seed_results)
    for provider_name in provider_names:
        provider = PROVIDERS.get(provider_name)
        routed_query = _query_for_provider(provider_name, provider_query or query)
        if provider is None:
            attempts.append(
                {
                    "provider": provider_name,
                    "status": "unavailable",
                    "count": 0,
                    "query": routed_query,
                }
            )
            continue
        try:
            provider_results = provider(routed_query, max_results=max_results_per_provider)
            accepted_results, rejected_results = _prefilter_provider_results(
                provider_name,
                routed_query,
                list(provider_results),
            )
            attempts.append({
                "provider": provider_name,
                "status": "pass",
                "count": len(accepted_results),
                "returned_count": len(provider_results),
                "rejected_count": len(rejected_results),
                "rejected_urls": [
                    str(item.get("url") or "") for item in rejected_results[:10]
                ],
                "query": routed_query,
                "query_normalized": routed_query != query,
            })
            results.extend(accepted_results)
        except Exception as exc:  # pragma: no cover - network/provider dependent
            attempts.append({
                "provider": provider_name,
                "status": "error",
                "error": str(exc),
                "query": routed_query,
                "query_normalized": routed_query != query,
            })
    return results, attempts


def _task_seed_results(task: dict[str, Any]) -> list[dict[str, Any]]:
    task_type = str(task.get("task_type") or "")
    if task_type in PRIVATE_SOURCE_TASK_TYPES:
        payload = _loads(str(task.get("task_json") or ""))
        title = str(payload.get("source_title") or payload.get("title") or task.get("query") or "Private source item").strip()
        url = str(payload.get("source_item_url") or payload.get("url") or "").strip()
        if not url:
            return []
        summary_parts = [
            "Private personalized source seed. Use as interest prior and source-document seed, not as public fact.",
            f"Route: {payload.get('route')}" if payload.get("route") else "",
            f"Interest tags: {', '.join(payload.get('interest_tags') or [])}" if isinstance(payload.get("interest_tags"), list) else "",
            str(payload.get("rationale") or ""),
        ]
        return [
            _result(
                provider="task_seed",
                title=trim_text(title, 280),
                url=url,
                summary=trim_text(" ".join(part for part in summary_parts if part), 1200),
                source_type="private_personalized_source_document",
                raw={"source": "private_source_task_seed", "task_json": payload},
                score_hint=0.74,
            )
        ]
    if task_type == "finance_policy_backfill":
        payload = _loads(str(task.get("task_json") or ""))
        source_record = payload.get("source_record") if isinstance(payload.get("source_record"), dict) else {}
        title = str(
            payload.get("source_record_title")
            or source_record.get("title")
            or task.get("query")
            or "Finance/policy source record"
        ).strip()
        url = str(payload.get("source_record_url") or source_record.get("source_url") or "").strip()
        summary = " ".join(
            part
            for part in [
                f"Finance/policy backfill seed for: {title}.",
                str(source_record.get("summary") or ""),
                "Use this seed as the original market/source record; backfill earnings, capex, guidance, rates, tax/accounting, labor, shareholder pressure, supply-chain, cloud-contract, and AI infrastructure evidence before promoting a finance conclusion.",
            ]
            if part
        )
        if not url:
            return []
        return [
            _result(
                provider="task_seed",
                title=title,
                url=url,
                summary=summary,
                source_type=str(source_record.get("source_type") or "market_quote"),
                raw={"source": "finance_policy_backfill_seed", "source_record": source_record, "task_json": payload},
                published_at=str(source_record.get("published_at") or ""),
                score_hint=0.78,
            )
        ]
    if task_type != "paper_fulltext_backfill":
        return []
    payload = _loads(str(task.get("task_json") or ""))
    publication = payload.get("publication") if isinstance(payload.get("publication"), dict) else {}
    title = str(publication.get("title") or task.get("query") or "Publication full text candidate").strip()
    canonical_url = str(publication.get("canonical_url") or "").strip()
    pdf_url = str(publication.get("pdf_url") or "").strip()
    authors = publication.get("authors") if isinstance(publication.get("authors"), list) else []
    author_text = ", ".join(str(author) for author in authors[:6] if str(author))
    summary = " ".join(
        part
        for part in [
            f"Publication seed for full-text backfill: {title}.",
            f"Authors: {author_text}." if author_text else "",
            "Use this seed to retrieve PDF/HTML full text, method, experiments, code, citations, and reproduction evidence.",
        ]
        if part
    )
    results: list[dict[str, Any]] = []
    if canonical_url:
        results.append(
            _result(
                provider="task_seed",
                title=title,
                url=canonical_url,
                summary=summary,
                source_type="paper_index",
                raw={"source": "paper_fulltext_backfill_seed", "publication": publication},
                published_at=str(publication.get("published_at") or ""),
                score_hint=0.82,
            )
        )
    if pdf_url and pdf_url != canonical_url:
        results.append(
            _result(
                provider="task_seed",
                title=f"{title} PDF",
                url=pdf_url,
                summary=summary + " PDF URL is available and should be grounded before formal paper walkthrough.",
                source_type="paper_index",
                raw={"source": "paper_fulltext_backfill_seed_pdf", "publication": publication},
                published_at=str(publication.get("published_at") or ""),
                score_hint=0.86,
            )
        )
    return results


def _critique(
    *,
    task: dict[str, Any],
    evidence: list[dict[str, Any]],
    round_index: int,
    min_distinct_sources: int = 3,
    min_rounds_before_convergence: int = 1,
    max_rounds: int = 3,
    max_follow_up_queries: int = 4,
) -> dict[str, Any]:
    spec = _task_spec(task)
    expectations = [str(item) for item in spec.get("evidence_expectations", []) if item] if isinstance(spec.get("evidence_expectations"), list) else []
    providers = {str(item.get("provider") or "") for item in evidence}
    source_types = {str(item.get("source_type") or "") for item in evidence}
    urls = {str(item.get("url") or "") for item in evidence if item.get("url")}
    text = " ".join(str(item.get("title") or "") + " " + str(item.get("summary") or "") for item in evidence).lower()
    atomic_acceptance = _evaluate_atomic_acceptance(task, evidence)
    if atomic_acceptance["applicable"]:
        gaps = list(atomic_acceptance["blocking_gaps"])
        if round_index < min_rounds_before_convergence:
            gaps.append("minimum_deepening_rounds_not_met")
        base_query = _compact_provider_query(str(task["query"]), task=task, max_length=180) or str(task["query"])
        follow_up_queries = [
            f"{base_query} retrieve exact primary document {target}"
            for target in atomic_acceptance["missing_targets"]
        ]
        if "minimum_deepening_rounds_not_met" in gaps:
            follow_up_queries.append(f"{base_query} verify captured documents against the atomic success criteria")
        return {
            "round_index": round_index,
            "evidence_count": len(evidence),
            "distinct_url_count": len(urls),
            "min_distinct_sources": atomic_acceptance["minimum_distinct_urls"],
            "providers": sorted(provider for provider in providers if provider),
            "gaps": gaps,
            "follow_up_queries": _prioritize_follow_up_queries(
                follow_up_queries,
                task_type=str(task.get("task_type") or ""),
                max_follow_up_queries=max_follow_up_queries,
            ),
            "converged": round_index >= min_rounds_before_convergence and not gaps,
            "atomic_acceptance": atomic_acceptance,
        }
    gaps: list[str] = []
    if len(urls) < min_distinct_sources:
        gaps.append("not_enough_distinct_sources")
    task_type = str(task["task_type"])
    if task_type in {"paper_lineage_search", "paper_lineage_backfill", "paper_fulltext_backfill", "lab_strategy_backfill"} and not {"arxiv_api", "openalex"} & providers:
        gaps.append("missing_paper_index_evidence")
    if task_type in {"reproduction_probe", "paper_lineage_search", "paper_lineage_backfill", "paper_fulltext_backfill", "experiment_blueprint_repair"} and "github_repos" not in providers:
        gaps.append("missing_code_or_repo_evidence")
    if task_type == "lab_strategy_backfill" and not any(token in text for token in ("lab", "research", "team", "jobs", "talk")):
        gaps.append("missing_lab_strategy_evidence")
    if round_index < min_rounds_before_convergence:
        gaps.append("minimum_deepening_rounds_not_met")
    follow_up_queries: list[str] = []
    base_query = _compact_provider_query(str(task["query"]), task=task, max_length=180) or str(task["query"])
    if "missing_paper_index_evidence" in gaps:
        follow_up_queries.append(f"{base_query} arxiv OpenAlex papers citations")
    if "missing_code_or_repo_evidence" in gaps:
        follow_up_queries.append(f"{base_query} GitHub implementation dataset benchmark")
    if "missing_lab_strategy_evidence" in gaps:
        follow_up_queries.append(f"{base_query} official lab team talks jobs research agenda")
    if (
        "not_enough_distinct_sources" in gaps
        and task_type != "source_universe_gap_expansion"
        and round_index < max(1, min_rounds_before_convergence + 1)
    ):
        follow_up_queries.append(f"{base_query} official paper code discussion")
    if "minimum_deepening_rounds_not_met" in gaps and task_type != "source_universe_gap_expansion":
        follow_up_queries.append(f"{base_query} independent evidence contradictions experiments implementation")
    if task_type in {"neuron_cross_domain_deepening", "neuron_gap_deepening"}:
        if not any(token in text for token in ("experiment", "benchmark", "evaluation", "ablation")):
            gaps.append("missing_experiment_or_evaluation_angle")
            follow_up_queries.append(f"{base_query} experiment benchmark evaluation ablation reproducibility")
        if not any(token in text for token in ("policy", "market", "finance", "startup", "funding", "chip", "gpu")):
            gaps.append("missing_market_policy_or_infrastructure_angle")
            follow_up_queries.append(f"{base_query} market policy infrastructure finance catalyst")
    if task_type in {"opportunity_search", "deadline_opportunity_monitor"} or (
        task_type != "source_universe_gap_expansion" and "opportunity_watch" in spec.get("output_routes", [])
    ):
        if not any(token in text for token in ("deadline", "apply", "application", "register", "closes", "due")):
            gaps.append("missing_deadline_or_application_window")
            follow_up_queries.append(f"{base_query} deadline apply application eligibility")
        if not any(token in text for token in ("student", "university", "maintainer", "startup", "researcher", "eligible", "eligibility")):
            gaps.append("missing_eligibility")
            follow_up_queries.append(f"{base_query} eligibility students developers maintainers")
        if not any(token in text for token in ("credit", "credits", "free", "grant", "prize", "award", "funding", "scholarship")):
            gaps.append("missing_benefit_or_prize")
            follow_up_queries.append(f"{base_query} credits grant prize benefit funding")
        if task_type == "deadline_opportunity_monitor":
            if not any(token in text for token in ("timezone", "utc", "gmt", "pst", "est", "cst", "aoe", "anywhere on earth")):
                gaps.append("missing_deadline_timezone")
                follow_up_queries.append(f"{base_query} deadline timezone AoE UTC official")
            if not any(token in text for token in ("how to apply", "application steps", "submit", "submission", "requirements", "materials")):
                gaps.append("missing_application_steps")
                follow_up_queries.append(f"{base_query} how to apply application steps requirements materials")
            if not any(token in text for token in ("reminder", "calendar", "notify", "subscribe", "email updates", "watch")):
                gaps.append("missing_reminder_or_followup_cadence")
                follow_up_queries.append(f"{base_query} calendar reminder subscribe notification deadline updates")
    if task_type == "source_universe_gap_expansion":
        if not any(token in text for token in ("official", "announcement", "blog", "developer", "docs", "program", "challenge")):
            gaps.append("missing_official_or_primary_source")
            follow_up_queries.append(f"{base_query} official announcement blog docs program challenge")
        if not ({"arxiv_api", "openalex"} & providers) and not any(
            token in text for token in ("arxiv", "paper", "preprint", "openreview", "citation")
        ):
            gaps.append("missing_paper_or_preprint")
            follow_up_queries.append(f"{base_query} arxiv OpenAlex OpenReview paper citation")
        if "github_repos" not in providers and not any(token in text for token in ("github", "code", "repo", "dataset", "benchmark")):
            gaps.append("missing_code_or_dataset")
            follow_up_queries.append(f"{base_query} GitHub code dataset benchmark implementation")
        if not any(token in text for token in ("author", "researcher", "lab", "team", "university", "affiliation")):
            gaps.append("missing_author_or_lab_signal")
            follow_up_queries.append(f"{base_query} author researcher lab team affiliation")
        if not any(token in text for token in ("market", "policy", "finance", "tax", "rate", "funding", "grant", "competition", "credit", "prize")):
            gaps.append("missing_market_policy_or_opportunity_signal")
            follow_up_queries.append(f"{base_query} market policy finance grants competition credits")
        if len(source_types) < 3:
            gaps.append("source_types_still_too_narrow")
            follow_up_queries.append(f"{base_query} official paper code forum policy opportunity")
    if task_type == "person_article_backfill":
        if not any(token in text for token in ("blog", "essay", "article", "homepage", "author", "personal", "original")):
            gaps.append("missing_author_owned_original_article")
            follow_up_queries.append(f"{base_query} original article author homepage blog essay")
        if "github_repos" not in providers and not any(token in text for token in ("github", "repo", "code", "implementation", "demo", "example")):
            gaps.append("missing_related_project_or_code")
            follow_up_queries.append(f"{base_query} GitHub implementation demo code examples")
        if not ({"arxiv_api", "openalex"} & providers) and not any(token in text for token in ("paper", "arxiv", "preprint", "citation", "method")):
            gaps.append("missing_related_paper_or_method_lineage")
            follow_up_queries.append(f"{base_query} arxiv paper method lineage citations")
        if not any(token in text for token in ("comment", "discussion", "react", "response", "hn", "hacker news", "quote", "thread")):
            gaps.append("missing_downstream_expert_reaction")
            follow_up_queries.append(f"{base_query} discussion reaction Hacker News expert commentary")
        if not any(token in text for token in ("experiment", "prototype", "benchmark", "workflow", "build", "apply", "opportunity")):
            gaps.append("missing_actionable_research_or_build_opportunity")
            follow_up_queries.append(f"{base_query} experiment prototype benchmark workflow build opportunity")
    if task_type == "source_document_backfill":
        if not any(token in text for token in ("official", "blog", "paper", "docs", "article", "release", "homepage", "original")):
            gaps.append("missing_source_document_candidate")
            follow_up_queries.append(f"{base_query} official article paper docs original source")
    if task_type == "paper_fulltext_backfill":
        if not any(token in text for token in ("pdf", "full text", "method", "experiment", "dataset", "baseline", "citation", "arxiv")):
            gaps.append("missing_paper_fulltext_or_method_evidence")
            follow_up_queries.append(f"{base_query} PDF HTML full text method experiments dataset baseline citations code")
    if task_type == "people_graph_backfill":
        if not any(token in text for token in ("author", "researcher", "lab", "team", "affiliation", "coauthor", "github")):
            gaps.append("missing_author_or_lab_signal")
            follow_up_queries.append(f"{base_query} author researcher lab affiliation coauthor GitHub")
    if task_type == "finance_policy_backfill":
        if not any(token in text for token in ("earnings", "capex", "guidance", "rates", "tax", "section 174", "layoff", "shareholder", "supply chain", "datacenter", "gpu")):
            gaps.append("missing_finance_policy_catalyst_evidence")
            follow_up_queries.append(f"{base_query} earnings capex guidance rates tax Section 174 layoffs shareholder supply chain")
    if task_type in {"record_insight_repair", "research_invention_repair", "experiment_blueprint_repair", "method_transfer_repair"}:
        if not any(token in text for token in ("experiment", "benchmark", "metric", "ablation", "dataset", "reproduce", "implementation", "method")):
            gaps.append("missing_experiment_or_method_evidence")
            follow_up_queries.append(f"{base_query} experiment benchmark metric ablation dataset implementation method")
    if task_type == "record_insight_repair":
        if not any(token in text for token in ("claim", "source", "article", "paper", "official", "excerpt", "原文", "source chunk")):
            gaps.append("missing_record_source_claims")
            follow_up_queries.append(f"{base_query} original source claims excerpt article paper official")
    if task_type == "forecast_watchpoint_repair":
        if not any(token in text for token in ("watch", "trigger", "forecast", "roadmap", "release", "adoption", "risk")):
            gaps.append("missing_forecast_trigger_evidence")
            follow_up_queries.append(f"{base_query} watch trigger forecast roadmap release adoption risk")
    for expectation in expectations:
        if expectation == "official_or_primary_source" and "missing_official_or_primary_source" not in gaps:
            if not any(token in text for token in ("official", "announcement", "blog", "developer", "docs", "program", "challenge")):
                gaps.append("missing_official_or_primary_source")
                follow_up_queries.append(f"{base_query} official announcement blog docs program challenge")
        if expectation == "author_owned_original_article" and "missing_author_owned_original_article" not in gaps:
            if not any(token in text for token in ("blog", "essay", "article", "homepage", "author", "personal", "original")):
                gaps.append("missing_author_owned_original_article")
                follow_up_queries.append(f"{base_query} original article author homepage blog essay")
        if expectation == "paper_or_preprint" and "missing_paper_or_preprint" not in gaps:
            if not ({"arxiv_api", "openalex"} & providers) and not any(token in text for token in ("arxiv", "paper", "preprint", "openreview", "citation")):
                gaps.append("missing_paper_or_preprint")
                follow_up_queries.append(f"{base_query} arxiv OpenAlex OpenReview paper citation")
        if expectation in {"related_paper_or_method_lineage", "method_lineage"} and "missing_related_paper_or_method_lineage" not in gaps:
            if not ({"arxiv_api", "openalex"} & providers) and not any(token in text for token in ("arxiv", "paper", "preprint", "citation", "method", "lineage")):
                gaps.append("missing_related_paper_or_method_lineage")
                follow_up_queries.append(f"{base_query} arxiv OpenAlex paper method lineage citations")
        if expectation == "code_or_dataset" and "github_repos" not in providers:
            gaps.append("missing_expected_code_or_dataset")
            follow_up_queries.append(f"{base_query} GitHub dataset implementation code")
        if expectation == "related_project_or_code" and "github_repos" not in providers:
            gaps.append("missing_related_project_or_code")
            follow_up_queries.append(f"{base_query} GitHub implementation demo code examples")
        if expectation == "author_or_lab_signal" and "missing_author_or_lab_signal" not in gaps:
            if not any(token in text for token in ("author", "researcher", "lab", "team", "university", "affiliation")):
                gaps.append("missing_author_or_lab_signal")
                follow_up_queries.append(f"{base_query} author researcher lab team affiliation")
        if expectation == "downstream_expert_reaction" and "missing_downstream_expert_reaction" not in gaps:
            if not any(token in text for token in ("comment", "discussion", "react", "response", "hn", "hacker news", "quote", "thread")):
                gaps.append("missing_downstream_expert_reaction")
                follow_up_queries.append(f"{base_query} discussion reaction Hacker News expert commentary")
        if expectation == "actionable_research_or_build_opportunity" and "missing_actionable_research_or_build_opportunity" not in gaps:
            if not any(token in text for token in ("experiment", "prototype", "benchmark", "workflow", "build", "apply", "opportunity")):
                gaps.append("missing_actionable_research_or_build_opportunity")
                follow_up_queries.append(f"{base_query} experiment prototype benchmark workflow build opportunity")
        if expectation == "market_policy_or_opportunity_signal" and "missing_market_policy_or_opportunity_signal" not in gaps:
            if not any(token in text for token in ("market", "policy", "finance", "tax", "rate", "funding", "grant", "competition", "credit", "prize")):
                gaps.append("missing_market_policy_or_opportunity_signal")
                follow_up_queries.append(f"{base_query} market policy finance grants competition credits")
        if expectation == "counter_evidence" and not any(token in text for token in ("risk", "criticism", "contradiction", "counter", "uncertain")):
            gaps.append("missing_expected_counter_evidence")
            follow_up_queries.append(f"{base_query} risks criticism contradiction counter evidence")
    can_converge_by_round = round_index >= min_rounds_before_convergence
    enough_sources = len(urls) >= min_distinct_sources
    forced_last_round = round_index >= max(1, max_rounds) - 1
    return {
        "round_index": round_index,
        "evidence_count": len(evidence),
        "distinct_url_count": len(urls),
        "min_distinct_sources": min_distinct_sources,
        "providers": sorted(provider for provider in providers if provider),
        "gaps": gaps,
        "follow_up_queries": _prioritize_follow_up_queries(
            follow_up_queries,
            task_type=task_type,
            max_follow_up_queries=max_follow_up_queries,
        ),
        "converged": (can_converge_by_round and len(gaps) == 0) or (forced_last_round and enough_sources),
    }


def _ai_critique(
    *,
    task: dict[str, Any],
    evidence: list[dict[str, Any]],
    deterministic: dict[str, Any],
    budget: dict[str, Any],
    artifact_dir: Path,
    run_id: str,
    ai_mode: str | None,
) -> dict[str, Any]:
    task_payload = _loads(str(task.get("task_json") or ""))
    task_contract = {
        key: task_payload.get(key)
        for key in (
            "contract_version",
            "objective",
            "evidence_targets",
            "required_evidence",
            "atomic_acceptance",
            "research_tier",
            "bootstrap_acceptance",
            "success_criteria",
            "non_goals",
            "allow_noncritical_gaps",
            "allow_bounded_negative_findings",
            "minimum_independent_sources",
            "minimum_verified_source_families",
        )
        if task_payload.get(key) is not None
    }
    task_contract["allow_bounded_negative_findings"] = (
        _allows_bounded_negative_findings(task)
    )
    evidence_pack = {
        "task": {key: task.get(key) for key in ("id", "topic_id", "task_type", "query", "rationale", "privacy_scope")},
        "task_contract": task_contract,
        "deterministic_critique": deterministic,
        "exploration_budget": budget,
        "evidence": _analysis_evidence_pack_items(evidence, limit=20),
    }
    output_contract = {
        "gaps": ["missing evidence or reasoning gap"],
        "blocking_acceptance_gaps": ["gap inside the declared atomic success criteria"],
        "follow_up_nonblocking_gaps": ["valuable adjacent question that must become a child task"],
        "follow_up_queries": ["specific next search query"],
        "contradictions": [
            {
                "claim": "claim under review",
                "counterpoint": "conflicting grounded observation",
                "contradiction_scope": "source_to_source|source_internal|claim_to_counterevidence|task_progress",
                "severity": "low|medium|high|critical",
                "evidence_urls": ["url"],
                "resolved": False,
            }
        ],
        "resolved_contradiction_ids": ["contradiction id"],
        "bounded_negative_findings": [
            {
                "statement": "No result was found within the explicitly checked scope; never claim universal absence.",
                "bounded_scope": "exact official pages, repositories, or indexes checked in this run",
                "checked_source_urls": ["verified source URL"],
                "evidence_urls": ["same verified source URL"],
                "bounded_gap_ids": ["gap id from gaps"],
                "exhaustive_within_scope": True,
                "confidence": 0.5,
            }
        ],
        "converged": False,
        "reason": "why this round is or is not enough",
        "risk_flags": ["unsupported_claim"],
    }
    payload = run_ai_json_agent(
        agent_id="exploration_critic",
        task=(
            "Critique the current research evidence and decide whether another search round is "
            "needed. If an expected result is absent, emit a bounded negative finding only for "
            "verified sources actually checked in this run; never claim universal absence. "
            "For an atomic_exploration_v1 task, only failures inside success_criteria may appear "
            "in blocking_acceptance_gaps. Put repository history, downstream adoption, unrelated "
            "benchmarks, and other non-goals in follow_up_nonblocking_gaps so they can become child tasks. "
            "This is a pre-synthesis review: a requested ledger, matrix, specification, or narrative does "
            "not need to exist yet because synthesis creates it after evidence convergence. Never encode "
            "task readiness, deterministic-gate disagreement, or missing final rendering as a source "
            "contradiction; use contradiction_scope=task_progress for those observations. Source "
            "contradictions must describe conflicts inside or between grounded source claims. Treat a "
            "git_blob_sha plus immutable_source_url as immutable file provenance."
        ),
        evidence_pack=evidence_pack,
        output_contract=output_contract,
        artifact_dir=artifact_dir,
        run_id=run_id,
        mode=ai_mode,
        fallback=deterministic,
        timeout=90,
    )
    atomic_acceptance = deterministic.get("atomic_acceptance")
    is_atomic = isinstance(atomic_acceptance, dict) and bool(atomic_acceptance.get("applicable"))
    if is_atomic:
        blocking = payload.get("blocking_acceptance_gaps")
        model_blocking = [str(item) for item in blocking if str(item)] if isinstance(blocking, list) else []
        deterministic_gaps = [str(item) for item in deterministic["gaps"] if str(item)]
        allowed_machine_gaps = {item.casefold(): item for item in deterministic_gaps}
        admitted_model_gaps = [
            allowed_machine_gaps[item.casefold()]
            for item in model_blocking
            if item.casefold() in allowed_machine_gaps
        ]
        effective_gaps = list(
            dict.fromkeys(
                [
                    *deterministic_gaps,
                    *admitted_model_gaps,
                ]
            )
        )
    else:
        gaps = payload.get("gaps")
        effective_gaps = (
            [str(item) for item in gaps if str(item)]
            if isinstance(gaps, list)
            else [str(item) for item in deterministic["gaps"] if str(item)]
        )
    nonblocking_follow_up_gaps = [
        str(item)
        for item in payload.get("follow_up_nonblocking_gaps", ())
        if isinstance(payload.get("follow_up_nonblocking_gaps"), list) and str(item)
    ]
    follow_up = payload.get("follow_up_queries")
    raw_contradictions = [
        dict(item)
        for item in payload.get("contradictions", ())
        if isinstance(item, dict)
    ] if isinstance(payload.get("contradictions"), list) else []
    task_progress_observations = [
        item for item in raw_contradictions if _is_task_progress_contradiction(item)
    ]
    contradictions = [
        item for item in raw_contradictions if not _is_task_progress_contradiction(item)
    ]
    resolved_ids = [
        str(item)
        for item in payload.get("resolved_contradiction_ids", ())
        if str(item).strip()
    ] if isinstance(payload.get("resolved_contradiction_ids"), list) else []
    bounded_negative_findings = [
        dict(item)
        for item in payload.get("bounded_negative_findings", ())
        if isinstance(item, dict)
    ] if isinstance(payload.get("bounded_negative_findings"), list) else []
    contradiction_queries = [
        "Resolve or bound the contradiction: "
        + str(item.get("claim") or item.get("counterpoint") or "conflicting evidence")
        for item in contradictions
        if item.get("resolved") is not True
    ]
    follow_up_limit = int(budget.get("max_follow_up_queries") or 4)
    candidate_follow_up = (
        [str(item) for item in follow_up if str(item)]
        if isinstance(follow_up, list)
        else []
    )
    if not candidate_follow_up and effective_gaps:
        candidate_follow_up = _gap_link_follow_up_queries(
            task=task,
            evidence=evidence,
            gaps=effective_gaps,
            limit=follow_up_limit,
        )
    if not candidate_follow_up and not contradiction_queries:
        candidate_follow_up = list(deterministic["follow_up_queries"])
    if not candidate_follow_up and not contradiction_queries and effective_gaps:
        base_query = str(task.get("query") or "").strip()
        candidate_follow_up = [
            _normalize_generated_query(
                f"{base_query} Resolve this evidence gap: {gap}",
                max_length=500,
            )
            for gap in effective_gaps[:follow_up_limit]
        ]
    return {
        **deterministic,
        "gaps": effective_gaps,
        "follow_up_queries": _prioritize_follow_up_queries(
            [*contradiction_queries, *candidate_follow_up],
            task_type=str(task.get("task_type") or ""),
            max_follow_up_queries=follow_up_limit,
        ),
        "contradictions": contradictions,
        "task_progress_observations": task_progress_observations,
        "resolved_contradiction_ids": resolved_ids,
        "bounded_negative_findings": bounded_negative_findings,
        "converged": (
            (bool(deterministic["converged"]) and not effective_gaps)
            if is_atomic
            else (
                bool(payload.get("converged"))
                if "converged" in payload
                else bool(deterministic["converged"])
            )
        ) and not contradiction_queries,
        "follow_up_nonblocking_gaps": nonblocking_follow_up_gaps,
        "ai_reason": str(payload.get("reason") or ""),
        "risk_flags": [str(item) for item in payload.get("risk_flags", []) if str(item)] if isinstance(payload.get("risk_flags"), list) else [],
        "_ai": payload.get("_ai", {"status": "skipped"}),
    }


def _ai_evidence_intake(
    *,
    task: dict[str, Any],
    evidence: list[dict[str, Any]],
    artifact_dir: Path,
    run_id: str,
    ai_mode: str | None,
) -> dict[str, Any]:
    task_payload = _loads(str(task.get("task_json") or ""))
    fallback = {
        "accepted": False,
        "accepted_result_urls": [],
        "rejected_result_urls": [],
        "risk_flags": ["model_intake_unavailable"],
    }
    return run_ai_json_agent(
        agent_id="exploration_evidence_intake",
        task=(
            "Inspect the governed provider results for obvious result corruption or scope "
            "drift. This stage does not grant source independence and does not synthesize claims."
        ),
        evidence_pack={
            "task": {
                key: task.get(key)
                for key in ("id", "topic_id", "task_type", "query", "privacy_scope")
            },
            "task_contract": {
                key: task_payload.get(key)
                for key in (
                    "contract_version",
                    "evidence_targets",
                    "required_evidence",
                    "atomic_acceptance",
                    "bootstrap_acceptance",
                    "success_criteria",
                    "non_goals",
                )
                if task_payload.get(key) is not None
            },
            "evidence": [
                {
                    "provider": item.get("provider"),
                    "title": item.get("title"),
                    "url": item.get("url"),
                    "source_type": item.get("source_type"),
                }
                for item in evidence[:30]
            ],
        },
        output_contract={
            "accepted": True,
            "accepted_result_urls": ["provider result URL allowed into the evidence store"],
            "rejected_result_urls": ["provider result URL rejected as scope drift or corruption"],
            "risk_flags": ["scope_drift_or_corruption"],
        },
        artifact_dir=artifact_dir,
        run_id=run_id,
        mode=ai_mode,
        fallback=fallback,
        timeout=60,
    )


def _apply_intake_decision(
    results: list[dict[str, Any]],
    decision: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Apply the semantic intake verdict before any provider result is stored.

    Older test/provider adapters may not emit the new item-level fields, so an
    absent ``accepted`` key preserves the prior compatible behavior. An
    explicit pack rejection is fail-closed unless the critic names individual
    URLs that remain in scope.
    """

    accepted_urls = {
        canonicalize_url(str(item))
        for item in decision.get("accepted_result_urls", ())
        if str(item).strip()
    } if isinstance(decision.get("accepted_result_urls"), list) else set()
    rejected_urls = {
        canonicalize_url(str(item))
        for item in decision.get("rejected_result_urls", ())
        if str(item).strip()
    } if isinstance(decision.get("rejected_result_urls"), list) else set()
    pack_accepted = decision.get("accepted")
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for result in results:
        raw_url = str(result.get("url") or "").strip()
        canonical_url = canonicalize_url(raw_url) if raw_url else ""
        explicitly_allowed = bool(canonical_url and canonical_url in accepted_urls)
        explicitly_rejected = bool(canonical_url and canonical_url in rejected_urls)
        keep = not explicitly_rejected
        if pack_accepted is False:
            keep = explicitly_allowed and not explicitly_rejected
        if keep:
            accepted.append(result)
        else:
            rejected.append(result)
    return accepted, rejected


def _write_result_artifact(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    raw_event_id: str,
    task_id: str,
    result: dict[str, Any],
) -> None:
    docs_dir = artifact_dir / "exploration-documents"
    docs_dir.mkdir(parents=True, exist_ok=True)
    artifact_id = f"artifact_exploration_{_digest(run_id, raw_event_id, task_id)}"
    path = docs_dir / f"{artifact_id}.md"
    raw = result.get("raw") if isinstance(result.get("raw"), dict) else {}
    body = str(raw.get("body") or raw.get("document_text") or result.get("summary") or "")
    text = "\n\n".join(
        [
            f"# {result['title']}",
            f"Source: {result['url']}",
            f"Provider: {result['provider']}",
            "",
            body,
        ]
    ).strip()
    path.write_text(text, encoding="utf-8")
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
           size_bytes, created_at, raw_json)
        VALUES (?, ?, ?, 'exploration_source_markdown', ?, ?, 'text/markdown', ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET uri=excluded.uri, size_bytes=excluded.size_bytes, raw_json=excluded.raw_json
        """,
        (
            artifact_id,
            run_id,
            raw_event_id,
            str(path),
            hashlib.sha256(path.read_bytes()).hexdigest(),
            path.stat().st_size,
            utc_now(),
            json.dumps({"source": "deep_research_exploration_loop", "task_id": task_id}, ensure_ascii=False),
        ),
    )


def _insert_result_evidence(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    task: dict[str, Any],
    result: dict[str, Any],
    round_index: int,
) -> tuple[str, str]:
    topic_ids = _task_topic_ids(task)
    task_json = _loads(str(task.get("task_json") or ""))
    source_record = task_json.get("source_record") if isinstance(task_json.get("source_record"), dict) else {}
    source_record_id = str(task_json.get("source_record_id") or source_record.get("normalized_event_id") or "").strip()
    source_record_url = str(task_json.get("source_record_url") or source_record.get("source_url") or "").strip()
    source_record_title = str(task_json.get("source_record_title") or source_record.get("title") or "").strip()
    normalized = {
        "title": result["title"],
        "summary": result["summary"],
        "topic_ids": topic_ids,
        "source_type": result["source_type"],
        "privacy_level": task["privacy_scope"],
        "layer": "fact"
        if result["source_type"]
        in {
            "paper_index",
            "paper_fulltext",
            "github_repo",
            "source_document",
            "repository_history",
            "issue_tracker",
            "reproduction_record",
            "market_quote",
            "market_data",
            "market_dashboard",
        }
        else "commentary",
        "commentary_source": result["source_type"] in {"community_search", "web_search"},
        "exploration_task_id": task["id"],
        "exploration_run_id": run_id,
        "exploration_round": round_index,
        "provider": result["provider"],
        "published_at": result.get("published_at"),
        "fingerprint": result.get("url") or f"{task['id']}:{result['title']}",
    }
    if source_record_id:
        normalized.update(
            {
                "source_record_id": source_record_id,
                "source_record_url": source_record_url,
                "source_record_title": source_record_title,
                "record_repair_task_type": task.get("task_type"),
            }
        )
    raw_id, normalized_id = insert_raw_normalized_event(
        conn,
        source_id="src_deep_research_agent",
        url=str(result.get("url") or f"getinfo://exploration/{task['id']}"),
        title=str(result.get("title") or task["query"]),
        normalized=normalized,
        raw_payload={"result": result, "task": task, "round_index": round_index},
        provenance={
            "collector": "deep_research_agent",
            "task_id": task["id"],
            "task_type": task["task_type"],
            "provider": result["provider"],
            "run_id": run_id,
            "layer": normalized["layer"],
            "round_index": round_index,
        },
        canonical_url=str(result.get("url") or f"getinfo://exploration/{task['id']}/{round_index}"),
        event_key=str(result.get("url") or f"{task['id']}:{round_index}:{result['title']}"),
    )
    conn.execute(
        """
        INSERT INTO topic_evidence
          (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
           layer, privacy_level, observed_at, raw_json)
        VALUES (?, ?, 'normalized_event', ?, 'src_deep_research_agent', ?, ?,
                ?, ?, ?, ?)
        ON CONFLICT(topic_id, evidence_type, ref_id) DO UPDATE SET
          strength=MAX(strength, excluded.strength),
          observed_at=excluded.observed_at,
          raw_json=excluded.raw_json
        """,
        (
            f"topic_evidence_{_digest(task['topic_id'], normalized_id)}",
            task["topic_id"],
            normalized_id,
            result.get("url") or f"getinfo://exploration/{task['id']}",
            float(result.get("score_hint") or 0.55),
            normalized["layer"],
            task["privacy_scope"],
            utc_now(),
            json.dumps({"source": "deep_research_agent", "task_id": task["id"], "provider": result["provider"]}, ensure_ascii=False),
        ),
    )
    _write_result_artifact(
        conn,
        run_id=run_id,
        artifact_dir=Path(task["_artifact_dir"]),
        raw_event_id=raw_id,
        task_id=str(task["id"]),
        result=result,
    )
    discovered_source_id = _materialize_discovered_source(
        conn,
        task=task,
        result=result,
        normalized_id=normalized_id,
    )
    if discovered_source_id:
        conn.execute(
            """
            INSERT INTO topic_evidence
              (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
               layer, privacy_level, observed_at, raw_json)
            VALUES (?, ?, 'source_candidate', ?, ?, ?, 58, 'inference', ?, ?, ?)
            ON CONFLICT(topic_id, evidence_type, ref_id) DO UPDATE SET
              source_id=excluded.source_id,
              evidence_url=excluded.evidence_url,
              observed_at=excluded.observed_at,
              raw_json=excluded.raw_json
            """,
            (
                f"topic_evidence_{_digest(task['topic_id'], discovered_source_id, normalized_id)}",
                task["topic_id"],
                discovered_source_id,
                discovered_source_id,
                result.get("url") or f"getinfo://exploration/{task['id']}",
                task["privacy_scope"],
                utc_now(),
                json.dumps(
                    {
                        "source": "deep_research_source_discovery",
                        "task_id": task["id"],
                        "normalized_event_id": normalized_id,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
            ),
        )
    return raw_id, normalized_id


def _render_synthesis_payload_markdown(payload: Mapping[str, Any]) -> str:
    title = str(payload.get("title") or "Deep research synthesis").strip()
    summary = str(payload.get("summary") or "").strip()
    lines = [f"# {title}"]
    if summary:
        lines.extend(["", summary])

    product = payload.get("evidence_product")
    if isinstance(product, Mapping):
        lines.extend(
            [
                "",
                "## Evidence Product",
                "",
                f"- Type: `{str(product.get('product_type') or 'research_note')}`",
                f"- Coverage: `{str(product.get('coverage_status') or 'unknown')}`",
            ]
        )
        sections = product.get("sections")
        for section in sections if isinstance(sections, list) else ():
            if not isinstance(section, Mapping):
                continue
            heading = str(section.get("heading") or "Finding").strip()
            lines.extend(["", f"### {heading}"])
            findings = section.get("findings")
            for finding in findings if isinstance(findings, list) else ():
                if not isinstance(finding, Mapping):
                    continue
                claim = str(finding.get("claim") or "").strip()
                if not claim:
                    continue
                claim_type = str(finding.get("claim_type") or "fact").strip()
                source_url = str(finding.get("source_url") or "").strip()
                locator = str(finding.get("source_locator") or "").strip()
                lines.append(f"- **{claim_type}**: {claim}")
                if locator:
                    lines.append(f"  - Locator: `{locator}`")
                if source_url:
                    lines.append(f"  - Source: {source_url}")
        unresolved = product.get("unresolved_requirements")
        unresolved_items = [
            str(item).strip()
            for item in (unresolved if isinstance(unresolved, list) else ())
            if str(item).strip()
        ]
        if unresolved_items:
            lines.extend(["", "### Unresolved Requirements"])
            lines.extend(f"- {item}" for item in unresolved_items)

    return "\n".join(lines).strip() + "\n"


def _insert_synthesis_event(
    conn: sqlite3.Connection,
    *,
    task: dict[str, Any],
    run_id: str,
    evidence: list[dict[str, Any]],
    critiques: list[dict[str, Any]],
    synthesis_payload: dict[str, Any] | None = None,
) -> tuple[str, str]:
    providers = sorted({str(item.get("provider") or "") for item in evidence if item.get("provider")})
    top_titles = [str(item.get("title") or "") for item in evidence[:8]]
    remaining_gaps = critiques[-1]["gaps"] if critiques else []
    synthesis_payload = synthesis_payload or {}
    summary = (
        str(synthesis_payload.get("summary") or "")
        or f"Deep research synthesis for '{task['query']}'. Providers: {', '.join(providers) or 'none'}. "
        f"Evidence: {'; '.join(top_titles[:5])}. Remaining gaps: {', '.join(remaining_gaps) or 'none'}."
    )
    body = _render_synthesis_payload_markdown(synthesis_payload)
    result = _result(
        provider=str(synthesis_payload.get("provider") or "deep_research_synthesis"),
        title=str(synthesis_payload.get("title") or f"Synthesis: {task['query'][:180]}"),
        url=f"getinfo://exploration-synthesis/{task['id']}",
        summary=summary,
        source_type="deep_research_synthesis",
        raw={
            "body": body,
            "critiques": critiques,
            "evidence_urls": [item.get("url") for item in evidence],
            "evidence_product": synthesis_payload.get("evidence_product"),
            "hypotheses": synthesis_payload.get("hypotheses", []),
            "contradictions": synthesis_payload.get("contradictions", []),
            "bounded_negative_findings": synthesis_payload.get(
                "bounded_negative_findings", []
            ),
            "next_exploration_tasks": synthesis_payload.get("next_exploration_tasks", []),
            "confidence": synthesis_payload.get("confidence"),
            "ai": synthesis_payload.get("_ai"),
        },
        score_hint=0.66,
    )
    return _insert_result_evidence(conn, run_id=run_id, task=task, result=result, round_index=len(critiques))


def _compile_atomic_nonblocking_child_tasks(
    parent_task: dict[str, Any],
    critiques: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    gaps = list(
        dict.fromkeys(
            str(gap).strip()
            for critique in critiques
            for gap in (
                critique.get("follow_up_nonblocking_gaps", ())
                if isinstance(critique.get("follow_up_nonblocking_gaps"), list)
                else ()
            )
            if str(gap).strip()
        )
    )
    tasks: list[dict[str, Any]] = []
    parent_query = str(parent_task.get("query") or "").strip()
    for gap in gaps:
        lowered = gap.casefold()
        if any(token in lowered for token in ("commit", "release", "issue", "repository history")):
            task_type = "source_document_backfill"
        elif any(token in lowered for token in ("production", "adoption", "deployment", "serving integration")):
            task_type = "cross_source_validation"
        elif any(token in lowered for token in ("paper", "citation", "prior work", "lineage")):
            task_type = "paper_lineage_search"
        elif any(token in lowered for token in ("benchmark", "leaderboard", "metric", "workload")):
            task_type = "reproduction_probe"
        else:
            task_type = "contextual_backfill"
        query = _normalize_generated_query(
            f"{parent_query} Separate evidence product: {gap}",
            max_length=240,
        )
        tasks.append(
            {
                "task_type": task_type,
                "query": query,
                "objective": f"Resolve one adjacent evidence product without reopening the parent task: {gap}",
                "rationale": f"The atomic critic recorded this as valuable but outside the parent completion boundary: {gap}",
                "priority": str(parent_task.get("priority") or "p1"),
                "privacy_scope": str(parent_task.get("privacy_scope") or "public"),
                "contract_version": "atomic_exploration_v1",
                "evidence_targets": [],
                "required_evidence": [f"one readable primary evidence product addressing: {gap}"],
                "success_criteria": [
                    f"Capture and cite at least one readable primary source that directly addresses: {gap}."
                ],
                "non_goals": [
                    "Do not reopen or invalidate the completed parent evidence product.",
                    "Do not combine additional adjacent questions into this child task.",
                ],
                "atomic_acceptance": {
                    "required_target_tokens": [],
                    "minimum_target_matches": 0,
                    "minimum_document_chars": 120,
                    "minimum_distinct_urls": 1,
                },
                "minimum_independent_sources": 1,
                "minimum_verified_source_families": 1,
                "allow_noncritical_gaps": False,
                "generated_by": "atomic_nonblocking_gap_compiler",
            }
        )
    return tasks


def _merge_atomic_nonblocking_child_tasks(
    parent_task: dict[str, Any],
    payload: dict[str, Any],
    critiques: list[dict[str, Any]],
) -> dict[str, Any]:
    existing = payload.get("next_exploration_tasks")
    existing_tasks = [dict(item) for item in existing if isinstance(item, dict)] if isinstance(existing, list) else []
    combined = [
        *existing_tasks,
        *_compile_atomic_nonblocking_child_tasks(parent_task, critiques),
    ]
    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for task in combined:
        key = (
            str(task.get("task_type") or ""),
            _normalize_generated_query(str(task.get("query") or ""), max_length=240).casefold(),
        )
        if not all(key) or key in seen:
            continue
        seen.add(key)
        deduped.append(task)
    return {**payload, "next_exploration_tasks": deduped}


def _ai_synthesis(
    *,
    task: dict[str, Any],
    evidence: list[dict[str, Any]],
    critiques: list[dict[str, Any]],
    artifact_dir: Path,
    run_id: str,
    ai_mode: str | None,
) -> dict[str, Any]:
    task_payload = _loads(str(task.get("task_json") or ""))
    providers = sorted({str(item.get("provider") or "") for item in evidence if item.get("provider")})
    raw_continuation_query = f"{task['query']} {FOLLOWUP_QUERY_PHRASE}"
    continuation_query = _continuation_query_for(str(task.get("query") or ""))
    fallback = {
        "provider": "deep_research_synthesis",
        "title": f"Synthesis: {task['query'][:180]}",
        "summary": (
            f"Deep research synthesis for '{task['query']}'. Providers: {', '.join(providers) or 'none'}. "
            f"Evidence: {'; '.join(str(item.get('title') or '') for item in evidence[:5])}."
        ),
        "evidence_product": {
            "product_type": "bounded_research_synthesis",
            "coverage_status": "blocked_model_fallback",
            "sections": [],
            "unresolved_requirements": list(task_payload.get("success_criteria") or []),
        },
        "hypotheses": [],
        "contradictions": [],
        "next_exploration_tasks": [
            {
                "task_type": str(task.get("task_type") or "paper_lineage_search"),
                "query": continuation_query,
                "original_query": raw_continuation_query,
                "query_normalized": raw_continuation_query != continuation_query,
                "rationale": "Continue the deep-research loop by checking follow-up evidence, code, papers, and contradictions.",
                "priority": str(task.get("priority") or "p1"),
                "privacy_scope": str(task.get("privacy_scope") or "public"),
            }
        ],
        "confidence": 0.55,
    }
    evidence_pack = {
        "task": {key: task.get(key) for key in ("id", "topic_id", "task_type", "query", "rationale", "privacy_scope")},
        "task_contract": {
            key: task_payload.get(key)
            for key in (
                "contract_version",
                "evidence_targets",
                "required_evidence",
                "atomic_acceptance",
                "allow_bounded_negative_findings",
                "success_criteria",
                "non_goals",
            )
            if task_payload.get(key) is not None
        }
        | {
            "allow_bounded_negative_findings": _allows_bounded_negative_findings(
                task
            )
        },
        "critiques": critiques,
        "evidence": _analysis_evidence_pack_items(
            evidence,
            limit=30,
            total_chars=140_000,
            per_item_chars=16_000,
        ),
    }
    output_contract = {
        "title": "short synthesis title",
        "summary": "deep synthesis grounded in evidence",
        "evidence_product": {
            "product_type": "ledger|matrix|protocol_sheet|workflow_specification|research_note",
            "coverage_status": "complete|partial|blocked",
            "sections": [
                {
                    "heading": "section or requested dimension",
                    "findings": [
                        {
                            "claim": "bounded source-grounded finding",
                            "claim_type": "fact|commentary|inference|forecast",
                            "source_url": "source URL",
                            "source_locator": "page, section, line range, blob SHA, or immutable URL",
                        }
                    ],
                }
            ],
            "unresolved_requirements": ["declared success criterion not satisfied"],
        },
        "hypotheses": [{"title": "hypothesis", "layer": "inference", "evidence_urls": ["url"], "confidence": 0.5}],
        "contradictions": [{"claim": "claim", "counterpoint": "counterpoint", "evidence_urls": ["url"]}],
        "bounded_negative_findings": [
            {
                "statement": "No result was found within the explicitly checked scope; never claim universal absence.",
                "bounded_scope": "exact official pages, repositories, or indexes checked in this run",
                "checked_source_urls": ["verified source URL"],
                "evidence_urls": ["same verified source URL"],
                "bounded_gap_ids": ["gap id preserved from critic"],
                "exhaustive_within_scope": True,
                "confidence": 0.5,
            }
        ],
        "next_exploration_tasks": [{"task_type": "paper_lineage_search", "query": "specific query", "rationale": "why"}],
        "confidence": 0.5,
    }
    return run_ai_json_agent(
        agent_id="exploration_synthesizer",
        task=(
            "Synthesize multi-round research evidence into grounded conclusions, hypotheses, "
            "contradictions, and next exploration tasks. For an atomic task, fulfill the requested "
            "evidence product now: use the task query, success_criteria, and non_goals to choose a "
            "ledger, matrix, protocol sheet, workflow specification, or research note; place its "
            "complete structured content in evidence_product and bind every finding to a source URL "
            "plus page, section, line range, git blob SHA, or immutable source URL. Do not leave the "
            "requested product implicit in a generic summary. A negative finding is valid only when "
            "it is explicitly bounded to verified sources checked in this run; never infer "
            "universal absence from a failed or incomplete search."
        ),
        evidence_pack=evidence_pack,
        output_contract=output_contract,
        artifact_dir=artifact_dir,
        run_id=run_id,
        mode=ai_mode,
        fallback=fallback,
        timeout=120,
    )


def _persist_generated_exploration_tasks(
    conn: sqlite3.Connection,
    *,
    parent_task: dict[str, Any],
    tasks: list[dict[str, Any]],
    synthesis_normalized_event_id: str | None,
    dossier_id: str,
    parent_evidence_ids: tuple[str, ...],
) -> int:
    now = utc_now()
    count = 0
    for task in tasks:
        if not isinstance(task, dict):
            continue
        original_query = str(task.get("query") or "")
        normalized_task = {
            **task,
            "query": _normalize_generated_query(original_query, max_length=240),
        }
        try:
            request = InvestigationChildRequest.from_model_task(
                normalized_task,
                dossier_id=dossier_id,
                parent_task_id=str(parent_task["id"]),
                parent_topic_id=str(parent_task["topic_id"]),
                parent_objective=str(
                    parent_task.get("rationale") or parent_task.get("query") or parent_task["id"]
                ),
                parent_privacy_scope=str(parent_task.get("privacy_scope") or "public"),
                parent_evidence_ids=parent_evidence_ids,
            )
        except ValueError:
            continue
        topic_id = request.parent_topic_id
        task_type = request.task_type
        query = request.query
        privacy_scope = request.privacy_scope
        status = request.status
        payload = {
            **task,
            "status": status,
            "privacy_scope": privacy_scope,
            "parent_task_id": parent_task["id"],
            "generated_by": "exploration_synthesis",
            "source_normalized_event_id": synthesis_normalized_event_id,
            "governed_child_request": request.to_dict(),
        }
        payload_original_query = str(payload.get("original_query") or original_query)
        if payload_original_query and payload_original_query != query:
            payload["original_query"] = payload_original_query
            payload["query_normalized"] = True
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
              status=CASE
                WHEN exploration_tasks.status IN ('completed', 'running') THEN exploration_tasks.status
                ELSE excluded.status
              END,
              priority=excluded.priority,
              privacy_scope=CASE
                WHEN exploration_tasks.privacy_scope = 'restricted'
                  OR excluded.privacy_scope = 'restricted' THEN 'restricted'
                WHEN excluded.privacy_scope IN ('private', 'private_local')
                  THEN excluded.privacy_scope
                WHEN exploration_tasks.privacy_scope IN ('private', 'private_local')
                  THEN exploration_tasks.privacy_scope
                WHEN exploration_tasks.privacy_scope = 'private_personalized'
                  OR excluded.privacy_scope = 'private_personalized'
                  THEN 'private_personalized'
                WHEN exploration_tasks.privacy_scope = 'public_or_private_prior'
                  OR excluded.privacy_scope = 'public_or_private_prior'
                  THEN 'public_or_private_prior'
                ELSE 'public'
              END,
              rationale=excluded.rationale,
              task_json=excluded.task_json,
              updated_at=excluded.updated_at
            """,
            (
                f"task_{_digest(topic_id, task_type, query)}",
                topic_id,
                task_type,
                status,
                str(task.get("priority") or parent_task.get("priority") or "p1"),
                privacy_scope,
                query,
                str(task.get("rationale") or "Generated by exploration synthesis for the next research loop."),
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        count += 1
    return count


def _plain_json(value: object) -> object:
    if isinstance(value, Mapping):
        return {str(key): _plain_json(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_plain_json(item) for item in value]
    return value


def _harness_integrity_key() -> bytes:
    raw = os.environ.get("GETINFO_HARNESS_INTEGRITY_KEY", "").strip()
    if raw:
        try:
            decoded = bytes.fromhex(raw)
        except ValueError:
            decoded = raw.encode("utf-8")
        if len(decoded) < 32:
            decoded = hashlib.sha256(decoded).digest()
        return decoded
    if os.environ.get("GETINFO_ENV", "").strip().lower() == "test":
        return b"getinfo-task10-test-integrity-key!!"
    raise RuntimeError("GETINFO_HARNESS_INTEGRITY_KEY is required for governed research")


class _LegacyIdentityResolver:
    """Resolve legacy results only against verified Source Universe identities."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.by_source_id: dict[str, dict[str, Any]] = {}
        self.by_url: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        evidence_rows = _dict_rows(
            self.conn.execute(
                """
                SELECT source_id,
                       SUM(CASE WHEN verified=1 AND independent=1 AND confidence >= 0.75
                                THEN 1 ELSE 0 END) AS verified_independent_count
                FROM source_identity_evidence
                GROUP BY source_id
                """
            )
        )
        evidence_counts = {
            str(row["source_id"]): int(row["verified_independent_count"] or 0)
            for row in evidence_rows
        }
        source_rows = _dict_rows(
            self.conn.execute("SELECT * FROM source_universe_sources ORDER BY id")
        )
        for row in source_rows:
            admission = _loads(str(row.get("admission_json") or ""))
            identity = admission.get("identity") if isinstance(admission.get("identity"), dict) else {}
            raw = _loads(str(row.get("raw_json") or ""))
            admission_count = int(identity.get("independent_evidence_count") or 0)
            verified = bool(identity.get("verified")) and max(
                evidence_counts.get(str(row["id"]), 0), admission_count
            ) > 0
            family = str(
                raw.get("source_family")
                or (
                    raw.get("candidate_raw", {}).get("source_family")
                    if isinstance(raw.get("candidate_raw"), dict)
                    else ""
                )
                or row.get("source_type")
                or "unknown"
            )
            record = {
                "source_id": str(row["id"]),
                "canonical_url": canonicalize_url(str(row["canonical_url"])),
                "source_family": family,
                "verified": verified,
            }
            self.by_source_id[str(row["id"])] = record
            self.by_url[record["canonical_url"]] = record

        channel_rows = _dict_rows(
            self.conn.execute(
                "SELECT source_id, canonical_url FROM source_universe_channels"
            )
        )
        for row in channel_rows:
            record = self.by_source_id.get(str(row["source_id"]))
            if record is not None:
                self.by_url[canonicalize_url(str(row["canonical_url"]))] = record

        alias_rows = _dict_rows(
            self.conn.execute("SELECT * FROM source_identity_aliases_v2 ORDER BY alias_source_id")
        )
        for row in alias_rows:
            record = self.by_source_id.get(str(row["canonical_source_id"]))
            if record is None:
                continue
            self.by_source_id[str(row["alias_source_id"])] = record
            alias_raw = _loads(str(row.get("raw_json") or ""))
            candidates = [
                alias_raw.get("canonical_url"),
                alias_raw.get("url"),
                (
                    alias_raw.get("candidate_raw", {}).get("canonical_url")
                    if isinstance(alias_raw.get("candidate_raw"), dict)
                    else None
                ),
            ]
            for candidate in candidates:
                if str(candidate or "").strip():
                    self.by_url[canonicalize_url(str(candidate))] = record

    def resolve(
        self,
        result: dict[str, Any],
        *,
        privacy_scope: str,
    ) -> object:
        url = str(result.get("canonical_url") or result.get("url") or "").strip()
        canonical_url = canonicalize_url(url) if url else ""
        source_id = str(result.get("source_id") or "").strip()
        record = self.by_source_id.get(source_id) or self.by_url.get(canonical_url)
        enriched = dict(result)
        raw = dict(result.get("raw") or {})
        if record is not None and record["verified"]:
            raw["origin_url"] = record["canonical_url"]
            raw["identity_verification"] = {
                "authority": "source_universe",
                "verified": True,
                "independence_group": f"source_universe:{record['source_id']}",
                "source_family": record["source_family"],
                "source_family_verified": True,
            }
            enriched["source_id"] = record["source_id"]
            enriched["source_family"] = record["source_family"]
        enriched["raw"] = raw
        return _legacy_result_identity(enriched, privacy_scope=privacy_scope)


def _legacy_result_identity(result: dict[str, Any], *, privacy_scope: str) -> object:
    url = str(result.get("url") or "").strip()
    evidence_id = "ev_" + _digest(url or result.get("title"), size=24)
    raw = dict(result.get("raw") or {})
    raw["legacy_result"] = {
        key: _plain_json(value)
        for key, value in result.items()
        if key != "raw"
    } | {"raw": _plain_json(result.get("raw") or {})}
    return canonical_source_identity(
        {
            "source_id": result.get("source_id"),
            "url": url,
            "source_type": result.get("source_type") or "web_document",
            "source_family": result.get("source_family") or result.get("source_type"),
            "provider": result.get("provider") or "unknown",
            "privacy_scope": privacy_scope,
            "evidence_id": evidence_id,
            "raw": raw,
        }
    )


def _task_scope_identity(task: dict[str, Any]) -> object:
    evidence_id = "ev_task_scope_" + _digest(task.get("id"), size=16)
    return canonical_source_identity(
        {
            "url": f"https://getinfo.local/task/{urllib.parse.quote(str(task['id']))}",
            "source_type": "task_contract",
            "provider": "task_seed_only",
            "privacy_scope": task.get("privacy_scope") or "public",
            "evidence_id": evidence_id,
            "raw": {
                "legacy_result": {
                    "provider": "task_seed",
                    "title": str(task.get("query") or task["id"]),
                    "url": f"getinfo://exploration-task/{task['id']}",
                    "summary": str(task.get("rationale") or task.get("query") or "Research task scope"),
                    "source_type": "task_contract",
                    "raw": {"task_id": task["id"]},
                    "score_hint": 0.0,
                }
            },
        }
    )


def _legacy_results_from_evidence(evidence: EvidenceSet) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for source in evidence.sources:
        raw = source.raw.get("legacy_result") if isinstance(source.raw, Mapping) else None
        if not isinstance(raw, Mapping):
            continue
        result = {str(key): _plain_json(value) for key, value in raw.items()}
        if str(result.get("source_type") or "") == "task_contract":
            continue
        results.append(result)
    return results


class _LegacyToolBroker:
    def __init__(self, *, task: dict[str, Any], conn: sqlite3.Connection, max_results: int) -> None:
        self.task = task
        self.conn = conn
        self.max_results = max_results
        self.results: list[dict[str, Any]] = []
        self.attempts: list[dict[str, Any]] = []

    def execute(
        self,
        *,
        request: ToolCallRequest,
        permit: ExecutionPermit,
        context: object,
    ) -> ToolCallResult:
        arguments = request.arguments
        queries = arguments.get("queries") if isinstance(arguments, Mapping) else ()
        if not isinstance(queries, (tuple, list)):
            queries = ()
        for query in queries:
            results, attempts = _collect_round_results(
                str(query),
                task=self.task,
                conn=self.conn,
                max_results_per_provider=self.max_results,
            )
            self.results.extend(results)
            self.attempts.extend(attempts)
        return ToolCallResult(
            request_id=request.request_id,
            tool_name=request.tool_name,
            status="completed",
            evidence_ids=request.evidence_ids,
            payload={
                "results": self.results,
                "attempts": self.attempts,
            },
        )


class _LegacyModelDriver:
    route_provider = "legacy_ai"

    def __init__(
        self,
        *,
        stage: str,
        callback: Callable[[], dict[str, Any]],
        ai_mode: str | None,
    ) -> None:
        self.stage = stage
        self.callback = callback
        self.ai_mode = ai_mode or os.environ.get("GETINFO_AI_MODE") or "off"
        self.route_model = str(self.ai_mode)
        self.last_payload: dict[str, Any] = {}
        self.last_provider = self.route_provider
        self.last_model = self.route_model
        self.last_error: str | None = None

    def capture_reported_identity(self, ai: Mapping[str, Any]) -> bool:
        provider = str(ai.get("provider") or "").strip()
        model = str(ai.get("model") or ai.get("requested_model") or "").strip()
        self.last_provider = provider or "unreported"
        self.last_model = model or "unreported"
        return bool(provider and model)

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            provider=self.route_provider,
            model=self.route_model,
            reasoning_tier="high",
            structured_output=True,
            context_tokens=1_000_000,
        )

    def healthcheck(self) -> ProviderHealth:
        return ProviderHealth(
            self.route_provider, self.route_model, "available", utc_now()
        )

    def estimate(self, request: ModelRequest) -> CostEstimate:
        return CostEstimate(
            self.route_provider,
            self.route_model,
            0,
            0,
            0.0,
            "exact",
            "compatibility_driver",
        )

    def generate_json(self, request: ModelRequest) -> ModelResponse:
        payload = self.callback()
        self.last_payload = payload
        ai = payload.get("_ai") if isinstance(payload.get("_ai"), dict) else {}
        identity_complete = self.capture_reported_identity(ai)
        status = str(ai.get("status") or "missing_ai_receipt")
        if status == "pass" and not identity_complete:
            self.last_error = "missing_ai_identity"
            return ModelResponse(
                status="blocked",
                provider=self.route_provider,
                model=self.route_model,
                error_type=self.last_error,
            )
        if status == "pass":
            return ModelResponse(
                status="completed",
                provider=self.route_provider,
                model=self.route_model,
                output={"status": "completed", "analysis": payload},
                trace_id=str(ai.get("trace_id") or "") or None,
                usage=ProviderUsage(request.request_id, 0, 0, provider_reported_cost_usd=0.0),
            )
        error = str(ai.get("error") or status)
        self.last_error = "http_503" if "503" in error else status
        return ModelResponse(
            status="blocked",
            provider=self.route_provider,
            model=self.route_model,
            error_type=self.last_error,
        )

    def record_health(self, response: ModelResponse) -> None:
        return None


def _governed_stage_receipt(
    *,
    stage: str,
    execution: object,
    driver: _LegacyModelDriver,
    evidence_ids: tuple[str, ...],
) -> GovernedStageReceipt:
    model_receipt = execution.model_receipt
    return GovernedStageReceipt(
        receipt_id=(model_receipt.call_id if model_receipt is not None else f"no_call_{stage}"),
        stage=stage,
        status=(model_receipt.status if model_receipt is not None else "blocked"),
        provider=driver.last_provider,
        model=driver.last_model,
        external_call_ids=((model_receipt.call_id,) if model_receipt is not None else ()),
        evidence_ids=evidence_ids,
        cost_usd=(model_receipt.cost_usd if model_receipt is not None else 0.0),
        fallback_used=False,
        error_type=driver.last_error or execution.failure_kind,
        context_receipt_sha256=execution.context_receipt_sha256,
    )


class _LegacyGovernedInvestigationBackend:
    def __init__(
        self,
        *,
        conn: sqlite3.Connection,
        run_id: str,
        task: dict[str, Any],
        task_budget: dict[str, Any],
        artifact_dir: Path,
        ai_mode: str | None,
    ) -> None:
        self.conn = conn
        self.run_id = run_id
        self.task = task
        self.task_budget = task_budget
        self.artifact_dir = artifact_dir
        self.ai_mode = ai_mode
        self.state_dir = artifact_dir / "investigation-harness" / str(task["id"])
        self.integrity_key = _harness_integrity_key()
        self.critiques: list[dict[str, Any]] = []
        self.round_attempts: dict[str, list[dict[str, Any]]] = {}
        self.round_results: dict[str, list[dict[str, Any]]] = {}
        self.inserted_normalized_ids: list[str] = []
        self.inserted_event_count = 0
        self.generated_task_count = 0
        self.last_raw_id: str | None = None
        self.last_normalized_id: str | None = None
        self.last_synthesis_payload: dict[str, Any] | None = None
        self.identity_resolver = _LegacyIdentityResolver(conn)

    def persist_results(self, results: list[dict[str, Any]], *, round_index: int) -> None:
        seen_urls: set[str] = set()
        for result in results:
            url = str(result.get("url") or "")
            key = url or str(result.get("title") or "")
            if not key or key in seen_urls:
                continue
            seen_urls.add(key)
            before = self.conn.execute(
                "SELECT id FROM normalized_events WHERE canonical_url = ?",
                (url or f"getinfo://exploration/{self.task['id']}/{round_index}",),
            ).fetchone()
            raw_id, normalized_id = _insert_result_evidence(
                self.conn,
                run_id=self.run_id,
                task=self.task,
                result=result,
                round_index=round_index,
            )
            self.last_raw_id = raw_id
            self.last_normalized_id = normalized_id
            if normalized_id not in self.inserted_normalized_ids:
                self.inserted_normalized_ids.append(normalized_id)
            if before is None:
                self.inserted_event_count += 1
        self.conn.commit()

    def investigate_round(
        self,
        *,
        round_id: str,
        dossier_id: str,
        contract: InvestigationContract,
        plan: object,
        evidence: EvidenceSet,
        remaining_wall_seconds: float,
        remaining_cost_usd: float,
    ) -> InvestigationRoundOutcome:
        started = time.monotonic()
        broker = _LegacyToolBroker(
            task=self.task,
            conn=self.conn,
            max_results=int(self.task_budget["max_results_per_provider"]),
        )
        prior_results = _legacy_results_from_evidence(evidence)

        def intake_callback() -> dict[str, Any]:
            return _ai_evidence_intake(
                task=self.task,
                evidence=self._dedupe_results([*prior_results, *broker.results]),
                artifact_dir=self.artifact_dir,
                run_id=self.run_id,
                ai_mode=self.ai_mode,
            )

        intake_execution, intake_driver, intake_context_evidence_ids = self._execute_governed(
            stage="evidence_intake",
            stage_id=f"{round_id}_intake",
            dossier_id=dossier_id,
            objective=f"Acquire bounded evidence for: {contract.objective}",
            evidence=evidence,
            callback=intake_callback,
            broker=broker,
            questions=plan.questions,
            remaining_cost_usd=remaining_cost_usd,
        )
        self._hydrate_driver_from_execution(intake_driver, intake_execution)
        intake_receipt = _governed_stage_receipt(
            stage="evidence_intake",
            execution=intake_execution,
            driver=intake_driver,
            evidence_ids=intake_context_evidence_ids,
        )
        if intake_receipt.successful:
            accepted_results, rejected_results = _apply_intake_decision(
                broker.results,
                intake_driver.last_payload,
            )
            if rejected_results:
                broker.attempts.append(
                    {
                        "provider": "semantic_intake_gate",
                        "status": "quarantined",
                        "count": len(rejected_results),
                        "urls": [
                            str(item.get("url") or "")
                            for item in rejected_results[:20]
                        ],
                        "risk_flags": list(
                            intake_driver.last_payload.get("risk_flags") or []
                        ),
                    }
                )
            broker.results = accepted_results
        persisted_results = self._load_persisted_task_results()
        combined_results = self._dedupe_results(
            [*prior_results, *persisted_results, *broker.results]
        )
        self.persist_results(broker.results, round_index=plan.round_index)
        self.round_attempts[round_id] = list(broker.attempts)
        self.round_results[round_id] = list(broker.results)
        identities = self._merge_identities(
            self.identity_resolver.resolve(
                result, privacy_scope=str(self.task["privacy_scope"])
            )
            for result in combined_results
        )
        task_scope = next(
            (source for source in evidence.sources if source.provenance_kind == "task_seed_only"),
            _task_scope_identity(self.task),
        )
        candidate_evidence = EvidenceSet(
            sources=(task_scope, *identities),
            claims=evidence.claims,
            contradictions=evidence.contradictions,
            critical_gaps=evidence.critical_gaps,
            blackboard_anchor=f"blackboard:{round_id}:precritic",
            context_anchor=evidence.context_anchor,
        )
        if not intake_receipt.successful:
            blocked_evidence = EvidenceSet(
                sources=evidence.sources,
                claims=evidence.claims,
                contradictions=evidence.contradictions,
                critical_gaps=evidence.critical_gaps,
                blackboard_anchor=f"blackboard:{round_id}:intake_blocked",
                context_anchor=intake_execution.context_receipt_sha256,
            )
            blocked_receipt = GovernedStageReceipt(
                receipt_id=intake_receipt.receipt_id,
                stage="critic",
                status=intake_receipt.status,
                provider=intake_receipt.provider,
                model=intake_receipt.model,
                external_call_ids=intake_receipt.external_call_ids,
                evidence_ids=intake_context_evidence_ids,
                cost_usd=intake_receipt.cost_usd,
                fallback_used=intake_receipt.fallback_used,
                error_type=intake_receipt.error_type,
                context_receipt_sha256=intake_execution.context_receipt_sha256,
            )
            return InvestigationRoundOutcome(
                status=stage_failure_status(blocked_receipt),
                evidence=blocked_evidence,
                critic_receipt=blocked_receipt,
                next_questions=plan.questions,
                converged=False,
                tool_receipts=(),
                model_receipts=(intake_receipt,),
                child_task_ids=(),
                cost_usd=intake_receipt.cost_usd,
                wall_seconds=max(0.0, time.monotonic() - started),
            )

        deterministic_holder: dict[str, Any] = {}

        def critic_callback() -> dict[str, Any]:
            deterministic = _critique(
                task=self.task,
                evidence=combined_results,
                round_index=plan.round_index,
                min_distinct_sources=int(self.task_budget["min_distinct_sources"]),
                min_rounds_before_convergence=int(self.task_budget["min_rounds_before_convergence"]),
                max_rounds=int(self.task_budget["max_rounds"]),
                max_follow_up_queries=int(self.task_budget["max_follow_up_queries"]),
            )
            deterministic_holder.update(deterministic)
            return _ai_critique(
                task=self.task,
                evidence=combined_results,
                deterministic=deterministic,
                budget=self.task_budget,
                artifact_dir=self.artifact_dir,
                run_id=self.run_id,
                ai_mode=self.ai_mode,
            )

        critic_broker = _LegacyToolBroker(
            task=self.task,
            conn=self.conn,
            max_results=int(self.task_budget["max_results_per_provider"]),
        )
        execution, driver, context_evidence_ids = self._execute_governed(
            stage="critic",
            stage_id=f"{round_id}_critic",
            dossier_id=dossier_id,
            objective=contract.objective,
            evidence=candidate_evidence,
            callback=critic_callback,
            broker=critic_broker,
            questions=(),
            remaining_cost_usd=max(0.0, remaining_cost_usd - intake_receipt.cost_usd),
            include_tool=False,
        )
        self._hydrate_driver_from_execution(driver, execution)
        critique = driver.last_payload or deterministic_holder
        critique["attempts"] = list(broker.attempts)
        typed_contradictions, contradiction_gaps = self._contradictions_from_payload(
            critique,
            candidate_evidence,
        )
        contradiction_by_id = {
            item.contradiction_id: item for item in candidate_evidence.contradictions
        }
        contradiction_by_id.update(
            {item.contradiction_id: item for item in typed_contradictions}
        )
        resolved_ids = {
            str(item)
            for item in critique.get("resolved_contradiction_ids", ())
            if str(item).strip()
        }
        for contradiction_id in resolved_ids:
            existing = contradiction_by_id.get(contradiction_id)
            if existing is not None:
                contradiction_by_id[contradiction_id] = EvidenceContradiction(
                    contradiction_id=existing.contradiction_id,
                    proposition=existing.proposition,
                    severity=existing.severity,
                    evidence_ids=existing.evidence_ids,
                    resolved=True,
                )
        gaps = (
            critique.get("gaps")
            if isinstance(critique.get("gaps"), list)
            else deterministic_holder.get("gaps", ())
        )
        critical_gaps = tuple(
            str(item) for item in [*(gaps or ()), *contradiction_gaps]
        )
        claim_context = EvidenceSet(
            sources=candidate_evidence.sources,
            claims=candidate_evidence.claims,
            contradictions=tuple(
                sorted(contradiction_by_id.values(), key=lambda item: item.contradiction_id)
            ),
            critical_gaps=critical_gaps,
            blackboard_anchor=f"blackboard:{round_id}:critic_claim_context",
            context_anchor=execution.context_receipt_sha256,
        )
        typed_claims = self._claims_from_synthesis(critique, claim_context)
        claims_by_id = {
            item.claim_id: item for item in candidate_evidence.claims
        }
        claims_by_id.update({item.claim_id: item for item in typed_claims})
        updated = EvidenceSet(
            sources=candidate_evidence.sources,
            claims=tuple(sorted(claims_by_id.values(), key=lambda item: item.claim_id)),
            contradictions=tuple(
                sorted(contradiction_by_id.values(), key=lambda item: item.contradiction_id)
            ),
            critical_gaps=critical_gaps,
            blackboard_anchor=f"blackboard:{round_id}:critic",
            context_anchor=execution.context_receipt_sha256,
        )
        critic_receipt = _governed_stage_receipt(
            stage="critic",
            execution=execution,
            driver=driver,
            evidence_ids=context_evidence_ids,
        )
        if critic_receipt.evidence_ids != updated.evidence_ids:
            raise RuntimeError("critic receipt evidence differs from signed context")
        self.critiques.append(critique)
        tool_receipts = tuple(
            GovernedStageReceipt(
                receipt_id=item.receipt_id,
                stage="tool",
                status="completed",
                provider="legacy_provider_router",
                model=item.tool_name,
                external_call_ids=(item.receipt_id,),
                evidence_ids=item.evidence_ids,
                cost_usd=0.0,
                context_receipt_sha256=intake_execution.context_receipt_sha256,
            )
            for item in intake_execution.tool_receipts
        )
        status = "completed"
        if execution.output.status == "blocked_unknown_external_outcome":
            status = "blocked_unknown_external_outcome"
        elif execution.output.status == "deferred_budget":
            status = "deferred_budget"
        elif not critic_receipt.successful:
            status = "blocked_model_unavailable"
        return InvestigationRoundOutcome(
            status=status,
            evidence=updated,
            critic_receipt=critic_receipt,
            next_questions=tuple(str(item) for item in critique.get("follow_up_queries", ()) if str(item)),
            converged=critic_receipt.successful and bool(critique.get("converged")),
            tool_receipts=tool_receipts,
            model_receipts=(intake_receipt, critic_receipt),
            child_task_ids=(),
            cost_usd=intake_receipt.cost_usd + critic_receipt.cost_usd,
            wall_seconds=max(0.0, time.monotonic() - started),
        )

    def synthesize(
        self,
        *,
        synthesis_id: str,
        dossier_id: str,
        contract: InvestigationContract,
        evidence: EvidenceSet,
        round_receipts: tuple[object, ...],
        remaining_wall_seconds: float,
        remaining_cost_usd: float,
    ) -> InvestigationSynthesisOutcome:
        legacy_evidence = _legacy_results_from_evidence(evidence)

        def synthesis_callback() -> dict[str, Any]:
            payload = _ai_synthesis(
                task=self.task,
                evidence=legacy_evidence,
                critiques=self.critiques,
                artifact_dir=self.artifact_dir,
                run_id=self.run_id,
                ai_mode=self.ai_mode,
            )
            return _merge_atomic_nonblocking_child_tasks(
                self.task,
                payload,
                self.critiques,
            )

        broker = _LegacyToolBroker(
            task=self.task,
            conn=self.conn,
            max_results=int(self.task_budget["max_results_per_provider"]),
        )
        execution, driver, _ = self._execute_governed(
            stage="synthesis",
            stage_id=synthesis_id,
            dossier_id=dossier_id,
            objective=f"Synthesize validated investigation for: {contract.objective}",
            evidence=evidence,
            callback=synthesis_callback,
            broker=broker,
            questions=(),
            remaining_cost_usd=remaining_cost_usd,
            include_tool=False,
        )
        self._hydrate_driver_from_execution(driver, execution)
        receipt = _governed_stage_receipt(
            stage="synthesis",
            execution=execution,
            driver=driver,
            evidence_ids=evidence.evidence_ids,
        )
        payload = driver.last_payload
        self.last_synthesis_payload = payload if receipt.successful else None
        claims = self._claims_from_synthesis(payload, evidence) if receipt.successful else ()
        contradictions, contradiction_gaps = (
            self._contradictions_from_payload(payload, evidence)
            if receipt.successful
            else ((), ())
        )
        contradiction_questions = tuple(
            f"Resolve or bound the contradiction {item.contradiction_id}: {item.proposition}"
            for item in contradictions
            if not item.resolved
        )
        status = "completed" if receipt.successful else "blocked_model_unavailable"
        return InvestigationSynthesisOutcome(
            status=status,
            receipt=receipt,
            final_claims=claims,
            unresolved_gaps=contradiction_gaps,
            summary=str(payload.get("summary") or "") if receipt.successful else "",
            next_questions=tuple(
                [
                    *(
                        str(item.get("query") or "")
                        for item in payload.get("next_exploration_tasks", ())
                        if isinstance(item, dict) and str(item.get("query") or "")
                    ),
                    *contradiction_questions,
                ]
            ) if receipt.successful and isinstance(payload.get("next_exploration_tasks"), list) else contradiction_questions,
            child_task_ids=(),
            contradictions=contradictions,
        )

    def recover_synthesis_payload(self) -> dict[str, Any] | None:
        if self.last_synthesis_payload is not None:
            return self.last_synthesis_payload
        for path in sorted(self.state_dir.glob("synthesis_*/gateway/permit_*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                execution = payload.get("execution") if isinstance(payload, dict) else None
                analysis = self._analysis_from_execution_payload(execution)
            except (OSError, json.JSONDecodeError, TypeError, ValueError):
                continue
            if analysis:
                self.last_synthesis_payload = analysis
                return analysis
        return None

    def _execute_governed(
        self,
        *,
        stage: str,
        stage_id: str,
        dossier_id: str,
        objective: str,
        evidence: EvidenceSet,
        callback: Callable[[], dict[str, Any]],
        broker: _LegacyToolBroker,
        questions: tuple[str, ...],
        remaining_cost_usd: float,
        include_tool: bool = True,
    ) -> tuple[object, _LegacyModelDriver, tuple[str, ...]]:
        stage_dir = self.state_dir / stage_id
        board = ResearchBlackboard(stage_dir / "blackboard")
        existing = {item.observation_id for item in board.snapshot(dossier_id).observations}
        for source in evidence.sources:
            observation_id = "obs_" + _digest(stage_id, source.source_id, size=20)
            if observation_id in existing:
                continue
            legacy = source.raw.get("legacy_result") if isinstance(source.raw, Mapping) else {}
            text = "\n\n".join(
                part
                for part in (
                    str(legacy.get("title") or source.source_family),
                    str(legacy.get("summary") or source.canonical_url),
                )
                if part
            )
            board.append_observation(
                Observation(
                    dossier_id=dossier_id,
                    observation_id=observation_id,
                    evidence_ids=source.evidence_ids,
                    chunk_id="chunk_" + _digest(observation_id, size=20),
                    text=trim_text(text, 12_000) or source.canonical_url,
                    source_ref=source.canonical_url or source.source_id,
                )
            )
            existing.add(observation_id)
        evidence_ids = evidence.evidence_ids
        tool_name = "legacy_collect_round"
        tool_requests = (
            ToolCallRequest(
                request_id="request_" + _digest(stage_id, questions, size=20),
                tool_name=tool_name,
                evidence_ids=evidence_ids,
                arguments={"queries": questions},
            ),
        ) if include_tool else ()
        task = TaskNode(
            task_id="task_" + _digest(stage_id, size=20),
            dossier_id=dossier_id,
            objective=objective,
            task_type=f"exploration_{stage}",
            evidence_ids=evidence_ids,
            required_output_fields=("analysis",),
            allowed_tools=((tool_name,) if include_tool else ()),
        )
        snapshot = board.snapshot(dossier_id)
        max_chars = max(2_000, sum(len(item.text) for item in snapshot.observations) + 512)
        context = board.allocate(
            task,
            ContextBudget(max_chars=max_chars, max_chunks=max(1, len(snapshot.observations))),
        )
        permit = ExecutionPermit(
            permit_id="permit_" + _digest(stage_id, context.receipt.receipt_sha256, size=20),
            dossier_id=dossier_id,
            task_id=task.task_id,
            task_type=task.task_type,
            context_id=context.context_id,
            context_receipt_sha256=context.receipt.receipt_sha256,
            evidence_ids=context.evidence_ids,
            allowed_tools=task.allowed_tools,
            max_cost_usd=max(0.001, remaining_cost_usd),
            deadline_monotonic=1e18,
        )
        driver = _LegacyModelDriver(stage=stage, callback=callback, ai_mode=self.ai_mode)
        gateway = GovernedExecutionGateway(
            state_dir=stage_dir / "gateway",
            model_registry=ModelRegistry((driver,)),
            tool_broker=broker,
            integrity_key=self.integrity_key,
        )
        program = WorkerProgram(
            instruction=(
                "Use only the governed context and trusted tool results. Return a structured "
                f"{stage} analysis; do not treat fallback text as research evidence."
            ),
            capability_requirements=CapabilityRequirements("high"),
            routing_policy=RoutingPolicy(
                preferred_providers=("legacy_ai",),
                allow_degraded_health=False,
                max_estimated_cost_usd=max(0.001, remaining_cost_usd),
                allow_escalation=False,
            ),
            tool_requests=tool_requests,
            required_output_fields=("analysis",),
        )
        try:
            execution = gateway.execute(
                program=program,
                task=task,
                context=context,
                permit=permit,
            )
        except GatewayBudgetExceeded:
            driver.last_error = "budget_exhausted"
            raise
        except GatewayPolicyError:
            driver.last_error = "gateway_policy_error"
            raise
        return execution, driver, context.evidence_ids

    @staticmethod
    def _dedupe_results(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
        output: list[dict[str, Any]] = []
        seen: set[str] = set()
        for result in results:
            key = str(result.get("url") or result.get("title") or "")
            if key and key not in seen:
                seen.add(key)
                output.append(result)
        return output

    @staticmethod
    def _merge_identities(
        identities: object,
    ) -> tuple[CanonicalSourceIdentity, ...]:
        by_id: dict[str, CanonicalSourceIdentity] = {}
        for identity in identities:
            if not isinstance(identity, CanonicalSourceIdentity):
                raise TypeError("legacy identity resolver returned an invalid identity")
            current = by_id.get(identity.source_id)
            if current is None:
                by_id[identity.source_id] = identity
                continue
            by_id[identity.source_id] = replace(
                current,
                evidence_ids=tuple(
                    sorted(set(current.evidence_ids) | set(identity.evidence_ids))
                ),
                capture_ids=tuple(
                    sorted(set(current.capture_ids) | set(identity.capture_ids))
                ),
                alias_urls=tuple(
                    sorted(set(current.alias_urls) | set(identity.alias_urls))
                ),
            )
        return tuple(sorted(by_id.values(), key=lambda item: item.source_id))

    def _load_persisted_task_results(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT re.raw_json
            FROM normalized_events ne
            JOIN raw_events re ON re.id = ne.raw_event_id
            WHERE json_extract(ne.normalized_json, '$.exploration_task_id') = ?
              AND ne.canonical_url NOT LIKE 'getinfo://exploration-synthesis/%'
            ORDER BY ne.id
            """,
            (self.task["id"],),
        ).fetchall()
        results: list[dict[str, Any]] = []
        for row in rows:
            try:
                payload = json.loads(row[0])
            except (TypeError, json.JSONDecodeError):
                continue
            result = payload.get("result") if isinstance(payload, dict) else None
            if isinstance(result, dict):
                results.append(result)
        return self._dedupe_results(results)

    @staticmethod
    def _analysis_from_execution_payload(execution: object) -> dict[str, Any]:
        if not isinstance(execution, Mapping):
            return {}
        output = execution.get("output")
        if not isinstance(output, Mapping):
            return {}
        results = output.get("results")
        if not isinstance(results, (tuple, list)):
            return {}
        for result in results:
            if not isinstance(result, Mapping):
                continue
            payload = result.get("payload")
            analysis = payload.get("analysis") if isinstance(payload, Mapping) else None
            if isinstance(analysis, Mapping):
                return {str(key): _plain_json(value) for key, value in analysis.items()}
        return {}

    def _hydrate_driver_from_execution(
        self, driver: _LegacyModelDriver, execution: object
    ) -> None:
        if not driver.last_payload:
            driver.last_payload = self._analysis_from_execution_payload(
                {
                    "output": {
                        "results": [
                            {
                                "payload": _plain_json(result.payload),
                            }
                            for result in execution.output.results
                        ]
                    }
                }
            )
        ai = driver.last_payload.get("_ai") if isinstance(driver.last_payload.get("_ai"), dict) else {}
        if ai:
            identity_complete = driver.capture_reported_identity(ai)
            if str(ai.get("status") or "") == "pass" and not identity_complete:
                driver.last_error = "missing_ai_identity"
            elif str(ai.get("status") or "") != "pass":
                error = str(ai.get("error") or ai.get("status") or "model_unavailable")
                driver.last_error = "http_503" if "503" in error else error

    @staticmethod
    def _contradictions_from_payload(
        payload: dict[str, Any],
        evidence: EvidenceSet,
    ) -> tuple[tuple[EvidenceContradiction, ...], tuple[str, ...]]:
        url_to_evidence: dict[str, tuple[str, ...]] = {}
        for source in evidence.sources:
            for url in (source.canonical_url, *source.alias_urls):
                if url:
                    url_to_evidence[canonicalize_url(url)] = source.evidence_ids
        raw_items = payload.get("contradictions")
        if not isinstance(raw_items, list):
            return (), ()
        contradictions: list[EvidenceContradiction] = []
        gaps: list[str] = []
        for index, raw in enumerate(raw_items):
            if not isinstance(raw, dict):
                continue
            if _is_task_progress_contradiction(raw):
                continue
            claim = str(raw.get("claim") or raw.get("proposition") or "").strip()
            counterpoint = str(raw.get("counterpoint") or raw.get("counterclaim") or "").strip()
            proposition = " | ".join(item for item in (claim, counterpoint) if item)
            if not proposition:
                continue
            contradiction_id = str(raw.get("contradiction_id") or "").strip() or (
                "contradiction_" + _digest(proposition.casefold(), size=20)
            )
            urls: list[str] = []
            for key in (
                "evidence_urls",
                "supporting_evidence_urls",
                "counterevidence_urls",
            ):
                value = raw.get(key)
                if isinstance(value, list):
                    urls.extend(str(item) for item in value if str(item).strip())
            grounded: set[str] = set()
            for key in (
                "evidence_ids",
                "supporting_evidence_ids",
                "counterevidence_ids",
            ):
                value = raw.get(key)
                if isinstance(value, list):
                    grounded.update(
                        str(item)
                        for item in value
                        if str(item) in set(evidence.evidence_ids)
                    )
            for url in urls:
                try:
                    grounded.update(url_to_evidence.get(canonicalize_url(url), ()))
                except ValueError:
                    continue
            if not grounded:
                gaps.append(f"ungrounded_contradiction:{contradiction_id}")
                continue
            severity = str(raw.get("severity") or "medium").lower()
            if severity not in {"low", "medium", "high", "critical"}:
                severity = "medium"
            contradictions.append(
                EvidenceContradiction(
                    contradiction_id=contradiction_id,
                    proposition=proposition,
                    severity=severity,
                    evidence_ids=tuple(sorted(grounded)),
                    resolved=bool(raw.get("resolved")),
                )
            )
        return tuple(contradictions), tuple(sorted(set(gaps)))

    @staticmethod
    def _claims_from_synthesis(
        payload: dict[str, Any], evidence: EvidenceSet
    ) -> tuple[EvidenceClaim, ...]:
        url_to_evidence: dict[str, tuple[str, ...]] = {}
        verified_urls: set[str] = set()
        for source in evidence.sources:
            for url in (source.canonical_url, *source.alias_urls):
                if url:
                    canonical_url = canonicalize_url(url)
                    url_to_evidence[canonical_url] = source.evidence_ids
                    if source.counts_as_independent:
                        verified_urls.add(canonical_url)
        claims: list[EvidenceClaim] = []
        hypotheses = payload.get("hypotheses")
        bounded_findings = payload.get("bounded_negative_findings")
        candidates: list[tuple[dict[str, Any], bool]] = []
        evidence_product = payload.get("evidence_product")
        if isinstance(evidence_product, dict):
            sections = evidence_product.get("sections")
            for section in sections if isinstance(sections, list) else ():
                if not isinstance(section, dict):
                    continue
                findings = section.get("findings")
                for finding in findings if isinstance(findings, list) else ():
                    if not isinstance(finding, dict):
                        continue
                    claim = str(finding.get("claim") or "").strip()
                    source_url = str(finding.get("source_url") or "").strip()
                    source_locator = str(finding.get("source_locator") or "").strip()
                    if not claim or not source_url or not source_locator:
                        continue
                    candidates.append(
                        (
                            {
                                **finding,
                                "title": claim,
                                "layer": str(finding.get("claim_type") or "fact"),
                                "evidence_urls": [source_url],
                                "confidence": float(finding.get("confidence") or 0.8),
                            },
                            False,
                        )
                    )
        if isinstance(hypotheses, list):
            candidates.extend((raw, False) for raw in hypotheses if isinstance(raw, dict))
        if isinstance(bounded_findings, list):
            candidates.extend(
                (raw, True) for raw in bounded_findings if isinstance(raw, dict)
            )
        for index, (raw, is_bounded_negative) in enumerate(candidates):
            if not isinstance(raw, dict):
                continue
            statement = str(raw.get("statement") or raw.get("title") or "").strip()
            evidence_urls = raw.get("evidence_urls")
            supporting_ids = raw.get("supporting_evidence_ids") or raw.get("evidence_ids")
            if not statement or not isinstance(evidence_urls, list) and not isinstance(
                supporting_ids, list
            ):
                continue
            available_ids = set(evidence.evidence_ids)
            grounded: set[str] = {
                str(item)
                for item in (supporting_ids if isinstance(supporting_ids, list) else ())
                if str(item) in available_ids
            }
            for url in evidence_urls if isinstance(evidence_urls, list) else ():
                try:
                    grounded.update(url_to_evidence.get(canonicalize_url(str(url)), ()))
                except ValueError:
                    continue
            if not grounded:
                continue
            counterevidence: set[str] = {
                str(item)
                for item in raw.get("contradicting_evidence_ids", ())
                if isinstance(raw.get("contradicting_evidence_ids"), list)
                and str(item) in available_ids
            }
            counter_urls = raw.get("contradicting_evidence_urls")
            for url in counter_urls if isinstance(counter_urls, list) else ():
                try:
                    counterevidence.update(
                        url_to_evidence.get(canonicalize_url(str(url)), ())
                    )
                except ValueError:
                    continue
            unresolved_gaps = raw.get("unresolved_gaps")
            bounded_scope = str(raw.get("bounded_scope") or "").strip() or None
            checked_source_urls: tuple[str, ...] = ()
            bounded_gap_ids: tuple[str, ...] = ()
            exhaustive_within_scope = False
            if is_bounded_negative:
                try:
                    checked_source_urls = tuple(
                        sorted(
                            {
                                canonicalize_url(str(item))
                                for item in raw.get("checked_source_urls", ())
                                if isinstance(raw.get("checked_source_urls"), list)
                                and str(item).strip()
                            }
                        )
                    )
                except ValueError:
                    continue
                bounded_gap_ids = tuple(
                    sorted(
                        {
                            str(item)
                            for item in raw.get("bounded_gap_ids", ())
                            if isinstance(raw.get("bounded_gap_ids"), list)
                            and str(item).strip()
                        }
                    )
                )
                exhaustive_within_scope = bool(raw.get("exhaustive_within_scope"))
                if (
                    not bounded_scope
                    or not checked_source_urls
                    or not set(checked_source_urls) <= verified_urls
                    or not bounded_gap_ids
                    or not set(bounded_gap_ids) <= set(evidence.critical_gaps)
                    or not exhaustive_within_scope
                ):
                    continue
            claims.append(
                EvidenceClaim(
                    claim_id="claim_" + _digest(statement, index, size=20),
                    normalized_proposition=statement,
                    claim_type=(
                        "bounded_negative_finding"
                        if is_bounded_negative
                        else str(raw.get("layer") or "inference")
                    ),
                    supporting_evidence_ids=tuple(sorted(grounded)),
                    contradicting_evidence_ids=tuple(sorted(counterevidence)),
                    confidence=float(raw.get("confidence") or 0.5),
                    unresolved_gaps=tuple(
                        str(item)
                        for item in (
                            unresolved_gaps if isinstance(unresolved_gaps, list) else ()
                        )
                        if str(item).strip()
                    ),
                    bounded_scope=bounded_scope,
                    checked_source_urls=checked_source_urls,
                    bounded_gap_ids=bounded_gap_ids,
                    exhaustive_within_scope=exhaustive_within_scope,
                )
            )
        return tuple(claims)


def _resolve_compatibility_dossier_id(conn: sqlite3.Connection, task: dict[str, Any]) -> str:
    task_json = _loads(str(task.get("task_json") or ""))
    explicit = str(task_json.get("dossier_id") or "").strip()
    if explicit:
        return explicit
    row = conn.execute(
        "SELECT id FROM research_dossiers WHERE primary_topic_id = ? ORDER BY updated_at DESC LIMIT 1",
        (task.get("topic_id"),),
    ).fetchone()
    if row is not None:
        return str(row[0])
    return "legacy_topic_" + _digest(task.get("topic_id"), size=20)


def _legacy_task_status(typed_status: str) -> str:
    if typed_status in {"completed_validated", "completed_with_gaps"}:
        return "completed"
    if typed_status == "deferred_budget":
        return "queued"
    return "blocked"


def _parse_timestamp(value: object) -> dt.datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.UTC)
    return parsed.astimezone(dt.UTC)


_EXECUTION_BINDING_TASK_JSON_KEYS = (
    "generated_by",
    "origin_run_id",
    "parent_run_id",
    "source_iteration_id",
    "source_depth_task_id",
    "dossier_id",
    "dossier_snapshot_sha256",
)


def _exploration_execution_binding(task: Mapping[str, Any]) -> dict[str, str]:
    raw_task_json = task.get("task_json")
    task_json = (
        _loads(raw_task_json)
        if isinstance(raw_task_json, str)
        else dict(raw_task_json)
        if isinstance(raw_task_json, Mapping)
        else {}
    )
    binding = {
        "task_id": str(task.get("id") or ""),
        "topic_id": str(task.get("topic_id") or ""),
        "task_type": str(task.get("task_type") or ""),
        "query": str(task.get("query") or ""),
        "privacy_scope": str(task.get("privacy_scope") or ""),
    }
    binding.update(
        {
            key: str(task_json.get(key) or "")
            for key in _EXECUTION_BINDING_TASK_JSON_KEYS
        }
    )
    return binding


def _exploration_execution_binding_sha256(task: Mapping[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(
            _exploration_execution_binding(task),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _execution_claim_payload(
    *,
    claim_id: str,
    run_id: str,
    task_binding_sha256: str,
    claimed_at: dt.datetime,
    lease_seconds: float,
    attempt: int,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "claim_id": claim_id,
        "owner_run_id": run_id,
        "task_binding_sha256": task_binding_sha256,
        "claimed_at": claimed_at.isoformat(),
        "expires_at": (
            claimed_at + dt.timedelta(seconds=max(1.0, lease_seconds))
        ).isoformat(),
        "attempt": max(1, attempt),
    }


def _valid_execution_claim(value: object) -> dict[str, Any] | None:
    if not isinstance(value, Mapping):
        return None
    claim = dict(value)
    if int(claim.get("schema_version") or 0) != 1:
        return None
    if not str(claim.get("claim_id") or "").strip():
        return None
    if not str(claim.get("owner_run_id") or "").strip():
        return None
    binding_sha256 = str(claim.get("task_binding_sha256") or "")
    if not re.fullmatch(r"[0-9a-f]{64}", binding_sha256):
        return None
    if _parse_timestamp(claim.get("claimed_at")) is None:
        return None
    if _parse_timestamp(claim.get("expires_at")) is None:
        return None
    if int(claim.get("attempt") or 0) < 1:
        return None
    return claim


def _claim_exploration_task(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    task: Mapping[str, Any],
    source_mode: str,
    initial_run_payload: Mapping[str, Any],
    lease_seconds: float,
    claim_id: str | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    """Atomically claim one task, or classify its existing execution claim."""

    if conn.in_transaction:
        raise RuntimeError("exploration claim requires a transaction boundary")
    task_id = str(task.get("id") or "").strip()
    if not task_id:
        raise ValueError("exploration claim requires task id")
    effective_run_id = str(run_id or "").strip()
    if not effective_run_id:
        raise ValueError("exploration claim requires run id")
    claimed_at = _parse_timestamp(now or utc_now())
    if claimed_at is None:
        raise ValueError("exploration claim time is invalid")
    effective_lease_seconds = float(lease_seconds)
    if not 0 < effective_lease_seconds <= 86_400:
        raise ValueError("exploration lease duration is invalid")
    effective_claim_id = str(claim_id or hashlib.sha256(os.urandom(32)).hexdigest())
    expected_binding_sha256 = _exploration_execution_binding_sha256(task)
    exploration_run_id = f"exploration_run_{_digest(effective_run_id, task_id)}"

    try:
        conn.execute("BEGIN IMMEDIATE")
        current_rows = _dict_rows(
            conn.execute("SELECT * FROM exploration_tasks WHERE id=?", (task_id,))
        )
        if not current_rows:
            conn.rollback()
            return {"status": "missing", "task_id": task_id}
        current_task = current_rows[0]
        current_binding_sha256 = _exploration_execution_binding_sha256(current_task)
        if current_binding_sha256 != expected_binding_sha256:
            conn.rollback()
            return {"status": "binding_mismatch", "task_id": task_id}

        run_rows = _dict_rows(
            conn.execute(
                """
                SELECT *
                FROM exploration_runs
                WHERE task_id=? AND status='running'
                ORDER BY started_at ASC, id ASC
                """,
                (task_id,),
            )
        )
        if len(run_rows) > 1:
            conn.rollback()
            return {"status": "invalid_legacy_claim", "task_id": task_id}

        active_run = run_rows[0] if run_rows else None
        active_payload = _loads(active_run.get("raw_json")) if active_run else {}
        active_claim = _valid_execution_claim(
            active_payload.get("execution_claim") if active_payload else None
        )
        current_status = str(current_task.get("status") or "")
        if current_status == "running" or active_run is not None:
            if active_run is None or active_claim is None:
                conn.rollback()
                return {"status": "invalid_legacy_claim", "task_id": task_id}
            if str(active_run.get("run_id") or "") != effective_run_id:
                conn.rollback()
                return {"status": "owned_by_other_run", "task_id": task_id}
            if (
                str(active_claim.get("task_binding_sha256") or "")
                != current_binding_sha256
            ):
                conn.rollback()
                return {"status": "binding_mismatch", "task_id": task_id}
            expires_at = _parse_timestamp(active_claim.get("expires_at"))
            if expires_at is None:
                conn.rollback()
                return {"status": "invalid_legacy_claim", "task_id": task_id}
            if expires_at > claimed_at:
                conn.rollback()
                return {
                    "status": "active",
                    "task_id": task_id,
                    "claim_id": str(active_claim["claim_id"]),
                    "exploration_run_id": str(active_run["id"]),
                }
            next_claim = _execution_claim_payload(
                claim_id=effective_claim_id,
                run_id=effective_run_id,
                task_binding_sha256=current_binding_sha256,
                claimed_at=claimed_at,
                lease_seconds=effective_lease_seconds,
                attempt=int(active_claim.get("attempt") or 1) + 1,
            )
            history = list(active_payload.get("execution_claim_history") or [])
            history.append(active_claim)
            next_payload = {
                **dict(initial_run_payload),
                "execution_claim": next_claim,
                "execution_claim_history": history[-8:],
            }
            cursor = conn.execute(
                """
                UPDATE exploration_runs
                SET status='running', result_raw_event_id=NULL,
                    result_normalized_event_id=NULL, finished_at=NULL, raw_json=?
                WHERE id=? AND status='running'
                  AND json_extract(raw_json, '$.execution_claim.claim_id')=?
                """,
                (
                    json.dumps(next_payload, ensure_ascii=False, sort_keys=True),
                    active_run["id"],
                    active_claim["claim_id"],
                ),
            )
            if cursor.rowcount != 1:
                conn.rollback()
                return {"status": "active", "task_id": task_id}
            conn.execute(
                """
                UPDATE exploration_tasks
                SET status='running', updated_at=?
                WHERE id=? AND status IN ('candidate', 'queued', 'running')
                """,
                (claimed_at.isoformat(), task_id),
            )
            conn.commit()
            return {
                "status": "reclaimed",
                "task_id": task_id,
                "claim_id": effective_claim_id,
                "exploration_run_id": str(active_run["id"]),
            }

        if current_status not in {"candidate", "queued"}:
            conn.rollback()
            return {"status": "not_claimable", "task_id": task_id}

        existing_rows = _dict_rows(
            conn.execute(
                "SELECT * FROM exploration_runs WHERE run_id=? AND task_id=?",
                (effective_run_id, task_id),
            )
        )
        if existing_rows:
            existing = existing_rows[0]
            existing_status = str(existing.get("status") or "")
            if existing_status == "completed":
                conn.rollback()
                return {"status": "completed", "task_id": task_id}
            if existing_status not in {"blocked", "deferred"}:
                conn.rollback()
                return {"status": "invalid_legacy_claim", "task_id": task_id}

        task_cursor = conn.execute(
            """
            UPDATE exploration_tasks
            SET status='running', updated_at=?
            WHERE id=? AND status IN ('candidate', 'queued')
            """,
            (claimed_at.isoformat(), task_id),
        )
        if task_cursor.rowcount != 1:
            conn.rollback()
            return {"status": "active", "task_id": task_id}
        attempt = 1
        claim_history: list[dict[str, Any]] = []
        if existing_rows:
            prior_payload = _loads(existing_rows[0].get("raw_json"))
            prior_claim = _valid_execution_claim(prior_payload.get("execution_claim"))
            if prior_claim is not None:
                attempt = int(prior_claim.get("attempt") or 1) + 1
                claim_history = [
                    *list(prior_payload.get("execution_claim_history") or []),
                    prior_claim,
                ][-8:]
        execution_claim = _execution_claim_payload(
            claim_id=effective_claim_id,
            run_id=effective_run_id,
            task_binding_sha256=current_binding_sha256,
            claimed_at=claimed_at,
            lease_seconds=effective_lease_seconds,
            attempt=attempt,
        )
        run_payload = {
            **dict(initial_run_payload),
            "execution_claim": execution_claim,
            **(
                {"execution_claim_history": claim_history}
                if claim_history
                else {}
            ),
        }
        if existing_rows:
            run_cursor = conn.execute(
                """
                UPDATE exploration_runs
                SET status='running', source_mode=?, started_at=?, finished_at=NULL,
                    result_raw_event_id=NULL, result_normalized_event_id=NULL,
                    raw_json=?
                WHERE run_id=? AND task_id=? AND status IN ('blocked', 'deferred')
                """,
                (
                    source_mode,
                    claimed_at.isoformat(),
                    json.dumps(run_payload, ensure_ascii=False, sort_keys=True),
                    effective_run_id,
                    task_id,
                ),
            )
            if run_cursor.rowcount != 1:
                conn.rollback()
                return {"status": "active", "task_id": task_id}
            exploration_run_id = str(existing_rows[0]["id"])
        else:
            conn.execute(
                """
                INSERT INTO exploration_runs
                  (id, run_id, task_id, topic_id, status, source_mode,
                   started_at, raw_json)
                VALUES (?, ?, ?, ?, 'running', ?, ?, ?)
                """,
                (
                    exploration_run_id,
                    effective_run_id,
                    task_id,
                    current_task["topic_id"],
                    source_mode,
                    claimed_at.isoformat(),
                    json.dumps(run_payload, ensure_ascii=False, sort_keys=True),
                ),
            )
        conn.commit()
        return {
            "status": "acquired",
            "task_id": task_id,
            "claim_id": effective_claim_id,
            "exploration_run_id": exploration_run_id,
        }
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise


def _finalize_exploration_claim(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    task_id: str,
    claim_id: str,
    run_status: str,
    task_status: str,
    result_raw_event_id: str | None,
    result_normalized_event_id: str | None,
    final_run_payload: Mapping[str, Any],
    finished_at: str | None = None,
) -> bool:
    """Commit terminal task state only while the caller still owns the claim."""

    terminal_at = str(finished_at or utc_now())
    started_transaction = not conn.in_transaction
    try:
        if started_transaction:
            conn.execute("BEGIN IMMEDIATE")
        run_rows = _dict_rows(
            conn.execute(
                """
                SELECT id, raw_json
                FROM exploration_runs
                WHERE run_id=? AND task_id=? AND status='running'
                  AND json_extract(raw_json, '$.execution_claim.claim_id')=?
                """,
                (run_id, task_id, claim_id),
            )
        )
        if len(run_rows) != 1:
            conn.rollback()
            return False
        run_payload = _loads(run_rows[0].get("raw_json"))
        execution_claim = _valid_execution_claim(run_payload.get("execution_claim"))
        if execution_claim is None:
            conn.rollback()
            return False
        final_payload = {
            **dict(final_run_payload),
            "execution_claim": {
                **execution_claim,
                "finalized_at": terminal_at,
                "final_status": run_status,
            },
            **(
                {"execution_claim_history": run_payload["execution_claim_history"]}
                if isinstance(run_payload.get("execution_claim_history"), list)
                else {}
            ),
        }
        run_cursor = conn.execute(
            """
            UPDATE exploration_runs
            SET status=?, result_raw_event_id=?, result_normalized_event_id=?,
                finished_at=?, raw_json=?
            WHERE id=? AND status='running'
              AND json_extract(raw_json, '$.execution_claim.claim_id')=?
            """,
            (
                run_status,
                result_raw_event_id,
                result_normalized_event_id,
                terminal_at,
                json.dumps(final_payload, ensure_ascii=False, sort_keys=True),
                run_rows[0]["id"],
                claim_id,
            ),
        )
        if run_cursor.rowcount != 1:
            conn.rollback()
            return False
        task_cursor = conn.execute(
            """
            UPDATE exploration_tasks
            SET status=?, updated_at=?
            WHERE id=? AND status='running'
            """,
            (task_status, terminal_at, task_id),
        )
        if task_cursor.rowcount != 1:
            conn.rollback()
            return False
        conn.commit()
        return True
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise


def _latest_structured_provider_recovery() -> dict[str, str] | None:
    """Return the newest successful live receipt without exposing credentials."""

    configured_path = str(os.environ.get("GETINFO_PROVIDER_HEALTH_PATH") or "").strip()
    if not configured_path:
        return None
    path = Path(configured_path).expanduser()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    receipts = payload.get("receipts", []) if isinstance(payload, dict) else []
    eligible: list[tuple[dt.datetime, dict[str, str]]] = []
    for item in receipts:
        if not isinstance(item, dict) or item.get("status") != "completed":
            continue
        capabilities = {
            str(capability)
            for capability in item.get("verified_capabilities", [])
            if str(capability).strip()
        }
        if "structured_output" not in capabilities:
            continue
        checked_at = _parse_timestamp(item.get("at"))
        if checked_at is None:
            continue
        eligible.append(
            (
                checked_at,
                {
                    "at": str(item.get("at") or ""),
                    "provider": str(item.get("provider") or ""),
                    "model": str(item.get("model") or ""),
                    "binding": str(item.get("binding") or ""),
                },
            )
        )
    return max(eligible, key=lambda pair: pair[0])[1] if eligible else None


def _requeue_tasks_after_model_recovery(
    conn: sqlite3.Connection,
    *,
    topic_ids: tuple[str, ...],
    generated_by: str | None,
    origin_run_id: str | None,
) -> list[dict[str, Any]]:
    """Retry only transient model blocks proven stale by a newer live receipt."""

    recovery = _latest_structured_provider_recovery()
    recovery_at = _parse_timestamp((recovery or {}).get("at"))
    if recovery is None or recovery_at is None:
        return []
    try:
        retry_limit = max(
            0,
            int(os.environ.get("GETINFO_EXPLORATION_MODEL_RECOVERY_RETRIES", "3")),
        )
    except ValueError:
        retry_limit = 3
    if retry_limit == 0:
        return []

    topic_clause = ""
    params: list[Any] = []
    if topic_ids:
        topic_clause = f"AND topic_id IN ({','.join('?' for _ in topic_ids)})"
        params.extend(topic_ids)
    blocked_tasks = _dict_rows(
        conn.execute(
            f"""
            SELECT *
            FROM exploration_tasks
            WHERE status = 'blocked'
              {topic_clause}
            ORDER BY updated_at ASC
            """,
            tuple(params),
        )
    )
    recovered: list[dict[str, Any]] = []
    for task in blocked_tasks:
        task_json = _loads(task.get("task_json"))
        if generated_by and task_json.get("generated_by") != generated_by:
            continue
        if origin_run_id and task_json.get("origin_run_id") != origin_run_id:
            continue
        recovery_state = task_json.get("model_recovery", {})
        recovery_state = recovery_state if isinstance(recovery_state, dict) else {}
        retry_count = int(recovery_state.get("retry_count") or 0)
        if retry_count >= retry_limit:
            continue
        run_rows = _dict_rows(
            conn.execute(
                """
                SELECT finished_at, raw_json
                FROM exploration_runs
                WHERE task_id = ? AND status = 'blocked'
                ORDER BY COALESCE(finished_at, started_at) DESC
                LIMIT 1
                """,
                (task["id"],),
            )
        )
        if not run_rows:
            continue
        run_row = run_rows[0]
        run_payload = _loads(run_row["raw_json"])
        investigation_receipt = run_payload.get("investigation_receipt", {})
        if not isinstance(investigation_receipt, dict):
            continue
        if investigation_receipt.get("status") != "blocked_model_unavailable":
            continue
        blocked_at = _parse_timestamp(run_row["finished_at"])
        if blocked_at is None or recovery_at <= blocked_at:
            continue
        next_recovery_state = {
            "retry_count": retry_count + 1,
            "health_receipt_at": recovery["at"],
            "provider": recovery["provider"],
            "model": recovery["model"],
            "previous_status": "blocked_model_unavailable",
        }
        task_json["model_recovery"] = next_recovery_state
        conn.execute(
            """
            UPDATE exploration_tasks
            SET status = 'queued', task_json = ?, updated_at = ?
            WHERE id = ? AND status = 'blocked'
            """,
            (
                json.dumps(task_json, ensure_ascii=False, sort_keys=True),
                utc_now(),
                task["id"],
            ),
        )
        recovered.append({"task_id": task["id"], **next_recovery_state})
    return recovered


_LEGACY_EXPLORATION_POLICY_VERSION = "v5"


def _requeue_tasks_after_investigation_policy_upgrade(
    conn: sqlite3.Connection,
    *,
    topic_ids: tuple[str, ...],
    generated_by: str | None,
    origin_run_id: str | None,
) -> list[dict[str, Any]]:
    """Retry evidence blocks once when the governed adapter policy changes."""

    topic_clause = ""
    params: list[Any] = []
    if topic_ids:
        topic_clause = f"AND topic_id IN ({','.join('?' for _ in topic_ids)})"
        params.extend(topic_ids)
    blocked_tasks = _dict_rows(
        conn.execute(
            f"""
            SELECT *
            FROM exploration_tasks
            WHERE status = 'blocked'
              {topic_clause}
            ORDER BY updated_at ASC
            """,
            tuple(params),
        )
    )
    recovered: list[dict[str, Any]] = []
    for task in blocked_tasks:
        task_json = _loads(task.get("task_json"))
        if generated_by and task_json.get("generated_by") != generated_by:
            continue
        if origin_run_id and task_json.get("origin_run_id") != origin_run_id:
            continue
        run_rows = _dict_rows(
            conn.execute(
                """
                SELECT raw_json
                FROM exploration_runs
                WHERE task_id = ? AND status = 'blocked'
                ORDER BY COALESCE(finished_at, started_at) DESC
                LIMIT 1
                """,
                (task["id"],),
            )
        )
        if not run_rows:
            continue
        receipt = _loads(run_rows[0].get("raw_json")).get("investigation_receipt")
        if not isinstance(receipt, dict):
            continue
        if receipt.get("status") != "blocked_missing_evidence":
            continue
        previous_contract_id = str(receipt.get("contract_id") or "")
        match = re.match(r"legacy_exploration:(v\d+):", previous_contract_id)
        previous_version = match.group(1) if match else "unknown"
        current_contract_id = _legacy_investigation_contract_id(task)
        if previous_contract_id == current_contract_id:
            continue
        recovery_state = task_json.get("investigation_policy_recovery")
        recovery_state = recovery_state if isinstance(recovery_state, dict) else {}
        if recovery_state.get("current_policy_version") == _LEGACY_EXPLORATION_POLICY_VERSION:
            continue
        next_recovery_state = {
            "retry_count": int(recovery_state.get("retry_count") or 0) + 1,
            "previous_policy_version": previous_version,
            "current_policy_version": _LEGACY_EXPLORATION_POLICY_VERSION,
            "previous_status": str(receipt.get("status") or ""),
            "previous_stop_reason": str(receipt.get("stop_reason") or ""),
        }
        task_json["investigation_policy_recovery"] = next_recovery_state
        conn.execute(
            """
            UPDATE exploration_tasks
            SET status = 'queued', task_json = ?, updated_at = ?
            WHERE id = ? AND status = 'blocked'
            """,
            (
                json.dumps(task_json, ensure_ascii=False, sort_keys=True),
                utc_now(),
                task["id"],
            ),
        )
        recovered.append({"task_id": str(task["id"]), **next_recovery_state})
    return recovered


def _legacy_investigation_contract_id(task: dict[str, Any]) -> str:
    """Bind resumable journals to one task and one adapter behavior version."""

    task_id = str(task.get("id") or "").strip() or _digest(
        task.get("task_type"),
        task.get("query"),
        size=20,
    )
    contract_id = (
        f"legacy_exploration:{_LEGACY_EXPLORATION_POLICY_VERSION}:"
        f"{str(task.get('task_type') or 'unknown')}:{task_id}"
    )
    task_json = task.get("task_json")
    task_payload = (
        _loads(task_json)
        if isinstance(task_json, str)
        else dict(task_json)
        if isinstance(task_json, dict)
        else {}
    )
    if task_payload.get("generated_by") == "expert_lens_depth_improvement":
        binding = {
            "task_id": task_id,
            "topic_id": str(task.get("topic_id") or task_payload.get("topic_id") or ""),
            "origin_run_id": str(task_payload.get("origin_run_id") or ""),
            "parent_run_id": str(task_payload.get("parent_run_id") or ""),
            "source_iteration_id": str(
                task_payload.get("source_iteration_id") or ""
            ),
            "dossier_id": str(task_payload.get("dossier_id") or ""),
            "dossier_snapshot_sha256": str(
                task_payload.get("dossier_snapshot_sha256") or ""
            ),
        }
        binding_digest = hashlib.sha256(
            json.dumps(
                binding,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        contract_id = f"{contract_id}:binding:{binding_digest}"
    return contract_id


def _recover_validated_exploration_runs(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    topic_ids: tuple[str, ...],
    generated_by: str | None,
    origin_run_id: str | None,
) -> list[dict[str, Any]]:
    """Re-verify completed receipts so a checkpoint resume preserves progress."""

    topic_filter = ""
    params: list[Any] = [run_id]
    if topic_ids:
        topic_filter = f"AND er.topic_id IN ({','.join('?' for _ in topic_ids)})"
        params.extend(topic_ids)
    rows = _dict_rows(
        conn.execute(
            f"""
            SELECT
              er.task_id,
              er.result_normalized_event_id,
              er.raw_json AS run_raw_json,
              et.task_json
            FROM exploration_runs er
            JOIN exploration_tasks et ON et.id = er.task_id
            JOIN normalized_events ne ON ne.id = er.result_normalized_event_id
            WHERE er.run_id = ?
              AND er.status = 'completed'
              AND er.result_normalized_event_id IS NOT NULL
              {topic_filter}
            ORDER BY er.finished_at ASC, er.task_id ASC
            """,
            tuple(params),
        )
    )
    if not rows:
        return []
    integrity_key = _harness_integrity_key()
    recovered: list[dict[str, Any]] = []
    for row in rows:
        task_json = _loads(row.get("task_json"))
        if generated_by and task_json.get("generated_by") != generated_by:
            continue
        if origin_run_id and task_json.get("origin_run_id") != origin_run_id:
            continue
        run_payload = _loads(row.get("run_raw_json"))
        stored_receipt = run_payload.get("investigation_receipt")
        if not isinstance(stored_receipt, dict):
            continue
        journal_path = str(stored_receipt.get("journal_path") or "").strip()
        if not journal_path:
            continue
        try:
            receipt = load_verified_investigation_journal(
                journal_path,
                integrity_key=integrity_key,
            )
        except (OSError, TypeError, ValueError):
            continue
        if (
            receipt.receipt_id != str(stored_receipt.get("receipt_id") or "")
            or receipt.status not in {"completed_validated", "completed_with_gaps"}
            or receipt.completed_task_count != 1
        ):
            continue
        recovered.append(
            {
                "task_id": str(row["task_id"]),
                "result_normalized_event_id": str(row["result_normalized_event_id"]),
                "receipt": receipt.to_dict(),
            }
        )
    return recovered


def run_exploration_loop(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    limit: int = 20,
    execute_private: bool = False,
    max_rounds: int = 3,
    hard_max_rounds: int | None = None,
    max_results_per_provider: int = 4,
    ai_mode: str | None = None,
    require_queued: bool = False,
    policy_path: str | Path | None = None,
    dry_run: bool = False,
    generated_by: str | None = None,
    topic_ids: tuple[str, ...] | None = None,
    origin_run_id: str | None = None,
    max_wall_seconds: int | None = None,
    artifact_slug: str | None = None,
) -> dict[str, Any]:
    """Consume exploration_tasks through a multi-round deep-research loop.

    The loop is:
    task query -> provider search -> critique gaps -> follow-up queries ->
    repeat until convergence -> synthesis event -> evidence/topic backflow.
    Private tasks stay blocked unless explicitly enabled.
    """

    trace_path = artifact_dir / "exploration-loop.jsonl"
    trace_summary_paths = [artifact_dir / "deep-research-trace.json"]
    if artifact_slug:
        safe_slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", artifact_slug).strip("-")
        if safe_slug:
            trace_summary_paths.append(artifact_dir / f"deep-research-trace-{safe_slug}.json")
    started_monotonic = time.monotonic()
    wall_limit = int(max_wall_seconds or 0)

    def wall_budget_exhausted() -> bool:
        return wall_limit > 0 and (time.monotonic() - started_monotonic) >= wall_limit

    def elapsed_seconds() -> float:
        return round(time.monotonic() - started_monotonic, 3)

    ensure_runtime_source(
        conn,
        source_id="src_deep_research_agent",
        name="Deep Research Agent",
        source_type="deep_research_agent",
        platform="getinformation",
        collector="deep_research_exploration_loop",
        status="active",
        tier=1,
        raw={"mode": "multi_round_search_critique_synthesis"},
    )
    depth_policy = load_exploration_depth_policy(policy_path)
    recovered_model_tasks: list[dict[str, Any]] = []
    recovered_policy_tasks: list[dict[str, Any]] = []
    if require_queued and not dry_run:
        recovered_model_tasks = _requeue_tasks_after_model_recovery(
            conn,
            topic_ids=tuple(
                dict.fromkeys(str(item) for item in (topic_ids or ()) if str(item))
            ),
            generated_by=generated_by,
            origin_run_id=origin_run_id,
        )
        if recovered_model_tasks:
            append_jsonl(
                trace_path,
                {
                    "event": "exploration_tasks.requeued_after_model_recovery",
                    "task_count": len(recovered_model_tasks),
                    "tasks": recovered_model_tasks,
                    "at": utc_now(),
                },
            )
        recovered_policy_tasks = _requeue_tasks_after_investigation_policy_upgrade(
            conn,
            topic_ids=tuple(
                dict.fromkeys(str(item) for item in (topic_ids or ()) if str(item))
            ),
            generated_by=generated_by,
            origin_run_id=origin_run_id,
        )
        if recovered_policy_tasks:
            append_jsonl(
                trace_path,
                {
                    "event": "exploration_tasks.requeued_after_policy_upgrade",
                    "task_count": len(recovered_policy_tasks),
                    "tasks": recovered_policy_tasks,
                    "at": utc_now(),
                },
            )
    if conn.in_transaction:
        conn.commit()
    queued_filter = (
        "status = 'queued'"
        if require_queued
        else "status IN ('candidate', 'queued')"
    )
    running_filters = [
        "EXISTS (SELECT 1 FROM exploration_runs er "
        "WHERE er.task_id = exploration_tasks.id "
        "AND er.run_id = ? AND er.status = 'running')"
    ]
    params_list: list[Any] = [run_id]
    if origin_run_id:
        running_filters.append(
            "json_extract(task_json, '$.origin_run_id') = ?"
        )
        params_list.append(origin_run_id)
    status_filter = (
        f"({queued_filter} OR (status = 'running' AND "
        f"({' OR '.join(running_filters)})))"
    )
    scoped_topic_ids = tuple(dict.fromkeys(str(item) for item in (topic_ids or ()) if str(item)))
    topic_filter = ""
    if scoped_topic_ids:
        topic_filter = f"AND topic_id IN ({','.join('?' for _ in scoped_topic_ids)})"
        params_list.extend(scoped_topic_ids)
    rows = _dict_rows(conn.execute(
        f"""
        SELECT *
        FROM exploration_tasks
        WHERE {status_filter}
          {topic_filter}
        ORDER BY
          CASE priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 WHEN 'p2' THEN 2 ELSE 3 END,
          created_at ASC
        """,
        tuple(params_list),
    ))
    if generated_by or origin_run_id:
        rows = [
            row
            for row in rows
            if (
                not generated_by
                or _loads(row["task_json"]).get("generated_by") == generated_by
            )
            and (
                not origin_run_id
                or _loads(row["task_json"]).get("origin_run_id") == origin_run_id
            )
        ]
    rows = sorted(rows, key=task_execution_sort_key)[:limit]
    if dry_run:
        planned: list[dict[str, Any]] = []
        for row in rows:
            task = dict(row)
            task_budget = resolve_exploration_depth_budget(
                task,
                policy=depth_policy,
                default_max_rounds=max_rounds,
                default_max_results_per_provider=max_results_per_provider,
                hard_max_rounds=hard_max_rounds,
            )
            planned.append(
                {
                    "task_id": task["id"],
                    "topic_id": task["topic_id"],
                    "task_type": task["task_type"],
                    "priority": task["priority"],
                    "privacy_scope": task["privacy_scope"],
                    "query": task["query"],
                    "budget": task_budget,
                    "would_block_private": task["privacy_scope"] != "public" and not execute_private,
                }
            )
        result = {
            "status": "pass",
            "run_id": run_id,
            "dry_run": True,
            "loop_type": "multi_round_search_critique_synthesis",
            "inspected": len(rows),
            "planned_task_count": len(planned),
            "planned": planned,
            "require_queued": require_queued,
            "generated_by": generated_by,
            "topic_ids": list(scoped_topic_ids),
            "origin_run_id": origin_run_id,
            "recovered_model_task_count": len(recovered_model_tasks),
            "recovered_policy_task_count": len(recovered_policy_tasks),
            "max_wall_seconds": wall_limit or None,
            "elapsed_seconds": elapsed_seconds(),
        }
        append_jsonl(trace_path, {"event": "exploration_loop.dry_run", **result, "at": utc_now()})
        for trace_summary_path in trace_summary_paths:
            write_json(trace_summary_path, result)
        return result
    recovered_validated_runs = _recover_validated_exploration_runs(
        conn,
        run_id=run_id,
        topic_ids=scoped_topic_ids,
        generated_by=generated_by,
        origin_run_id=origin_run_id,
    )
    if recovered_validated_runs:
        append_jsonl(
            trace_path,
            {
                "event": "exploration_receipts.recovered_and_reverified",
                "run_id": run_id,
                "receipt_count": len(recovered_validated_runs),
                "task_ids": [item["task_id"] for item in recovered_validated_runs],
                "at": utc_now(),
            },
        )
    completed = len(recovered_validated_runs)
    blocked = 0
    deferred = 0
    inserted_events = len(recovered_validated_runs)
    generated_tasks = 0
    total_rounds = sum(
        len(item["receipt"].get("round_receipts") or [])
        for item in recovered_validated_runs
    )
    investigation_receipts: list[dict[str, Any]] = [
        item["receipt"] for item in recovered_validated_runs
    ]
    deferred_due_to_wall_time = 0
    wall_time_exhausted = False
    active_claim_count = 0
    reclaimed_claim_count = 0
    invalid_claim_count = 0
    lost_lease_count = 0
    for index, row in enumerate(rows):
        if wall_budget_exhausted():
            wall_time_exhausted = True
            deferred_due_to_wall_time = len(rows) - index
            append_jsonl(
                trace_path,
                {
                    "event": "exploration_loop.wall_budget_exhausted",
                    "deferred_task_count": deferred_due_to_wall_time,
                    "max_wall_seconds": wall_limit,
                    "elapsed_seconds": elapsed_seconds(),
                    "at": utc_now(),
                },
            )
            break
        task = dict(row)
        task["_artifact_dir"] = str(artifact_dir)
        task_json = _loads(task["task_json"])
        effective_allow_noncritical_gaps = _effective_allow_noncritical_gaps(task_json)
        task_json_changed = False
        if bool(task_json.get("allow_noncritical_gaps", False)) != effective_allow_noncritical_gaps:
            task_json = {
                **task_json,
                "allow_noncritical_gaps": effective_allow_noncritical_gaps,
                "runtime_policy_migration": "atomic_noncritical_gaps_v1",
            }
            task["task_json"] = json.dumps(
                task_json,
                ensure_ascii=False,
                sort_keys=True,
            )
            task_json_changed = True
        task_budget = resolve_exploration_depth_budget(
            task,
            policy=depth_policy,
            default_max_rounds=max_rounds,
            default_max_results_per_provider=max_results_per_provider,
            hard_max_rounds=hard_max_rounds,
        )
        if task["privacy_scope"] != "public" and not execute_private:
            conn.execute(
                "UPDATE exploration_tasks SET status = 'blocked', updated_at = ? WHERE id = ?",
                (utc_now(), task["id"]),
            )
            conn.commit()
            blocked += 1
            append_jsonl(trace_path, {"event": "exploration_task.blocked_private", "task_id": task["id"], "at": utc_now()})
            continue
        remaining_wall_seconds = (
            max(1.0, float(wall_limit) - (time.monotonic() - started_monotonic))
            if wall_limit
            else 900.0
        )
        claim_result = _claim_exploration_task(
            conn,
            run_id=run_id,
            task=task,
            source_mode="multi_round_provider_router",
            initial_run_payload={
                "task": task_json,
                "query": task["query"],
                "max_rounds": task_budget["max_rounds"],
                "max_results_per_provider": task_budget["max_results_per_provider"],
                "exploration_budget": task_budget,
                "ai_mode": ai_mode,
            },
            lease_seconds=min(86_400.0, remaining_wall_seconds + 60.0),
        )
        claim_status = str(claim_result.get("status") or "")
        if claim_status in {"active", "owned_by_other_run"}:
            active_claim_count += 1
            deferred += 1
            append_jsonl(
                trace_path,
                {
                    "event": "exploration_task.claim_active",
                    "task_id": task["id"],
                    "claim_status": claim_status,
                    "at": utc_now(),
                },
            )
            continue
        if claim_status in {"invalid_legacy_claim", "binding_mismatch"}:
            invalid_claim_count += 1
            blocked += 1
            append_jsonl(
                trace_path,
                {
                    "event": "exploration_task.claim_invalid",
                    "task_id": task["id"],
                    "claim_status": claim_status,
                    "at": utc_now(),
                },
            )
            continue
        if claim_status not in {"acquired", "reclaimed"}:
            invalid_claim_count += 1
            blocked += 1
            append_jsonl(
                trace_path,
                {
                    "event": "exploration_task.claim_unavailable",
                    "task_id": task["id"],
                    "claim_status": claim_status,
                    "at": utc_now(),
                },
            )
            continue
        if claim_status == "reclaimed":
            reclaimed_claim_count += 1
        exploration_run_id = str(claim_result["exploration_run_id"])
        execution_claim_id = str(claim_result["claim_id"])
        inserted_events_before_task = inserted_events
        generated_tasks_before_task = generated_tasks
        total_rounds_before_task = total_rounds
        if task_json_changed:
            conn.execute(
                """
                UPDATE exploration_tasks
                SET task_json=?, updated_at=?
                WHERE id=? AND status='running'
                """,
                (task["task_json"], utc_now(), task["id"]),
            )
            conn.commit()
        backend = _LegacyGovernedInvestigationBackend(
            conn=conn,
            run_id=run_id,
            task=task,
            task_budget=task_budget,
            artifact_dir=artifact_dir,
            ai_mode=ai_mode,
        )
        initial_results = _task_seed_results(task)
        initial_results.extend(
            _load_source_document_results(
                conn,
                topic_id=str(task["topic_id"]),
                query=str(task.get("query") or ""),
                limit=max(6, int(task_budget["min_distinct_sources"]) + 2),
                include_private=str(task.get("privacy_scope") or "public") != "public",
                run_id=run_id,
            )
        )
        initial_sources = (
            _task_scope_identity(task),
            *backend._merge_identities(
                backend.identity_resolver.resolve(
                    result,
                    privacy_scope=str(task.get("privacy_scope") or "public"),
                )
                for result in initial_results
            ),
        )
        initial_critique = _critique(
            task=task,
            evidence=initial_results,
            round_index=0,
            min_distinct_sources=int(task_budget["min_distinct_sources"]),
            min_rounds_before_convergence=int(task_budget["min_rounds_before_convergence"]),
            max_rounds=int(task_budget["max_rounds"]),
            max_follow_up_queries=int(task_budget["max_follow_up_queries"]),
        )
        initial_evidence = EvidenceSet(
            sources=tuple(initial_sources),
            claims=(),
            contradictions=(),
            critical_gaps=tuple(str(item) for item in initial_critique.get("gaps", ())),
            blackboard_anchor=f"legacy-task:{task['id']}",
            context_anchor=hashlib.sha256(
                f"legacy-run:{run_id}:{task['id']}".encode("utf-8")
            ).hexdigest(),
        )
        dossier_id = _resolve_compatibility_dossier_id(conn, task)
        research_tier = str(
            task_json.get("research_tier") or task_json.get("dossier_tier") or "compatibility"
        ).lower()
        minimum_sources = int(
            task_json.get("minimum_independent_sources")
            or (3 if research_tier == "golden" else 1)
        )
        contract = InvestigationContract(
            contract_id=_legacy_investigation_contract_id(task),
            dossier_id=dossier_id,
            objective=str(task.get("rationale") or task.get("query") or task["id"]),
            initial_questions=(str(task["query"]),),
            minimum_independent_sources=minimum_sources,
            minimum_verified_source_families=int(
                task_json.get("minimum_verified_source_families") or minimum_sources
            ),
            zero_gain_patience=int(task_json.get("zero_gain_patience") or 2),
            max_rounds_budget=max(1, int(task_budget["max_rounds"])),
            max_wall_seconds=float(
                max(1, wall_limit - int(elapsed_seconds())) if wall_limit else 900
            ),
            max_cost_usd=float(os.environ.get("GETINFO_INVESTIGATION_MAX_COST_USD", "10")),
            allow_noncritical_gaps=effective_allow_noncritical_gaps,
            allow_bounded_negative_findings=_allows_bounded_negative_findings(task),
        )
        backend.persist_results(initial_results, round_index=-1)
        receipt = InvestigationLoop(
            backend=backend,
            state_dir=backend.state_dir / "loop",
        ).run(dossier_id, contract, initial_evidence=initial_evidence)
        receipt_payload = receipt.to_dict()
        total_rounds += len(receipt.round_receipts)
        inserted_events += backend.inserted_event_count
        generated_tasks += backend.generated_task_count
        for round_receipt in receipt.round_receipts:
            critique = (
                backend.critiques[round_receipt.round_index]
                if round_receipt.round_index < len(backend.critiques)
                else {
                    "gaps": list(round_receipt.unresolved_gaps),
                    "follow_up_queries": list(round_receipt.next_questions),
                    "converged": round_receipt.converged,
                    "_ai": round_receipt.critic_receipt.to_dict(),
                }
            )
            append_jsonl(
                trace_path,
                {
                    "event": "exploration_round.completed",
                    "task_id": task["id"],
                    "round_index": round_receipt.round_index,
                    "query_count": len(round_receipt.plan.questions),
                    "result_count": len(backend.round_results.get(round_receipt.round_id, ())),
                    "budget": task_budget,
                    "critique": critique,
                    "investigation_round_receipt": round_receipt.to_dict(),
                    "at": utc_now(),
                },
            )
        evidence = _legacy_results_from_evidence(receipt.final_evidence)
        expert_backfill_summary: dict[str, Any] = {"document_count": 0, "signature_count": 0}
        if evidence:
            expert_backfill_summary = _persist_expert_corpus_backfill(
                conn,
                task=task,
                task_json=task_json,
                evidence=evidence,
            )
        if receipt.status in {"completed_validated", "completed_with_gaps"}:
            synthesis_payload = backend.recover_synthesis_payload()
            if synthesis_payload is None:
                raise RuntimeError("validated investigation is missing synthesis payload")
            synthesis_url = f"getinfo://exploration-synthesis/{task['id']}"
            existed = conn.execute(
                "SELECT id FROM normalized_events WHERE canonical_url = ?", (synthesis_url,)
            ).fetchone()
            backend.last_raw_id, backend.last_normalized_id = _insert_synthesis_event(
                conn,
                task=task,
                run_id=run_id,
                evidence=evidence,
                critiques=backend.critiques,
                synthesis_payload=synthesis_payload,
            )
            if existed is None:
                inserted_events += 1
            if backend.last_normalized_id not in backend.inserted_normalized_ids:
                backend.inserted_normalized_ids.append(backend.last_normalized_id)
            next_tasks = synthesis_payload.get("next_exploration_tasks")
            if isinstance(next_tasks, list):
                created_children = _persist_generated_exploration_tasks(
                    conn,
                    parent_task=task,
                    tasks=next_tasks,
                    synthesis_normalized_event_id=backend.last_normalized_id,
                    dossier_id=dossier_id,
                    parent_evidence_ids=receipt.final_evidence.evidence_ids,
                )
                generated_tasks += created_children
        legacy_task_status = _legacy_task_status(receipt.status)
        run_status = "completed" if legacy_task_status == "completed" else (
            "deferred" if legacy_task_status == "queued" else "blocked"
        )
        finalized = _finalize_exploration_claim(
            conn,
            run_id=run_id,
            task_id=str(task["id"]),
            claim_id=execution_claim_id,
            run_status=run_status,
            task_status=legacy_task_status,
            result_raw_event_id=backend.last_raw_id,
            result_normalized_event_id=backend.last_normalized_id,
            final_run_payload={
                "task": task_json,
                "query": task["query"],
                "exploration_budget": task_budget,
                "critiques": backend.critiques,
                "inserted_normalized_ids": backend.inserted_normalized_ids,
                "evidence_count": len(evidence),
                "expert_corpus_backfill": expert_backfill_summary,
                "dossier_resolution": (
                    "explicit_or_repository"
                    if not dossier_id.startswith("legacy_topic_")
                    else "legacy_topic_subject"
                ),
                "investigation_receipt": receipt_payload,
            },
        )
        if not finalized:
            inserted_events = inserted_events_before_task
            generated_tasks = generated_tasks_before_task
            total_rounds = total_rounds_before_task
            invalid_claim_count += 1
            deferred += 1
            append_jsonl(
                trace_path,
                {
                    "event": "exploration_task.claim_lost_before_finalization",
                    "task_id": task["id"],
                    "typed_status": receipt.status,
                    "at": utc_now(),
                },
            )
            continue
        investigation_receipts.append(receipt_payload)
        if legacy_task_status == "completed":
            completed += 1
        elif legacy_task_status == "blocked":
            blocked += 1
        elif legacy_task_status == "queued":
            deferred += 1
        append_jsonl(
            trace_path,
            {
                "event": f"exploration_task.{legacy_task_status}",
                "task_id": task["id"],
                "typed_status": receipt.status,
                "investigation_receipt_id": receipt.receipt_id,
                "normalized_event_id": backend.last_normalized_id,
                "evidence_count": len(evidence),
                "independent_source_count": receipt.independent_source_count,
                "evidence_gain": receipt.cumulative_evidence_gain.to_dict(),
                "round_count": len(receipt.round_receipts),
                "budget": task_budget,
                "at": utc_now(),
            },
        )
        if wall_budget_exhausted():
            wall_time_exhausted = True
    conn.commit()
    if deferred_due_to_wall_time:
        deferred += deferred_due_to_wall_time
    if completed and not blocked and not deferred:
        overall_status = "pass"
    elif completed:
        overall_status = "partial"
    elif blocked:
        overall_status = "blocked"
    elif deferred:
        overall_status = "deferred"
    else:
        overall_status = "pass"
    result = {
        "status": overall_status,
        "run_id": run_id,
        "loop_type": "multi_round_search_critique_synthesis",
        "typed_loop_type": "evidence_gain_investigation",
        "completed": completed,
        "blocked": blocked,
        "deferred": deferred,
        "validated_receipt_count": completed,
        "recovered_validated_receipt_count": len(recovered_validated_runs),
        "newly_completed_count": completed - len(recovered_validated_runs),
        "investigation_receipts": investigation_receipts,
        "inspected": len(rows),
        "round_count": total_rounds,
        "inserted_event_count": inserted_events,
        "recovered_event_count": len(recovered_validated_runs),
        "generated_task_count": generated_tasks,
        "require_queued": require_queued,
        "generated_by": generated_by,
        "topic_ids": list(scoped_topic_ids),
        "origin_run_id": origin_run_id,
        "recovered_model_task_count": len(recovered_model_tasks),
        "recovered_policy_task_count": len(recovered_policy_tasks),
        "max_wall_seconds": wall_limit or None,
        "elapsed_seconds": elapsed_seconds(),
        "wall_time_exhausted": wall_time_exhausted,
        "deferred_due_to_wall_time": deferred_due_to_wall_time,
        "active_claim_count": active_claim_count,
        "reclaimed_claim_count": reclaimed_claim_count,
        "invalid_claim_count": invalid_claim_count,
    }
    append_jsonl(trace_path, {"event": "exploration_loop.completed", **result, "at": utc_now()})
    for trace_summary_path in trace_summary_paths:
        write_json(trace_summary_path, result)
    return result
