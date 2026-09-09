from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sqlite3
import urllib.parse
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from getinfo.collectors.common import (
    fetch_json,
    fetch_public_url_text,
    insert_raw_normalized_event,
    record_source_markdown_artifact,
    source_family_from_raw,
    source_raw,
    strip_html,
    trim_text,
)
from getinfo.collectors.entry_discovery import (
    DiscoveredEntry,
    discover_feed_links,
    parse_feed_entries,
    parse_html_entry_links,
    parse_jsonld_entries,
    parse_sitemap_entries,
    parse_sitemap_links,
)
from getinfo.collectors.fai_seminar import collect_fai_seminar_items
from getinfo.collectors.official_sources import collect_page
from getinfo.source_documents.repository import SourceDocumentRepository
from getinfo.source_documents.versioning import CapturedPage
from getinfo.sources.identity import canonicalize_url
from getinfo.utils import append_jsonl, utc_now, write_json

DEFAULT_SOURCE_TYPES = (
    "personal_blog",
    "community_search",
    "community_forum",
    "developer_qna",
    "github_discussions",
    "developer_events",
    "developer_platform",
    "university_lab_news",
    "official_blog",
    "official_docs",
    "research_page",
    "paper_index",
    "research_seminar",
    "jobs_page",
    "finance_policy",
    "prediction_market",
)

OPPORTUNITY_SOURCE_TYPES = {
    "developer_events",
    "developer_platform",
    "official_docs",
    "community_search",
    "community_forum",
    "jobs_page",
}

OPPORTUNITY_KEYWORDS = (
    "competition",
    "challenge",
    "hackathon",
    "grant",
    "fellowship",
    "scholarship",
    "student",
    "university",
    "credit",
    "free",
    "award",
    "prize",
    "apply",
    "application",
    "deadline",
    "register",
    "workshop",
    "webinar",
    "bootcamp",
    "developer preview",
    "maintainer",
    "open source",
    "hiring",
    "job",
    "role",
)

OPPORTUNITY_TARGET_RE = re.compile(
    r"\b(?:"
    r"call for (?:papers|proposals|applications)|"
    r"competitions?|contests?|challenges?|hackathons?|"
    r"grants?|fellowships?|scholarships?|residenc(?:y|ies)|internships?|"
    r"jobs?|careers?|positions?|"
    r"student developer pack|summer of code|imagine cup|"
    r"(?:cloud|research|startup|developer|student) credits?|"
    r"startup program|for startups|github sponsors|"
    r"workshops?|webinars?|bootcamps?|events?|"
    r"developer preview|early access|beta program|waitlist"
    r")\b",
    re.IGNORECASE,
)


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def _topic_ids_for_source(source_type: str, text: str) -> list[str]:
    lowered = text.lower()
    topics: list[str] = []
    if source_type in {"university_lab_news", "official_blog", "research_seminar"}:
        topics.append("topic_ai_for_science")
    if source_type == "research_seminar":
        topics.extend(["topic_people_labs", "topic_ai_research_methods"])
    if source_type == "jobs_page":
        topics.extend(["topic_lab_resource_allocation", "topic_developer_opportunities"])
    if source_type in {"developer_platform", "developer_events", "developer_qna", "github_discussions"}:
        topics.append("topic_developer_platforms")
    if source_type in OPPORTUNITY_SOURCE_TYPES and any(keyword in lowered for keyword in OPPORTUNITY_KEYWORDS):
        topics.append("topic_developer_opportunities")
        if any(keyword in lowered for keyword in ("student", "university", "course", "bootcamp", "workshop")):
            topics.append("topic_learning_opportunities")
    if source_type in {"community_search", "community_forum"}:
        topics.append("topic_research_workflow")
    if any(token in lowered for token in ("agent", "codex", "tool", "workflow")):
        topics.append("topic_agent_runtime")
    if any(token in lowered for token in ("gpu", "inference", "nvidia", "serving")):
        topics.append("topic_ai_infra")
    return list(dict.fromkeys(topics)) or ["topic_research_workflow"]


def _section_for_source(source_type: str) -> str:
    if source_type in {"community_search", "community_forum", "developer_qna"}:
        return "community_signal"
    if source_type in {"developer_events", "developer_platform", "github_discussions"}:
        return "developer_platform"
    if source_type in {"university_lab_news", "official_blog", "research_seminar"}:
        return "research_labs"
    if source_type == "jobs_page":
        return "hiring_strategy"
    return "source_coverage"


def _commentary_for_source(source_type: str) -> bool:
    return source_type in {"community_search", "community_forum", "developer_qna", "github_discussions"}


def _nearby_phrase(text: str, markers: tuple[str, ...], *, radius: int = 96) -> str:
    lowered = text.lower()
    positions = [lowered.find(marker) for marker in markers if lowered.find(marker) >= 0]
    if not positions:
        return ""
    pos = min(positions)
    start = max(0, pos - radius)
    end = min(len(text), pos + radius)
    return trim_text(text[start:end], 220)


def _keyword_hits(text: str, keywords: tuple[str, ...]) -> list[str]:
    lowered = text.lower()
    return [keyword for keyword in keywords if keyword in lowered]


def _opportunity_action_type(text: str) -> str:
    lowered = text.lower()
    if any(token in lowered for token in ("hiring", "job", "role", "position")):
        return "employment_opportunity"
    if any(token in lowered for token in ("competition", "challenge", "hackathon", "prize", "award")):
        return "competition_or_challenge"
    if any(token in lowered for token in ("grant", "fellowship", "scholarship", "residency")):
        return "grant_or_fellowship"
    if any(token in lowered for token in ("credit", "free", "pro", "plus", "coupon")):
        return "credits_or_benefit"
    if any(token in lowered for token in ("workshop", "webinar", "bootcamp", "event", "conference")):
        return "event_or_workshop"
    if any(token in lowered for token in ("student", "university", "internship")):
        return "student_program"
    if any(token in lowered for token in ("developer preview", "beta", "early access", "waitlist")):
        return "early_access"
    return "platform_update"


def _opportunity_urgency(text: str) -> str:
    lowered = text.lower()
    if any(token in lowered for token in ("deadline", "apply by", "due ", "last chance", "today", "tomorrow")):
        return "high"
    if any(token in lowered for token in ("applications open", "now open", "register", "limited", "waitlist")):
        return "medium"
    return "watch"


def _opportunity_eligibility(text: str) -> list[str]:
    lowered = text.lower()
    eligibility: list[str] = []
    if any(token in lowered for token in ("student", "students", "university", "college", "campus")):
        eligibility.append("students")
    if any(token in lowered for token in ("open source", "maintainer", "oss")):
        eligibility.append("open_source_maintainers")
    if "startup" in lowered:
        eligibility.append("startups")
    if "researcher" in lowered or "research" in lowered:
        eligibility.append("researchers")
    if "developer" in lowered or "builder" in lowered:
        eligibility.append("developers")
    return eligibility or ["unknown"]


def _opportunity_benefits(text: str) -> list[str]:
    lowered = text.lower()
    benefits: list[str] = []
    if any(token in lowered for token in ("credit", "credits", "coupon")):
        benefits.append("credits")
    if any(token in lowered for token in ("free", "pro", "plus")):
        benefits.append("free_or_discounted_access")
    if any(token in lowered for token in ("grant", "fellowship", "scholarship")):
        benefits.append("funding")
    if any(token in lowered for token in ("prize", "award")):
        benefits.append("prize_or_award")
    if any(token in lowered for token in ("early access", "preview", "beta")):
        benefits.append("early_access")
    if any(token in lowered for token in ("workshop", "webinar", "bootcamp")):
        benefits.append("learning_access")
    return benefits


