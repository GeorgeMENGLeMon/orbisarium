"""arXiv Atom/RSS adapter with explicit v1/v2 version tracking."""
from __future__ import annotations

import xml.etree.ElementTree as ET

from getinfo.collector_v2.adapters import CollectedEntry, strip_html
from getinfo.collector_v2.adapters.rss_atom import ATOM_NS, parse_rss_or_atom
from getinfo.collector_v2.normalize import extract_arxiv_version

ARXIV_NS = "{http://arxiv.org/schemas/atom}"


def parse_arxiv_feed(payload: bytes, *, max_items: int = 10) -> list[CollectedEntry]:
    """Parse arXiv API Atom feed or arXiv category RSS feed, preserving arXiv ID & version metadata."""
    root = ET.fromstring(payload)
    if root.tag.lower().endswith("feed"):
        entries: list[CollectedEntry] = []
        for entry in root.findall(f"{ATOM_NS}entry")[:max_items]:
            id_text = (entry.findtext(f"{ATOM_NS}id") or "").strip()
            link = id_text
            for l_el in entry.findall(f"{ATOM_NS}link"):
                if l_el.attrib.get("rel", "alternate") == "alternate" and l_el.attrib.get("href"):
                    link = l_el.attrib["href"].strip()
                    break
            if not link:
                continue
            arxiv_id, arxiv_ver = extract_arxiv_version(id_text or link)
            title = strip_html(entry.findtext(f"{ATOM_NS}title") or link)
            summary = strip_html(entry.findtext(f"{ATOM_NS}summary") or "")
            authors = [
                a.text.strip()
                for a in entry.findall(f"{ATOM_NS}author/{ATOM_NS}name")
                if a.text and a.text.strip()
            ]
            published = (entry.findtext(f"{ATOM_NS}published") or entry.findtext(f"{ATOM_NS}updated") or "").strip() or None
            updated = (entry.findtext(f"{ATOM_NS}updated") or "").strip() or None
            comment = strip_html(entry.findtext(f"{ARXIV_NS}comment") or "") or None
            categories = [
                c.attrib.get("term")
                for c in entry.findall(f"{ATOM_NS}category")
                if c.attrib.get("term")
            ]
            body_parts = [summary] if summary else [title]
            if comment:
                body_parts.append(f"Author comment: {comment}")
            entries.append(
                CollectedEntry(
                    url=link,
                    title=title,
                    body="\n\n".join(body_parts),
                    source_kind="arxiv",
                    author=", ".join(authors) if authors else None,
                    published_at=published,
                    raw_payload=ET.tostring(entry, encoding="utf-8"),
                    raw_ext="xml",
                    metadata={
                        "arxivId": arxiv_id,
                        "arxivVersion": arxiv_ver,
                        "updatedAt": updated,
                        "categories": categories,
                        "comment": comment,
                    },
                )
            )
        return entries

    # Fallback: arXiv RSS category feed
    raw_entries = parse_rss_or_atom(payload, max_items=max_items, default_kind="arxiv")
    enriched: list[CollectedEntry] = []
    for item in raw_entries:
        arxiv_id, arxiv_ver = extract_arxiv_version(item.url)
        enriched.append(
            CollectedEntry(
                url=item.url,
                title=item.title,
                body=item.body,
                source_kind="arxiv",
                author=item.author,
                published_at=item.published_at,
                raw_payload=item.raw_payload,
                raw_ext="xml",
                metadata={**item.metadata, "arxivId": arxiv_id, "arxivVersion": arxiv_ver},
            )
        )
    return enriched
