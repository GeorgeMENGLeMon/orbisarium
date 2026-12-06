"""Read-only, single-request discovery from the packaged public source catalog."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from importlib.resources import files
from urllib.parse import unquote, urlsplit

from bs4 import BeautifulSoup

from getinfo.workbench.ingest import public_asset_url, published_date


_FIELDS = ("id", "name", "url", "enabled", "kind")
_MAX_BYTES = 4_000_000
_MAX_ITEMS = 25
_ATOM = "{http://www.w3.org/2005/Atom}"
_CREATOR = "{http://purl.org/dc/elements/1.1/}creator"


def _catalog():
    return json.loads(files(__package__).joinpath("public-presets.json").read_text("utf-8"))


def load_presets() -> list[dict]:
    """Return fresh editable settings; loading does not contact any source."""
    return [{field: record[field] for field in _FIELDS} for record in _catalog()]


def _date(raw):
    if not raw:
        return None
    raw = raw.strip()
    if re.fullmatch(r"[1-9][0-9]{3}(?:-(?:0[1-9]|1[0-2]))?", raw):
        return raw
    for fmt in ("%B %Y", "%b %Y"):
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m")
        except ValueError:
            continue
    return published_date(raw)


def _plain(raw):
    if "<" in raw and ">" in raw:
        raw = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
    return " ".join(raw.split())


def _article_url(base, link, paths):
    url = public_asset_url(base, link)
    if not url:
        return None
    target = urlsplit(url)
    # A server may normalize encoded separators, percent signs or dot
    # segments after our prefix test. Do not emit those ambiguous references.
    path = unquote(target.path)
    if (re.search(r"%(?:25|2f|5c)", target.path, re.I) or "\\" in path
            or any(part in {".", ".."} for part in path.split("/"))
            or any(ord(char) < 32 or ord(char) == 127 for char in path)):
        return None
    if any(target.path.startswith(p) and target.path != p
           for p in paths.get(target.hostname, ())):
        return url
    return None


def _feed(payload, base, record):
    # All shipped feeds are UTF-8. Decode before checking declarations so a
    # UTF-16/NUL-encoded DTD cannot slip past the declaration guard.
    xml = payload.decode("utf-8-sig")
    if "\x00" in xml or re.search(r"<!\s*(DOCTYPE|ENTITY)\b", xml, re.I):
        raise ValueError("Unsafe XML declaration")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ValueError("Malformed public feed") from exc
    atom = root.tag == _ATOM + "feed"
    if not atom and (root.tag != "rss" or root.find("channel") is None):
        raise ValueError("Expected an RSS or Atom feed")
    rows = {}
    for item in root.iterfind(_ATOM + "entry" if atom else "./channel/item"):
        if atom:
            link = next((tag.get("href") for tag in item.findall(_ATOM + "link")
                         if tag.get("rel", "alternate") == "alternate"), None)
        else:
            link = item.findtext("link")
        url = _article_url(base, link, record["article_paths"])
        prefix = _ATOM if atom else ""
        title = " ".join((item.findtext(prefix + "title") or "").split())
        if not url or url in rows or not title:
            continue
        authors = [a.text.strip() for a in item.findall(_ATOM + "author/" + _ATOM + "name"
                  if atom else _CREATOR) if a.text and a.text.strip()]
        published = item.findtext(_ATOM + "published" if atom else "pubDate")
        summary = item.find(_ATOM + "summary" if atom else "description")
        excerpt = _plain(" ".join(summary.itertext())) if summary is not None else ""
        rows[url] = dict(url=url, title=title[:500],
                         published_at=None if record.get("announcement_dates") else _date(published),
                         updated_at=_date(item.findtext(_ATOM + "updated")), excerpt=excerpt[:600],
                         author=(", ".join(authors) or item.findtext("author") or "")[:500] or None)
        if len(rows) == _MAX_ITEMS:
            break
    return list(rows.values())


def _developer_blog(payload, base, record):
    soup = BeautifulSoup(payload, "html.parser")
    rows = {}
    for link in soup.select("main a.resource-item[href]"):
        url = _article_url(base, link["href"], record["article_paths"])
        heading = link.select_one("h2, h3, .line-clamp-2")
        title = heading.get_text(" ", strip=True) if heading else ""
        if not url or url in rows or not title:
            continue
        summary = link.find("p")
        stamp = link.find("time", datetime=True)
        rows[url] = dict(url=url, title=title[:500], author=None, updated_at=None,
                         published_at=_date(stamp["datetime"]) if stamp else None,
                         excerpt=summary.get_text(" ", strip=True)[:600] if summary else "")
        if len(rows) == _MAX_ITEMS:
            break
    if not rows:
        raise ValueError("Unrecognized public developer blog index")
    return list(rows.values())


def _changelog(payload, base):
    soup = BeautifulSoup(payload, "html.parser")
    title = soup.select_one("main h1")
    first = soup.select_one('main [class*="ChangelogMarkdown"] p')
    if not title or title.get_text(strip=True) != "Changelog" or not first:
        raise ValueError("Unrecognized public changelog page")
    # The dated notes have no permalinks. The first note is an excerpt, not
    # the publication/modification date of the entire document.
    return [dict(url=base, title="OpenAI API Changelog", published_at=None, updated_at=None,
                 excerpt=first.get_text(" ", strip=True)[:600], author=None)]


def discover(preset: dict, fetch) -> list[dict]:
    """Return at most 25 candidates. Fetch errors propagate; no retries or writes."""
    record = next((r for r in _catalog() if r["id"] == preset.get("id")), None)
    if not record or any(preset.get(k) != record[k] for k in ("url", "kind")):
        raise ValueError("Unknown or modified public discovery endpoint")
    if preset.get("enabled") is not True:
        return []
    url = record["url"]

    def check_endpoint(target):
        if target.rstrip("/") != url.rstrip("/"):
            raise ValueError("Redirect left the configured discovery endpoint")

    response = fetch(url, max_bytes=_MAX_BYTES, deadline_seconds=20, redirect_policy=check_endpoint)
    check_endpoint(response.url)
    if len(response.payload) > _MAX_BYTES:
        raise ValueError("Discovery response too large")
    if record["kind"] in {"rss", "atom"}:
        return _feed(response.payload, response.url, record)
    if record["id"] == "openai-developer" and record["kind"] == "html":
        return _developer_blog(response.payload, response.url, record)
    if record["id"] == "openai-changelog" and record["kind"] == "html":
        return _changelog(response.payload, response.url)
    raise ValueError("Unknown discovery kind")


_ARXIV_ABS = re.compile(
    r"https://arxiv\.org/abs/(?P<paper>(?:[0-9]{4}\.[0-9]{4,5}|[a-z][a-z.-]*/[0-9]{7}))"
    r"(?P<version>v[1-9][0-9]{0,3})?"
)
_DETAIL_BYTES = 256_000


def _arxiv_history(history):
    versions = {}
    for label in history.select("strong, b") if history else ():
        version = re.fullmatch(r"\[v([1-9][0-9]{0,3})\]", label.get_text(strip=True))
        if not version:
            continue
        sibling = label.next_sibling
        stamp = sibling.split("(", 1)[0].strip() if isinstance(sibling, str) else ""
        value = None
        for fmt in ("%a, %d %b %Y %H:%M:%S UTC", "%a, %d %b %Y %H:%M:%S GMT", "%a, %d %b %Y"):
            try:
                dt = datetime.strptime(stamp, fmt)
            except ValueError:
                continue
            value = dt.replace(tzinfo=timezone.utc).isoformat() if "%S" in fmt else dt.date().isoformat()
            break
        # Keep unreadable markers so an older parseable revision cannot be
        # mistaken for the latest. A sole v1 is not a revision.
        versions[int(version[1])] = value
    latest = max(versions, default=0)
    return versions.get(1), versions.get(latest) if latest > 1 else None


def enrich_arxiv(row: dict, fetch) -> dict:
    """Read one official abstract page via the caller's session; never follow format links."""
    url = row.get("url")
    match = _ARXIV_ABS.fullmatch(url) if isinstance(url, str) else None
    if not match:
        raise ValueError("Expected an official arXiv /abs paper URL")

    def same_page(target):
        if target != url:
            raise ValueError("Redirect left the requested arXiv abstract page")

    response = fetch(url, max_bytes=_DETAIL_BYTES, deadline_seconds=12, redirect_policy=same_page)
    same_page(response.url)
    if (len(response.payload) > _DETAIL_BYTES
            or response.content_type.partition(";")[0].strip().lower() != "text/html"):
        raise ValueError("Expected bounded arXiv abstract HTML")
    soup = BeautifulSoup(response.payload, "html.parser")
    paper, version = match.groups()
    identity = soup.select_one('meta[name="citation_arxiv_id"]')
    if identity and identity.get("content") not in {paper, paper + (version or "")}:
        raise ValueError("arXiv page identifies a different paper")
    abstract = soup.select_one("blockquote.abstract")
    if abstract is None:
        raise ValueError("arXiv abstract not found")
    for descriptor in abstract.select(".descriptor"):
        descriptor.decompose()
    text = " ".join(abstract.get_text(" ", strip=True).split())
    if not text:
        raise ValueError("Empty arXiv abstract")
    published, updated = _arxiv_history(soup.select_one(".submission-history"))
    result = dict(row, abstract=text, excerpt=text[:600],
                  published_at=published or row.get("published_at"),
                  updated_at=updated or row.get("updated_at"), pdf_url=None, html_url=None)
    # Match the entire destination, including the paper ID, before exposing a
    # format link. No inferred HTML URL: not every submission offers HTML.
    suffix = re.escape(version) if version else r"(?:v[1-9][0-9]{0,3})?"
    for link in soup.select(".full-text a[href], a.abs-button[href], a.mobile-submission-download[href]"):
        target = public_asset_url(url, link["href"])
        for kind in ("pdf", "html"):
            pattern = rf"https://arxiv\.org/{kind}/{re.escape(paper)}{suffix}"
            if kind == "pdf":
                pattern += r"(?:\.pdf)?"
            if target and re.fullmatch(pattern, target):
                result[kind + "_url"] = target
    return result
