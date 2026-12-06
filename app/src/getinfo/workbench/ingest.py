from __future__ import annotations

import ipaddress
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Literal
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, NavigableString
from markdown_it import MarkdownIt
import yaml

from getinfo.collectors.official_sources import _html_capture_complete, validate_fetched_page
from getinfo.sources.identity import canonicalize_url
from getinfo.workbench.network import fetch


@dataclass
class Article:
    url: str
    title: str
    body: str
    payload: bytes
    content_type: str
    author: str | None = None
    published_at: str | None = None
    source_label: str = "Public web"
    updated_at: str | None = None
    publication_source: str | None = None
    images: list[dict] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    content_kind: str = "article"


@dataclass(frozen=True)
class HtmlQuality:
    status: Literal["FULL_TEXT", "EXCERPT_ONLY", "METADATA_ONLY", "BLOCKED", "FAILED"]
    reason: str
    title: str = ""
    excerpt: str = ""
    article: Article | None = None


def published_date(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.isoformat() if parsed.tzinfo else parsed.date().isoformat()
    except (ValueError, TypeError):
        try:
            return parsedate_to_datetime(str(value)).isoformat()
        except (ValueError, TypeError):
            return None


def public_asset_url(base: str, value: str | None) -> str | None:
    """Store public references without fetching; the fetcher rechecks DNS before access."""
    try:
        target = urljoin(base, str(value or "").strip())
        parsed = urlsplit(target)
        port = parsed.port
    except ValueError:
        return None
    host = (parsed.hostname or "").rstrip(".").casefold()
    if (not value or parsed.scheme not in {"http", "https"} or not host
            or parsed.username or parsed.password or port not in {None, 80, 443}
            or host == "localhost" or host.endswith((".local", ".localhost"))):
        return None
    try:
        if not ipaddress.ip_address(host).is_global:
            return None
    except ValueError:
        pass
    return target.split("#", 1)[0]


def _json_ld_article(soup, url):
    records = []
    identities = {url.split("?", 1)[0].rstrip("/")}
    canonical = soup.find("link", rel="canonical")
    canonical_url = public_asset_url(url, canonical.get("href")) if canonical else None
    if canonical_url and urlsplit(canonical_url).hostname == urlsplit(url).hostname:
        identities.add(canonical_url.split("?", 1)[0].rstrip("/"))
    def visit(value):
        if isinstance(value, list):
            for entry in value:
                visit(entry)
        elif isinstance(value, dict):
            kinds = value.get("@type", [])
            if isinstance(kinds, str):
                kinds = [kinds]
            if isinstance(kinds, list) and any(isinstance(k, str) and k in {
                "Article", "NewsArticle", "BlogPosting", "TechArticle", "ResearchArticle"
            } for k in kinds):
                identity = value.get("mainEntityOfPage") or value.get("url")
                if isinstance(identity, dict):
                    identity = identity.get("@id") or identity.get("url")
                if not identity or str(identity).rstrip("/") in identities:
                    records.append(value)
            if "@graph" in value:
                visit(value["@graph"])
    for tag in soup.select('script[type="application/ld+json"]'):
        try:
            visit(json.loads(tag.get_text()))
        except (ValueError, TypeError):
            continue
    return records[0] if len(records) == 1 else {}


def _image_record(url, target, *, alt="", caption=None, variants=None, method="img"):
    return {"url": target, "alt": alt, "caption": caption, "variants": variants or [],
            "source_url": url, "extraction_method": method,
            "download_status": "not_attempted", "license_status": "private_review_required"}


def classify_html(url: str, payload: bytes, content_type: str, *, status_code: int = 200) -> HtmlQuality:
    """Classify one already-authorized response; never fetch or synthesize missing text."""
    if status_code in {401, 403, 407, 429, 451}:
        return HtmlQuality("BLOCKED", f"HTTP {status_code}")
    if status_code == 206:
        return HtmlQuality("FAILED", "truncated_page (HTTP 206)")
    if not 200 <= status_code < 300:
        return HtmlQuality("FAILED", f"HTTP {status_code}")
    if content_type.partition(";")[0].strip().lower() not in {"text/html", "application/xhtml+xml"}:
        return HtmlQuality("FAILED", "Only public HTML articles are supported")
    if not payload.strip() or len(payload) > 5_000_000:
        return HtmlQuality("FAILED", "Empty or oversized HTML capture")
    parsed = urlsplit(url)
    # Strip tracking parameters without changing relative-link directory semantics.
    url = parsed._replace(query=urlsplit(canonicalize_url(url)).query, fragment="").geturl()
    soup = BeautifulSoup(payload, "html.parser")

    def meta(name):
        tag = soup.find("meta", attrs={"property": name}) or soup.find("meta", attrs={"name": name})
        return str(tag.get("content", "")).strip() if tag else None

    title = meta("og:title") or (soup.title.get_text(" ", strip=True) if soup.title else "")
    structured = _json_ld_article(soup, url)
    title = title or str(structured.get("headline") or "")
    authors = structured.get("author", [])
    authors = authors if isinstance(authors, list) else [authors]
    author = meta("author") or ", ".join(
        str(a.get("name") or "") if isinstance(a, dict) else str(a) for a in authors
    ) or None
    published = meta("article:published_time")
    publication_source = "meta" if published_date(published) else None
    structured_date = published_date(structured.get("datePublished"))
    meta_date = published_date(published)
    if structured_date and (not publication_source or (
            meta_date and len(meta_date) == 10 and len(structured_date) > 10
            and structured_date[:10] == meta_date)):
        published = structured["datePublished"]
        publication_source = "json_ld.datePublished"
    if not published and meta("date"):
        published = meta("date")
        publication_source = "meta.date"
    if not published:
        time = soup.find("time", datetime=True)
        published = time.get("datetime") if time else None
        publication_source = "time.datetime" if published else None
    updated = meta("article:modified_time") or structured.get("dateModified")
    for tag in soup.select("script,style,template,nav,footer,aside,object,svg,"
                           "[hidden],[inert],[aria-hidden=true i],[role=navigation]"):
        tag.decompose()
    for tag in soup.select("[style]"):
        if tag.attrs and re.search(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b",
                                   tag["style"], re.I):
            tag.decompose()
    # Check visible wall notices before removing their forms, buttons or noscript messages.
    visible = soup.get_text(" ", strip=True)
    validation = validate_fetched_page(url, {
        "url": url, "title": title, "body_text": visible, "status_code": status_code,
        "capture_complete": _html_capture_complete(payload.decode("utf-8", errors="replace")),
    })
    if validation["soft_blocked"] or validation["login_wall"]:
        return HtmlQuality("BLOCKED", ", ".join(validation["reasons"]), title)
    if (re.search(r"\b(?:subscribe|sign in|log in) to (?:continue reading|read (?:the )?(?:full|rest))",
                  visible, re.I) or soup.select_one('form input[type=password i]')
            or any(re.search(r"\b(?:sign in|log in) to continue\b", form.get_text(" ", strip=True), re.I)
                   for form in soup.select("form"))):
        return HtmlQuality("BLOCKED", "access_wall", title)
    if validation["status"] != "pass" and validation["reasons"] != ["empty_extracted_text"]:
        return HtmlQuality("FAILED", ", ".join(validation["reasons"]), title)
    for tag in soup.select("form,noscript,button"):
        tag.decompose()
    for header in soup.select("header"):
        if not header.find_parent("article"):
            header.decompose()
    for card in soup.select("article.card"):
        card.decompose()
    if len([a for a in soup.find_all("article") if not a.find_parent("article")]) > 1:
        return HtmlQuality("METADATA_ONLY" if title else "FAILED", "Multiple article entries", title)
    root = soup.find("article") or soup.find("main") or soup.body or soup
    heading = root.find("h1")
    title = title or (heading.get_text(" ", strip=True) if heading else "")
    for div in root.find_all("div"):
        if (not div.find(["div", "section", "p", "li", "pre", "table", "blockquote", "figure",
                          "h1", "h2", "h3", "h4", "h5", "h6"])
                and len(div.get_text(" ", strip=True)) >= 40):
            div.name = "p"
    # Count prose/code before expanding URLs, image alt text and Markdown delimiters.
    chunks = []
    for node in root.find_all(string=True):
        if (type(node) is NavigableString and node.find_parent(["p", "li", "blockquote", "pre", "td"])
                and not node.find_parent("a") and node.strip()):
            chunks.append(node.strip())
    evidence = " ".join(chunks)
    list_only_menu = (not root.find(["p", "pre", "blockquote", "td"])
                      and all(len(item.get_text(" ", strip=True)) < 40 for item in root.find_all("li")))
    anchors = root.find_all("a", href=True)
    linked_chars = sum(len(a.get_text(" ", strip=True)) for a in anchors)
    teaser = any(re.fullmatch(r"(?:read (?:the )?full (?:article|post)|continue reading|read more)[\s.…→]*",
                              a.get_text(" ", strip=True), re.I) for a in anchors)
    if not evidence or list_only_menu or (len(anchors) >= 3 and linked_chars > len(evidence)):
        return HtmlQuality("METADATA_ONLY" if title else "FAILED", "No readable article body", title)
    images, links = [], []
    for tag in root.select("iframe[src], video[src], video source[src], audio[src]"):
        target = public_asset_url(url, tag.get("src"))
        if target:
            links.append(target)
    for tag in root.select("iframe,video,audio"):
        tag.decompose()
    for img in root.select("img"):
        variants = []
        lazy_target = None
        for attr in ("srcset", "data-srcset"):
            variants.extend(filter(None, [public_asset_url(url, part.strip().split(" ")[0])
                                         for part in str(img.get(attr, "")).split(",")]))
        try:
            loading = json.loads(img.get("data-loading", "{}"))
            if isinstance(loading, dict):
                variants.extend(filter(None, [public_asset_url(url, v) for v in loading.values()
                                             if isinstance(v, str)]))
                lazy_target = public_asset_url(url, loading.get("desktop"))
        except ValueError:
            pass
        target = public_asset_url(url, img.get("data-src")) or lazy_target
        if not target and img.get("data-srcset") and variants:
            target = variants[-1]
        target = target or public_asset_url(url, img.get("src"))
        target = target or (variants[-1] if variants else None)
        if not target:
            img.decompose()
            continue
        figure = img.find_parent("figure")
        caption_tag = figure.find("figcaption") if figure else None
        caption = caption_tag.get_text(" ", strip=True) if caption_tag else None
        alt = str(img.get("alt", "")).replace("[", "\\[").replace("]", "\\]")
        if not any(i["url"] == target for i in images):
            images.append(_image_record(url, target, alt=alt, caption=caption,
                                        variants=list(dict.fromkeys(variants))))
        if img.find_parent(["p", "li", "blockquote"]):
            img.replace_with(f"![{alt}]({target})")
        else:
            paragraph = soup.new_tag("p")
            paragraph.string = f"![{alt}]({target})"
            img.replace_with(paragraph)
    cover = public_asset_url(url, meta("og:image") or meta("twitter:image"))
    if cover and not any(i["url"] == cover for i in images):
        images.append(_image_record(url, cover, method="meta.cover"))
    for link in root.find_all("a", href=True):
        target = public_asset_url(url, link["href"])
        text = link.get_text(" ", strip=True)
        if target:
            links.append(target)
        if target and text:
            link.replace_with(f"[{text}]({target})")
    for code in root.find_all("code"):
        if not code.find_parent("pre"):
            value = code.get_text()
            ticks = "`" * (1 + max(map(len, re.findall(r"`+", value)), default=0))
            pad = " " if value.startswith("`") or value.endswith("`") else ""
            code.replace_with(f"{ticks}{pad}{value}{pad}{ticks}")
    parts = []
    for tag in root.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "pre", "blockquote", "figcaption", "table"]):
        if tag.find_parent(["p", "li", "pre", "blockquote", "table", "figcaption"]):
            continue
        text = tag.get_text(" ", strip=True)
        if not text:
            continue
        if tag.name.startswith("h"):
            text = "#" * int(tag.name[1]) + " " + text
        elif tag.name == "li":
            text = "- " + text
        elif tag.name == "blockquote":
            text = "> " + text
        elif tag.name == "pre":
            value = tag.get_text()
            fence = "`" * max(3, 1 + max(map(len, re.findall(r"`+", value)), default=0))
            text = f"{fence}\n{value}\n{fence}"
        elif tag.name == "table":
            rows = [[cell.get_text(" ", strip=True).replace("|", "\\|")
                     for cell in row.find_all(["th", "td"])] for row in tag.find_all("tr")]
            rows = [row for row in rows if row]
            if rows:
                width = max(map(len, rows))
                lines = ["| " + " | ".join(row + [""]*(width-len(row))) + " |" for row in rows]
                lines.insert(1, "| " + " | ".join(["---"]*width) + " |")
                text = "\n".join(lines)
        parts.append(text)
    body = "\n\n".join(parts)
    if not title:
        return HtmlQuality("FAILED", "Article title missing")
    if len(evidence) < 200 or teaser:
        return HtmlQuality("EXCERPT_ONLY", "Partial article body", title, body)
    article = Article(url, title, body, payload, content_type, author, published_date(published),
                   urlsplit(url).hostname or "Public web", published_date(updated),
                   publication_source if published_date(published) else None, images,
                   list(dict.fromkeys(links)))
    return HtmlQuality("FULL_TEXT", "Readable article body", title, article=article)


