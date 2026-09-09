from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import urllib.parse
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from getinfo.collectors.common import (
    build_person_entity_lookup,
    ensure_runtime_source,
    fetch_json,
    fetch_xml,
    insert_event_entity,
    insert_raw_normalized_event,
    record_source_markdown_artifact,
    slugify_handle,
    source_raw,
    strip_html,
    sync_people_to_entities,
    trim_text,
    upsert_entity,
    upsert_entity_alias,
    upsert_entity_channel,
    upsert_entity_edge,
)
from getinfo.people_graph.edges import record_edge
from getinfo.runtime.env import load_runtime_env_files
from getinfo.utils import append_jsonl, utc_now


DEFAULT_RSSHUB_BASES = (
    "https://rsshub.app",
    "https://rsshub.rssforever.com",
)
DEFAULT_FX_BASES = (
    "https://api.fxtwitter.com",
    "https://api.fxembed.com",
)
BRAVE_SEARCH_URL = "https://api.search.brave.com/res/v1/web/search"
MIN_INTERACTION_VALUE_SCORE = 35.0
MIN_SUBSTANTIVE_REPLY_SCORE = 35.0
X_RESEARCH_SIGNAL_TERMS = (
    "agent",
    "arxiv",
    "baseline",
    "benchmark",
    "code",
    "dataset",
    "eval",
    "experiment",
    "github",
    "model",
    "paper",
    "repo",
    "research",
    "trace",
)


