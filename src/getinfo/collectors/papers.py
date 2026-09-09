from __future__ import annotations

import os
import re
import sqlite3
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from getinfo.collectors.common import (
    build_person_entity_lookup,
    candidate_person_entity_id,
    canonicalize_person_name,
    ensure_publication,
    fetch_json,
    fetch_xml,
    insert_event_entity,
    insert_raw_normalized_event,
    record_source_markdown_artifact,
    source_family_from_raw,
    source_raw,
    sync_people_to_entities,
    trim_text,
    upsert_entity,
    upsert_entity_alias,
    upsert_entity_channel,
    upsert_entity_edge,
)
from getinfo.intelligence.topics import infer_topic_ids, refine_topic_ids
from getinfo.utils import append_jsonl, utc_now

ARXIV_API = "https://export.arxiv.org/api/query"
OPENALEX_API = "https://api.openalex.org/works"
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}
RSS_DC_NS = "{http://purl.org/dc/elements/1.1/}"


def _topic_ids_for_paper(text: str) -> list[str]:
    return infer_topic_ids(text, source_type="paper")


def _parse_arxiv_feed(root: ET.Element) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for entry in root.findall("atom:entry", ATOM_NS):
        title = " ".join((entry.findtext("atom:title", default="", namespaces=ATOM_NS) or "").split())
        summary = trim_text(entry.findtext("atom:summary", default="", namespaces=ATOM_NS) or "", 500)
        entry_id = (entry.findtext("atom:id", default="", namespaces=ATOM_NS) or "").strip()
        published = (entry.findtext("atom:published", default="", namespaces=ATOM_NS) or "").strip()
        updated = (entry.findtext("atom:updated", default="", namespaces=ATOM_NS) or "").strip()
        authors = [
            " ".join((author.findtext("atom:name", default="", namespaces=ATOM_NS) or "").split())
            for author in entry.findall("atom:author", ATOM_NS)
        ]
        pdf_url = None
        links: list[str] = []
        for link in entry.findall("atom:link", ATOM_NS):
            href = link.attrib.get("href")
            if href:
                links.append(href)
            if link.attrib.get("title") == "pdf" and href:
                pdf_url = href
        entries.append(
            {
                "id": entry_id,
                "title": title,
                "summary": summary,
                "published_at": published or updated,
                "updated_at": updated,
                "authors": authors,
                "pdf_url": pdf_url,
                "links": links,
            }
        )
    return entries


def _rss_url_for_query(query: str) -> str | None:
    match = re.search(r"cat:([A-Za-z0-9.\-]+)", query)
    if not match:
        return None
    category = match.group(1)
    return f"https://rss.arxiv.org/rss/{category}"


def _openalex_search_term(query: str) -> str:
    category_map = {
        "cs.AI": "artificial intelligence",
        "cs.LG": "machine learning",
        "cs.CL": "natural language processing",
        "cs.CV": "computer vision",
        "cs.RO": "robotics",
        "stat.ML": "statistical machine learning",
    }
    match = re.search(r"cat:([A-Za-z0-9.\-]+)", query)
    if match:
        return category_map.get(match.group(1), match.group(1).replace(".", " "))
    cleaned = re.sub(r"\s+", " ", query.replace("AND", " ").replace("OR", " ")).strip()
    return cleaned or "artificial intelligence"


def _openalex_url(
    query: str,
    *,
    max_results: int,
    api_key: str | None = None,
) -> str:
    params = {
        "search": _openalex_search_term(query),
        "per-page": max_results,
        "sort": "publication_date:desc",
        "mailto": "codex@getinformation.local",
    }
    if api_key:
        params["api_key"] = api_key
    return f"{OPENALEX_API}?{urllib.parse.urlencode(params)}"


