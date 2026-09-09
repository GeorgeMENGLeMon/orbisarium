from __future__ import annotations

import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any, Iterable

from getinfo.collectors.common import strip_html


ARTICLE_TYPES = {"Article", "BlogPosting", "NewsArticle", "ScholarlyArticle"}
OPPORTUNITY_TYPES = {"Event", "JobPosting"}
ENTRY_TYPES = ARTICLE_TYPES | OPPORTUNITY_TYPES
FEED_CONTENT_TYPES = {
    "application/atom+xml",
    "application/rss+xml",
    "application/rdf+xml",
}
ENTRY_PATH_SEGMENTS = {
    "article",
    "articles",
    "blog",
    "blogs",
    "career",
    "careers",
    "event",
    "events",
    "job",
    "jobs",
    "news",
    "paper",
    "papers",
    "post",
    "posts",
    "publication",
    "publications",
    "research",
    "seminar",
    "seminars",
    "talk",
    "talks",
    "update",
    "updates",
}
NON_ENTRY_PATH_SEGMENTS = {
    "about",
    "account",
    "archive",
    "author",
    "category",
    "contact",
    "cookie",
    "faq",
    "legal",
    "login",
    "privacy",
    "search",
    "sign-in",
    "signin",
    "tag",
    "terms",
}
SEMANTIC_ENTRY_HINTS = {
    "article",
    "card",
    "event",
    "item",
    "job",
    "news",
    "post",
    "publication",
    "research",
    "result",
    "seminar",
    "talk",
}


@dataclass(frozen=True)
class DiscoveredEntry:
    title: str
    url: str
    summary: str = ""
    body: str = ""
    published_at: str = ""
    author: str | None = None
    discovery_method: str = "unknown"
    raw: dict[str, Any] | None = None


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _first_text(node: ET.Element, *names: str) -> str:
    accepted = {name.lower() for name in names}
    for child in node.iter():
        if _local_name(child.tag) in accepted and child.text and child.text.strip():
            return child.text.strip()
    return ""


def _entry_url(node: ET.Element, base_url: str) -> str:
    for child in node.iter():
        if _local_name(child.tag) != "link":
            continue
        href = str(child.attrib.get("href") or "").strip()
        rel = str(child.attrib.get("rel") or "alternate").strip().lower()
        if href and rel in {"", "alternate"}:
            return urllib.parse.urljoin(base_url, href)
        if child.text and child.text.strip():
            return urllib.parse.urljoin(base_url, child.text.strip())
    guid = _first_text(node, "guid", "id")
    return urllib.parse.urljoin(base_url, guid) if guid.startswith(("http://", "https://", "/")) else ""


class _FeedLinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "link":
            return
        values = {key.lower(): str(value or "") for key, value in attrs}
        rels = {part.strip().lower() for part in values.get("rel", "").split()}
        content_type = values.get("type", "").split(";", 1)[0].strip().lower()
        href = values.get("href", "").strip()
        if "alternate" in rels and content_type in FEED_CONTENT_TYPES and href:
            self.links.append(href)


class _JsonLdParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._capture = False
        self._parts: list[str] = []
        self.payloads: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "script":
            return
        values = {key.lower(): str(value or "") for key, value in attrs}
        if values.get("type", "").split(";", 1)[0].strip().lower() == "application/ld+json":
            self._capture = True
            self._parts = []

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self._capture:
            self.payloads.append("".join(self._parts).strip())
            self._capture = False
            self._parts = []

    def handle_data(self, data: str) -> None:
        if self._capture:
            self._parts.append(data)