def _rss_candidates(handle: str, raw: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    if raw.get("rss_url"):
        urls.append(str(raw["rss_url"]))
    for base in raw.get("rsshub_bases", []) or []:
        urls.append(f"{str(base).rstrip('/')}/twitter/user/{handle}")
    for base in DEFAULT_RSSHUB_BASES:
        urls.append(f"{base}/twitter/user/{handle}")
    return list(dict.fromkeys(urls))


def _fx_bases(raw: dict[str, Any]) -> list[str]:
    return list(
        dict.fromkeys([*(raw.get("fx_api_bases", []) or []), *DEFAULT_FX_BASES])
    )


def _parse_feed(root: ET.Element) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        description = strip_html(item.findtext("description") or "")
        published = (item.findtext("pubDate") or item.findtext("published") or "").strip()
        guid = (item.findtext("guid") or link or title).strip()
        items.append(
            {
                "id": guid,
                "title": title,
                "url": link,
                "summary": description,
                "full_text": description,
                "published_at": published,
                "source_mode": "rsshub",
            }
        )
    for entry in root.findall(".//{http://www.w3.org/2005/Atom}entry"):
        title = (entry.findtext("{http://www.w3.org/2005/Atom}title") or "").strip()
        link = ""
        for node in entry.findall("{http://www.w3.org/2005/Atom}link"):
            href = node.attrib.get("href")
            if href:
                link = href
                break
        summary = strip_html(
            entry.findtext("{http://www.w3.org/2005/Atom}summary")
            or entry.findtext("{http://www.w3.org/2005/Atom}content")
            or ""
        )
        published = (
            entry.findtext("{http://www.w3.org/2005/Atom}published")
            or entry.findtext("{http://www.w3.org/2005/Atom}updated")
            or ""
        ).strip()
        guid = (entry.findtext("{http://www.w3.org/2005/Atom}id") or link or title).strip()
        items.append(
            {
                "id": guid,
                "title": title,
                "url": link,
                "summary": summary,
                "full_text": summary,
                "published_at": published,
                "source_mode": "rsshub",
            }
        )
    return items


def _known_handle_map(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute(
        "SELECT entity_id, handle FROM entity_channels WHERE platform = 'x' AND handle IS NOT NULL"
    ).fetchall()
    return {str(row["handle"]).lower(): row["entity_id"] for row in rows}


def _priority_for_source(source: dict[str, Any], person_priority: str | None) -> str:
    if person_priority == "p0" or source.get("tier") == 1:
        return "p0"
    if person_priority == "p1" or source.get("tier") == 2:
        return "p1"
    return "p2"


def _cached_items(conn: sqlite3.Connection, source_id: str, *, limit: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT re.url, re.title, re.fetched_at, ne.normalized_json
        FROM raw_events re
        JOIN normalized_events ne ON ne.raw_event_id = re.id
        WHERE re.source_id = ?
        ORDER BY re.fetched_at DESC
        LIMIT ?
        """,
        (source_id, limit),
    ).fetchall()
    cached: list[dict[str, str]] = []
    for row in rows:
        try:
            normalized = json.loads(row["normalized_json"])
        except Exception:
            normalized = {}
        cached.append(
            {
                "id": row["url"] or row["title"] or row["fetched_at"],
                "title": normalized.get("title") or row["title"] or "Cached X item",
                "url": row["url"] or "",
                "summary": normalized.get("summary") or "",
                "full_text": normalized.get("content_text") or normalized.get("summary") or "",
                "content_complete": bool(normalized.get("content_complete")),
                "published_at": normalized.get("published_at") or row["fetched_at"] or "",
                "source_mode": "local_cache",
            }
        )
    return cached


def _captured_source_urls(conn: sqlite3.Connection, source_id: str) -> set[str]:
    rows = conn.execute(
        "SELECT url FROM raw_events WHERE source_id = ? AND url IS NOT NULL",
        (source_id,),
    ).fetchall()
    return {str(row[0]).strip() for row in rows if str(row[0] or "").strip()}


def _parse_x_status_url(url: str) -> tuple[str | None, str | None]:
    match = re.search(r"x\.com/([^/]+)/status/(\d+)", url)
    if match:
        return match.group(1), match.group(2)
    return None, None


def _fx_candidates(post_url: str, raw: dict[str, Any]) -> list[str]:
    handle, status_id = _parse_x_status_url(post_url)
    candidates: list[str] = []
    for base in _fx_bases(raw):
        normalized_base = str(base).rstrip("/")
        if status_id:
            candidates.append(f"{normalized_base}/status/{status_id}")
        if handle and status_id:
            candidates.append(f"{normalized_base}/{handle}/status/{status_id}")
    return list(dict.fromkeys(candidates))


def _fx_timeline_candidates(handle: str, raw: dict[str, Any], *, count: int) -> list[str]:
    page_size = max(1, min(100, count))
    encoded_handle = urllib.parse.quote(handle, safe="")
    query = urllib.parse.urlencode({"count": page_size, "with_replies": "1"})
    return [
        f"{str(base).rstrip('/')}/2/profile/{encoded_handle}/statuses?{query}"
        for base in _fx_bases(raw)
    ]


def _fx_conversation_candidates(status_id: str, raw: dict[str, Any]) -> list[str]:
    return [
        f"{str(base).rstrip('/')}/2/conversation/{urllib.parse.quote(status_id, safe='')}"
        for base in _fx_bases(raw)
    ]


def _flatten_candidate_text(*values: object) -> str:
    for value in values:
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _reply_count(tweet: dict[str, Any], payload: dict[str, Any]) -> int | None:
    values: list[object] = []
    for container in (tweet, payload):
        values.extend(
            container.get(key)
            for key in ("reply_count", "replies_count", "replyCount", "replies")
        )
        for metrics_key in ("public_metrics", "legacy", "metrics"):
            metrics = container.get(metrics_key)
            if isinstance(metrics, dict):
                values.extend(
                    metrics.get(key)
                    for key in ("reply_count", "replies_count", "replyCount", "replies")
                )
    for value in values:
        if isinstance(value, bool) or value is None:
            continue
        if isinstance(value, (int, float)):
            return max(0, int(value))
        if isinstance(value, list):
            return len(value)
        if isinstance(value, dict):
            for key in ("count", "total", "reply_count", "replies_count"):
                nested = value.get(key)
                if isinstance(nested, (int, float)) and not isinstance(nested, bool):
                    return max(0, int(nested))
    return None


def _interaction_rows(value: object) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if not isinstance(value, dict):
        return []
    for key in ("results", "items", "data", "replies"):
        rows = value.get(key)
        if isinstance(rows, list):
            return [row for row in rows if isinstance(row, dict)]
    return [value] if value else []


def _interaction_value_score(row: dict[str, Any], text: str) -> float:
    engagement = 0.0
    for key in ("likes", "like_count", "favorites", "favorite_count", "retweets", "reposts", "replies"):
        try:
            engagement += max(0.0, float(row.get(key) or 0))
        except (TypeError, ValueError):
            continue
    lowered = text.casefold()
    has_reference = "http://" in lowered or "https://" in lowered
    has_research_signal = any(
        token in lowered
        for token in ("paper", "arxiv", "github", "dataset", "benchmark", "baseline", "trace", "code", "repo")
    )
    score = 20.0 + min(20.0, len(text) / 40.0) + min(20.0, engagement / 5.0)
    if has_reference:
        score += 15.0
    if has_research_signal:
        score += 10.0
    return round(min(100.0, score), 2)


def _parse_fx_interactions(
    payload: dict[str, Any],
    *,
    tweet: dict[str, Any],
    parent_id: str,
) -> list[dict[str, Any]]:
    candidates: list[tuple[str, dict[str, Any]]] = []
    for container in (tweet, payload):
        for key, interaction_type in (
            ("replies", "reply"),
            ("conversation", "reply"),
            ("thread", "reply"),
            ("quotes", "quote"),
            ("quote", "quote"),
            ("quoted_tweet", "quote"),
        ):
            for row in _interaction_rows(container.get(key)):
                nested = row.get("tweet") if isinstance(row.get("tweet"), dict) else row
                candidates.append((interaction_type, nested))

    parsed: list[dict[str, Any]] = []
    seen: set[str] = set()
    for interaction_type, row in candidates:
        external_id = str(row.get("id") or row.get("rest_id") or "").strip()
        if not external_id or external_id == parent_id or external_id in seen:
            continue
        author = row.get("author") if isinstance(row.get("author"), dict) else row.get("user")
        if not isinstance(author, dict):
            author = {}
        author_handle = str(
            author.get("screen_name") or author.get("username") or row.get("author_handle") or ""
        ).strip().lstrip("@").lower()
        author_name = str(author.get("name") or row.get("author_name") or author_handle).strip()
        text = _flatten_candidate_text(
            row.get("text"),
            row.get("content"),
            row.get("description"),
            row.get("note_tweet", {}).get("text") if isinstance(row.get("note_tweet"), dict) else None,
        )
        if not author_handle or not text:
            continue
        canonical_url = str(row.get("url") or row.get("tweetURL") or "").strip()
        if not canonical_url:
            canonical_url = f"https://x.com/{author_handle}/status/{external_id}"
        if not _parse_x_status_url(canonical_url)[1]:
            continue
        seen.add(external_id)
        parsed.append(
            {
                "interaction_type": interaction_type,
                "external_id": external_id,
                "canonical_url": canonical_url,
                "author_name": author_name,
                "author_handle": author_handle,
                "author_url": f"https://x.com/{author_handle}",
                "text": text,
                "published_at": str(row.get("created_at") or row.get("date") or "").strip(),
                "value_score": _interaction_value_score(row, text),
                "raw": row,
            }
        )
    return parsed


def _parse_fx_conversation_payload(
    payload: dict[str, Any],
    *,
    parent_id: str,
) -> list[dict[str, Any]]:
    direct_thread: list[dict[str, Any]] = []
    for row in _interaction_rows(payload.get("thread")):
        replying_to = row.get("replying_to")
        replying_to_status = (
            replying_to.get("status") if isinstance(replying_to, dict) else row.get("replying_to_status")
        )
        if str(replying_to_status or "").strip() == parent_id:
            direct_thread.append(row)
    return _parse_fx_interactions(
        {
            "replies": _interaction_rows(payload.get("replies")),
            "thread": direct_thread,
        },
        tweet={},
        parent_id=parent_id,
    )


def _parse_fx_payload(payload: dict[str, Any], *, fallback_url: str) -> dict[str, Any]:
    tweet = payload.get("tweet") if isinstance(payload.get("tweet"), dict) else payload
    user = tweet.get("author") if isinstance(tweet.get("author"), dict) else payload.get("author")
    user_name = ""
    if isinstance(user, dict):
        user_name = str(user.get("screen_name") or user.get("username") or user.get("name") or "").strip()
    text = _flatten_candidate_text(
        tweet.get("text"),
        tweet.get("content"),
        tweet.get("description"),
        payload.get("text"),
    )
    title = trim_text(
        str(tweet.get("title") or text.split(". ", 1)[0] or user_name or "Resolved X post"),
        220,
    )
    link = str(
        tweet.get("url")
        or payload.get("tweetURL")
        or payload.get("url")
        or fallback_url
    ).strip()
    published = str(
        tweet.get("created_at")
        or tweet.get("date")
        or payload.get("created_at")
        or payload.get("date")
        or ""
    ).strip()
    external_id = str(tweet.get("id") or payload.get("id") or link or title)
    reply_count = _reply_count(tweet, payload)
    return {
        "id": external_id,
        "title": title or "Resolved X post",
        "url": link or fallback_url,
        "summary": text,
        "full_text": text,
        "content_complete": True,
        "published_at": published,
        "source_mode": "fxembed",
        "reply_count": reply_count,
        "interactions": _parse_fx_interactions(
            payload,
            tweet=tweet,
            parent_id=external_id,
        ),
    }


def _parse_fx_timeline_payload(
    payload: dict[str, Any],
    *,
    handle: str,
    limit: int,
) -> list[dict[str, Any]]:
    results = payload.get("results")
    if not isinstance(results, list):
        return []

    def created_timestamp(row: dict[str, Any]) -> float:
        raw_timestamp = row.get("created_timestamp")
        if isinstance(raw_timestamp, (int, float)):
            timestamp = float(raw_timestamp)
            return timestamp / 1000 if timestamp >= 1_000_000_000_000 else timestamp
        try:
            return parsedate_to_datetime(str(row.get("created_at") or "")).timestamp()
        except (TypeError, ValueError, OverflowError):
            return 0.0

    ordered_results = sorted(
        (row for row in results if isinstance(row, dict)),
        key=created_timestamp,
        reverse=True,
    )
    parsed: list[dict[str, Any]] = []
    for row in ordered_results:
        author = row.get("author") if isinstance(row.get("author"), dict) else {}
        author_handle = str(
            author.get("screen_name") or author.get("username") or ""
        ).lstrip("@").lower()
        if author_handle != handle.lstrip("@").lower():
            continue
        status_id = str(row.get("id") or "").strip()
        fallback_url = str(row.get("url") or "").strip()
        if not fallback_url and status_id:
            fallback_url = f"https://x.com/{handle}/status/{status_id}"
        item = _parse_fx_payload({"tweet": row}, fallback_url=fallback_url)
        item["source_mode"] = "fx_timeline"
        item["replying_to"] = row.get("replying_to")
        item["is_reply"] = bool(row.get("replying_to"))
        parsed.append(item)
        if len(parsed) >= limit:
            break
    return parsed


def _looks_like_reply(item: dict[str, Any]) -> bool:
    if item.get("is_reply") or item.get("replying_to"):
        return True
    text = str(item.get("full_text") or item.get("summary") or item.get("title") or "").lstrip()
    return bool(re.match(r"@[A-Za-z0-9_]{1,32}(?:\s|$)", text))


def _x_item_value_score(item: dict[str, Any]) -> float:
    text = str(item.get("full_text") or item.get("summary") or item.get("title") or "").strip()
    lowered = text.casefold()
    score = min(30.0, len(text) / 8.0)
    score += min(30.0, sum(term in lowered for term in X_RESEARCH_SIGNAL_TERMS) * 6.0)
    if "http://" in lowered or "https://" in lowered:
        score += 15.0
    if item.get("article_text") or item.get("is_note_tweet"):
        score += 15.0
    if not _looks_like_reply(item):
        score += 25.0
    return round(min(100.0, score), 2)


def _select_x_items(
    items: list[dict[str, Any]],
    *,
    limit: int,
    captured_urls: set[str],
) -> list[dict[str, Any]]:
    ranked: list[tuple[bool, float, int, dict[str, Any]]] = []
    for index, item in enumerate(items):
        url = str(item.get("url") or item.get("id") or "").strip()
        score = _x_item_value_score(item)
        if _looks_like_reply(item) and score < MIN_SUBSTANTIVE_REPLY_SCORE:
            continue
        ranked.append((url not in captured_urls, score, -index, item))
    pool = ranked or [
        (
            str(item.get("url") or item.get("id") or "").strip() not in captured_urls,
            _x_item_value_score(item),
            -index,
            item,
        )
        for index, item in enumerate(items)
    ]
    pool.sort(key=lambda row: (row[0], row[1], row[2]), reverse=True)
    return [item for _unseen, _score, _index, item in pool[: max(0, limit)]]


def _resolve_known_urls(raw: dict[str, Any]) -> list[str]:
    values = raw.get("known_post_urls") or raw.get("known_urls") or []
    return [str(value) for value in values if str(value).startswith(("https://x.com/", "https://twitter.com/"))]


def _brave_results(raw: dict[str, Any], handle: str) -> list[dict[str, str]]:
    load_runtime_env_files()
    api_key = os.environ.get("BRAVE_SEARCH_API_KEY") or os.environ.get("BRAVE_API_KEY")
    if not api_key:
        return []
    queries = raw.get("brave_queries") or [f'site:x.com/{handle} "{handle}"']
    results: list[dict[str, str]] = []
    for query in queries:
        url = f"{BRAVE_SEARCH_URL}?{urllib.parse.urlencode({'q': str(query), 'count': 5})}"
        payload = fetch_json(url, headers={"Accept": "application/json", "X-Subscription-Token": api_key})
        web = payload.get("web")
        if not isinstance(web, dict):
            continue
        for row in web.get("results", []) or []:
            if not isinstance(row, dict):
                continue
            result_url = str(row.get("url") or "").strip()
            if "x.com/" not in result_url:
                continue
            results.append(
                {
                    "id": result_url,
                    "title": trim_text(str(row.get("title") or "Brave X result"), 220),
                    "url": result_url,
                    "summary": trim_text(str(row.get("description") or ""), 340),
                    "published_at": "",
                    "source_mode": "brave_backfill",
                }
            )
    deduped: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in results:
        if row["url"] in seen:
            continue
        seen.add(row["url"])
        deduped.append(row)
    return deduped


def _candidate_entity_for_handle(conn: sqlite3.Connection, handle: str, *, evidence_url: str) -> str:
    entity_id = f"entity_person_x_{slugify_handle(handle)}"
    upsert_entity(
        conn,
        entity_id=entity_id,
        entity_type="person",
        display_name=f"@{handle}",
        canonical_url=f"https://x.com/{handle}",
        status="candidate",
        priority="p2",
        trust_score=4,
        raw={"discovered_from": "x_sources", "handle": handle},
    )
    upsert_entity_alias(
        conn,
        alias_id=f"alias_x_{slugify_handle(handle)}",
        entity_id=entity_id,
        alias=f"@{handle}",
        alias_type="x_handle",
        source_id=None,
    )
    upsert_entity_channel(
        conn,
        channel_id=f"{entity_id}_x",
        entity_id=entity_id,
        platform="x",
        channel_type="profile",
        url=f"https://x.com/{handle}",
        handle=handle,
        collector="x_sources",
        status="candidate",
        raw={"source": "x_sources", "evidence_url": evidence_url},
    )
    return entity_id


def _persist_source_interactions(
    conn: sqlite3.Connection,
    *,
    parent_normalized_event_id: str,
    source_id: str,
    source_person: str | None,
    interactions: list[dict[str, Any]],
    handle_map: dict[str, str],
) -> tuple[int, int, int]:
    persisted = 0
    candidate_people = 0
    created_edges = 0
    now = utc_now()
    for interaction in interactions:
        handle = str(interaction.get("author_handle") or "").strip().lstrip("@").lower()
        external_id = str(interaction.get("external_id") or "").strip()
        canonical_url = str(interaction.get("canonical_url") or "").strip()
        text = str(interaction.get("text") or "").strip()
        if not handle or not external_id or not canonical_url or not text:
            continue
        if float(interaction.get("value_score") or 0.0) < MIN_INTERACTION_VALUE_SCORE:
            continue
        author_entity_id = handle_map.get(handle)
        if not author_entity_id:
            author_entity_id = _candidate_entity_for_handle(
                conn,
                handle,
                evidence_url=canonical_url,
            )
            handle_map[handle] = author_entity_id
            candidate_people += 1
        interaction_id = "source_interaction_" + hashlib.sha256(
            f"x:{external_id}".encode("utf-8")
        ).hexdigest()[:20]
        provenance = {
            "collector": "x_sources",
            "platform": "x",
            "parent_normalized_event_id": parent_normalized_event_id,
            "source_id": source_id,
            "canonical_url": canonical_url,
        }
        conn.execute(
            """
            INSERT INTO source_interactions (
              id, parent_normalized_event_id, source_id, platform, interaction_type,
              external_id, canonical_url, author_entity_id, author_name, author_handle,
              author_url, text, published_at, value_score, provenance_json, raw_json,
              first_seen_at, last_seen_at
            ) VALUES (?, ?, ?, 'x', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(platform, external_id) DO UPDATE SET
              parent_normalized_event_id=excluded.parent_normalized_event_id,
              source_id=excluded.source_id,
              interaction_type=excluded.interaction_type,
              canonical_url=excluded.canonical_url,
              author_entity_id=excluded.author_entity_id,
              author_name=excluded.author_name,
              author_handle=excluded.author_handle,
              author_url=excluded.author_url,
              text=excluded.text,
              published_at=excluded.published_at,
              value_score=excluded.value_score,
              provenance_json=excluded.provenance_json,
              raw_json=excluded.raw_json,
              last_seen_at=excluded.last_seen_at
            """,
            (
                interaction_id,
                parent_normalized_event_id,
                source_id,
                str(interaction.get("interaction_type") or "reply"),
                external_id,
                canonical_url,
                author_entity_id,
                str(interaction.get("author_name") or handle),
                handle,
                str(interaction.get("author_url") or f"https://x.com/{handle}"),
                text,
                str(interaction.get("published_at") or "") or None,
                float(interaction.get("value_score") or 0.0),
                json.dumps(provenance, ensure_ascii=False, sort_keys=True),
                json.dumps(interaction.get("raw") or interaction, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        insert_event_entity(
            conn,
            event_id=parent_normalized_event_id,
            entity_id=author_entity_id,
            role="reply_author",
            confidence=0.9,
            evidence=canonical_url,
        )
        if source_person and source_person != author_entity_id:
            upsert_entity_edge(
                conn,
                from_entity_id=author_entity_id,
                to_entity_id=source_person,
                edge_type="replies_to",
                confidence=0.82,
                evidence_url=canonical_url,
                evidence_event_id=parent_normalized_event_id,
                raw={"platform": "x", "interaction_type": interaction.get("interaction_type") or "reply"},
            )
            created_edges += 1
        persisted += 1
    return persisted, candidate_people, created_edges


def collect_x_sources(
    conn: sqlite3.Connection,
    *,
    artifact_dir: Path,
    source_types: tuple[str, ...] = ("personal_x", "x_official"),
    source_ids: tuple[str, ...] = (),
    limit_per_source: int = 5,
    dry_run: bool = False,
) -> dict[str, Any]:
    conn.row_factory = sqlite3.Row
    sync_people_to_entities(conn)
    handle_map = _known_handle_map(conn)
    person_lookup = build_person_entity_lookup(conn)
    source_id_filter = ""
    params: list[str] = list(source_types)
    if source_ids:
        source_id_filter = f" AND s.id IN ({','.join('?' for _ in source_ids)})"
        params.extend(source_ids)
    rows = conn.execute(
        f"""
        SELECT s.*, p.priority AS person_priority
        FROM sources s
        LEFT JOIN people p ON p.id = s.parent_person_id
        WHERE s.type IN ({','.join('?' for _ in source_types)})
          AND s.status IN ('candidate', 'probation', 'active')
          {source_id_filter}
        ORDER BY s.tier, s.id
        """,
        params,
    ).fetchall()

    if not rows and not source_ids:
        person_rows = conn.execute(
            """
            SELECT p.id, p.display_name, p.priority, pc.handle
            FROM people p
            JOIN person_channels pc ON pc.parent_person_id = p.id
            WHERE pc.platform = 'x' AND pc.handle IS NOT NULL
            ORDER BY p.priority, p.display_name
            """
        ).fetchall()
        for person in person_rows:
            handle = str(person["handle"])
            source_id = f"src_x_{slugify_handle(handle)}"
            ensure_runtime_source(
                conn,
                source_id=source_id,
                name=f"{person['display_name']} X",
                source_type="personal_x",
                platform="x",
                collector="x_sources",
                status="candidate",
                tier=1 if person["priority"] == "p0" else 2,
                parent_person_id=person["id"],
                raw={"handle": handle, "auto_generated_from_people_registry": True},
            )
        rows = conn.execute(
            f"""
            SELECT s.*, p.priority AS person_priority
            FROM sources s
            LEFT JOIN people p ON p.id = s.parent_person_id
            WHERE s.type IN ({','.join('?' for _ in source_types)})
              AND s.status IN ('candidate', 'probation', 'active')
            ORDER BY s.tier, s.id
            """,
            source_types,
        ).fetchall()

    trace_path = artifact_dir / "collector-x.jsonl"
    created_events = 0
    created_edges = 0
    captured_interactions = 0
    candidate_people = 0
    source_results: list[dict[str, Any]] = []

    if dry_run:
        append_jsonl(trace_path, {"event": "collector.dry_run", "collector": "x_sources", "source_count": len(rows), "at": utc_now()})
        return {
            "status": "pass",
            "collector": "x_sources",
            "source_ids": list(source_ids),
            "source_count": len(rows),
            "event_count": 0,
            "edge_count": 0,
        }

    for row in rows:
        source = dict(row)
        raw = source_raw(conn, source["id"])
        handle = raw.get("handle")
        if not handle:
            source_results.append({"source_id": source["id"], "status": "skipped", "reason": "missing_handle"})
            continue

        items: list[dict[str, Any]] = []
        errors: list[str] = []
        modes: list[str] = []

        captured_urls = _captured_source_urls(conn, source["id"])
        cached = _cached_items(conn, source["id"], limit=limit_per_source)
        for candidate_url in _rss_candidates(str(handle), raw):
            try:
                feed_root = fetch_xml(candidate_url)
                items.extend(_parse_feed(feed_root))
                modes.append("rsshub")
                break
            except Exception as exc:  # pragma: no cover - network dependent
                errors.append(f"rsshub={exc}")

        if len(items) < limit_per_source:
            timeline_fetch_limit = max(limit_per_source * 4, 20)
            for candidate_url in _fx_timeline_candidates(
                str(handle),
                raw,
                count=timeline_fetch_limit,
            ):
                try:
                    timeline_payload = fetch_json(candidate_url)
                    timeline_items = _parse_fx_timeline_payload(
                        timeline_payload,
                        handle=str(handle),
                        limit=timeline_fetch_limit,
                    )
                    if timeline_items:
                        items.extend(timeline_items)
                        modes.append("fx_timeline")
                        break
                except Exception as exc:  # pragma: no cover - network dependent
                    errors.append(f"fx_timeline={exc}")

        if len(items) < limit_per_source:
            for post_url in _resolve_known_urls(raw):
                resolved = None
                for candidate_url in _fx_candidates(post_url, raw):
                    try:
                        payload = fetch_json(candidate_url)
                        resolved = _parse_fx_payload(payload, fallback_url=post_url)
                        break
                    except Exception as exc:  # pragma: no cover - network dependent
                        errors.append(f"fx={exc}")
                if resolved:
                    items.append(resolved)
                    modes.append("fxembed")
                if len(items) >= limit_per_source:
                    break

        if len(items) < limit_per_source:
            try:
                brave_rows = _brave_results(raw, str(handle))
            except Exception as exc:  # pragma: no cover - network dependent
                brave_rows = []
                errors.append(f"brave={exc}")
            if brave_rows:
                items.extend(brave_rows)
                modes.append("brave_backfill")

        if len(items) < limit_per_source and cached:
            items.extend(cached)
            modes.append("local_cache")

        deduped: list[dict[str, Any]] = []
        seen_urls: set[str] = set()
        for item in items:
            url = item.get("url") or item.get("id")
            if url in seen_urls:
                continue
            seen_urls.add(url)
            deduped.append(item)
        items = _select_x_items(
            deduped,
            limit=limit_per_source,
            captured_urls=captured_urls,
        )

        try:
            max_conversation_posts = max(0, min(int(raw.get("max_conversation_posts", 2)), len(items)))
        except (TypeError, ValueError):
            max_conversation_posts = min(2, len(items))
        hydrated_conversations = 0
        for item in items:
            if hydrated_conversations >= max_conversation_posts:
                break
            _item_handle, status_id = _parse_x_status_url(str(item.get("url") or ""))
            reply_count = item.get("reply_count")
            if not status_id or (
                reply_count is not None and int(reply_count) <= 0
            ):
                continue
            if any(
                str(interaction.get("interaction_type") or "") == "reply"
                for interaction in item.get("interactions", [])
                if isinstance(interaction, dict)
            ):
                continue
            for candidate_url in _fx_conversation_candidates(status_id, raw):
                try:
                    conversation_payload = fetch_json(candidate_url)
                    interactions = _parse_fx_conversation_payload(
                        conversation_payload,
                        parent_id=status_id,
                    )
                    item.setdefault("interactions", []).extend(interactions)
                    modes.append("fx_conversation")
                    hydrated_conversations += 1
                    break
                except Exception as exc:  # pragma: no cover - network dependent
                    errors.append(f"fx_conversation={exc}")

        if not items:
            source_results.append(
                {
                    "source_id": source["id"],
                    "status": "error",
                    "error": "; ".join(errors) or "feed_unavailable",
                }
            )
            append_jsonl(
                trace_path,
                {
                    "event": "source.failed",
                    "source_id": source["id"],
                    "error": "; ".join(errors) or "feed_unavailable",
                    "at": utc_now(),
                },
            )
            continue

        priority = _priority_for_source(source, source.get("person_priority"))
        source_person = source.get("parent_person_id")
        for item in items:
            content_text = str(item.get("full_text") or item.get("summary") or "").strip()
            summary = trim_text(content_text, 340)
            normalized = {
                "title": item["title"],
                "summary": summary,
                "section": "x_timeline",
                "priority": priority,
                "commentary_source": True,
                "topic_ids": ["topic_agent_runtime"] if "agent" in f"{item['title']} {summary}".lower() else [],
                "org_ids": [],
                "history": [],
                "published_at": item.get("published_at"),
                "handle": handle,
                "content_text": content_text,
                "text_length": len(content_text),
                "content_complete": bool(item.get("content_complete")),
                "is_reply": bool(item.get("is_reply")),
                "replying_to": item.get("replying_to"),
                "fingerprint": item.get("url") or item["id"],
                "source_mode": item.get("source_mode"),
            }
            raw_payload = {
                "handle": handle,
                "item": item,
                "fallback_chain": modes,
            }
            provenance = {
                "collector": "x_sources",
                "source_url": item.get("url"),
                "source_id": source["id"],
                "source_mode": item.get("source_mode"),
                "fallback_chain": modes,
            }
            _raw_id, normalized_id = insert_raw_normalized_event(
                conn,
                source_id=source["id"],
                url=item.get("url") or "",
                title=item["title"],
                normalized=normalized,
                raw_payload=raw_payload,
                provenance=provenance,
                canonical_url=item.get("url") or "",
                event_key=item.get("url") or item["id"],
            )
            record_source_markdown_artifact(
                conn,
                artifact_dir=artifact_dir,
                raw_event_id=_raw_id,
                normalized_event_id=normalized_id,
                title=item["title"],
                source_url=item.get("url") or f"https://x.com/{handle}",
                summary=content_text,
                body="\n".join(
                    part
                    for part in (
                        f"Handle: @{handle}",
                        f"Source mode: {item.get('source_mode') or 'unknown'}",
                        f"Fallback chain: {', '.join(modes) if modes else 'none'}",
                    )
                    if part
                ),
                raw={
                    "collector": "x_sources",
                    "source_mode": item.get("source_mode"),
                    "fallback_chain": modes,
                    "commentary_source": True,
                },
            )
            interaction_count, interaction_candidates, interaction_edges = _persist_source_interactions(
                conn,
                parent_normalized_event_id=normalized_id,
                source_id=source["id"],
                source_person=source_person,
                interactions=[
                    interaction
                    for interaction in item.get("interactions", [])
                    if isinstance(interaction, dict)
                ],
                handle_map=handle_map,
            )
            captured_interactions += interaction_count
            candidate_people += interaction_candidates
            created_edges += interaction_edges
            if source_person:
                insert_event_entity(
                    conn,
                    event_id=normalized_id,
                    entity_id=source_person,
                    role="source_person",
                    confidence=0.95,
                    evidence=item.get("url"),
                )

            text = f"{item['title']} {summary}"
            mentioned_handles = {match.lower() for match in re.findall(r"@([A-Za-z0-9_]{2,32})", text)}
            for mentioned_handle in mentioned_handles:
                target_entity = handle_map.get(mentioned_handle) or person_lookup.get(mentioned_handle)
                if not target_entity:
                    target_entity = _candidate_entity_for_handle(
                        conn,
                        mentioned_handle,
                        evidence_url=item.get("url") or f"https://x.com/{handle}",
                    )
                    handle_map[mentioned_handle] = target_entity
                    candidate_people += 1
                insert_event_entity(
                    conn,
                    event_id=normalized_id,
                    entity_id=target_entity,
                    role="mentioned_person",
                    confidence=0.72,
                    evidence=item.get("url"),
                )
                if source_person and target_entity != source_person:
                    upsert_entity_edge(
                        conn,
                        from_entity_id=source_person,
                        to_entity_id=target_entity,
                        edge_type="mentions",
                        confidence=0.72,
                        evidence_url=item.get("url"),
                        evidence_event_id=normalized_id,
                        raw={"platform": "x", "source_mode": item.get("source_mode")},
                    )
                    created_edges += 1
                    if source_person.startswith("person_") and target_entity.startswith("person_"):
                        record_edge(
                            conn,
                            from_person_id=source_person,
                            to_person_id=target_entity,
                            edge_type="mentions",
                            confidence=0.72,
                            evidence=item.get("url"),
                        )
                        created_edges += 1
            created_events += 1

        source_results.append(
            {
                "source_id": source["id"],
                "status": "pass",
                "handle": handle,
                "items": len(items),
                "modes": modes,
                "errors": errors,
            }
        )
        append_jsonl(
            trace_path,
            {
                "event": "source.completed",
                "source_id": source["id"],
                "item_count": len(items),
                "modes": modes,
                "errors": errors,
                "at": utc_now(),
            },
        )

    conn.commit()
    passed_source_count = sum(
        1 for source_result in source_results if source_result.get("status") == "pass"
    )
    failed_source_count = len(source_results) - passed_source_count
    if passed_source_count == 0:
        status = "failed"
    elif failed_source_count:
        status = "partial"
    else:
        status = "pass"
    return {
        "status": status,
        "collector": "x_sources",
        "source_count": len(rows),
        "passed_source_count": passed_source_count,
        "failed_source_count": failed_source_count,
        "event_count": created_events,
        "interaction_count": captured_interactions,
        "edge_count": created_edges,
        "candidate_people": candidate_people,
        "sources": source_results,
    }
