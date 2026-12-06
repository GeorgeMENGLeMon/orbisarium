from __future__ import annotations

import base64
import hashlib
import json
import re
import sqlite3
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from getinfo.collectors.common import (
    fetch_json,
    fetch_xml,
    insert_raw_normalized_event,
    record_source_markdown_artifact,
    source_family_from_raw,
    source_raw,
    strip_html,
    trim_text,
)
from getinfo.collectors.official_sources import collect_page, validate_fetched_page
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
    "finance_policy",
    "prediction_market",
)

OPPORTUNITY_SOURCE_TYPES = {
    "developer_events",
    "developer_platform",
    "official_docs",
    "community_search",
    "community_forum",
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
)


class RejectedSourcePageError(ValueError):
    """A fetched page that failed the shared evidence-quality gate."""

    def __init__(self, validation: dict[str, Any]) -> None:
        self.validation = dict(validation)
        self.status = validation.get("status_code")
        reasons = [str(reason) for reason in validation.get("reasons", []) if reason]
        super().__init__("rejected_source_page:" + ",".join(reasons or ["unknown_reason"]))


def _parse_feed_items(
    root: ET.Element,
    *,
    feed_url: str,
    categories: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    allowed = {item.casefold() for item in categories if item.strip()}
    items: list[dict[str, Any]] = []
    rss_entries = root.findall("./channel/item")
    atom_namespace = {"atom": "http://www.w3.org/2005/Atom"}
    atom_entries = root.findall("atom:entry", atom_namespace)
    for entry in [*rss_entries, *atom_entries]:
        is_atom = entry.tag.endswith("entry")
        if is_atom:
            title = entry.findtext("atom:title", default="", namespaces=atom_namespace)
            date_text = (
                entry.findtext("atom:published", default="", namespaces=atom_namespace)
                or entry.findtext("atom:updated", default="", namespaces=atom_namespace)
            )
            summary_html = (
                entry.findtext("atom:summary", default="", namespaces=atom_namespace)
                or entry.findtext("atom:content", default="", namespaces=atom_namespace)
            )
            entry_categories = {
                str(node.attrib.get("term") or "").strip().casefold()
                for node in entry.findall("atom:category", atom_namespace)
            }
            href = ""
            for link in entry.findall("atom:link", atom_namespace):
                candidate = str(link.attrib.get("href") or "").strip()
                if candidate and str(link.attrib.get("rel") or "alternate") in {"alternate", ""}:
                    href = candidate
                    break
        else:
            title = entry.findtext("title", default="")
            date_text = entry.findtext("pubDate", default="") or entry.findtext("date", default="")
            summary_html = entry.findtext("description", default="")
            entry_categories = {
                str(node.text or "").strip().casefold() for node in entry.findall("category")
            }
            href = str(entry.findtext("link", default="") or "").strip()
        if allowed and not (allowed & entry_categories):
            continue
        published_at = _normalize_listing_date(str(date_text or ""))
        title = trim_text(strip_html(str(title or "")), 240)
        url = urllib.parse.urljoin(feed_url, href)
        if not published_at or len(title) < 8 or urllib.parse.urlsplit(url).scheme not in {"http", "https"}:
            continue
        summary = trim_text(strip_html(str(summary_html or "")), 900) or title
        items.append(
            {
                "title": title,
                "url": url,
                "summary": summary,
                "published_at": published_at,
                "is_source_observation": False,
                "raw": {
                    "feed_url": feed_url,
                    "feed_categories": sorted(entry_categories),
                    "feed_date": str(date_text or ""),
                },
                "fetch_method": "rss_atom_feed",
            }
        )
    items.sort(
        key=lambda item: (str(item.get("published_at") or ""), str(item.get("title") or "")),
        reverse=True,
    )
    return items


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def _topic_ids_for_source(source_type: str, text: str) -> list[str]:
    lowered = text.lower()
    topics: list[str] = []
    if source_type in {"university_lab_news", "official_blog"}:
        topics.append("topic_ai_for_science")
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
    if source_type in {"university_lab_news", "official_blog"}:
        return "research_labs"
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
    hits = _keyword_hits(text, OPPORTUNITY_KEYWORDS)
    if source_type not in OPPORTUNITY_SOURCE_TYPES and len(hits) < 2:
        return None
    if not hits:
        return None
    action_required = bool(
        _keyword_hits(text, ("apply", "application", "register", "submit", "join", "request", "sign up", "deadline"))
    )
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
        "source_confidence": "official_or_direct" if source_type in {"developer_events", "developer_platform", "official_docs"} else "community_discovery",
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


def _collect_hn_items(raw: dict[str, Any], *, max_results: int) -> list[dict[str, Any]]:
    query = str(raw.get("query") or "AI agents OR machine learning")
    url = "https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode(
        {"query": query, "tags": "story", "hitsPerPage": max_results}
    )
    payload = fetch_json(url)
    items: list[dict[str, Any]] = []
    for hit in payload.get("hits", []) or []:
        if not isinstance(hit, dict):
            continue
        title = str(hit.get("title") or hit.get("story_title") or "").strip()
        if not title:
            continue
        item_url = str(hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID')}").strip()
        items.append(
            {
                "title": title,
                "url": item_url,
                "summary": trim_text(str(hit.get("_highlightResult", {}).get("title", {}).get("value") or title), 300),
                "published_at": str(hit.get("created_at") or ""),
                "raw": hit,
                "fetch_method": "hn_algolia",
            }
        )
    return items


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


def _normalize_listing_date(value: str) -> str | None:
    text = " ".join(str(value or "").split()).strip()
    if not text:
        return None
    normalized = text.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(normalized).date().isoformat()
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(text).date().isoformat()
    except (TypeError, ValueError, OverflowError):
        pass
    for pattern in ("%b %d, %Y", "%B %d, %Y", "%b %d %Y", "%B %d %Y"):
        try:
            return datetime.strptime(text, pattern).date().isoformat()
        except ValueError:
            continue
    return None


class _DatedListingParser(HTMLParser):
    _HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
    _DATED_CONTAINER_CLASSES = {"post-teaser"}

    def __init__(self, *, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.frames: list[dict[str, Any]] = []
        self.date_buffers: list[tuple[str, list[str]]] = []
        self.heading_depth = 0
        self.tag_depths: dict[str, int] = {}
        self.candidates: list[dict[str, Any]] = []

    @staticmethod
    def _mapping(attrs: list[tuple[str, str | None]]) -> dict[str, str]:
        return {key.casefold(): str(value or "") for key, value in attrs}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.casefold()
        mapping = self._mapping(attrs)
        self.tag_depths[tag] = self.tag_depths.get(tag, 0) + 1
        classes = set(mapping.get("class", "").casefold().split())
        is_dated_container = tag == "div" and bool(classes & self._DATED_CONTAINER_CLASSES)
        if tag in {"article", "a"} or is_dated_container:
            href = mapping.get("href", "") if tag == "a" else ""
            frame = {
                "tag": tag,
                "href": href,
                "links": [],
                "text": [],
                "heading": [],
                "date": "",
                "aria_label": mapping.get("aria-label", ""),
                "tag_depth": self.tag_depths[tag],
                "heading_done": False,
            }
            self.frames.append(frame)
            if tag == "a" and len(self.frames) >= 2:
                for parent in self.frames[:-1]:
                    if parent["tag"] != "a" and href:
                        parent["links"].append(href)
        is_date_var = tag == "var" and "atc_date_start" in classes
        if tag == "time" or is_date_var:
            self.date_buffers.append((tag, []))
            date_value = mapping.get("datetime") or mapping.get("content")
            if date_value:
                for frame in self.frames:
                    if not frame["date"]:
                        frame["date"] = date_value
        if tag in self._HEADING_TAGS:
            self.heading_depth += 1

    def handle_data(self, data: str) -> None:
        text = " ".join(data.split()).strip()
        if not text:
            return
        for frame in self.frames:
            frame["text"].append(text)
            if self.heading_depth and not frame["heading_done"]:
                frame["heading"].append(text)
        if self.date_buffers:
            self.date_buffers[-1][1].append(text)

    def handle_comment(self, data: str) -> None:
        date_text = " ".join(data.split()).strip()
        if not _normalize_listing_date(date_text):
            return
        for frame in self.frames:
            if not frame["date"]:
                frame["date"] = date_text

    def handle_endtag(self, tag: str) -> None:
        tag = tag.casefold()
        if tag in self._HEADING_TAGS:
            self.heading_depth = max(0, self.heading_depth - 1)
            for frame in self.frames:
                if frame["heading"]:
                    frame["heading_done"] = True
        if self.date_buffers and self.date_buffers[-1][0] == tag:
            _, chunks = self.date_buffers.pop()
            time_text = " ".join(chunks).strip()
            for frame in self.frames:
                if not frame["date"] and time_text:
                    frame["date"] = time_text
        if tag in {"a", "article", "div"}:
            current_depth = self.tag_depths.get(tag, 0)
            index = next(
                (
                    position
                    for position in range(len(self.frames) - 1, -1, -1)
                    if self.frames[position]["tag"] == tag
                    and self.frames[position]["tag_depth"] == current_depth
                ),
                None,
            )
            if index is not None:
                frame = self.frames.pop(index)
                self._emit(frame)
        self.tag_depths[tag] = max(0, self.tag_depths.get(tag, 0) - 1)

    def _emit(self, frame: dict[str, Any]) -> None:
        published_at = _normalize_listing_date(str(frame.get("date") or ""))
        if not published_at:
            return
        href = str(frame.get("href") or "").strip()
        if not href:
            links = [str(value).strip() for value in frame.get("links") or [] if str(value).strip()]
            href = links[0] if links else ""
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            return
        url = urllib.parse.urljoin(self.base_url, href)
        if urllib.parse.urlsplit(url).scheme not in {"http", "https"}:
            return
        if url.rstrip("/") == self.base_url.rstrip("/"):
            return

        heading = " ".join(frame.get("heading") or [])
        aria_label = str(frame.get("aria_label") or "")
        if aria_label.casefold().startswith(("read more about ", "read paper about ")):
            aria_label = aria_label.split(" ", 3)[-1]
        title = " ".join((heading or aria_label).split()).strip()
        listing_date = str(frame.get("date") or "").strip()
        full_text = " ".join(frame.get("text") or [])
        full_text = " ".join(full_text.split()).strip()
        if not title:
            title = full_text
        if listing_date and listing_date in title:
            title = " ".join(title.replace(listing_date, " ").split()).strip()
        title = re.sub(
            r"^(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
            r"Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|"
            r"Dec(?:ember)?)\s+\d{1,2},\s+\d{4}\s+",
            "",
            title,
            flags=re.IGNORECASE,
        ).strip()
        title = trim_text(title, 240)
        if len(title) < 8 or len(full_text) > 4_000:
            return
        if title.casefold() in {"read more", "learn more", "research", "news", "view all"}:
            return
        summary = full_text
        for fragment in (title, str(frame.get("date") or "")):
            if fragment:
                summary = summary.replace(fragment, " ")
        summary = trim_text(" ".join(summary.split()), 900) or title
        self.candidates.append(
            {
                "title": title,
                "url": url,
                "summary": summary,
                "published_at": published_at,
                "is_source_observation": False,
                "raw": {
                    "listing_date": str(frame.get("date") or ""),
                    "listing_text": full_text,
                    "listing_container": str(frame.get("tag") or ""),
                },
                "fetch_method": "html_listing_item",
            }
        )


class _SeminarTableParser(HTMLParser):
    """Extract dated seminar rows from simple schedule tables such as FAI Seminar."""

    def __init__(self, *, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.current_year: int | None = None
        self.row: dict[str, Any] | None = None
        self.cell: dict[str, Any] | None = None
        self.candidates: list[dict[str, Any]] = []

    @staticmethod
    def _mapping(attrs: list[tuple[str, str | None]]) -> dict[str, str]:
        return {key.casefold(): str(value or "") for key, value in attrs}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.casefold()
        if tag == "tr":
            self.row = {"year": self.current_year, "cells": []}
        elif tag == "td" and self.row is not None:
            self.cell = {"text": [], "links": []}
        elif tag == "a" and self.cell is not None:
            href = self._mapping(attrs).get("href", "").strip()
            if href:
                self.cell["links"].append(href)

    def handle_data(self, data: str) -> None:
        text = " ".join(data.split()).strip()
        if not text:
            return
        match = re.search(r"\b(20\d{2})\s+R\d+\b", text, flags=re.IGNORECASE)
        if match:
            self.current_year = int(match.group(1))
        if self.cell is not None:
            self.cell["text"].append(text)
            return

    def handle_endtag(self, tag: str) -> None:
        tag = tag.casefold()
        if tag == "td" and self.row is not None and self.cell is not None:
            self.row["cells"].append(self.cell)
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self._emit(self.row)
            self.row = None
            self.cell = None

    def _emit(self, row: dict[str, Any]) -> None:
        cells = list(row.get("cells") or [])
        year = row.get("year")
        if not isinstance(year, int) or len(cells) < 3:
            return
        date_text = " ".join(cells[0].get("text") or []).strip()
        match = re.fullmatch(r"(\d{1,2})/(\d{1,2})", date_text)
        if not match:
            return
        try:
            published_at = datetime(year, int(match.group(1)), int(match.group(2))).date().isoformat()
        except ValueError:
            return
        title = trim_text(" ".join(cells[2].get("text") or []).strip(), 240)
        if len(title) < 8:
            return
        preferred_links: list[str] = []
        for index in (3, 5, 4):
            if index < len(cells):
                preferred_links.extend(cells[index].get("links") or [])
        href = next((str(value).strip() for value in preferred_links if str(value).strip()), "")
        if not href:
            return
        url = urllib.parse.urljoin(self.base_url, href)
        if urllib.parse.urlsplit(url).scheme not in {"http", "https"}:
            return
        speaker = " ".join(cells[1].get("text") or []).strip() if len(cells) > 1 else ""
        attachments = [
            urllib.parse.urljoin(self.base_url, str(link).strip())
            for cell in cells[3:]
            for link in cell.get("links") or []
            if str(link).strip()
        ]
        self.candidates.append(
            {
                "title": title,
                "url": url,
                "summary": trim_text(f"Speaker: {speaker}" if speaker else title, 900),
                "published_at": published_at,
                "is_source_observation": False,
                "raw": {
                    "listing_date": date_text,
                    "listing_text": " | ".join(
                        " ".join(cell.get("text") or []).strip() for cell in cells
                    ),
                    "listing_container": "seminar_table_row",
                    "attachments": attachments,
                },
                "fetch_method": "html_listing_item",
            }
        )


def _extract_dated_listing_items(
    html: str,
    *,
    base_url: str,
    reference_date: str | None = None,
) -> list[dict[str, Any]]:
    parser = _DatedListingParser(base_url=base_url)
    parser.feed(html)
    parser.close()
    seminar_parser = _SeminarTableParser(base_url=base_url)
    seminar_parser.feed(html)
    seminar_parser.close()
    deduplicated: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for item in [*parser.candidates, *seminar_parser.candidates]:
        canonical_url = str(item["url"]).split("#", 1)[0]
        if canonical_url in seen_urls:
            continue
        seen_urls.add(canonical_url)
        item["url"] = canonical_url
        deduplicated.append(item)
    today = reference_date or datetime.now(tz=UTC).date().isoformat()
    published = [item for item in deduplicated if str(item.get("published_at") or "") <= today]
    upcoming = [item for item in deduplicated if str(item.get("published_at") or "") > today]
    published.sort(
        key=lambda item: (str(item.get("published_at") or ""), str(item.get("title") or "")),
        reverse=True,
    )
    upcoming.sort(
        key=lambda item: (str(item.get("published_at") or ""), str(item.get("title") or "")),
    )
    return [*published, *upcoming]


def _collect_page_item(source: dict[str, Any], raw: dict[str, Any], *, artifact_dir: Path) -> list[dict[str, Any]]:
    url = str(raw.get("url") or source.get("url") or "").strip()
    if not url:
        return []
    feed_url = str(raw.get("feed_url") or "").strip()
    if feed_url:
        root = fetch_xml(feed_url)
        return _parse_feed_items(
            root,
            feed_url=feed_url,
            categories=tuple(str(value) for value in raw.get("feed_categories") or ()),
        )
    stem = f"coverage-{source['id']}"
    page = collect_page(
        url,
        html_dir=artifact_dir / "source-coverage" / "html",
        asset_dir=artifact_dir / "source-coverage" / "images",
        stem=stem,
    )
    validation = validate_fetched_page(url, page)
    recorded_validation = page.get("fetch_validation")
    if (
        isinstance(recorded_validation, dict)
        and recorded_validation.get("status") == "reject"
        and validation.get("status") == "pass"
    ):
        validation = dict(recorded_validation)
    page["fetch_validation"] = validation
    if validation.get("status") != "pass":
        raise RejectedSourcePageError(validation)
    html_path = Path(str(page.get("html_path") or ""))
    listing_items: list[dict[str, Any]] = []
    if html_path.is_file() and html_path.stat().st_size <= 5_000_000:
        try:
            listing_items = _extract_dated_listing_items(
                html_path.read_text(encoding="utf-8", errors="replace"),
                base_url=str(page["url"]),
            )
        except (OSError, UnicodeError):
            listing_items = []
    if listing_items:
        for item in listing_items:
            item.update(
                {
                    "image_path": None,
                    "html_path": page.get("html_path"),
                    "status_code": page.get("status_code"),
                }
            )
            item["raw"] = {
                **dict(item.get("raw") or {}),
                "source_page_url": page["url"],
                "fetch_validation": validation,
            }
        return listing_items
    return [
        {
            "title": page["title"],
            "url": page["url"],
            "summary": page.get("summary") or page.get("excerpt") or page["title"],
            "published_at": page.get("published_at") or "",
            "is_source_observation": True,
            "raw": page,
            "image_path": page.get("image_path"),
            "html_path": page.get("html_path"),
            "fetch_method": page.get("fetch_method"),
            "status_code": page.get("status_code"),
        }
    ]


def _capture_body(item: dict[str, Any]) -> tuple[bytes, str]:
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


def _rejected_capture_validation(raw_payload: dict[str, Any]) -> dict[str, Any] | None:
    item = raw_payload.get("item")
    if not isinstance(item, dict):
        return None
    page = item.get("raw")
    if not isinstance(page, dict):
        return None
    validation = page.get("fetch_validation")
    if not isinstance(validation, dict) or validation.get("status") != "reject":
        return None
    return dict(validation)


def quarantine_rejected_source_coverage_events(
    conn: sqlite3.Connection,
    *,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Quarantine historical source pages that should never have become events.

    Raw captures remain available for audit. Derived research documents are
    removed, normalized events are hidden, and false-success receipts are
    corrected in place so source health is truthful.
    """

    conn.row_factory = sqlite3.Row
    candidates: list[tuple[sqlite3.Row, dict[str, Any]]] = []
    for row in conn.execute(
        """
        SELECT id, source_id, provenance_json, raw_json
        FROM raw_events
        ORDER BY id
        """
    ).fetchall():
        try:
            provenance = json.loads(row["provenance_json"] or "{}")
            raw_payload = json.loads(row["raw_json"] or "{}")
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(provenance, dict) or provenance.get("collector") != "source_coverage":
            continue
        if not isinstance(raw_payload, dict):
            continue
        validation = _rejected_capture_validation(raw_payload)
        if validation is None:
            continue
        if run_id:
            linked = conn.execute(
                """
                SELECT 1
                FROM source_capture_receipts_v2
                WHERE json_extract(raw_json, '$.raw_event_id')=?
                  AND json_extract(raw_json, '$.run_id')=?
                LIMIT 1
                """,
                (row["id"], run_id),
            ).fetchone()
            if linked is None:
                continue
        candidates.append((row, validation))

    corrected_receipt_count = 0
    removed_document_count = 0
    quarantined_ids: list[str] = []
    repaired_at = utc_now()
    for row, validation in candidates:
        raw_event_id = str(row["id"])
        quarantined_ids.append(raw_event_id)
        provenance = json.loads(row["provenance_json"] or "{}")
        provenance.update(
            {
                "capture_validation_status": "reject",
                "quarantined": True,
                "quarantined_at": repaired_at,
                "quarantine_reasons": list(validation.get("reasons") or []),
            }
        )
        conn.execute(
            "UPDATE raw_events SET provenance_json=? WHERE id=?",
            (json.dumps(provenance, ensure_ascii=False, sort_keys=True), raw_event_id),
        )

        normalized_rows = conn.execute(
            "SELECT id, normalized_json FROM normalized_events WHERE raw_event_id=?",
            (raw_event_id,),
        ).fetchall()
        normalized_ids: list[str] = []
        for normalized_row in normalized_rows:
            normalized_id = str(normalized_row["id"])
            normalized_ids.append(normalized_id)
            try:
                normalized_payload = json.loads(normalized_row["normalized_json"] or "{}")
            except (TypeError, json.JSONDecodeError):
                normalized_payload = {}
            if not isinstance(normalized_payload, dict):
                normalized_payload = {}
            normalized_payload.update(
                {
                    "capture_validation": validation,
                    "quality_status": "rejected_capture",
                    "visibility_status": "quarantined",
                }
            )
            conn.execute(
                "UPDATE normalized_events SET normalized_json=? WHERE id=?",
                (
                    json.dumps(normalized_payload, ensure_ascii=False, sort_keys=True),
                    normalized_id,
                ),
            )
            conn.execute(
                "DELETE FROM signal_events WHERE normalized_event_id=?",
                (normalized_id,),
            )
            conn.execute(
                "DELETE FROM media_assets WHERE owner_type='normalized_event' AND owner_id=?",
                (normalized_id,),
            )

        documents = conn.execute(
            "SELECT id FROM source_documents WHERE raw_event_id=?",
            (raw_event_id,),
        ).fetchall()
        for document in documents:
            document_id = str(document["id"])
            conn.execute("DELETE FROM evidence_spans WHERE document_id=?", (document_id,))
            conn.execute("DELETE FROM document_blocks WHERE document_id=?", (document_id,))
            conn.execute("DELETE FROM document_chunks WHERE document_id=?", (document_id,))
            conn.execute("DELETE FROM source_documents WHERE id=?", (document_id,))
            removed_document_count += 1

        receipt_rows = conn.execute(
            """
            SELECT id, success, raw_json
            FROM source_capture_receipts_v2
            WHERE json_extract(raw_json, '$.raw_event_id')=?
            """
            + (" AND json_extract(raw_json, '$.run_id')=?" if run_id else ""),
            (raw_event_id, run_id) if run_id else (raw_event_id,),
        ).fetchall()
        for receipt in receipt_rows:
            try:
                metadata = json.loads(receipt["raw_json"] or "{}")
            except (TypeError, json.JSONDecodeError):
                metadata = {}
            if not isinstance(metadata, dict):
                metadata = {}
            metadata.update(
                {
                    "fetch_validation": validation,
                    "quality_status": "rejected_capture",
                    "corrected_at": repaired_at,
                }
            )
            cursor = conn.execute(
                """
                UPDATE source_capture_receipts_v2
                SET success=0, error_type='RejectedSourcePageError', raw_json=?
                WHERE id=?
                """,
                (json.dumps(metadata, ensure_ascii=False, sort_keys=True), receipt["id"]),
            )
            if cursor.rowcount and int(receipt["success"] or 0) == 1:
                corrected_receipt_count += 1

        for artifact in conn.execute(
            "SELECT id, raw_json FROM artifacts WHERE raw_event_id=?",
            (raw_event_id,),
        ).fetchall():
            try:
                artifact_payload = json.loads(artifact["raw_json"] or "{}")
            except (TypeError, json.JSONDecodeError):
                artifact_payload = {}
            if not isinstance(artifact_payload, dict):
                artifact_payload = {}
            artifact_payload.update(
                {
                    "capture_validation": validation,
                    "quality_status": "rejected_capture",
                }
            )
            conn.execute(
                "UPDATE artifacts SET raw_json=? WHERE id=?",
                (
                    json.dumps(artifact_payload, ensure_ascii=False, sort_keys=True),
                    artifact["id"],
                ),
            )

    conn.commit()
    successful_after = 0
    for raw_event_id in quarantined_ids:
        successful_after += int(
            conn.execute(
                """
                SELECT COUNT(*)
                FROM source_capture_receipts_v2
                WHERE success=1 AND json_extract(raw_json, '$.raw_event_id')=?
                """
                + (" AND json_extract(raw_json, '$.run_id')=?" if run_id else ""),
                (raw_event_id, run_id) if run_id else (raw_event_id,),
            ).fetchone()[0]
        )
    return {
        "status": "pass" if successful_after == 0 else "fail",
        "run_id": run_id,
        "quarantined_event_count": len(quarantined_ids),
        "corrected_receipt_count": corrected_receipt_count,
        "removed_document_count": removed_document_count,
        "successful_rejected_receipt_count_after": successful_after,
        "raw_event_ids": quarantined_ids,
    }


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
    where_parts = [f"type IN ({','.join('?' for _ in source_types)})", "status IN ('candidate', 'probation', 'active')"]
    params: list[str] = list(source_types)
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
    source_results: list[dict[str, Any]] = []
    run_scope = str(run_id or artifact_dir.name or "source-coverage")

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
            elif source.get("platform") == "stack_exchange" or source.get("collector") == "stack_exchange_api":
                items = _collect_stack_exchange_items(raw, max_results=limit_per_source)
            elif source.get("platform") == "github" and (raw.get("watch_repos") or source_type == "github_discussions"):
                items = _collect_github_release_items(raw, max_results=limit_per_source)
            else:
                items = _collect_page_item(source, raw, artifact_dir=artifact_dir)
        except Exception as exc:  # pragma: no cover - network dependent
            failed_source_count += 1
            failure_method = str(
                raw.get("fetch_method")
                or source.get("collector")
                or source.get("platform")
                or "source_coverage"
            )
            failure_validation = getattr(exc, "validation", None)
            failure_metadata = {
                "schema_version": "source_capture_receipt.v1",
                "collector": "source_coverage",
                "run_id": run_scope,
                "source_id": source["id"],
                "source_type": source_type,
                "source_family": source_family,
                "source_url": str(raw.get("url") or source.get("url") or ""),
                "capture_phase": "source_fetch",
            }
            if isinstance(failure_validation, dict):
                failure_metadata["fetch_validation"] = failure_validation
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
                metadata=failure_metadata,
            )
            count_receipt(failure_outcome, success=False)
            source_results.append(
                {
                    "source_id": source["id"],
                    "status": "error",
                    "error": str(exc),
                    "capture_receipt_count": 1 if failure_outcome == "inserted" else 0,
                    "capture_receipt_outcome": failure_outcome,
                }
            )
            append_jsonl(trace_path, {"event": "source.failed", "source_id": source["id"], "error": str(exc), "at": utc_now()})
            continue

        processed = 0
        source_capture_receipt_count = 0
        source_skipped_capture_receipt_count = 0
        for item in items[:limit_per_source]:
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
                "section": "opportunity_watch" if opportunity else _section_for_source(source_type),
                "priority": "p0" if source.get("tier") == 1 else "p1",
                "commentary_source": _commentary_for_source(source_type),
                "topic_ids": topic_ids,
                "org_ids": [],
                "history": [],
                "published_at": item.get("published_at"),
                "image_path": item.get("image_path"),
                "fingerprint": item.get("url") or item["title"],
            }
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
            }
            _raw_id, normalized_id = insert_raw_normalized_event(
                conn,
                source_id=source["id"],
                url=item.get("url") or "",
                title=item["title"],
                normalized=normalized,
                raw_payload={"source": source, "item": item},
                provenance=provenance,
                canonical_url=item.get("url") or "",
                event_key=item.get("url") or f"{source['id']}:{item['title']}",
            )
            _insert_media_asset(
                conn,
                owner_type="normalized_event",
                owner_id=normalized_id,
                storage_path=item.get("image_path"),
                source_url=item.get("url"),
                caption=item["title"],
                extraction_method=str(item.get("fetch_method") or "source_coverage"),
            )
            record_source_markdown_artifact(
                conn,
                artifact_dir=artifact_dir,
                raw_event_id=_raw_id,
                normalized_event_id=normalized_id,
                title=item["title"],
                source_url=item.get("url") or "",
                summary=str(item.get("summary") or ""),
                body=str(item.get("raw", {}).get("excerpt") or ""),
                raw={
                    "collector": "source_coverage",
                    "fetch_method": item.get("fetch_method"),
                    "source_family": source_family,
                },
            )
            capture_body, capture_representation = _capture_body(item)
            receipt_outcome = _insert_capture_receipt(
                conn,
                source_id=str(source["id"]),
                run_scope=run_scope,
                success=True,
                method=str(item.get("fetch_method") or "source_coverage"),
                content=capture_body,
                status_code=_known_status_code(item.get("status_code")),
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
        source_results.append(
            {
                "source_id": source["id"],
                "status": "pass",
                "items": processed,
                "capture_receipt_count": source_capture_receipt_count,
                "skipped_capture_receipt_count": source_skipped_capture_receipt_count,
            }
        )
        append_jsonl(trace_path, {"event": "source.completed", "source_id": source["id"], "item_count": processed, "at": utc_now()})
    conn.commit()
    result = {
        "status": "partial" if failed_source_count else "pass",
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
        "sources": source_results,
    }
    write_json(artifact_dir / "source-coverage.json", result)
    return result
