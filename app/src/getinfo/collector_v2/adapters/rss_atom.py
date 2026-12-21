"""Deterministic RSS 2.0 and Atom 1.0 feed parser."""
from __future__ import annotations

import xml.etree.ElementTree as ET

from getinfo.collector_v2.adapters import CollectedEntry, strip_html

ATOM_NS = "{http://www.w3.org/2005/Atom}"
DC_CREATOR = "{http://purl.org/dc/elements/1.1/}creator"
CONTENT_ENCODED = "{http://purl.org/rss/1.0/modules/content/}encoded"


def _child_text(elem: ET.Element, *tags: str) -> str | None:
    for tag in tags:
        found = elem.find(tag)
        if found is not None and found.text and found.text.strip():
            return found.text.strip()
    return None


def parse_rss_or_atom(payload: bytes, *, max_items: int = 10, default_kind: str = "rss") -> list[CollectedEntry]:
    root = ET.fromstring(payload)
    tag = root.tag.lower()
    entries: list[CollectedEntry] = []

    if tag.endswith("feed"):
        for entry in root.findall(f"{ATOM_NS}entry")[:max_items]:
            title = strip_html(_child_text(entry, f"{ATOM_NS}title", "title") or "")
            link = None
            for l_el in entry.findall(f"{ATOM_NS}link"):
                rel = l_el.attrib.get("rel", "alternate")
                href = l_el.attrib.get("href")
                if href and rel in {"alternate", ""}:
                    link = href.strip()
                    break
            if not link:
                first_link = entry.find(f"{ATOM_NS}link")
                if first_link is not None:
                    link = (first_link.attrib.get("href") or first_link.text or "").strip()
            if not link:
                continue
            body_raw = (
                _child_text(entry, f"{ATOM_NS}content", f"{ATOM_NS}summary", "content", "summary")
                or title
            )
            author_el = entry.find(f"{ATOM_NS}author/{ATOM_NS}name")
            author = author_el.text.strip() if (author_el is not None and author_el.text) else None
            published = _child_text(entry, f"{ATOM_NS}published", f"{ATOM_NS}updated", "published", "updated")
            entries.append(
                CollectedEntry(
                    url=link,
                    title=title or link,
                    body=strip_html(body_raw) or title or link,
                    source_kind="atom" if default_kind == "rss" else default_kind,
                    author=author,
                    published_at=published,
                    raw_payload=ET.tostring(entry, encoding="utf-8"),
                    raw_ext="xml",
                    metadata={"feedFormat": "atom"},
                )
            )
        return entries

    # RSS 2.0 / RDF
    channel = root.find("channel")
    items = (channel.findall("item") if channel is not None else root.findall(".//item"))[:max_items]
    for item in items:
        title = strip_html(_child_text(item, "title") or "")
        link = _child_text(item, "link")
        if not link:
            continue
        body_raw = _child_text(item, CONTENT_ENCODED, "description") or title
        author = _child_text(item, DC_CREATOR, "author")
        published = _child_text(item, "pubDate", "{http://purl.org/dc/elements/1.1/}date")
        entries.append(
            CollectedEntry(
                url=link,
                title=title or link,
                body=strip_html(body_raw) or title or link,
                source_kind=default_kind,
                author=author,
                published_at=published,
                raw_payload=ET.tostring(item, encoding="utf-8"),
                raw_ext="xml",
                metadata={"feedFormat": "rss"},
            )
        )
    return entries
