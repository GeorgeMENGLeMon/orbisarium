"""Pure official-source discovery, shared by manual refresh and bounded backfills."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from markdown_it import MarkdownIt
import yaml

from getinfo.sources.identity import canonicalize_url
from getinfo.workbench.ingest import extract_markdown, public_asset_url, published_date


CHANNELS = {
    "src_openai_research": {"name": "OpenAI Research", "entity_id": "org_openai",
        "url": "https://openai.com/research/index/", "feed": "https://openai.com/news/rss.xml",
        "sitemaps": ["https://openai.com/sitemap.xml/"+section+"/"
                     for section in ("research", "publication", "engineering", "release")],
        "paths": {"openai.com": ["/index/"]},
        "categories": {"research", "publication", "engineering", "release"}},
    "src_google_deepmind_blog": {"name": "Google DeepMind Blog", "entity_id": "org_google_deepmind",
        "url": "https://deepmind.google/blog/", "feed": "https://deepmind.google/blog/rss.xml",
        "paths": {"deepmind.google": ["/blog/"], "blog.google": ["/innovation-and-ai/", "/technology/", "/products/", "/products-and-platforms/"],
                  "cloud.google.com": ["/blog/"]}},
    "src_anthropic_research": {"name": "Anthropic Research", "entity_id": "org_anthropic",
        "url": "https://www.anthropic.com/research", "sitemap": "https://www.anthropic.com/sitemap.xml",
        "paths": {"anthropic.com": ["/research/"]}},
    "src_anthropic_engineering": {"name": "Anthropic Engineering", "entity_id": "org_anthropic",
        "url": "https://www.anthropic.com/engineering", "sitemap": "https://www.anthropic.com/sitemap.xml",
        "paths": {"anthropic.com": ["/engineering/"]}},
    "src_claude_articles": {"name": "Claude Articles", "entity_id": "org_anthropic",
        "url": "https://claude.com/resources/articles", "sitemap": "https://claude.com/sitemap.xml",
        "extra_indexes": ["https://claude.dev/"], "sitemaps": ["https://claude.dev/sitemap.xml"],
        "paths": {"claude.com": ["/blog/"], "claude.dev": ["/blog/"]}},
    "src_claude_developer_docs": {"name": "Claude Developer Documentation", "entity_id": "org_anthropic",
        "url": "https://platform.claude.com/llms.txt", "bundle": "https://platform.claude.com/llms-full.txt",
        "content_kind": "developer_documentation", "paths": {"platform.claude.com": ["/docs/en/"]}},
    "src_claude_code_docs": {"name": "Claude Code Documentation", "entity_id": "org_anthropic",
        "url": "https://code.claude.com/docs/llms.txt", "bundle": "https://code.claude.com/docs/llms-full.txt",
        "content_kind": "developer_documentation", "paths": {"code.claude.com": ["/docs/en/"]}},
}


def is_official_url(url: str, channel: dict) -> bool:
    if not public_asset_url(url, url):
        return False
    parsed = urlsplit(url)
    host = (parsed.hostname or "").removeprefix("www.")
    path = parsed.path
    if path.rstrip("/") == "/research/team" or path.startswith("/research/team/"):
        return False
    if re.search(r"/blog/page/\d+/?$", path) or path.endswith("rss.xml"):
        return False
    return any(path.startswith(prefix) and path.rstrip("/") != prefix.rstrip("/")
               for prefix in channel["paths"].get(host, []))


def source_date(value: str | None) -> tuple[str | None, str | None]:
    parsed = published_date(value)
    if parsed:
        return parsed, "day" if len(parsed) == 10 else "timestamp"
    for pattern in ("%b %d, %Y", "%B %d, %Y", "%d %B %Y"):
        try:
            return datetime.strptime(str(value), pattern).date().isoformat(), "day"
        except ValueError:
            pass
    for pattern in ("%B %Y", "%b %Y", "%Y-%m"):
        try:
            return datetime.strptime(str(value), pattern).strftime("%Y-%m"), "month"
        except ValueError:
            pass
    return None, None


@dataclass
class CaptureCandidate:
    url: str
    title: str = ""
    published_at: str | None = None
    date_precision: str | None = None
    publication_source: str | None = None
    updated_at: str | None = None
    content_kind: str = "article"
    discovered_from: list[str] = field(default_factory=list)

    def window_status(self, start: date, end: date) -> str:
        if self.content_kind == "developer_documentation":
            return "current_snapshot"
        if not self.published_at:
            return "needs_article_date"
        if self.date_precision == "month":
            return "outside" if (self.published_at < start.strftime("%Y-%m")
                                  or self.published_at > end.strftime("%Y-%m")) else "needs_article_date"
        parsed = datetime.fromisoformat(self.published_at)
        day = parsed.astimezone(ZoneInfo("Asia/Shanghai")).date() if parsed.tzinfo else parsed.date()
        return "in_window" if start <= day <= end else "outside"


def _xml(payload):
    if b"<!DOCTYPE" in payload.upper() or b"<!ENTITY" in payload.upper():
        raise ValueError("Unsafe XML declarations")
    return ET.fromstring(payload)


def discover_feed(payload: bytes, index_url: str, channel: dict) -> list[CaptureCandidate]:
    root = _xml(payload)
    rows = {}
    atom = "{http://www.w3.org/2005/Atom}"
    for item in root.findall(".//item") + root.findall(atom + "entry"):
        categories = [c.text or c.get("term", "") for c in
                      item.findall("category") + item.findall(atom + "category")]
        if channel.get("categories") and not (set(c.casefold() for c in categories) & channel["categories"]):
            continue
        links = item.findall("link") + item.findall(atom + "link")
        link = next((l for l in links if l.get("rel", "alternate") == "alternate"), None)
        url = public_asset_url(index_url, (link.get("href") or link.text) if link is not None else None)
        if not url or not is_official_url(url, channel):
            continue
        url = canonicalize_url(url)
        title = item.findtext("title") or item.findtext(atom + "title") or ""
        published = item.findtext("pubDate") or item.findtext(atom + "published")
        value, precision = source_date(published)
        rows[url] = CaptureCandidate(url, title, value, precision,
            "feed.pubDate" if value else None, published_date(item.findtext(atom + "updated")),
            discovered_from=[index_url])
    return list(rows.values())


def discover_sitemap(payload: bytes, index_url: str, channel: dict) -> list[CaptureCandidate]:
    root = _xml(payload)
    rows = {}
    for item in root:
        if item.tag.split("}")[-1] != "url":
            continue
        fields = {c.tag.split("}")[-1]: c.text for c in item}
        url = fields.get("loc", "")
        if url and is_official_url(url, channel):
            url = canonicalize_url(url)
            rows[url] = CaptureCandidate(url, updated_at=published_date(fields.get("lastmod")),
                                         discovered_from=[index_url])
    return list(rows.values())


def discover_index(payload: bytes, index_url: str, channel: dict) -> tuple[list[CaptureCandidate], list[str]]:
    soup = BeautifulSoup(payload, "html.parser")
    for tag in soup.select("nav,footer,header"):
        tag.decompose()
    rows, pages = {}, []
    for link in soup.select("a[href]"):
        url = public_asset_url(index_url, link["href"])
        if not url:
            continue
        url = canonicalize_url(url)
        if urlsplit(url).hostname == urlsplit(index_url).hostname and re.search(r"/blog/page/\d+/?$", urlsplit(url).path):
            pages.append(url)
            continue
        if not is_official_url(url, channel):
            continue
        card = link.find_parent("article") or link
        # Resource cards are anchors; an article wrapper may contain the entire index.
        if len(card.select("a[href]")) > 5:
            card = link
        heading = card.find(["h2", "h3", "h4"])
        title = heading.get_text(" ", strip=True) if heading else link.get_text(" ", strip=True)
        time = card.find("time")
        value, precision = source_date(time.get("datetime") or time.get_text(strip=True)) if time else (None, None)
        if value is None:
            match = re.search(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{1,2}, 20\d{2}\b", card.get_text(" ", strip=True))
            value, precision = source_date(match.group()) if match else (None, None)
        if url not in rows or len(title) > len(rows[url].title):
            rows[url] = CaptureCandidate(url, title, value, precision,
                                         "index.visible_date" if value else None,
                                         discovered_from=[index_url])
    return list(rows.values()), list(dict.fromkeys(pages))


def discover_document_index(payload: bytes, index_url: str, channel: dict) -> list[CaptureCandidate]:
    rows = {}
    for token in MarkdownIt().parse(payload.decode("utf-8")):
        children = token.children or []
        for i, child in enumerate(children):
            if child.type != "link_open":
                continue
            url = public_asset_url(index_url, child.attrGet("href"))
            if url and is_official_url(url, channel):
                url = canonicalize_url(url)
                title = children[i+1].content if i+1 < len(children) else ""
                rows[url] = CaptureCandidate(url, title, content_kind="developer_documentation",
                                             discovered_from=[index_url])
    return list(rows.values())


def split_document_bundle(payload: bytes, channel: dict):
    text = payload.decode("utf-8")
    source_boundaries = list(re.finditer(r"(?m)^# ([^\n]+)\nSource: (https://[^\s]+)\s*\n", text))
    yaml_boundaries = list(re.finditer(r"(?m)^---\r?\n(title:.*?)\r?\n---(?:\r?\n|$)", text, re.DOTALL))
    boundaries = source_boundaries or yaml_boundaries
    if not boundaries:
        raise ValueError("Official document bundle has no source-bound page boundaries")
    rows = {}
    for index, match in enumerate(boundaries):
        if source_boundaries:
            url = match.group(2)
        else:
            metadata = yaml.safe_load(match.group(1))
            url = metadata.get("url", "") if isinstance(metadata, dict) else ""
        if not is_official_url(url, channel):
            continue
        end = boundaries[index+1].start() if index+1 < len(boundaries) else len(text)
        page = text[match.start():end].strip().encode()
        article = extract_markdown(url, page, "text/markdown")
        rows[canonicalize_url(url)] = article
    return list(rows.values())
