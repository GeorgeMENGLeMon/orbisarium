from __future__ import annotations

import json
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
    exact_arxiv_id = _exact_arxiv_id(query)
    if exact_arxiv_id:
        return exact_arxiv_id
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


def _normalize_arxiv_id(value: str) -> str | None:
    text = urllib.parse.unquote(str(value or "")).strip()
    if not text:
        return None
    patterns = (
        r"(?i)(?:arxiv\.org/(?:abs|pdf)/|arxiv:|arxiv\.)([0-9]{4}\.[0-9]{4,5})(?:v\d+)?(?:\.pdf)?",
        r"(?i)([0-9]{4}\.[0-9]{4,5})(?:v\d+)?(?:\.pdf)?",
        r"(?i)(?:arxiv\.org/(?:abs|pdf)/|arxiv:)([a-z][a-z.\-]+/\d{7})(?:v\d+)?(?:\.pdf)?",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(1).lower()
    return None


def _exact_arxiv_id(query: str) -> str | None:
    match = re.fullmatch(r"\s*id\s*:\s*(\S+)\s*", str(query or ""), flags=re.IGNORECASE)
    if not match:
        return None
    return _normalize_arxiv_id(match.group(1))


def paper_entry_matches_exact_query(entry: dict[str, Any], query: str) -> bool:
    """Require exact arXiv identity when a source names one paper."""

    exact_arxiv_id = _exact_arxiv_id(query)
    if not exact_arxiv_id:
        return True
    references: list[str] = []
    for key in ("id", "canonical_url", "pdf_url", "doi", "raw_event_url"):
        value = entry.get(key)
        if value:
            references.append(str(value))
    for key in ("links", "external_ids"):
        value = entry.get(key)
        if isinstance(value, dict):
            references.extend(str(item) for item in value.values() if item)
        elif isinstance(value, list):
            references.extend(str(item) for item in value if item)
    return any(_normalize_arxiv_id(reference) == exact_arxiv_id for reference in references)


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
        external_ids = work.get("ids") if isinstance(work.get("ids"), dict) else {}
        links = [landing_page] if landing_page else []
        for value in external_ids.values():
            if value and str(value) not in links:
                links.append(str(value))
        locations = work.get("locations") if isinstance(work.get("locations"), list) else []
        for location in locations:
            if not isinstance(location, dict):
                continue
            for key in ("landing_page_url", "pdf_url"):
                value = str(location.get(key) or "").strip()
                if value and value not in links:
                    links.append(value)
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
                "links": links,
                "external_ids": external_ids,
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
        exact_match_rejected_count = 0
        if _exact_arxiv_id(query):
            matching_entries = [
                entry
                for entry in entries
                if paper_entry_matches_exact_query(entry, query)
            ]
            exact_match_rejected_count = len(entries) - len(matching_entries)
            entries = matching_entries[:1]
            if exact_match_rejected_count:
                append_jsonl(
                    trace_path,
                    {
                        "event": "source.exact_match_rejected",
                        "source_id": source["id"],
                        "query": query,
                        "rejected_count": exact_match_rejected_count,
                        "feed_mode": feed_mode,
                        "at": utc_now(),
                    },
                )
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
                raw={**entry, "feed_mode": feed_mode, "query": query},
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
        source_results.append(
            {
                "source_id": source["id"],
                "status": "pass",
                "items": len(entries),
                "query": query,
                "feed_mode": feed_mode,
                "exact_match_rejected_count": exact_match_rejected_count,
            }
        )
        append_jsonl(trace_path, {"event": "source.completed", "source_id": source["id"], "item_count": len(entries), "query": query, "feed_mode": feed_mode, "at": utc_now()})
    conn.commit()
    return {
        "status": "pass",
        "collector": "paper_sources",
        "source_ids": list(source_ids),
        "source_count": len(eligible_sources),
        "skipped_source_count": len(skipped_source_ids),
        "skipped_source_ids": sorted(skipped_source_ids),
        "event_count": created_events,
        "publication_count": publication_count,
        "sources": source_results,
    }


def quarantine_mismatched_exact_paper_events(
    conn: sqlite3.Connection,
) -> dict[str, Any]:
    """Hide historical exact-paper fallbacks that resolved to another work.

    Raw captures and artifacts remain for audit. Relationships and searchable
    derivatives are removed so the mismatch cannot reappear in profiles,
    reports, evidence search, or publication views.
    """

    conn.row_factory = sqlite3.Row
    candidates: list[tuple[sqlite3.Row, dict[str, Any], str]] = []
    for row in conn.execute(
        """
        SELECT id, source_id, url, provenance_json, raw_json
        FROM raw_events
        ORDER BY id
        """
    ).fetchall():
        try:
            provenance = json.loads(row["provenance_json"] or "{}")
            raw_payload = json.loads(row["raw_json"] or "{}")
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(provenance, dict) or provenance.get("collector") != "paper_sources":
            continue
        if provenance.get("quality_status") == "exact_paper_mismatch":
            continue
        if not isinstance(raw_payload, dict):
            continue
        query = str(provenance.get("query") or raw_payload.get("query") or "")
        if not _exact_arxiv_id(query):
            continue
        entry = raw_payload.get("entry") if isinstance(raw_payload.get("entry"), dict) else {}
        candidate_entry = {**entry, "raw_event_url": str(row["url"] or "")}
        if paper_entry_matches_exact_query(candidate_entry, query):
            continue
        candidates.append((row, provenance, query))

    repaired_at = utc_now()
    removed_binding_count = 0
    removed_document_count = 0
    removed_publication_count = 0
    quarantined_ids: list[str] = []
    for row, provenance, query in candidates:
        raw_event_id = str(row["id"])
        quarantined_ids.append(raw_event_id)
        provenance.update(
            {
                "quarantined": True,
                "quarantined_at": repaired_at,
                "quality_status": "exact_paper_mismatch",
                "quarantine_reasons": ["exact_arxiv_id_not_present_in_result"],
                "expected_arxiv_id": _exact_arxiv_id(query),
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
        normalized_ids = [str(item["id"]) for item in normalized_rows]
        publication_ids: set[str] = set()
        for normalized_row in normalized_rows:
            normalized_id = str(normalized_row["id"])
            publication_ids.update(
                str(binding["entity_id"])
                for binding in conn.execute(
                    "SELECT entity_id FROM event_entities WHERE event_id=? AND role='publication'",
                    (normalized_id,),
                ).fetchall()
            )
            try:
                normalized_payload = json.loads(normalized_row["normalized_json"] or "{}")
            except (TypeError, json.JSONDecodeError):
                normalized_payload = {}
            if not isinstance(normalized_payload, dict):
                normalized_payload = {}
            normalized_payload.update(
                {
                    "quality_status": "exact_paper_mismatch",
                    "visibility_status": "quarantined",
                    "expected_arxiv_id": _exact_arxiv_id(query),
                }
            )
            conn.execute(
                "UPDATE normalized_events SET normalized_json=? WHERE id=?",
                (json.dumps(normalized_payload, ensure_ascii=False, sort_keys=True), normalized_id),
            )
            conn.execute("DELETE FROM signal_events WHERE normalized_event_id=?", (normalized_id,))
            conn.execute(
                "DELETE FROM media_assets WHERE owner_type='normalized_event' AND owner_id=?",
                (normalized_id,),
            )
            conn.execute("DELETE FROM entity_edges WHERE evidence_event_id=?", (normalized_id,))

        for event_id in (raw_event_id, *normalized_ids):
            removed_binding_count += conn.execute(
                "DELETE FROM event_entities WHERE event_id=?",
                (event_id,),
            ).rowcount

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

        for publication_id in publication_ids:
            publication = conn.execute(
                "SELECT raw_json FROM publications WHERE id=?",
                (publication_id,),
            ).fetchone()
            if publication is None:
                continue
            try:
                publication_payload = json.loads(publication["raw_json"] or "{}")
            except (TypeError, json.JSONDecodeError):
                publication_payload = {}
            if isinstance(publication_payload, dict) and str(publication_payload.get("query") or "") == query:
                removed_publication_count += conn.execute(
                    "DELETE FROM publications WHERE id=?",
                    (publication_id,),
                ).rowcount
                conn.execute(
                    "DELETE FROM entity_edges WHERE to_entity_id=? OR from_entity_id=?",
                    (publication_id, publication_id),
                )
                conn.execute(
                    "DELETE FROM entities WHERE id=? AND entity_type='publication'",
                    (publication_id,),
                )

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
                    "quality_status": "exact_paper_mismatch",
                    "expected_arxiv_id": _exact_arxiv_id(query),
                }
            )
            conn.execute(
                "UPDATE artifacts SET raw_json=? WHERE id=?",
                (json.dumps(artifact_payload, ensure_ascii=False, sort_keys=True), artifact["id"]),
            )

    conn.commit()
    return {
        "status": "pass",
        "quarantined_event_count": len(quarantined_ids),
        "removed_binding_count": removed_binding_count,
        "removed_document_count": removed_document_count,
        "removed_publication_count": removed_publication_count,
        "raw_event_ids": quarantined_ids,
    }