def extract_article(url: str, payload: bytes, content_type: str) -> Article:
    result = classify_html(url, payload, content_type)
    if result.article is None:
        raise ValueError(f"{result.status}: {result.reason}")
    return result.article


def extract_markdown(url: str, payload: bytes, content_type: str) -> Article:
    text = payload.decode("utf-8", errors="strict").strip()
    frontmatter = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, re.DOTALL)
    metadata = yaml.safe_load(frontmatter.group(1)) if frontmatter else {}
    metadata = metadata if isinstance(metadata, dict) else {}
    if frontmatter:
        text = text[frontmatter.end():].strip()
    tokens = MarkdownIt().parse(text)
    title = next((tokens[i+1].content for i, t in enumerate(tokens[:-1])
                  if t.type == "heading_open" and t.tag == "h1"), "")
    if isinstance(metadata.get("title"), str) and metadata["title"].strip():
        body_has_title = bool(title)
        title = metadata["title"].strip()
        if not body_has_title:
            text = "# " + title + "\n\n" + text
    if not title or len(text) < 200 or text.lower().startswith(("<html", "<!doctype")):
        raise ValueError("No readable Markdown document")
    quality = validate_fetched_page(url, {"url": url, "title": title,
        "body_text": text, "status_code": 200, "capture_complete": True})
    if quality["status"] != "pass":
        raise ValueError(", ".join(quality["reasons"]))
    images, links = [], []
    html_fragments = []
    for token in tokens:
        if token.type == "html_block":
            html_fragments.append(token.content)
        for child in token.children or []:
            if child.type == "image":
                target = public_asset_url(url, child.attrGet("src"))
                if target and not any(i["url"] == target for i in images):
                    images.append(_image_record(url, target, alt=child.content, method="markdown.image"))
            elif child.type == "link_open":
                target = public_asset_url(url, child.attrGet("href"))
                if target:
                    links.append(target)
            elif child.type == "html_inline":
                html_fragments.append(child.content)
    # MDX is retained as source text, never executed; inspect literal asset attributes only.
    for fragment in html_fragments:
        soup = BeautifulSoup(fragment, "html.parser")
        for img in soup.select("img[src]"):
            target = public_asset_url(url, img["src"])
            if target and not any(i["url"] == target for i in images):
                images.append(_image_record(url, target, alt=img.get("alt", ""), method="mdx.img"))
        for link in soup.select("[href]"):
            target = public_asset_url(url, link["href"])
            if target:
                links.append(target)
    return Article(url, title, text, payload, content_type, source_label=urlsplit(url).hostname or "Public web",
                   images=images, links=list(dict.fromkeys(links)), content_kind="developer_documentation")