def _openalex_abstract(work: dict[str, Any]) -> str:
    index = work.get("abstract_inverted_index")
    if not isinstance(index, dict):
        return ""
    positions: list[tuple[int, str]] = []
    for token, values in index.items():
        if not isinstance(values, list):
            continue
        for position in values:
            if isinstance(position, int):
                positions.append((position, token))
    positions.sort(key=lambda item: item[0])
    if not positions:
        return ""
    return trim_text(" ".join(token for _position, token in positions), 500)


def _parse_openalex(payload: dict[str, Any]) -> list[dict[str, Any]]:
    works = payload.get("results", [])
    if not isinstance(works, list):
        return []
    entries: list[dict[str, Any]] = []
    for work in works:
        if not isinstance(work, dict):
            continue
        title = trim_text(str(work.get("title") or ""), 300)
        if not title:
            continue
        primary_location = work.get("primary_location") if isinstance(work.get("primary_location"), dict) else {}
        source = primary_location.get("source") if isinstance(primary_location.get("source"), dict) else {}
        landing_page = str(primary_location.get("landing_page_url") or work.get("id") or "").strip()
        pdf_url = str(primary_location.get("pdf_url") or "").strip() or None
        authorships = work.get("authorships", [])
        authors: list[str] = []
        if isinstance(authorships, list):
            for authorship in authorships:
                if not isinstance(authorship, dict):
                    continue
                author = authorship.get("author")
                if not isinstance(author, dict):
                    continue
                display_name = canonicalize_person_name(str(author.get("display_name") or ""))
                if display_name:
                    authors.append(display_name)
        entries.append(
            {
                "id": str(work.get("id") or landing_page or title),
                "canonical_url": landing_page or str(work.get("id") or ""),
                "title": title,
                "summary": _openalex_abstract(work) or trim_text(str(work.get("display_name") or title), 500),
                "published_at": str(work.get("publication_date") or work.get("updated_date") or "").strip(),
                "updated_at": str(work.get("updated_date") or work.get("publication_date") or "").strip(),
                "authors": authors,
                "pdf_url": pdf_url,
                "links": [landing_page] if landing_page else [],
                "doi": str(work.get("doi") or "").strip() or None,
                "venue": str(source.get("display_name") or "").strip() or None,
            }
        )
    return entries


def _summary_from_rss_description(description: str) -> str:
    compact = " ".join((description or "").split())
    if "Abstract:" in compact:
        compact = compact.split("Abstract:", 1)[1].strip()
    return trim_text(compact, 500)


def _parse_arxiv_rss(root: ET.Element, *, max_results: int) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    channel = root.find("channel")
    if channel is None:
        return entries
    for item in channel.findall("item")[:max_results]:
        title = trim_text(item.findtext("title", default="") or "", 300)
        link = (item.findtext("link", default="") or "").strip()
        published = (item.findtext("pubDate", default="") or "").strip()
        description = item.findtext("description", default="") or ""
        creator = item.findtext(f"{RSS_DC_NS}creator", default="") or ""
        authors = [canonicalize_person_name(part) for part in creator.split(",") if canonicalize_person_name(part)]
        entries.append(
            {
                "id": link,
                "title": title,
                "summary": _summary_from_rss_description(description),
                "published_at": published,
                "updated_at": published,
                "authors": authors,
                "pdf_url": link.replace("/abs/", "/pdf/") if "/abs/" in link else None,
                "links": [link] if link else [],
            }
        )
    return entries


