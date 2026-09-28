from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from getinfo.collectors.official_sources import _html_capture_complete, validate_fetched_page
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


def published_date(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.isoformat() if parsed.tzinfo else parsed.date().isoformat()
    except (ValueError, TypeError):
        return None


def extract_article(url: str, payload: bytes, content_type: str) -> Article:
    if "html" not in content_type.lower():
        raise ValueError(
            "Only public HTML articles are supported; PDF/audio/video require separate capture"
        )
    soup = BeautifulSoup(payload, "html.parser")

    def meta(name):
        tag = soup.find("meta", attrs={"property": name}) or soup.find("meta", attrs={"name": name})
        return str(tag.get("content", "")).strip() if tag else None

    title = meta("og:title") or (soup.title.get_text(" ", strip=True) if soup.title else "")
    author, published = meta("author"), meta("article:published_time") or meta("date")
    if not published:
        time = soup.find("time", datetime=True)
        published = time.get("datetime") if time else None
    for tag in soup.select(
        "script,style,noscript,template,nav,footer,header,form,iframe,object,svg,button"
    ):
        tag.decompose()
    root = soup.find("article") or soup.find("main") or soup.body or soup
    for link in root.find_all("a", href=True):
        target = urljoin(url, link["href"])
        text = link.get_text(" ", strip=True)
        if urlsplit(target).scheme in ("http", "https") and text:
            link.replace_with(f"[{text}]({target})")
    parts = []
    for tag in root.find_all(["h1", "h2", "h3", "h4", "p", "li", "pre", "blockquote"]):
        if tag.find_parent(["p", "li", "pre", "blockquote"]):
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
            text = "```\n" + tag.get_text() + "\n```"
        parts.append(text)
    body = "\n\n".join(parts)
    page = {
        "url": url,
        "title": title,
        "body_text": body,
        "status_code": 200,
        "capture_complete": _html_capture_complete(payload.decode("utf-8", errors="replace")),
    }
    validation = validate_fetched_page(url, page)
    if validation["status"] != "pass":
        raise ValueError(", ".join(validation["reasons"]))
    if len(body) < 200:
        raise ValueError("No readable article body (empty or shell page)")
    if not title:
        raise ValueError("Article title missing")
    return Article(
        url,
        title,
        body,
        payload,
        content_type,
        author,
        published_date(published),
        urlsplit(url).hostname or "Public web",
    )


def capture(url):
    host = (urlsplit(url).hostname or "").lower()
    if host in ("x.com", "twitter.com", "www.x.com", "www.twitter.com"):
        raise ValueError("X capture is not supported in local dogfood; open the source link")
    response = fetch(url)
    return extract_article(response.url, response.payload, response.content_type)


def refresh_source(source):
    urls = []
    feed_error = None
    if source["feed"]:
        try:
            response = fetch(source["feed"])
            if b"<!DOCTYPE" in response.payload.upper() or b"<!ENTITY" in response.payload.upper():
                raise ValueError("Unsafe or non-feed XML")
            root = ET.fromstring(response.payload)
            for item in root.findall(".//item") + root.findall(
                "{http://www.w3.org/2005/Atom}entry"
            ):
                if source["id"] == "src_openai_research":
                    categories = [c.text or "" for c in item.findall("category")]
                    if categories and not any("research" in c.lower() for c in categories):
                        continue
                link = item.find("link")
                if link is None:
                    link = item.find("{http://www.w3.org/2005/Atom}link")
                if link is not None:
                    urls.append(link.get("href") or link.text or "")
        except Exception as exc:
            feed_error = str(exc)
    if not urls:
        try:
            response = fetch(source["url"])
        except Exception as exc:
            raise ValueError(
                f"Official page failed: {exc}; feed: {feed_error or 'not configured'}"
            ) from exc
        soup = BeautifulSoup(response.payload, "html.parser")
        prefix = {
            "src_openai_research": "/index/",
            "src_anthropic_research": "/research/",
            "src_google_deepmind_blog": "/blog/",
        }[source["id"]]
        for a in soup.select("a[href]"):
            url = urljoin(response.url, a["href"])
            path = urlsplit(url).path
            if path.startswith(prefix) and path.rstrip("/") != prefix.rstrip("/"):
                urls.append(url)
    unique = list(dict.fromkeys(u.split("#")[0] for u in urls if u))[:10]
    if not unique:
        raise ValueError("No article links found; source parser needs review")
    for url in unique:
        if (urlsplit(url).hostname or "").removeprefix("www.") != (
            urlsplit(source["url"]).hostname or ""
        ).removeprefix("www."):
            yield ValueError("Feed link left the official source domain")
            continue
        try:
            article = capture(url)
            if (urlsplit(article.url).hostname or "").removeprefix("www.") != (
                urlsplit(source["url"]).hostname or ""
            ).removeprefix("www."):
                raise ValueError("Article redirect left the official source domain")
            yield article
        except Exception as exc:
            yield ValueError(f"{url}: {exc}")