def capture(url, *, fetcher=None):
    """Strict manual capture. An injected fetcher must enforce the caller's network policy."""
    host = (urlsplit(url).hostname or "").lower()
    if host in ("x.com", "twitter.com", "www.x.com", "www.twitter.com"):
        raise ValueError("X capture is not supported in local dogfood; open the source link")
    response = (fetch if fetcher is None else fetcher)(url)
    if "markdown" in response.content_type and host in {"platform.claude.com", "code.claude.com"}:
        return extract_markdown(response.url, response.payload, response.content_type)
    return extract_article(response.url, response.payload, response.content_type)


def refresh_source(source):
    from getinfo.collectors.official_discovery import CHANNELS, discover_feed, discover_index, is_official_url

    candidates = []
    channel = CHANNELS[source["id"]]
    feed_error = None
    if source["feed"]:
        try:
            response = fetch(source["feed"])
            candidates = discover_feed(response.payload, response.url, channel)
        except Exception as exc:
            feed_error = str(exc)
    if not candidates:
        try:
            response = fetch(source["url"])
        except Exception as exc:
            raise ValueError(
                f"Official page failed: {exc}; feed: {feed_error or 'not configured'}"
            ) from exc
        candidates, _ = discover_index(response.payload, response.url, channel)
    if not candidates:
        raise ValueError("No article links found; source parser needs review")
    for candidate in candidates[:10]:
        url = candidate.url
        try:
            article = capture(url)
            if not is_official_url(article.url, channel):
                raise ValueError("Article redirect left the official source domain")
            if not article.published_at and candidate.date_precision in {"day", "timestamp"}:
                article.published_at = candidate.published_at
                article.publication_source = candidate.publication_source
            yield article
        except Exception as exc:
            yield ValueError(f"{url}: {exc}")