def _ensure_author_entity(
    conn: sqlite3.Connection,
    *,
    author_name: str,
    publication_url: str,
    lookup: dict[str, str],
) -> tuple[str, bool]:
    canonical_name = canonicalize_person_name(author_name)
    lookup_key = canonical_name.lower()
    known_people_ids = {
        str(row["id"]) for row in conn.execute("SELECT id FROM people").fetchall()
    }
    entity_id = lookup.get(lookup_key)
    if entity_id is None:
        entity_id = candidate_person_entity_id(canonical_name)
        upsert_entity(
            conn,
            entity_id=entity_id,
            entity_type="person",
            display_name=canonical_name,
            canonical_url=None,
            status="candidate",
            priority="p2",
            trust_score=5,
            raw={"discovered_from": publication_url, "author_name": canonical_name},
        )
    upsert_entity_alias(
        conn,
        alias_id=f"alias_{re.sub(r'[^a-zA-Z0-9]+', '_', entity_id + canonical_name).strip('_').lower()}",
        entity_id=entity_id,
        alias=canonical_name,
        alias_type="paper_author_name",
        source_id=None,
    )
    upsert_entity_channel(
        conn,
        channel_id=f"{entity_id}_scholar_name",
        entity_id=entity_id,
        platform="scholar",
        channel_type="author_name",
        url=None,
        handle=canonical_name,
        collector="paper_sources",
        status="candidate" if entity_id not in known_people_ids else "probation",
        raw={"label": canonical_name, "discovered_from": publication_url},
    )
    lookup[lookup_key] = entity_id
    return entity_id, entity_id in known_people_ids


def _paper_feed_query(source: dict[str, Any], raw: dict[str, Any]) -> str | None:
    query = str(raw.get("query") or raw.get("category") or "").strip()
    if query:
        return query
    collector = str(source.get("collector") or raw.get("collector") or "").strip()
    platform = str(source.get("platform") or raw.get("platform") or "").strip()
    source_url = str(raw.get("url") or raw.get("source_url") or "").strip()
    if source_url:
        parsed = urllib.parse.urlparse(source_url)
        search_query = urllib.parse.parse_qs(parsed.query).get("search_query", [])
        if search_query and str(search_query[0]).strip():
            return str(search_query[0]).strip()
        if parsed.hostname and parsed.hostname.lower().endswith("arxiv.org"):
            match = re.match(r"^/(?:abs|pdf)/([^/?#]+?)(?:\.pdf)?$", parsed.path)
            if match:
                arxiv_id = re.sub(r"v\d+$", "", match.group(1), flags=re.IGNORECASE)
                if arxiv_id:
                    return f"id:{arxiv_id}"
    if collector == "arxiv_api":
        return "cat:cs.AI"
    return None