def _extract_opportunity_metadata(source_type: str, item: dict[str, Any]) -> dict[str, Any] | None:
    title = str(item.get("title") or "")
    summary = str(item.get("summary") or "")
    raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
    excerpt = str(raw.get("excerpt") or raw.get("body") or "")
    text = trim_text(" ".join(part for part in (title, summary, excerpt) if part), 3500)
    identity_text = trim_text(" ".join(part for part in (title, summary) if part), 1800)
    hits = _keyword_hits(text, OPPORTUNITY_KEYWORDS)
    if source_type not in OPPORTUNITY_SOURCE_TYPES and len(hits) < 2:
        return None
    if not hits:
        return None
    applicant_action = bool(
        re.search(
            r"\b(?:apply(?: now| for| to| by)?|how to apply|"
            r"applications? (?:are )?(?:open|accepted|reviewed)|"
            r"applicants? (?:must|should|can)|register(?: now| for)?|"
            r"submit(?: a| an| your)? (?:application|proposal|project|entry)|"
            r"request access|sign up)\b"
            r"|\bjoin\s+(?:the\s+)?(?:program|challenge|competition|hackathon|waitlist|workshop|event)\b",
            identity_text,
            re.IGNORECASE,
        )
    )
    non_applicant_appointment = bool(
        re.search(
            r"\b(joins?|joined|appointed|appointment|named|promoted)\b|任命|出任",
            title,
            re.IGNORECASE,
        )
    )
    if non_applicant_appointment and not applicant_action:
        return None
    target_shaped = bool(OPPORTUNITY_TARGET_RE.search(identity_text))
    if source_type != "jobs_page" and not (applicant_action or target_shaped):
        return None
    action_required = bool(applicant_action or _keyword_hits(text, ("deadline", "apply by", "due ")))
    deadline_phrase = _nearby_phrase(text, ("deadline", "apply by", "due ", "closes", "until", "before"))
    metadata = {
        "is_opportunity": True,
        "action_type": _opportunity_action_type(text),
        "urgency": _opportunity_urgency(text),
        "action_required": action_required,
        "eligibility": _opportunity_eligibility(text),
        "benefits": _opportunity_benefits(text),
        "keyword_hits": hits,
        "deadline_text": deadline_phrase,
        "source_confidence": (
            "official_or_direct"
            if source_type
            in {"developer_events", "developer_platform", "official_docs", "jobs_page"}
            else "community_discovery"
        ),
    }
    score = 35 + min(30, len(hits) * 5)
    if action_required:
        score += 10
    if deadline_phrase:
        score += 10
    if "students" in metadata["eligibility"]:
        score += 8
    if metadata["benefits"]:
        score += 7
    metadata["opportunity_score"] = min(100, score)
    return metadata


def _hn_keyword_match(text: str, keyword: str) -> bool:
    needle = keyword.strip().lower()
    if not needle:
        return False
    if needle.isalnum() and len(needle) <= 3:
        return re.search(rf"\b{re.escape(needle)}\b", text.lower()) is not None
    return needle in text.lower()