class _HtmlEntryLinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._stack: list[tuple[str, bool, int | None]] = []
        self._container_sequence = 0
        self._active_anchor: dict[str, Any] | None = None
        self._active_time: dict[str, Any] | None = None
        self.links: list[dict[str, Any]] = []
        self.container_times: dict[int, str] = {}

    def _current_container(self) -> int | None:
        for _tag, _forbidden, container_id in reversed(self._stack):
            if container_id is not None:
                return container_id
        return None

    def _in_forbidden_region(self) -> bool:
        return any(forbidden for _tag, forbidden, _container_id in self._stack)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered_tag = tag.lower()
        values = {key.lower(): str(value or "") for key, value in attrs}
        classes = " ".join((values.get("class", ""), values.get("id", ""))).lower()
        forbidden = lowered_tag in {"nav", "header", "footer"} or self._in_forbidden_region()
        semantic_container = lowered_tag == "article" or any(
            hint in classes for hint in SEMANTIC_ENTRY_HINTS
        )
        container_id: int | None = None
        if semantic_container:
            self._container_sequence += 1
            container_id = self._container_sequence
        self._stack.append((lowered_tag, forbidden, container_id))

        if lowered_tag == "a":
            self._active_anchor = {
                "href": values.get("href", "").strip(),
                "title": values.get("aria-label", "").strip() or values.get("title", "").strip(),
                "parts": [],
                "container_id": self._current_container(),
                "forbidden": forbidden,
            }
        elif lowered_tag == "time":
            self._active_time = {
                "datetime": values.get("datetime", "").strip(),
                "parts": [],
                "container_id": self._current_container(),
            }

    def handle_endtag(self, tag: str) -> None:
        lowered_tag = tag.lower()
        if lowered_tag == "a" and self._active_anchor is not None:
            self.links.append(self._active_anchor)
            self._active_anchor = None
        elif lowered_tag == "time" and self._active_time is not None:
            container_id = self._active_time.get("container_id")
            published_at = str(self._active_time.get("datetime") or "").strip()
            if not published_at:
                published_at = " ".join(self._active_time.get("parts") or []).strip()
            if container_id is not None and published_at:
                self.container_times[int(container_id)] = published_at
            self._active_time = None

        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index][0] == lowered_tag:
                del self._stack[index:]
                break

    def handle_data(self, data: str) -> None:
        text = " ".join(data.split())
        if not text:
            return
        if self._active_anchor is not None:
            self._active_anchor["parts"].append(text)
        if self._active_time is not None:
            self._active_time["parts"].append(text)


def discover_feed_links(html: str, base_url: str) -> list[str]:
    parser = _FeedLinkParser()
    parser.feed(html)
    return list(dict.fromkeys(urllib.parse.urljoin(base_url, href) for href in parser.links))


def _normalized_host(url: str) -> str:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return host.removeprefix("www.")


def _path_segments(url: str) -> tuple[str, ...]:
    return tuple(
        segment.lower()
        for segment in urllib.parse.unquote(urllib.parse.urlsplit(url).path).split("/")
        if segment
    )


def _meaningful_entry_path(url: str) -> bool:
    segments = _path_segments(url)
    if len(segments) < 2 or any(segment in NON_ENTRY_PATH_SEGMENTS for segment in segments):
        return False
    return any(segment in ENTRY_PATH_SEGMENTS for segment in segments[:-1])


def parse_html_entry_links(
    html: str,
    base_url: str,
    *,
    include_patterns: tuple[str, ...] = (),
    exclude_patterns: tuple[str, ...] = (),
    allowed_hosts: tuple[str, ...] = (),
) -> list[DiscoveredEntry]:
    """Discover likely item pages without treating navigation as a publication feed."""

    parser = _HtmlEntryLinkParser()
    parser.feed(html)
    base_host = _normalized_host(base_url)
    trusted_external_hosts = {
        str(host).strip().lower().removeprefix("www.")
        for host in allowed_hosts
        if str(host).strip()
    }
    base_canonical = base_url.rstrip("/")
    entries: list[DiscoveredEntry] = []
    seen_urls: set[str] = set()
    for link in parser.links:
        if link.get("forbidden"):
            continue
        href = str(link.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        url = urllib.parse.urljoin(base_url, href)
        parsed = urllib.parse.urlsplit(url)
        entry_host = _normalized_host(url)
        if parsed.scheme not in {"http", "https"} or (
            entry_host != base_host and entry_host not in trusted_external_hosts
        ):
            continue
        if url.rstrip("/") == base_canonical:
            continue
        if exclude_patterns and any(pattern in url for pattern in exclude_patterns):
            continue
        explicitly_included = bool(include_patterns and any(pattern in url for pattern in include_patterns))
        if include_patterns and not explicitly_included:
            continue
        if not explicitly_included and not _meaningful_entry_path(url):
            continue
        if parsed.path.lower().endswith(
            (".css", ".gif", ".ico", ".jpeg", ".jpg", ".js", ".pdf", ".png", ".svg", ".webp", ".xml")
        ):
            continue
        title = " ".join(link.get("parts") or []).strip() or str(link.get("title") or "").strip()
        if len(title) < 4:
            continue
        canonical = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, parsed.query, ""))
        if canonical in seen_urls:
            continue
        seen_urls.add(canonical)
        container_id = link.get("container_id")
        entries.append(
            DiscoveredEntry(
                title=title,
                url=canonical,
                published_at=(
                    parser.container_times.get(int(container_id), "")
                    if container_id is not None
                    else ""
                ),
                discovery_method="html_entry_link",
                raw={"listing_url": base_url, "href": href},
            )
        )
    return entries