def collect_paper_sources(
    conn: sqlite3.Connection,
    *,
    artifact_dir: Path,
    source_types: tuple[str, ...] = ("paper_index",),
    source_ids: tuple[str, ...] = (),
    default_max_results: int = 5,
    dry_run: bool = False,
) -> dict[str, Any]:
    conn.row_factory = sqlite3.Row
    where_parts = [
        f"type IN ({','.join('?' for _ in source_types)})",
        "status IN ('candidate', 'probation', 'active')",
    ]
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
    eligible_sources: list[tuple[dict[str, Any], dict[str, Any], str]] = []
    skipped_source_ids: list[str] = []
    for row in rows:
        source = dict(row)
        raw = source_raw(conn, source["id"])
        query = _paper_feed_query(source, raw)
        if query is None:
            skipped_source_ids.append(str(source["id"]))
            continue
        eligible_sources.append((source, raw, query))
    trace_path = artifact_dir / "collector-papers.jsonl"
    if dry_run:
        append_jsonl(
            trace_path,
            {
                "event": "collector.dry_run",
                "collector": "paper_sources",
                "source_count": len(eligible_sources),
                "skipped_source_count": len(skipped_source_ids),
                "at": utc_now(),
            },
        )
        return {
            "status": "pass",
            "collector": "paper_sources",
            "source_ids": list(source_ids),
            "source_count": len(eligible_sources),
            "skipped_source_count": len(skipped_source_ids),
            "skipped_source_ids": sorted(skipped_source_ids),
            "event_count": 0,
        }

    sync_people_to_entities(conn)
    person_lookup = build_person_entity_lookup(conn)
    created_events = 0
    publication_count = 0
    source_results: list[dict[str, Any]] = []
    for source, raw, query in eligible_sources:
        max_results = int(raw.get("max_results", default_max_results))
        feed_url = f"{ARXIV_API}?{urllib.parse.urlencode({'search_query': query, 'sortBy': 'lastUpdatedDate', 'sortOrder': 'descending', 'max_results': max_results})}"
        feed_mode = "api"
        try:
            root = fetch_xml(feed_url)
            entries = _parse_arxiv_feed(root)
        except Exception as exc:  # pragma: no cover - network dependent
            rss_url = _rss_url_for_query(query)
            rss_exc: Exception | None = None
            if rss_url:
                try:
                    root = fetch_xml(rss_url)
                    entries = _parse_arxiv_rss(root, max_results=max_results)
                    feed_url = rss_url
                    feed_mode = "rss_fallback"
                    append_jsonl(
                        trace_path,
                        {
                            "event": "source.fallback",
                            "source_id": source["id"],
                            "query": query,
                            "fallback_url": rss_url,
                            "fallback_mode": "rss_fallback",
                            "error": str(exc),
                            "at": utc_now(),
                        },
                    )
                except Exception as fallback_exc:
                    rss_exc = fallback_exc
            if feed_mode == "api":
                openalex_url = _openalex_url(query, max_results=max_results)
                openalex_request_url = _openalex_url(
                    query,
                    max_results=max_results,
                    api_key=os.environ.get("OPENALEX_API_KEY"),
                )
                try:
                    payload = fetch_json(openalex_request_url)
                    entries = _parse_openalex(payload)
                    feed_url = openalex_url
                    feed_mode = "openalex_fallback"
                    append_jsonl(
                        trace_path,
                        {
                            "event": "source.fallback",
                            "source_id": source["id"],
                            "query": query,
                            "fallback_url": openalex_url,
                            "fallback_mode": "openalex_fallback",
                            "error": f"{exc}; rss_fallback={rss_exc}" if rss_exc else str(exc),
                            "at": utc_now(),
                        },
                    )
                except Exception as openalex_exc:
                    source_results.append(
                        {
                            "source_id": source["id"],
                            "status": "error",
                            "error": f"{exc}; rss_fallback={rss_exc}; openalex_fallback={openalex_exc}",
                        }
                    )
                    append_jsonl(
                        trace_path,
                        {
                            "event": "source.failed",
                            "source_id": source["id"],
                            "error": f"{exc}; rss_fallback={rss_exc}; openalex_fallback={openalex_exc}",
                            "at": utc_now(),
                        },
                    )
                    continue
        for entry in entries:
            entry_url = entry.get("canonical_url")
            if not entry_url:
                links = entry.get("links") or []
                entry_url = links[0] if links else entry["id"]
            arxiv_id = str(entry_url).rstrip("/").split("/")[-1]
            publication_id = f"pub_arxiv_{re.sub(r'[^a-zA-Z0-9]+', '_', arxiv_id).strip('_')}"
            topic_text = f"{entry['title']} {entry['summary']}"
            topic_ids = refine_topic_ids(
                [str(topic_id) for topic_id in raw.get("topic_ids") or []],
                topic_text,
                source_type="paper",
            ) if raw.get("topic_ids") else _topic_ids_for_paper(topic_text)
            normalized = {
                "title": entry["title"],
                "summary": entry["summary"],
                "section": "papers",
                "priority": "p0" if source.get("tier") == 1 else "p1",
                "commentary_source": False,
                "topic_ids": topic_ids,
                "org_ids": [],
                "history": [],
                "authors": entry["authors"],
                "published_at": entry["published_at"],
                "fingerprint": entry_url or entry["id"],
            }
            raw_payload = {
                "entry": entry,
                "feed_url": feed_url,
                "query": query,
                "feed_mode": feed_mode,
            }
            provenance = {
                "collector": "paper_sources",
                "feed_url": feed_url,
                "source_id": source["id"],
                "source_family": source_family_from_raw(raw),
                "query": query,
                "feed_mode": feed_mode,
            }
            _raw_id, normalized_id = insert_raw_normalized_event(
                conn,
                source_id=source["id"],
                url=entry_url,
                title=entry["title"],
                normalized=normalized,
                raw_payload=raw_payload,
                provenance=provenance,
                canonical_url=entry_url,
                event_key=entry_url,
            )
            record_source_markdown_artifact(
                conn,
                artifact_dir=artifact_dir,
                raw_event_id=_raw_id,
                normalized_event_id=normalized_id,
                title=entry["title"],
                source_url=entry_url,
                summary=entry["summary"],
                body="\n".join(f"Author: {author}" for author in entry["authors"]),
                raw={
                    "collector": "paper_sources",
                    "feed_mode": feed_mode,
                    "query": query,
                    "source_family": source_family_from_raw(raw),
                },
            )
            ensure_publication(
                conn,
                publication_id=publication_id,
                entity_id=None,
                title=entry["title"],
                canonical_url=entry_url,
                pdf_url=entry["pdf_url"],
                venue=entry.get("venue") or ("OpenAlex" if feed_mode == "openalex_fallback" else "arXiv"),
                published_at=entry["published_at"],
                doi=entry.get("doi"),
                arxiv_id=arxiv_id if "arxiv" in arxiv_id.lower() or arxiv_id[:2].isdigit() else None,
                raw={
                    **entry,
                    "feed_mode": feed_mode,
                    "query": query,
                    "source_id": source["id"],
                },
            )
            upsert_entity(
                conn,
                entity_id=publication_id,
                entity_type="publication",
                display_name=entry["title"],
                canonical_url=entry_url,
                status="candidate",
                priority="p1",
                trust_score=7,
                raw={"arxiv_id": arxiv_id, "authors": entry["authors"], "feed_mode": feed_mode},
            )
            insert_event_entity(conn, event_id=normalized_id, entity_id=publication_id, role="publication", evidence=entry_url)
            for author_order, author_name in enumerate(entry["authors"], start=1):
                entity_id, is_known_person = _ensure_author_entity(
                    conn,
                    author_name=author_name,
                    publication_url=entry_url,
                    lookup=person_lookup,
                )
                insert_event_entity(conn, event_id=normalized_id, entity_id=entity_id, role="author", evidence=entry_url)
                upsert_entity_edge(
                    conn,
                    from_entity_id=entity_id,
                    to_entity_id=publication_id,
                    edge_type="authored",
                    confidence=0.9 if is_known_person else 0.78,
                    evidence_url=entry_url,
                    evidence_event_id=normalized_id,
                    raw={"author_order": author_order, "venue": entry.get("venue") or "arXiv", "feed_mode": feed_mode},
                )
            publication_count += 1
            created_events += 1
        source_results.append({"source_id": source["id"], "status": "pass", "items": len(entries), "query": query, "feed_mode": feed_mode})
        append_jsonl(trace_path, {"event": "source.completed", "source_id": source["id"], "item_count": len(entries), "query": query, "feed_mode": feed_mode, "at": utc_now()})
    conn.commit()
    passed_source_count = sum(
        1 for source_result in source_results if source_result.get("status") == "pass"
    )
    failed_source_count = len(eligible_sources) - passed_source_count
    if passed_source_count == 0:
        status = "failed"
    elif failed_source_count:
        status = "partial"
    else:
        status = "pass"
    return {
        "status": status,
        "collector": "paper_sources",
        "source_ids": list(source_ids),
        "source_count": len(eligible_sources),
        "passed_source_count": passed_source_count,
        "failed_source_count": failed_source_count,
        "skipped_source_count": len(skipped_source_ids),
        "skipped_source_ids": sorted(skipped_source_ids),
        "event_count": created_events,
        "publication_count": publication_count,
        "sources": source_results,
    }