def _collect_hn_items(
    raw: dict[str, Any],
    *,
    max_results: int,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    query = str(raw.get("query") or "AI agents OR machine learning")
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    lookback_days = max(1, min(int(raw.get("lookback_days") or 30), 365))
    cutoff = now - timedelta(days=lookback_days)
    cutoff_epoch = int(cutoff.timestamp())
    fetch_multiplier = max(1, min(int(raw.get("fetch_multiplier") or 5), 20))
    requested_results = max(max_results, min(max_results * fetch_multiplier, 1000))
    endpoint = "search" if str(raw.get("search_mode") or "").lower() == "relevance" else "search_by_date"
    url = f"https://hn.algolia.com/api/v1/{endpoint}?" + urllib.parse.urlencode(
        {
            "query": query,
            "tags": "story",
            "hitsPerPage": requested_results,
            "numericFilters": f"created_at_i>={cutoff_epoch}",
        }
    )
    payload = fetch_json(url)
    required_keywords = tuple(
        str(keyword).strip()
        for keyword in (raw.get("required_keywords") or ())
        if str(keyword).strip()
    )
    min_points = max(0, int(raw.get("min_points") or 0))
    min_comments = max(0, int(raw.get("min_comments") or 0))
    items: list[dict[str, Any]] = []
    for hit in payload.get("hits", []) or []:
        if not isinstance(hit, dict):
            continue
        title = str(hit.get("title") or hit.get("story_title") or "").strip()
        if not title:
            continue
        try:
            created_epoch = int(hit.get("created_at_i") or 0)
        except (TypeError, ValueError):
            created_epoch = 0
        if created_epoch <= 0:
            try:
                created_epoch = int(datetime.fromisoformat(str(hit.get("created_at") or "").replace("Z", "+00:00")).timestamp())
            except (TypeError, ValueError):
                created_epoch = 0
        if created_epoch < cutoff_epoch:
            continue
        if required_keywords and not any(_hn_keyword_match(title, keyword) for keyword in required_keywords):
            continue
        points = int(hit.get("points") or 0)
        comments = int(hit.get("num_comments") or 0)
        if (min_points or min_comments) and points < min_points and comments < min_comments:
            continue
        discussion_url = f"https://news.ycombinator.com/item?id={hit.get('objectID')}"
        item_url = str(hit.get("url") or discussion_url).strip()
        raw_hit = dict(hit)
        raw_hit["discussion_url"] = discussion_url
        items.append(
            {
                "title": title,
                "url": item_url,
                "discussion_url": discussion_url,
                "summary": trim_text(
                    strip_html(str(hit.get("_highlightResult", {}).get("title", {}).get("value") or title)),
                    300,
                ),
                "published_at": str(hit.get("created_at") or ""),
                "raw": raw_hit,
                "fetch_method": "hn_algolia",
            }
        )
    items.sort(key=lambda item: str(item.get("published_at") or ""), reverse=True)
    return items[:max_results]


def _collect_stack_exchange_items(raw: dict[str, Any], *, max_results: int) -> list[dict[str, Any]]:
    query = str(raw.get("query") or raw.get("q") or "AI agents evaluation")
    site = str(raw.get("site") or "stackoverflow")
    params = {
        "order": "desc",
        "sort": str(raw.get("sort") or "activity"),
        "q": query,
        "site": site,
        "pagesize": max_results,
        "filter": "default",
    }
    if raw.get("tagged"):
        params["tagged"] = str(raw["tagged"])
    url = "https://api.stackexchange.com/2.3/search/advanced?" + urllib.parse.urlencode(params)
    payload = fetch_json(url)
    if not isinstance(payload, dict):
        return []
    items: list[dict[str, Any]] = []
    for row in payload.get("items", []) or []:
        if not isinstance(row, dict):
            continue
        title = str(row.get("title") or "").strip()
        link = str(row.get("link") or "").strip()
        if not title or not link:
            continue
        created_at = ""
        if row.get("creation_date") is not None:
            try:
                created_at = datetime.fromtimestamp(int(row["creation_date"]), tz=UTC).isoformat()
            except (TypeError, ValueError, OSError):
                created_at = str(row.get("creation_date") or "")
        tags = ", ".join(str(tag) for tag in row.get("tags", []) or [])
        summary_parts = [
            f"Score: {row.get('score')}",
            f"Answered: {row.get('is_answered')}",
            f"Tags: {tags}" if tags else "",
        ]
        items.append(
            {
                "title": title,
                "url": link,
                "summary": trim_text(" | ".join(part for part in summary_parts if part), 320),
                "published_at": created_at,
                "raw": row,
                "fetch_method": "stack_exchange_api",
            }
        )
    return items


def _collect_github_release_items(raw: dict[str, Any], *, max_results: int) -> list[dict[str, Any]]:
    repos = raw.get("watch_repos") or raw.get("repos") or []
    if isinstance(repos, str):
        repos = [repos]
    items: list[dict[str, Any]] = []
    per_repo = max(1, min(max_results, 5))
    for repo in repos:
        repo_name = str(repo).strip().strip("/")
        if not repo_name or "/" not in repo_name:
            continue
        if raw.get("capture_repo_snapshot"):
            metadata_url = f"https://api.github.com/repos/{repo_name}"
            metadata = fetch_json(
                metadata_url,
                headers={"Accept": "application/vnd.github+json"},
            )
            readme_payload: dict[str, Any] = {}
            readme_text = ""
            try:
                candidate = fetch_json(
                    f"https://api.github.com/repos/{repo_name}/readme",
                    headers={"Accept": "application/vnd.github+json"},
                )
                if isinstance(candidate, dict):
                    readme_payload = candidate
                    encoded = str(candidate.get("content") or "").replace("\n", "")
                    if encoded and str(candidate.get("encoding") or "").lower() == "base64":
                        readme_text = base64.b64decode(encoded).decode("utf-8", errors="replace")
            except Exception:
                readme_payload = {}
            if isinstance(metadata, dict):
                repo_url = str(
                    metadata.get("html_url")
                    or raw.get("url")
                    or f"https://github.com/{repo_name}"
                ).strip()
                description = str(metadata.get("description") or "").strip()
                summary = trim_text(
                    "\n\n".join(
                        part for part in (description, readme_text) if part
                    ),
                    1200,
                )
                items.append(
                    {
                        "title": str(metadata.get("full_name") or repo_name),
                        "url": repo_url,
                        "summary": summary or f"GitHub repository snapshot for {repo_name}",
                        "published_at": str(metadata.get("updated_at") or ""),
                        "raw": {
                            "repo": metadata,
                            "readme": readme_payload,
                            "excerpt": readme_text,
                        },
                        "fetch_method": "github_repository_snapshot_api",
                    }
                )
                if len(items) >= max_results:
                    return items[:max_results]
        url = f"https://api.github.com/repos/{repo_name}/releases?" + urllib.parse.urlencode(
            {"per_page": per_repo}
        )
        payload = fetch_json(url, headers={"Accept": "application/vnd.github+json"})
        releases = payload if isinstance(payload, list) else payload.get("releases", []) if isinstance(payload, dict) else []
        for release in releases or []:
            if not isinstance(release, dict):
                continue
            title = str(release.get("name") or release.get("tag_name") or repo_name).strip()
            link = str(release.get("html_url") or "").strip()
            if not title or not link:
                continue
            body = trim_text(str(release.get("body") or ""), 900)
            items.append(
                {
                    "title": f"{repo_name}: {title}",
                    "url": link,
                    "summary": body or f"GitHub release for {repo_name}",
                    "published_at": str(release.get("published_at") or release.get("created_at") or ""),
                    "raw": {"repo": repo_name, "release": release},
                    "fetch_method": "github_releases_api",
                }
            )
            if len(items) >= max_results:
                return items
    return items[:max_results]


def _normalized_openalex_id(value: object) -> str:
    return str(value or "").strip().rstrip("/").rsplit("/", 1)[-1]


def _openalex_abstract(work: dict[str, Any], *, limit: int = 1800) -> str:
    inverted = work.get("abstract_inverted_index")
    if not isinstance(inverted, dict):
        return ""
    positioned: list[tuple[int, str]] = []
    for token, positions in inverted.items():
        if not isinstance(positions, list):
            continue
        positioned.extend(
            (position, str(token))
            for position in positions
            if isinstance(position, int)
        )
    positioned.sort(key=lambda item: item[0])
    return trim_text(" ".join(token for _position, token in positioned), limit)


def _collect_openalex_author_items(
    raw: dict[str, Any],
    *,
    max_results: int,
) -> list[dict[str, Any]]:
    author_id = _normalized_openalex_id(raw.get("openalex_author_id"))
    if not author_id:
        return []
    params = {
        "filter": f"author.id:{author_id}",
        "per-page": max(1, min(max_results, 100)),
        "sort": "publication_date:desc",
        "mailto": "codex@getinformation.local",
    }
    payload = fetch_json(
        "https://api.openalex.org/works?" + urllib.parse.urlencode(params)
    )
    works = payload.get("results") if isinstance(payload, dict) else []
    if not isinstance(works, list):
        return []
    items: list[dict[str, Any]] = []
    for work in works:
        if not isinstance(work, dict):
            continue
        authorships = work.get("authorships")
        if not isinstance(authorships, list):
            continue
        matching_authorship = next(
            (
                authorship
                for authorship in authorships
                if isinstance(authorship, dict)
                and isinstance(authorship.get("author"), dict)
                and _normalized_openalex_id(authorship["author"].get("id")) == author_id
            ),
            None,
        )
        if matching_authorship is None:
            continue
        title = trim_text(str(work.get("title") or ""), 320)
        if not title:
            continue
        primary_location = (
            work.get("primary_location")
            if isinstance(work.get("primary_location"), dict)
            else {}
        )
        canonical_url = str(
            primary_location.get("landing_page_url") or work.get("id") or ""
        ).strip()
        if not canonical_url:
            continue
        authors = [
            str(authorship["author"].get("display_name") or "").strip()
            for authorship in authorships
            if isinstance(authorship, dict)
            and isinstance(authorship.get("author"), dict)
            and str(authorship["author"].get("display_name") or "").strip()
        ]
        abstract = _openalex_abstract(work)
        published_at = str(
            work.get("publication_date") or work.get("updated_date") or ""
        ).strip()
        capture_text = "\n\n".join(
            part
            for part in (
                f"# {title}",
                f"Authors: {', '.join(authors)}" if authors else "",
                f"Published: {published_at}" if published_at else "",
                abstract,
                f"OpenAlex: {work.get('id')}" if work.get("id") else "",
                f"Canonical URL: {canonical_url}",
            )
            if part
        )
        items.append(
            {
                "title": title,
                "url": canonical_url,
                "summary": abstract or title,
                "published_at": published_at,
                "author": ", ".join(authors),
                "capture_text": capture_text,
                "capture_content_type": "text/markdown",
                "fetch_method": "openalex_api",
                "status_code": 200,
                "error": "",
                "entry_kind": "paper_entry",
                "raw": work,
            }
        )
        if len(items) >= max_results:
            break
    return items


def _github_repository_raw(source: dict[str, Any], raw: dict[str, Any]) -> dict[str, Any]:
    """Complete a registered GitHub repository source without duplicating config."""

    prepared = dict(raw)
    repos = prepared.get("watch_repos") or prepared.get("repos") or []
    if repos:
        return prepared
    url = str(prepared.get("url") or source.get("url") or "").strip()
    parsed = urllib.parse.urlsplit(url)
    if parsed.netloc.casefold() not in {"github.com", "www.github.com"}:
        return prepared
    segments = [segment for segment in parsed.path.strip("/").split("/") if segment]
    if len(segments) < 2:
        return prepared
    prepared["watch_repos"] = [f"{segments[0]}/{segments[1].removesuffix('.git')}"]
    prepared.setdefault("capture_repo_snapshot", True)
    return prepared


def _discovered_entry_item(entry: DiscoveredEntry) -> dict[str, Any]:
    return {
        "title": entry.title,
        "url": entry.url,
        "summary": entry.summary or entry.body or entry.title,
        "published_at": entry.published_at,
        "author": entry.author,
        "raw": {
            "entry": entry.raw or {},
            "excerpt": entry.body or entry.summary,
            "author": entry.author,
        },
        "image_path": None,
        "html_path": None,
        "fetch_method": entry.discovery_method,
        "status_code": 200,
        "entry_kind": "individual_entry",
    }


def _collect_discovered_entry_detail(
    source: dict[str, Any],
    source_config: dict[str, Any],
    entry: DiscoveredEntry,
    *,
    artifact_dir: Path,
) -> dict[str, Any]:
    stem_hash = hashlib.sha256(entry.url.encode("utf-8")).hexdigest()[:12]
    page = collect_page(
        entry.url,
        html_dir=artifact_dir / "source-coverage" / "html",
        asset_dir=artifact_dir / "source-coverage" / "images",
        stem=f"coverage-{source['id']}-entry-{stem_hash}",
    )
    fallback_item = _public_reader_fallback_item(
        source_config,
        entry,
        direct_page=page,
    )
    if fallback_item is not None:
        return fallback_item
    return {
        "title": str(page.get("title") or entry.title).strip() or entry.title,
        "url": str(page.get("url") or entry.url).strip() or entry.url,
        "summary": str(
            page.get("summary")
            or page.get("excerpt")
            or entry.summary
            or entry.body
            or entry.title
        ),
        "published_at": str(entry.published_at or page.get("published_at") or ""),
        "author": str(entry.author or page.get("author") or ""),
        "raw": {
            **page,
            "discovery_entry": entry.raw or {},
            "discovery_method": entry.discovery_method,
        },
        "image_path": page.get("image_path"),
        "html_path": page.get("html_path"),
        "fetch_method": "+".join(
            part
            for part in (entry.discovery_method, str(page.get("fetch_method") or "detail_page"))
            if part
        ),
        "status_code": page.get("status_code"),
        "error": page.get("error"),
        "entry_kind": "individual_entry",
    }


def _public_reader_fallback_item(
    source_config: dict[str, Any],
    entry: DiscoveredEntry,
    *,
    direct_page: dict[str, Any],
) -> dict[str, Any] | None:
    provider = str(source_config.get("public_reader_fallback") or "").strip()
    if provider != "jina_ai":
        return None
    status_code = _known_status_code(direct_page.get("status_code"))
    direct_error = str(direct_page.get("error") or "").strip()
    if not direct_error and (status_code is None or status_code < 400):
        return None

    canonical_url = str(entry.url or "").strip()
    parsed = urllib.parse.urlsplit(canonical_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    retrieval_url = f"https://r.jina.ai/{canonical_url}"
    try:
        reader_markdown = fetch_public_url_text(
            retrieval_url,
            timeout=float(source_config.get("public_reader_timeout_seconds") or 45),
            max_bytes=int(source_config.get("public_reader_max_bytes") or 4 * 1024 * 1024),
        )
    except Exception:
        return None

    claimed_source_url = ""
    for line in reader_markdown.splitlines()[:12]:
        if line.casefold().startswith("url source:"):
            claimed_source_url = line.split(":", 1)[1].strip()
            break
    if not claimed_source_url or canonicalize_url(claimed_source_url) != canonicalize_url(canonical_url):
        return None
    marker = "Markdown Content:"
    marker_index = reader_markdown.find(marker)
    body = (
        reader_markdown[marker_index + len(marker) :].strip()
        if marker_index >= 0
        else ""
    )
    min_chars = max(500, int(source_config.get("public_reader_min_chars") or 1_000))
    if len(strip_html(body)) < min_chars:
        return None

    direct_method = str(direct_page.get("fetch_method") or "detail_page")
    capture_transport = {
        "authority": "official_canonical_source",
        "authority_url": canonical_url,
        "transport": "third_party_public_reader",
        "transport_provider": "jina_ai",
        "retrieval_url": retrieval_url,
        "direct_fetch_method": direct_method,
        "direct_fetch_status_code": status_code,
        "direct_fetch_error": direct_error or (f"HTTP {status_code}" if status_code else ""),
    }
    return {
        "title": entry.title,
        "url": canonical_url,
        "summary": entry.summary or entry.body or entry.title,
        "published_at": str(entry.published_at or ""),
        "author": str(entry.author or ""),
        "raw": {
            "excerpt": body,
            "capture_transport": capture_transport,
            "capture_completeness": "fulltext_reader_fallback",
            "discovery_entry": entry.raw or {},
            "discovery_method": entry.discovery_method,
        },
        "capture_text": body,
        "capture_content_type": "text/markdown",
        "capture_completeness": "fulltext_reader_fallback",
        "image_path": direct_page.get("image_path"),
        "html_path": None,
        "fetch_method": "+".join(
            part
            for part in (
                entry.discovery_method,
                direct_method,
                "public_reader:jina_ai",
            )
            if part
        ),
        "status_code": 200,
        "error": None,
        "entry_kind": "individual_entry",
    }


def _capture_discovered_entries(
    source: dict[str, Any],
    source_config: dict[str, Any],
    entries: list[DiscoveredEntry],
    *,
    artifact_dir: Path,
    max_results: int,
) -> list[dict[str, Any]]:
    return [
        _collect_discovered_entry_detail(
            source,
            source_config,
            entry,
            artifact_dir=artifact_dir,
        )
        for entry in entries[:max_results]
    ]


def _entry_patterns(raw: dict[str, Any], key: str) -> tuple[str, ...]:
    value = raw.get(key) or ()
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(str(item).strip() for item in value if str(item).strip())


def _filter_discovered_entries(
    entries: list[DiscoveredEntry],
    raw: dict[str, Any],
) -> list[DiscoveredEntry]:
    includes = _entry_patterns(raw, "entry_include")
    excludes = _entry_patterns(raw, "entry_exclude")
    selected: dict[str, DiscoveredEntry] = {}
    for entry in entries:
        if includes and not any(pattern in entry.url for pattern in includes):
            continue
        if excludes and any(pattern in entry.url for pattern in excludes):
            continue
        selected.setdefault(canonicalize_url(entry.url), entry)
    return sorted(
        selected.values(),
        key=lambda entry: (entry.published_at, entry.url),
        reverse=True,
    )


def _discover_sitemap_entries(
    raw: dict[str, Any],
    sitemap_url: str,
) -> list[DiscoveredEntry]:
    root_xml = fetch_public_url_text(sitemap_url)
    entries = parse_sitemap_entries(root_xml, sitemap_url)
    if not entries:
        max_sitemaps = max(1, min(int(raw.get("max_sitemaps") or 8), 20))
        for child_url in parse_sitemap_links(root_xml, sitemap_url)[:max_sitemaps]:
            child_xml = fetch_public_url_text(child_url)
            entries.extend(parse_sitemap_entries(child_xml, child_url))
    return _filter_discovered_entries(entries, raw)


def _collect_page_item(
    source: dict[str, Any],
    raw: dict[str, Any],
    *,
    artifact_dir: Path,
    max_results: int,
) -> list[dict[str, Any]]:
    url = str(raw.get("url") or source.get("url") or "").strip()
    if not url:
        return []
    fetch_url = str(raw.get("fetch_url") or url).strip()
    configured_feed = str(raw.get("feed_url") or raw.get("rss_url") or "").strip()
    if configured_feed:
        feed_url = urllib.parse.urljoin(url, configured_feed)
        entries = parse_feed_entries(fetch_public_url_text(feed_url), feed_url)
        if entries:
            return _capture_discovered_entries(
                source,
                raw,
                entries,
                artifact_dir=artifact_dir,
                max_results=max_results,
            )
    configured_sitemap = str(raw.get("sitemap_url") or "").strip()
    if configured_sitemap:
        sitemap_url = urllib.parse.urljoin(url, configured_sitemap)
        entries = _discover_sitemap_entries(raw, sitemap_url)
        if entries:
            return _capture_discovered_entries(
                source,
                raw,
                entries,
                artifact_dir=artifact_dir,
                max_results=max_results,
            )
    stem = f"coverage-{source['id']}"
    page = dict(collect_page(
        fetch_url,
        html_dir=artifact_dir / "source-coverage" / "html",
        asset_dir=artifact_dir / "source-coverage" / "images",
        stem=stem,
    ))
    page["capture_transport_url"] = fetch_url
    page["url"] = url
    html = ""
    html_path = str(page.get("html_path") or "").strip()
    if html_path:
        try:
            html = Path(html_path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            html = ""
    if page.get("error") and bool(raw.get("public_reader_index_fallback")):
        index_entry = DiscoveredEntry(
            title=str(source.get("name") or page.get("title") or url),
            url=str(page.get("url") or url),
            summary=str(source.get("name") or "Official source index"),
            published_at=str(page.get("published_at") or ""),
            discovery_method="configured_index_reader_fallback",
            raw={"entry_kind": "source_snapshot"},
        )
        fallback_item = _public_reader_fallback_item(raw, index_entry, direct_page=page)
        if fallback_item is not None:
            fallback_item["entry_kind"] = "source_snapshot"
            return [fallback_item]
    if html and not page.get("error"):
        jsonld_entries = parse_jsonld_entries(html, str(page.get("url") or url))
        if jsonld_entries:
            return _capture_discovered_entries(
                source,
                raw,
                jsonld_entries,
                artifact_dir=artifact_dir,
                max_results=max_results,
            )
        for feed_url in discover_feed_links(html, str(page.get("url") or url)):
            try:
                feed_entries = parse_feed_entries(
                    fetch_public_url_text(feed_url),
                    feed_url,
                )
            except Exception:
                continue
            if feed_entries:
                return _capture_discovered_entries(
                    source,
                    raw,
                    feed_entries,
                    artifact_dir=artifact_dir,
                    max_results=max_results,
                )
        html_entries = parse_html_entry_links(
            html,
            str(page.get("url") or url),
            include_patterns=_entry_patterns(raw, "entry_include"),
            exclude_patterns=_entry_patterns(raw, "entry_exclude"),
            allowed_hosts=_entry_patterns(raw, "entry_allowed_hosts"),
        )
        html_entries = _filter_discovered_entries(html_entries, raw)
        if html_entries:
            return _capture_discovered_entries(
                source,
                raw,
                html_entries,
                artifact_dir=artifact_dir,
                max_results=max_results,
            )
    if configured_feed or configured_sitemap or bool(raw.get("entry_discovery_required")):
        return []
    return [
        {
            "title": page["title"],
            "url": page["url"],
            "summary": page.get("summary") or page.get("excerpt") or page["title"],
            "published_at": page.get("published_at") or "",
            "raw": page,
            "image_path": page.get("image_path"),
            "html_path": page.get("html_path"),
            "fetch_method": page.get("fetch_method"),
            "status_code": page.get("status_code"),
            "error": page.get("error"),
            "entry_kind": "source_snapshot",
        }
    ]


def _capture_body(item: dict[str, Any]) -> tuple[bytes, str]:
    capture_text = item.get("capture_text")
    if capture_text is not None and str(capture_text).strip():
        return str(capture_text).encode("utf-8"), "source_text_payload"

    html_path = str(item.get("html_path") or "").strip()
    if html_path:
        path = Path(html_path)
        if path.is_file():
            try:
                return path.read_bytes(), "saved_response_body"
            except OSError:
                pass

    raw_payload = item.get("raw")
    if raw_payload is not None:
        return (
            json.dumps(
                raw_payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                default=str,
            ).encode("utf-8"),
            "normalized_json_payload",
        )

    text = "\n\n".join(
        str(value).strip()
        for value in (item.get("title"), item.get("summary"))
        if value and str(value).strip()
    )
    return text.encode("utf-8"), "normalized_text_payload"


def _known_status_code(value: object) -> int | None:
    try:
        status_code = int(value) if value is not None else None
    except (TypeError, ValueError):
        return None
    if status_code is None or not 100 <= status_code <= 599:
        return None
    return status_code


def _capture_validation(item: dict[str, Any]) -> dict[str, Any]:
    status_code = _known_status_code(item.get("status_code"))
    raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
    error = str(item.get("error") or raw.get("error") or "").strip()
    if status_code is not None and status_code >= 400:
        return {
            "success": False,
            "error_type": "http_error",
            "error": error or f"HTTP {status_code}",
            "status_code": status_code,
            "content": None,
            "representation": "none",
        }
    if error:
        return {
            "success": False,
            "error_type": "fetch_error",
            "error": error,
            "status_code": status_code,
            "content": None,
            "representation": "none",
        }
    if not str(item.get("url") or "").strip() or not str(item.get("title") or "").strip():
        return {
            "success": False,
            "error_type": "missing_identity",
            "error": "capture has no canonical URL or title",
            "status_code": status_code,
            "content": None,
            "representation": "none",
        }

    content, representation = _capture_body(item)
    semantic = strip_html(content.decode("utf-8", errors="replace"))
    validation_text = " ".join(
        part
        for part in (
            str(item.get("title") or "").strip(),
            str(item.get("summary") or "").strip(),
            semantic,
        )
        if part
    )
    identity_text = " ".join(
        part
        for part in (
            str(item.get("title") or "").strip(),
            str(item.get("summary") or "").strip(),
        )
        if part
    )
    identity_lowered = identity_text.casefold()
    early_semantic_lowered = semantic[:4_000].casefold()
    raw_lowered = content[:16_000].decode("utf-8", errors="replace").casefold()
    blocked_markers = (
        "access denied",
        "captcha",
        "verify you are human",
        "enable javascript and cookies to continue",
        "unsupported browser",
    )
    challenge_markup = (
        "cf-chl-",
        "challenge-platform",
        "__cf_chl",
        "challenges.cloudflare.com/turnstile",
        "g-recaptcha",
    )
    identity_is_blocked = any(marker in identity_lowered for marker in blocked_markers)
    short_early_block = (
        len(semantic.strip()) < 5_000
        and any(marker in early_semantic_lowered for marker in blocked_markers)
    )
    structural_challenge = any(marker in raw_lowered for marker in challenge_markup)
    if identity_is_blocked or short_early_block or structural_challenge:
        return {
            "success": False,
            "error_type": "blocked_page",
            "error": "capture contains an access or verification page",
            "status_code": status_code,
            "content": content,
            "representation": representation,
        }
    if len(validation_text) < 32:
        return {
            "success": False,
            "error_type": "empty_yield",
            "error": f"capture semantic yield is too small: {len(validation_text)} characters",
            "status_code": status_code,
            "content": content,
            "representation": representation,
        }
    return {
        "success": True,
        "error_type": None,
        "error": "",
        "status_code": status_code,
        "content": content,
        "representation": representation,
    }


def _capture_content_type(item: dict[str, Any], representation: str, content: bytes) -> str:
    configured = str(item.get("capture_content_type") or "").strip()
    if configured:
        return configured
    if str(item.get("html_path") or "").strip() or content.lstrip().startswith((b"<!DOCTYPE html", b"<html")):
        return "text/html"
    if representation == "normalized_json_payload":
        return "application/json"
    return "text/plain"


def _source_universe_has_source(conn: sqlite3.Connection, source_id: str) -> bool:
    try:
        return (
            conn.execute(
                "SELECT 1 FROM source_universe_sources WHERE id=?",
                (source_id,),
            ).fetchone()
            is not None
        )
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc).lower():
            return False
        raise


def _insert_capture_receipt(
    conn: sqlite3.Connection,
    *,
    source_id: str,
    run_scope: str,
    success: bool,
    method: str,
    content: bytes | None,
    status_code: int | None,
    error_type: str | None,
    metadata: dict[str, Any],
) -> str:
    if not _source_universe_has_source(conn, source_id):
        return "skipped_missing_source_universe"

    content_sha256 = hashlib.sha256(content).hexdigest() if content is not None else None
    body_bytes = len(content) if content is not None else 0
    receipt_id = "source_capture_" + _digest(
        "source_capture_receipt_v2",
        run_scope,
        source_id,
        metadata.get("item_url") or "",
        success,
        method,
        content_sha256,
        status_code,
        error_type,
        size=32,
    )
    try:
        cursor = conn.execute(
            """
            INSERT INTO source_capture_receipts_v2
              (id, source_id, success, captured_at, method, content_sha256,
               body_bytes, status_code, error_type, privacy_scope, raw_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'public', ?)
            ON CONFLICT(id) DO NOTHING
            """,
            (
                receipt_id,
                source_id,
                1 if success else 0,
                utc_now(),
                method,
                content_sha256,
                body_bytes,
                status_code,
                error_type,
                json.dumps(metadata, ensure_ascii=False, sort_keys=True),
            ),
        )
    except sqlite3.IntegrityError:
        return "skipped_source_universe_constraint"
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc).lower():
            return "skipped_source_universe_constraint"
        raise
    return "inserted" if cursor.rowcount == 1 else "duplicate"


def _insert_media_asset(
    conn: sqlite3.Connection,
    *,
    owner_type: str,
    owner_id: str,
    storage_path: str | None,
    source_url: str | None,
    caption: str,
    extraction_method: str,
) -> None:
    if not storage_path:
        return
    now = utc_now()
    media_id = f"media_{_digest(owner_type, owner_id, storage_path)}"
    conn.execute(
        """
        INSERT INTO media_assets
          (id, owner_type, owner_id, media_type, source_url, storage_path, storage_url,
           width, height, mime_type, alt_text, caption, license_status, extraction_method,
           content_sha256, created_at, raw_json)
        VALUES (?, ?, ?, 'evidence_asset', ?, ?, NULL, NULL, NULL, NULL, ?, ?,
                'private_review_required', ?, NULL, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          source_url=excluded.source_url,
          storage_path=excluded.storage_path,
          caption=excluded.caption,
          extraction_method=excluded.extraction_method,
          raw_json=excluded.raw_json
        """,
        (
            media_id,
            owner_type,
            owner_id,
            source_url,
            storage_path,
            caption,
            caption,
            extraction_method,
            now,
            json.dumps({"asset_type": "evidence_asset"}, ensure_ascii=False),
        ),
    )


def collect_source_coverage(
    conn: sqlite3.Connection,
    *,
    artifact_dir: Path,
    source_types: tuple[str, ...] = DEFAULT_SOURCE_TYPES,
    source_ids: tuple[str, ...] = (),
    limit_per_source: int = 3,
    dry_run: bool = False,
    run_id: str | None = None,
) -> dict[str, Any]:
    conn.row_factory = sqlite3.Row
    where_parts = ["status IN ('candidate', 'probation', 'active')"]
    params: list[str] = []
    if source_types:
        where_parts.append(f"type IN ({','.join('?' for _ in source_types)})")
        params.extend(source_types)
    if source_ids:
        where_parts.append(f"id IN ({','.join('?' for _ in source_ids)})")
        params.extend(source_ids)
    rows = conn.execute(
        f"""
        SELECT * FROM sources
        WHERE {' AND '.join(where_parts)}
        ORDER BY tier, id
        """,
        params,
    ).fetchall()
    matched_source_type_count = len({str(row["type"]) for row in rows if row["type"]})
    trace_path = artifact_dir / "collector-source-coverage.jsonl"
    if dry_run:
        append_jsonl(
            trace_path,
            {"event": "collector.dry_run", "collector": "source_coverage", "source_count": len(rows), "at": utc_now()},
        )
        result = {
            "status": "pass",
            "collector": "source_coverage",
            "run_id": run_id,
            "dry_run": True,
            "source_types": list(source_types),
            "source_ids": list(source_ids),
            "source_count": len(rows),
            "source_type_count": matched_source_type_count,
            "event_count": 0,
            "event_source_count": 0,
            "failed_source_count": 0,
            "capture_receipt_count": 0,
            "successful_capture_receipt_count": 0,
            "failed_capture_receipt_count": 0,
            "skipped_capture_receipt_count": 0,
            "duplicate_capture_receipt_count": 0,
            "health_status": "dry_run",
            "discovered_count": 0,
            "attempted_capture_count": 0,
            "rejected_count": 0,
            "new_document_count": 0,
            "updated_document_count": 0,
            "unchanged_document_count": 0,
            "full_capture_ok_count": 0,
            "normalized_events_created": 0,
        }
        write_json(artifact_dir / "source-coverage.json", result)
        return result

    event_count = 0
    event_source_count = 0
    failed_source_count = 0
    capture_receipt_count = 0
    successful_capture_receipt_count = 0
    failed_capture_receipt_count = 0
    skipped_capture_receipt_count = 0
    duplicate_capture_receipt_count = 0
    discovered_count = 0
    attempted_capture_count = 0
    rejected_count = 0
    new_document_count = 0
    updated_document_count = 0
    unchanged_document_count = 0
    full_capture_ok_count = 0
    normalized_events_created = 0
    source_results: list[dict[str, Any]] = []
    run_scope = str(run_id or artifact_dir.name or "source-coverage")
    configured_data_root = str(os.environ.get("GETINFO_DATA_ROOT") or "").strip()
    object_root = (
        Path(configured_data_root).expanduser() / "source-objects"
        if configured_data_root
        else artifact_dir / "source-objects"
    )
    source_document_repository = SourceDocumentRepository(
        conn,
        object_root=object_root,
        dialect="sqlite",
    )

    def count_receipt(outcome: str, *, success: bool) -> None:
        nonlocal capture_receipt_count
        nonlocal successful_capture_receipt_count
        nonlocal failed_capture_receipt_count
        nonlocal skipped_capture_receipt_count
        nonlocal duplicate_capture_receipt_count
        if outcome == "inserted":
            capture_receipt_count += 1
            if success:
                successful_capture_receipt_count += 1
            else:
                failed_capture_receipt_count += 1
        elif outcome == "duplicate":
            duplicate_capture_receipt_count += 1
        else:
            skipped_capture_receipt_count += 1

    for row in rows:
        source = dict(row)
        raw = source_raw(conn, source["id"])
        source_type = str(source.get("type") or "")
        source_family = source_family_from_raw(raw)
        try:
            if source["id"] == "src_hn_algolia" or source.get("platform") == "hacker_news":
                items = _collect_hn_items(raw, max_results=limit_per_source)
            elif source["id"] == "src_fai_seminar" or source.get("collector") == "fai_seminar_table":
                listing_url = str(raw.get("url") or source.get("url") or "").strip()
                items = collect_fai_seminar_items(
                    fetch_public_url_text(listing_url),
                    listing_url,
                )[:limit_per_source]
            elif source.get("platform") == "stack_exchange" or source.get("collector") == "stack_exchange_api":
                items = _collect_stack_exchange_items(raw, max_results=limit_per_source)
            elif source_type == "paper_author_watch" or source.get("collector") == "paper_author_watch":
                items = _collect_openalex_author_items(
                    raw,
                    max_results=limit_per_source,
                )
            elif source.get("platform") == "github" and (
                raw.get("watch_repos")
                or source_type in {"github_discussions", "github_repo"}
            ):
                github_raw = _github_repository_raw(source, raw)
                items = _collect_github_release_items(
                    github_raw,
                    max_results=limit_per_source,
                )
            else:
                items = _collect_page_item(
                    source,
                    raw,
                    artifact_dir=artifact_dir,
                    max_results=limit_per_source,
                )
        except Exception as exc:  # pragma: no cover - network dependent
            failed_source_count += 1
            failure_method = str(
                raw.get("fetch_method")
                or source.get("collector")
                or source.get("platform")
                or "source_coverage"
            )
            failure_outcome = _insert_capture_receipt(
                conn,
                source_id=str(source["id"]),
                run_scope=run_scope,
                success=False,
                method=failure_method,
                content=None,
                status_code=_known_status_code(
                    getattr(exc, "code", None) or getattr(exc, "status", None)
                ),
                error_type=type(exc).__name__,
                metadata={
                    "schema_version": "source_capture_receipt.v1",
                    "collector": "source_coverage",
                    "run_id": run_scope,
                    "source_id": source["id"],
                    "source_type": source_type,
                    "source_family": source_family,
                    "source_url": str(raw.get("url") or source.get("url") or ""),
                    "capture_phase": "source_fetch",
                },
            )
            count_receipt(failure_outcome, success=False)
            source_results.append(
                {
                    "source_id": source["id"],
                    "status": "error",
                    "health_status": "failed_transport_or_capture",
                    "error": str(exc),
                    "discovered_count": 0,
                    "attempted_capture_count": 0,
                    "rejected_count": 0,
                    "new_document_count": 0,
                    "updated_document_count": 0,
                    "unchanged_document_count": 0,
                    "full_capture_ok_count": 0,
                    "normalized_events_created": 0,
                    "capture_receipt_count": 1 if failure_outcome == "inserted" else 0,
                    "capture_receipt_outcome": failure_outcome,
                }
            )
            append_jsonl(trace_path, {"event": "source.failed", "source_id": source["id"], "error": str(exc), "at": utc_now()})
            continue

        if not items:
            failure_method = str(
                raw.get("fetch_method")
                or source.get("collector")
                or source.get("platform")
                or "source_coverage"
            )
            failure_outcome = _insert_capture_receipt(
                conn,
                source_id=str(source["id"]),
                run_scope=run_scope,
                success=False,
                method=failure_method,
                content=None,
                status_code=None,
                error_type="empty_yield",
                metadata={
                    "schema_version": "source_capture_receipt.v1",
                    "collector": "source_coverage",
                    "run_id": run_scope,
                    "source_id": source["id"],
                    "source_type": source_type,
                    "source_family": source_family,
                    "source_url": str(raw.get("url") or source.get("url") or ""),
                    "capture_phase": "entry_discovery",
                },
            )
            count_receipt(failure_outcome, success=False)
            failed_source_count += 1
            source_results.append(
                {
                    "source_id": source["id"],
                    "status": "empty_yield",
                    "health_status": "invalid_zero_yield",
                    "items": 0,
                    "discovered_count": 0,
                    "attempted_capture_count": 0,
                    "rejected_count": 0,
                    "new_document_count": 0,
                    "updated_document_count": 0,
                    "unchanged_document_count": 0,
                    "full_capture_ok_count": 0,
                    "normalized_events_created": 0,
                    "capture_receipt_count": 1 if failure_outcome == "inserted" else 0,
                    "capture_receipt_outcome": failure_outcome,
                }
            )
            append_jsonl(
                trace_path,
                {
                    "event": "source.empty_yield",
                    "source_id": source["id"],
                    "at": utc_now(),
                },
            )
            continue

        processed = 0
        source_capture_receipt_count = 0
        source_failed_capture_receipt_count = 0
        source_skipped_capture_receipt_count = 0
        source_had_failure = False
        source_discovered_count = len(items[:limit_per_source])
        source_attempted_capture_count = source_discovered_count
        source_rejected_count = 0
        source_new_document_count = 0
        source_updated_document_count = 0
        source_unchanged_document_count = 0
        source_full_capture_ok_count = 0
        source_normalized_events_created = 0
        discovered_count += source_discovered_count
        attempted_capture_count += source_attempted_capture_count
        for item in items[:limit_per_source]:
            validation = _capture_validation(item)
            if not validation["success"]:
                receipt_outcome = _insert_capture_receipt(
                    conn,
                    source_id=str(source["id"]),
                    run_scope=run_scope,
                    success=False,
                    method=str(item.get("fetch_method") or "source_coverage"),
                    content=validation["content"],
                    status_code=validation["status_code"],
                    error_type=str(validation["error_type"] or "capture_invalid"),
                    metadata={
                        "schema_version": "source_capture_receipt.v1",
                        "collector": "source_coverage",
                        "run_id": run_scope,
                        "source_id": source["id"],
                        "source_type": source_type,
                        "source_family": source_family,
                        "item_url": str(item.get("url") or ""),
                        "title": str(item.get("title") or ""),
                        "capture_representation": validation["representation"],
                        "capture_phase": "item_validation",
                        "error": validation["error"],
                    },
                )
                count_receipt(receipt_outcome, success=False)
                if receipt_outcome == "inserted":
                    source_failed_capture_receipt_count += 1
                elif receipt_outcome.startswith("skipped_"):
                    source_skipped_capture_receipt_count += 1
                source_had_failure = True
                source_rejected_count += 1
                rejected_count += 1
                append_jsonl(
                    trace_path,
                    {
                        "event": "source.item_rejected",
                        "source_id": source["id"],
                        "item_url": str(item.get("url") or ""),
                        "error_type": validation["error_type"],
                        "at": utc_now(),
                    },
                )
                continue
            capture_content = validation["content"]
            assert isinstance(capture_content, bytes)
            item_source_url = str(
                item.get("url") or raw.get("url") or source.get("url") or ""
            ).strip()
            canonical_item_url = canonicalize_url(item_source_url)
            content_sha256 = hashlib.sha256(capture_content).hexdigest()
            prior_document = conn.execute(
                "SELECT id FROM source_document_records_v2 WHERE canonical_url=?",
                (canonical_item_url,),
            ).fetchone()
            prior_same_version = source_document_repository.find_version(
                item_source_url,
                content_sha256,
            )
            document_change = (
                "unchanged"
                if prior_same_version is not None
                else "updated"
                if prior_document is not None
                else "new"
            )
            captured_at = utc_now()
            try:
                item_raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
                capture_transport = (
                    item_raw.get("capture_transport")
                    if isinstance(item_raw.get("capture_transport"), dict)
                    else {}
                )
                capture_completeness = str(
                    item.get("capture_completeness")
                    or item_raw.get("capture_completeness")
                    or "fulltext_direct"
                )
                source_version = source_document_repository.store_capture(
                    CapturedPage(
                        source_url=str(item.get("url") or ""),
                        title=str(item.get("title") or ""),
                        payload=capture_content,
                        content_type=_capture_content_type(
                            item,
                            str(validation["representation"]),
                            capture_content,
                        ),
                        privacy_scope="public",
                        rights_basis="public_web_observation",
                        capture_method=str(item.get("fetch_method") or "source_coverage"),
                        author=str(item.get("author") or "").strip() or None,
                        publisher=str(source.get("name") or "").strip() or None,
                        captured_at=captured_at,
                        raw={
                            "source_id": str(source["id"]),
                            "source_type": source_type,
                            "source_family": source_family,
                            "published_at": str(item.get("published_at") or ""),
                            "run_id": run_scope,
                            "capture_completeness": capture_completeness,
                            "capture_transport": capture_transport,
                        },
                    )
                )
            except Exception as exc:
                receipt_outcome = _insert_capture_receipt(
                    conn,
                    source_id=str(source["id"]),
                    run_scope=run_scope,
                    success=False,
                    method=str(item.get("fetch_method") or "source_coverage"),
                    content=capture_content,
                    status_code=validation["status_code"],
                    error_type="persistence_error",
                    metadata={
                        "schema_version": "source_capture_receipt.v1",
                        "collector": "source_coverage",
                        "run_id": run_scope,
                        "source_id": source["id"],
                        "source_type": source_type,
                        "source_family": source_family,
                        "item_url": str(item.get("url") or ""),
                        "title": str(item.get("title") or ""),
                        "capture_phase": "source_version_persistence",
                        "error": f"{type(exc).__name__}: {exc}",
                    },
                )
                count_receipt(receipt_outcome, success=False)
                if receipt_outcome == "inserted":
                    source_failed_capture_receipt_count += 1
                elif receipt_outcome.startswith("skipped_"):
                    source_skipped_capture_receipt_count += 1
                source_had_failure = True
                source_rejected_count += 1
                rejected_count += 1
                continue
            source_full_capture_ok_count += 1
            full_capture_ok_count += 1
            if document_change == "new":
                source_new_document_count += 1
                new_document_count += 1
            elif document_change == "updated":
                source_updated_document_count += 1
                updated_document_count += 1
            else:
                source_unchanged_document_count += 1
                unchanged_document_count += 1
            text = f"{item.get('title') or ''} {item.get('summary') or ''}"
            opportunity = _extract_opportunity_metadata(source_type, item)
            topic_ids = _topic_ids_for_source(source_type, text)
            if opportunity:
                topic_ids = list(dict.fromkeys(topic_ids + ["topic_developer_opportunities"]))
                if "students" in opportunity.get("eligibility", []):
                    topic_ids = list(dict.fromkeys(topic_ids + ["topic_learning_opportunities"]))
            normalized = {
                "title": item["title"],
                "summary": trim_text(str(item.get("summary") or item["title"]), 520),
                "section": (
                    "hiring_strategy"
                    if source_type == "jobs_page"
                    else "opportunity_watch"
                    if opportunity
                    else _section_for_source(source_type)
                ),
                "priority": "p0" if source.get("tier") == 1 else "p1",
                "commentary_source": _commentary_for_source(source_type),
                "topic_ids": topic_ids,
                "org_ids": [],
                "history": [],
                "published_at": item.get("published_at"),
                "image_path": item.get("image_path"),
                "fingerprint": item.get("url") or item["title"],
                "record_kind": str(item.get("entry_kind") or "individual_entry"),
                "headline_eligible": str(item.get("entry_kind") or "individual_entry") != "source_snapshot",
                "source_document_record_id": source_version.document_id,
                "source_document_version_id": source_version.id,
                "source_content_sha256": source_version.content_sha256,
                "capture_completeness": capture_completeness,
            }
            fai_talk = (
                item.get("raw", {}).get("fai_talk")
                if isinstance(item.get("raw"), dict)
                else None
            )
            if isinstance(fai_talk, dict):
                normalized.update(
                    {
                        "speaker_name": str(fai_talk.get("speaker_name") or ""),
                        "speaker_institution": str(fai_talk.get("speaker_institution") or ""),
                        "speaker_profile_url": str(fai_talk.get("speaker_profile_url") or ""),
                        "talk_info_url": str(fai_talk.get("talk_info_url") or ""),
                        "paper_urls": [str(url) for url in fai_talk.get("paper_urls", []) if str(url)],
                        "video_url": str(fai_talk.get("video_url") or ""),
                        "official_listing_url": str(fai_talk.get("official_listing_url") or ""),
                    }
                )
            if opportunity:
                normalized["opportunity"] = opportunity
            provenance = {
                "collector": "source_coverage",
                "source_id": source["id"],
                "source_type": source_type,
                "source_family": source_family,
                "privacy_level": "public",
                "fetch_method": item.get("fetch_method"),
                "opportunity_intelligence": bool(opportunity),
                "source_document_record_id": source_version.document_id,
                "source_document_version_id": source_version.id,
                "capture_completeness": capture_completeness,
                "record_kind": str(item.get("entry_kind") or "individual_entry"),
                "headline_eligible": str(item.get("entry_kind") or "individual_entry") != "source_snapshot",
                "authority_url": str(
                    capture_transport.get("authority_url") or item_source_url
                ),
                "retrieval_url": str(
                    capture_transport.get("retrieval_url") or item_source_url
                ),
                "retrieval_transport": str(
                    capture_transport.get("transport") or "direct_source"
                ),
            }
            existing_event = conn.execute(
                """
                SELECT re.id AS raw_event_id, ne.id AS normalized_event_id
                FROM normalized_events ne
                JOIN raw_events re ON re.id=ne.raw_event_id
                WHERE re.source_id=? AND ne.canonical_url=?
                LIMIT 1
                """,
                (source["id"], canonical_item_url),
            ).fetchone()
            if existing_event is not None and document_change == "unchanged":
                _raw_id = str(existing_event["raw_event_id"])
                normalized_id = str(existing_event["normalized_event_id"])
            else:
                _raw_id, normalized_id = insert_raw_normalized_event(
                    conn,
                    source_id=source["id"],
                    url=item_source_url,
                    title=item["title"],
                    normalized=normalized,
                    raw_payload={"source": source, "item": item},
                    provenance=provenance,
                    canonical_url=canonical_item_url,
                    event_key=canonical_item_url or f"{source['id']}:{item['title']}",
                )
                if existing_event is None:
                    source_normalized_events_created += 1
                    normalized_events_created += 1
                _insert_media_asset(
                    conn,
                    owner_type="normalized_event",
                    owner_id=normalized_id,
                    storage_path=item.get("image_path"),
                    source_url=item_source_url,
                    caption=item["title"],
                    extraction_method=str(item.get("fetch_method") or "source_coverage"),
                )
                record_source_markdown_artifact(
                    conn,
                    artifact_dir=artifact_dir,
                    raw_event_id=_raw_id,
                    normalized_event_id=normalized_id,
                    title=item["title"],
                    source_url=item_source_url,
                    summary=str(item.get("summary") or ""),
                    body=str(item.get("raw", {}).get("excerpt") or ""),
                    raw={
                        "collector": "source_coverage",
                        "fetch_method": item.get("fetch_method"),
                        "source_family": source_family,
                    },
                )
            capture_body = capture_content
            capture_representation = validation["representation"]
            receipt_outcome = _insert_capture_receipt(
                conn,
                source_id=str(source["id"]),
                run_scope=run_scope,
                success=True,
                method=str(item.get("fetch_method") or "source_coverage"),
                content=capture_body,
                status_code=validation["status_code"],
                error_type=None,
                metadata={
                    "schema_version": "source_capture_receipt.v1",
                    "collector": "source_coverage",
                    "run_id": run_scope,
                    "source_id": source["id"],
                    "source_type": source_type,
                    "source_family": source_family,
                    "item_url": str(item.get("url") or ""),
                    "title": str(item.get("title") or ""),
                    "capture_representation": capture_representation,
                    "capture_completeness": capture_completeness,
                    "capture_transport": capture_transport,
                    "raw_event_id": _raw_id,
                    "normalized_event_id": normalized_id,
                },
            )
            count_receipt(receipt_outcome, success=True)
            if receipt_outcome == "inserted":
                source_capture_receipt_count += 1
            elif receipt_outcome.startswith("skipped_"):
                source_skipped_capture_receipt_count += 1
            processed += 1
            event_count += 1
        if processed:
            event_source_count += 1
        if source_had_failure:
            failed_source_count += 1
        if source_had_failure and processed:
            source_health_status = "degraded_partial"
        elif source_had_failure:
            source_health_status = "failed_transport_or_capture"
        elif source_new_document_count:
            source_health_status = "healthy_new"
        elif source_updated_document_count:
            source_health_status = "healthy_updated"
        elif source_unchanged_document_count:
            source_health_status = "healthy_unchanged"
        else:
            source_health_status = "invalid_zero_yield"
        source_results.append(
            {
                "source_id": source["id"],
                "status": source_health_status,
                "health_status": source_health_status,
                "items": processed,
                "discovered_count": source_discovered_count,
                "attempted_capture_count": source_attempted_capture_count,
                "rejected_count": source_rejected_count,
                "new_document_count": source_new_document_count,
                "updated_document_count": source_updated_document_count,
                "unchanged_document_count": source_unchanged_document_count,
                "full_capture_ok_count": source_full_capture_ok_count,
                "normalized_events_created": source_normalized_events_created,
                "capture_receipt_count": source_capture_receipt_count,
                "failed_capture_receipt_count": source_failed_capture_receipt_count,
                "skipped_capture_receipt_count": source_skipped_capture_receipt_count,
            }
        )
        append_jsonl(trace_path, {"event": "source.completed", "source_id": source["id"], "item_count": processed, "at": utc_now()})
    conn.commit()
    result_healths = {
        str(source_result.get("health_status") or "")
        for source_result in source_results
    }
    if not rows:
        status = "failed"
        health_status = "invalid_zero_yield"
    elif event_source_count == 0 and result_healths == {"invalid_zero_yield"}:
        status = "failed"
        health_status = "invalid_zero_yield"
    elif event_source_count == 0 and failed_source_count:
        status = "failed"
        health_status = "failed_transport_or_capture"
    elif event_source_count == 0:
        status = "failed"
        health_status = "invalid_zero_yield"
    elif failed_source_count:
        status = "partial"
        health_status = "degraded_partial"
    elif new_document_count:
        status = "pass"
        health_status = "healthy_new"
    elif updated_document_count:
        status = "pass"
        health_status = "healthy_updated"
    else:
        status = "pass"
        health_status = "healthy_unchanged"
    result = {
        "status": status,
        "health_status": health_status,
        "collector": "source_coverage",
        "run_id": run_id,
        "dry_run": False,
        "source_types": list(source_types),
        "source_ids": list(source_ids),
        "source_count": len(rows),
        "source_type_count": matched_source_type_count,
        "event_count": event_count,
        "event_source_count": event_source_count,
        "failed_source_count": failed_source_count,
        "capture_receipt_count": capture_receipt_count,
        "successful_capture_receipt_count": successful_capture_receipt_count,
        "failed_capture_receipt_count": failed_capture_receipt_count,
        "skipped_capture_receipt_count": skipped_capture_receipt_count,
        "duplicate_capture_receipt_count": duplicate_capture_receipt_count,
        "discovered_count": discovered_count,
        "attempted_capture_count": attempted_capture_count,
        "rejected_count": rejected_count,
        "new_document_count": new_document_count,
        "updated_document_count": updated_document_count,
        "unchanged_document_count": unchanged_document_count,
        "full_capture_ok_count": full_capture_ok_count,
        "normalized_events_created": normalized_events_created,
        "sources": source_results,
    }
    write_json(artifact_dir / "source-coverage.json", result)
    return result