def parse_feed_entries(xml_text: str, base_url: str) -> list[DiscoveredEntry]:
    root = ET.fromstring(xml_text)
    nodes = [node for node in root.iter() if _local_name(node.tag) in {"item", "entry"}]
    entries: list[DiscoveredEntry] = []
    for node in nodes:
        title = strip_html(_first_text(node, "title"))
        url = _entry_url(node, base_url)
        if not title or not url:
            continue
        body = strip_html(_first_text(node, "content", "encoded", "description", "summary"))
        summary = strip_html(_first_text(node, "summary", "description")) or body
        entries.append(
            DiscoveredEntry(
                title=title,
                url=url,
                summary=summary,
                body=body,
                published_at=_first_text(node, "published", "updated", "pubDate", "date"),
                author=_first_text(node, "name", "author", "creator") or None,
                discovery_method="feed",
                raw={"feed_url": base_url},
            )
        )
    return entries


def parse_sitemap_entries(xml_text: str, base_url: str) -> list[DiscoveredEntry]:
    root = ET.fromstring(xml_text)
    entries: list[DiscoveredEntry] = []
    for node in root.iter():
        if _local_name(node.tag) != "url":
            continue
        url = _first_text(node, "loc")
        if not url:
            continue
        absolute = urllib.parse.urljoin(base_url, url)
        slug = urllib.parse.unquote(urllib.parse.urlsplit(absolute).path.rstrip("/").rsplit("/", 1)[-1])
        title = re.sub(r"[-_]+", " ", slug).strip() or absolute
        entries.append(
            DiscoveredEntry(
                title=title,
                url=absolute,
                published_at=_first_text(node, "lastmod"),
                discovery_method="sitemap",
                raw={"sitemap_url": base_url},
            )
        )
    return entries


def parse_sitemap_links(xml_text: str, base_url: str) -> list[str]:
    root = ET.fromstring(xml_text)
    if _local_name(root.tag) != "sitemapindex":
        return []
    links: list[str] = []
    for node in root.iter():
        if _local_name(node.tag) != "sitemap":
            continue
        url = _first_text(node, "loc")
        if url:
            links.append(urllib.parse.urljoin(base_url, url))
    return list(dict.fromkeys(links))


def _jsonld_nodes(payload: Any) -> Iterable[dict[str, Any]]:
    if isinstance(payload, list):
        for item in payload:
            yield from _jsonld_nodes(item)
        return
    if not isinstance(payload, dict):
        return
    graph = payload.get("@graph")
    if isinstance(graph, (dict, list)):
        yield from _jsonld_nodes(graph)
    item_list = payload.get("itemListElement")
    if isinstance(item_list, (dict, list)):
        yield from _jsonld_nodes(item_list)
    item = payload.get("item")
    if isinstance(item, (dict, list)):
        yield from _jsonld_nodes(item)
    yield payload


def _jsonld_author(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, dict):
        name = str(value.get("name") or "").strip()
        return name or None
    if isinstance(value, list):
        names = [name for item in value if (name := _jsonld_author(item))]
        return ", ".join(names) or None
    return None


def parse_jsonld_entries(html: str, base_url: str) -> list[DiscoveredEntry]:
    parser = _JsonLdParser()
    parser.feed(html)
    entries: list[DiscoveredEntry] = []
    seen_urls: set[str] = set()
    for text in parser.payloads:
        try:
            payload = json.loads(text)
        except (TypeError, json.JSONDecodeError):
            continue
        for node in _jsonld_nodes(payload):
            node_type = node.get("@type")
            types = {str(item) for item in node_type} if isinstance(node_type, list) else {str(node_type)}
            entry_types = ENTRY_TYPES.intersection(types)
            if not entry_types:
                continue
            title = str(
                node.get("headline")
                or node.get("title")
                or node.get("name")
                or ""
            ).strip()
            url_value = node.get("url") or node.get("mainEntityOfPage")
            if isinstance(url_value, dict):
                url_value = url_value.get("@id") or url_value.get("url")
            url = urllib.parse.urljoin(base_url, str(url_value or "").strip())
            if not title or not url or url in seen_urls:
                continue
            seen_urls.add(url)
            body = strip_html(
                str(node.get("articleBody") or node.get("description") or "")
            )
            summary = strip_html(str(node.get("description") or "")) or body
            author_value = node.get("author")
            published_at = str(
                node.get("datePublished")
                or node.get("dateModified")
                or ""
            )
            if "JobPosting" in entry_types:
                author_value = author_value or node.get("hiringOrganization")
                published_at = str(
                    node.get("datePosted")
                    or node.get("validThrough")
                    or published_at
                )
            elif "Event" in entry_types:
                author_value = author_value or node.get("organizer")
                published_at = str(
                    node.get("startDate")
                    or node.get("endDate")
                    or published_at
                )
            entries.append(
                DiscoveredEntry(
                    title=title,
                    url=url,
                    summary=summary,
                    body=body,
                    published_at=published_at,
                    author=_jsonld_author(author_value),
                    discovery_method="jsonld",
                    raw=node,
                )
            )
    return entries
