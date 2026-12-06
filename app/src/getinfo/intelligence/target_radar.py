from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from getinfo.collectors.common import ensure_runtime_source, sync_people_to_entities
from getinfo.collectors.papers import paper_entry_matches_exact_query
from getinfo.sources.models import IdentityEvidence, ProfileChannel, SourceCandidate
from getinfo.sources.registry import SourceUniverseService
from getinfo.storage.sync_registry import sync_people, sync_sources
from getinfo.utils import load_data, utc_now


PERSON_CHANNEL_MATRIX = (
    "homepage",
    "research",
    "blog",
    "x",
    "google_scholar",
    "openalex",
    "arxiv",
    "github",
    "talks",
    "careers",
    "events",
)

LAB_CHANNEL_MATRIX = (
    "website",
    "research",
    "blog",
    "x",
    "openalex",
    "arxiv",
    "github",
    "talks",
    "careers",
    "events",
)

P0_LAB_FAMILIES = frozenset(
    {
        "lab_radar_frontier_core",
        "lab_radar_emerging_core",
        "lab_radar_academic_public",
    }
)

OFFICIAL_ACTIVITY_ROLES = frozenset(
    {
        "author",
        "owner",
        "publisher",
        "official_source",
        "official_channel",
        "member",
    }
)

MENTION_ACTIVITY_ROLES = frozenset(
    {
        "external_mention",
        "mention",
        "commentary",
        "reply",
        "quote",
        "cites",
    }
)

TARGET_BUCKET_LABELS = {
    "person": "person",
    "lab_radar_frontier_core": "frontier_lab",
    "lab_radar_emerging_core": "emerging_lab",
    "lab_radar_academic_public": "academic_public_lab",
}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _loads(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    try:
        return json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return default


def _lab_id(source_id: str) -> str:
    stem = source_id.removeprefix("src_")
    return f"lab_{stem}"


def _source_slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")


def _p0_lab_seeds(config: dict[str, Any]) -> Iterable[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]:
    for domain in config.get("domains", []):
        if not isinstance(domain, dict):
            continue
        for family in domain.get("families", []):
            if not isinstance(family, dict) or family.get("id") not in P0_LAB_FAMILIES:
                continue
            for seed in family.get("seed_sources", []):
                if isinstance(seed, dict) and seed.get("id"):
                    yield domain, family, seed


def sync_target_radar_registry(
    connection: sqlite3.Connection,
    *,
    repo_root: str | Path,
) -> dict[str, Any]:
    root = Path(repo_root).expanduser().resolve()
    connection.row_factory = sqlite3.Row

    sync_sources(connection, root / "config" / "sources-registry.yaml")
    person_count = sync_people(connection, root / "config" / "people-registry.yaml")
    sync_people_to_entities(connection)

    service = SourceUniverseService(
        connection,
        dialect="sqlite",
        object_root=root / "data" / "objects",
    )
    source_receipt = service.seed_from_config(
        root / "config" / "source-universe-v2.yaml",
        repo_root=root,
    )

    people = connection.execute(
        "SELECT id, display_name, priority, raw_json FROM people ORDER BY id"
    ).fetchall()
    missing_person_x_ids: list[str] = []
    for person in people:
        raw = _loads(person["raw_json"], {})
        handles = raw.get("handles", {}) if isinstance(raw, dict) else {}
        handle = str(handles.get("x") or "").lstrip("@") if isinstance(handles, dict) else ""
        if not handle:
            missing_person_x_ids.append(str(person["id"]))
            continue
        existing = connection.execute(
            """
            SELECT id FROM sources
            WHERE parent_person_id=? AND type IN ('personal_x', 'x_official')
            ORDER BY tier, id LIMIT 1
            """,
            (person["id"],),
        ).fetchone()
        source_id = str(existing["id"]) if existing is not None else f"src_x_{_source_slug(handle)}"
        ensure_runtime_source(
            connection,
            source_id=source_id,
            name=f"{person['display_name']} X",
            source_type="personal_x",
            platform="x",
            collector="x_sources",
            status="probation",
            tier=1 if str(person["priority"] or "") == "p0" else 2,
            parent_person_id=str(person["id"]),
            raw={
                "handle": handle,
                "url": f"https://x.com/{handle}",
                "target_radar": True,
            },
        )
        if service.registry.get_optional(source_id) is None:
            service.admit(
                SourceCandidate(
                    id=source_id,
                    display_name=f"{person['display_name']} X",
                    source_type="personal_x",
                    canonical_url=f"https://x.com/{handle}",
                    identity_evidence=(
                        IdentityEvidence(
                            id=f"target_radar_people_registry:{person['id']}",
                            evidence_type="self_claimed_social_bio",
                            source_url=f"https://x.com/{handle}",
                            claim="Tracked X handle from the governed people registry.",
                            confidence=0.55,
                            verified=False,
                            independent=False,
                        ),
                    ),
                    parent_entity_id=str(person["id"]),
                    privacy_scope="public",
                    raw={"target_radar": True, "handle": handle},
                )
            )

    universe = load_data(root / "config" / "source-universe.yaml")
    lab_count = 0
    now = utc_now()
    for domain, family, seed in _p0_lab_seeds(universe):
        source_id = str(seed["id"])
        governed_source = service.registry.get(source_id)
        capture_source_id = governed_source.id
        entity_id = _lab_id(source_id)
        display_name = str(seed.get("name") or source_id)
        canonical_url = str(seed.get("url") or "")
        tier = str(seed.get("governance", {}).get("lab_tier") or "p0")
        raw = {
            "target_radar": True,
            "source_id": source_id,
            "capture_source_id": capture_source_id,
            "family_id": family.get("id"),
            "lab_tier": tier,
            "tracking_status": "active",
            "governance": seed.get("governance", {}),
        }
        if capture_source_id != source_id:
            connection.execute(
                "UPDATE sources SET status='alias' WHERE id=?",
                (source_id,),
            )
        ensure_runtime_source(
            connection,
            source_id=capture_source_id,
            name=display_name,
            source_type=str(seed.get("type") or "official_lab_research"),
            platform=str(seed.get("platform") or "web"),
            collector="source_coverage",
            status="active",
            tier=int(seed.get("tier") or 2),
            raw={
                **seed,
                "url": canonical_url,
                "source_family": family.get("id"),
                "target_radar": True,
            },
        )
        connection.execute(
            """
            INSERT INTO entities
              (id, entity_type, display_name, canonical_url, status, priority,
               trust_score, raw_json, created_at, updated_at)
            VALUES (?, 'lab', ?, ?, 'active', 'p0', ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              display_name=excluded.display_name,
              canonical_url=excluded.canonical_url,
              status=excluded.status,
              priority=excluded.priority,
              trust_score=excluded.trust_score,
              raw_json=excluded.raw_json,
              updated_at=excluded.updated_at
            """,
            (entity_id, display_name, canonical_url, 90 if seed.get("tier") == 1 else 80, _json(raw), now, now),
        )
        connection.execute(
            """
            INSERT INTO labs
              (id, entity_id, parent_org_entity_id, name, website_url,
               research_areas_json, raw_json)
            VALUES (?, ?, NULL, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              entity_id=excluded.entity_id,
              name=excluded.name,
              website_url=excluded.website_url,
              research_areas_json=excluded.research_areas_json,
              raw_json=excluded.raw_json
            """,
            (
                entity_id,
                entity_id,
                display_name,
                canonical_url,
                _json(domain.get("topic_ids", [])),
                _json(raw),
            ),
        )
        service.profiles.register_entity(
            entity_id=entity_id,
            entity_type="lab",
            display_name=display_name,
            canonical_url=canonical_url,
            why_tracked=str(domain.get("rationale") or family.get("title") or "P0 Lab Radar target."),
            research_topics=tuple(str(item) for item in domain.get("topic_ids", [])),
            unresolved_gaps=("Expand the official source matrix and verify capture freshness.",),
            raw=raw,
            replace_existing_scalars=True,
        )
        service.profiles.add_channel(
            ProfileChannel(
                id=f"profile_channel_{entity_id}_{source_id}",
                entity_id=entity_id,
                channel_type="research",
                url=canonical_url,
                handle=None,
                verification_status="verified",
                evidence_ids=(f"lab_radar_seed:{source_id}",),
            )
        )
        connection.execute(
            """
            UPDATE source_universe_sources
            SET parent_entity_id=?, updated_at=?
            WHERE id=?
            """,
            (entity_id, now, capture_source_id),
        )
        lab_count += 1

    connection.commit()
    person_x_source_count = int(
        connection.execute(
            """
            SELECT COUNT(DISTINCT parent_person_id)
            FROM sources
            WHERE type IN ('personal_x', 'x_official')
              AND parent_person_id IS NOT NULL
            """
        ).fetchone()[0]
    )
    return {
        "status": "pass" if source_receipt.get("failed", 0) == 0 else "partial",
        "person_count": person_count,
        "lab_count": lab_count,
        "target_count": person_count + lab_count,
        "person_x_source_count": person_x_source_count,
        "person_x_missing_ids": missing_person_x_ids,
        "source_seed": source_receipt,
    }


def bind_target_radar_activity(
    connection: sqlite3.Connection,
) -> dict[str, Any]:
    """Bind events from target-owned sources without guessing from event text."""

    connection.row_factory = sqlite3.Row
    rows = connection.execute(
        """
        SELECT DISTINCT raw.id AS event_id,
               COALESCE(universe.parent_entity_id, source.parent_person_id) AS entity_id,
               entity.entity_type,
               COALESCE(universe.source_type, source.type, '') AS source_type,
               COALESCE(universe.canonical_url, '') AS canonical_url,
               raw.provenance_json,
               raw.raw_json
        FROM raw_events raw
        LEFT JOIN source_universe_sources universe ON universe.id=raw.source_id
        LEFT JOIN sources source ON source.id=raw.source_id
        JOIN entities entity
          ON entity.id=COALESCE(universe.parent_entity_id, source.parent_person_id)
        JOIN entity_profiles_v2 profile ON profile.entity_id=entity.id
        WHERE COALESCE(universe.parent_entity_id, source.parent_person_id) IS NOT NULL
          AND profile.entity_type IN ('person', 'lab')
        ORDER BY raw.id
        """
    ).fetchall()
    inserted = 0
    existing = 0
    candidate_count = 0
    for row in rows:
        provenance = _loads(row["provenance_json"], {})
        raw_payload = _loads(row["raw_json"], {})
        if provenance.get("quarantined") is True:
            continue
        if str(provenance.get("collector") or "") == "paper_sources":
            query = str(provenance.get("query") or raw_payload.get("query") or "")
            entry = raw_payload.get("entry") if isinstance(raw_payload.get("entry"), dict) else {}
            if not paper_entry_matches_exact_query(entry, query):
                continue
        candidate_count += 1
        entity_type = str(row["entity_type"])
        source_type = str(row["source_type"] or "")
        canonical_url = str(row["canonical_url"] or "")
        if entity_type == "person":
            role = (
                "author"
                if source_type in {"personal_x", "x_official"}
                or "x.com/" in canonical_url
                else "owner"
            )
        else:
            role = "official_source"
        event_id = str(row["event_id"])
        entity_id = str(row["entity_id"])
        found = connection.execute(
            """
            SELECT 1 FROM event_entities
            WHERE event_id=? AND entity_id=? AND role=?
            """,
            (event_id, entity_id, role),
        ).fetchone()
        if found is not None:
            existing += 1
            continue
        connection.execute(
            """
            INSERT INTO event_entities
              (event_id, entity_id, role, confidence, evidence)
            VALUES (?, ?, ?, 1.0, ?)
            """,
            (
                event_id,
                entity_id,
                role,
                f"target_owned_source:{source_type or 'unknown'}",
            ),
        )
        inserted += 1
    connection.commit()
    return {
        "status": "pass",
        "candidate_event_count": candidate_count,
        "inserted_binding_count": inserted,
        "existing_binding_count": existing,
    }


def _target_channels(connection: sqlite3.Connection, entity_id: str) -> dict[str, list[dict[str, Any]]]:
    channels: dict[str, list[dict[str, Any]]] = {}
    rows = connection.execute(
        """
        SELECT channel_type, url, handle, verification_status
        FROM entity_profile_channels_v2
        WHERE entity_id=?
        ORDER BY channel_type, url
        """,
        (entity_id,),
    ).fetchall()
    aliases = {"personal_blog": "blog", "official_blog": "blog", "official_research_blog": "research"}
    for row in rows:
        channel_type = aliases.get(str(row["channel_type"]), str(row["channel_type"]))
        channels.setdefault(channel_type, []).append(
            {
                "url": str(row["url"]),
                "handle": str(row["handle"] or ""),
                "verificationStatus": str(row["verification_status"]),
            }
        )
    return channels


def _source_matrix(
    connection: sqlite3.Connection,
    *,
    entity_id: str,
    entity_type: str,
) -> list[dict[str, Any]]:
    channels = _target_channels(connection, entity_id)
    matrix = PERSON_CHANNEL_MATRIX if entity_type == "person" else LAB_CHANNEL_MATRIX
    return [
        {
            "channelType": channel_type,
            "status": "available" if channels.get(channel_type) else "missing",
            "sources": channels.get(channel_type, []),
        }
        for channel_type in matrix
    ]


def _capture_health(connection: sqlite3.Connection, entity_id: str) -> tuple[str, str]:
    captured = [
        str(source["lastCapturedAt"])
        for source in _target_sources(connection, entity_id)
        if source["lastCapturedAt"]
    ]
    last_captured = max(captured, key=lambda value: _parse_datetime(value)) if captured else ""
    return ("captured" if last_captured else "never_captured", last_captured)


def _accepted_source_event_health(
    connection: sqlite3.Connection,
    entity_id: str,
) -> dict[str, tuple[int, str]]:
    rows = connection.execute(
        """
        SELECT raw.source_id, raw.fetched_at, raw.provenance_json, raw.raw_json
        FROM raw_events raw
        JOIN source_universe_sources source ON source.id=raw.source_id
        WHERE source.parent_entity_id=?
        """,
        (entity_id,),
    ).fetchall()
    accepted: dict[str, list[str]] = {}
    for row in rows:
        raw_payload = _loads(row["raw_json"], {})
        provenance = _loads(row["provenance_json"], {})
        if _capture_is_rejected(raw_payload, provenance):
            continue
        fetched_at = str(row["fetched_at"] or "")
        if _parse_datetime(fetched_at) is not None:
            accepted.setdefault(str(row["source_id"]), []).append(fetched_at)
    return {
        source_id: (
            len(values),
            max(values, key=lambda value: _parse_datetime(value)),
        )
        for source_id, values in accepted.items()
    }


def _target_sources(connection: sqlite3.Connection, entity_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT source.id, source.display_name, source.source_type,
               source.canonical_url, source.lifecycle_status, source.trust_ceiling,
               source.privacy_scope,
               MAX(receipt.captured_at) AS last_captured_at,
               SUM(CASE WHEN receipt.success=1 THEN 1 ELSE 0 END) AS success_count,
               SUM(CASE WHEN receipt.success=0 THEN 1 ELSE 0 END) AS failure_count
        FROM source_universe_sources source
        LEFT JOIN source_capture_receipts_v2 receipt ON receipt.source_id=source.id
        WHERE source.parent_entity_id=?
        GROUP BY source.id, source.display_name, source.source_type,
                 source.canonical_url, source.lifecycle_status, source.trust_ceiling,
                 source.privacy_scope
        ORDER BY source.display_name
        """,
        (entity_id,),
    ).fetchall()
    event_health = _accepted_source_event_health(connection, entity_id)
    sources: list[dict[str, Any]] = []
    for row in rows:
        receipt_at = str(row["last_captured_at"] or "")
        accepted_count, event_at = event_health.get(str(row["id"]), (0, ""))
        candidates = [value for value in (receipt_at, event_at) if value]
        last_captured_at = (
            max(candidates, key=lambda value: _parse_datetime(value)) if candidates else ""
        )
        health_basis = "none"
        if last_captured_at:
            health_basis = (
                "capture_receipt" if last_captured_at == receipt_at else "accepted_event"
            )
        sources.append({
            "id": str(row["id"]),
            "displayName": str(row["display_name"]),
            "sourceType": str(row["source_type"]),
            "canonicalUrl": str(row["canonical_url"]),
            "lifecycleStatus": str(row["lifecycle_status"]),
            "trustCeiling": str(row["trust_ceiling"]),
            "privacyScope": str(row["privacy_scope"]),
            "lastCapturedAt": last_captured_at,
            "successCount": int(row["success_count"] or 0),
            "failureCount": int(row["failure_count"] or 0),
            "acceptedEventCount": accepted_count,
            "healthBasis": health_basis,
            "healthStatus": "captured" if last_captured_at else "never_captured",
        })
    return sources


def _profile_sections(
    connection: sqlite3.Connection,
    entity_id: str,
    activities: list[dict[str, Any]],
) -> dict[str, Any]:
    row = connection.execute(
        "SELECT * FROM entity_profiles_v2 WHERE entity_id=?",
        (entity_id,),
    ).fetchone()
    if row is None:
        return {}
    mapping = {
        "papers": "papers_json",
        "projects": "projects_json",
        "collaborators": "collaborators_json",
        "recentChanges": "recent_changes_json",
        "education": "education_json",
        "employment": "employment_json",
        "citations": "citations_json",
        "codeRepositories": "code_repositories_json",
        "talks": "talks_json",
        "courses": "courses_json",
        "blogs": "blogs_json",
        "programs": "programs_json",
        "peopleMovements": "people_movements_json",
        "hiringSignals": "hiring_signals_json",
        "benchmarks": "benchmarks_json",
        "releases": "releases_json",
        "patents": "patents_json",
        "grants": "grants_json",
        "partnerships": "partnerships_json",
        "capexSignals": "capex_signals_json",
        "filings": "filings_json",
        "resourceAllocationSignals": "resource_allocation_signals_json",
    }
    sections = {key: _loads(row[column], []) for key, column in mapping.items()}
    projected: dict[str, list[dict[str, Any]]] = {
        "papers": [],
        "projects": [],
        "codeRepositories": [],
        "talks": [],
        "hiringSignals": [],
    }
    for activity in activities:
        if activity["scope"] != "official":
            continue
        source_type = str(activity.get("sourceType") or "").casefold()
        destinations: list[str] = []
        if activity["activityKind"] == "paper" or source_type in {
            "paper_author_watch",
            "arxiv",
            "openalex",
            "google_scholar",
        }:
            destinations.append("papers")
        if source_type in {"github_repo", "project_page", "official_project"}:
            destinations.extend(("projects", "codeRepositories"))
        elif activity["activityKind"] == "code_release":
            destinations.append("codeRepositories")
        if source_type in {"talk", "talks", "seminar_page", "video_channel"}:
            destinations.append("talks")
        if activity["activityKind"] == "opportunity_event" or source_type in {
            "careers",
            "careers_page",
            "jobs",
        }:
            destinations.append("hiringSignals")
        if not destinations:
            continue
        item = {
            "title": str(activity["title"]),
            "url": str(activity["url"]),
            "sourceName": str(activity["sourceName"]),
            "sourceType": str(activity.get("sourceType") or ""),
            "publishedAt": str(activity["publishedAt"] or activity["observedAt"]),
            "activityKind": str(activity["activityKind"]),
        }
        for destination in destinations:
            projected[destination].append(item)

    def merge(values: list[Any], derived: list[dict[str, Any]]) -> list[Any]:
        merged: list[Any] = []
        seen: set[str] = set()
        for item in [*derived, *values]:
            if isinstance(item, dict):
                identity = str(item.get("url") or item.get("title") or _json(item))
            else:
                identity = str(item)
            normalized = " ".join(identity.casefold().split())
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            merged.append(item)
        return merged

    for key, values in projected.items():
        sections[key] = merge(list(sections.get(key) or []), values)
    return sections


def _target_relationships(connection: sqlite3.Connection, entity_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT edge.id, edge.from_entity_id, edge.to_entity_id, edge.edge_type,
               edge.confidence, edge.evidence_url, edge.last_seen_at,
               from_entity.display_name AS from_name,
               to_entity.display_name AS to_name
        FROM entity_edges edge
        LEFT JOIN entities from_entity ON from_entity.id=edge.from_entity_id
        LEFT JOIN entities to_entity ON to_entity.id=edge.to_entity_id
        WHERE edge.from_entity_id=? OR edge.to_entity_id=?
        ORDER BY edge.last_seen_at DESC, edge.confidence DESC
        LIMIT 100
        """,
        (entity_id, entity_id),
    ).fetchall()
    return [
        {
            "id": str(row["id"]),
            "edgeType": str(row["edge_type"]),
            "confidence": float(row["confidence"] or 0),
            "fromEntityId": str(row["from_entity_id"]),
            "fromName": str(row["from_name"] or row["from_entity_id"]),
            "toEntityId": str(row["to_entity_id"]),
            "toName": str(row["to_name"] or row["to_entity_id"]),
            "evidenceUrl": str(row["evidence_url"] or ""),
            "lastSeenAt": str(row["last_seen_at"] or ""),
        }
        for row in rows
    ]


def _parse_datetime(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        parsed = None
        for pattern in (
            "%a %b %d %H:%M:%S %z %Y",
            "%a, %d %b %Y %H:%M:%S %z",
        ):
            try:
                parsed = datetime.strptime(text, pattern)
                break
            except ValueError:
                continue
        if parsed is None:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo("UTC"))
    return parsed


def _published_at(*payloads: dict[str, Any]) -> str:
    keys = ("published_at", "publishedAt", "created_at", "createdAt", "posted_at", "date")
    shanghai = ZoneInfo("Asia/Shanghai")

    def nested_payloads(payload: dict[str, Any]) -> Iterable[dict[str, Any]]:
        yield payload
        for nested_key in ("metadata", "item", "raw", "release", "paper"):
            nested = payload.get(nested_key)
            if isinstance(nested, dict):
                yield nested
                child = nested.get("raw")
                if isinstance(child, dict):
                    yield child

    for payload in payloads:
        for candidate in nested_payloads(payload):
            for key in keys:
                parsed = _parse_datetime(candidate.get(key))
                if parsed is not None:
                    return parsed.astimezone(shanghai).isoformat()
    return ""


def _activity_kind(
    *,
    source_id: str,
    source_type: str,
    provenance: dict[str, Any],
    raw_payload: dict[str, Any],
    normalized_payload: dict[str, Any],
    published_at: str,
) -> str:
    if isinstance(normalized_payload.get("opportunity"), dict):
        return "opportunity_event"
    collector = str(provenance.get("collector") or "").strip().lower()
    item = raw_payload.get("item") if isinstance(raw_payload.get("item"), dict) else {}
    fetch_method = str(item.get("fetch_method") or "").strip().lower()
    if source_id.startswith("src_x_") or collector == "x_sources":
        return "x_post"
    if collector == "papers" or "paper" in source_id or source_type in {
        "paper_author_watch",
        "arxiv",
        "openalex",
        "google_scholar",
    }:
        return "paper"
    if fetch_method == "github_releases_api":
        return "code_release"
    if collector == "source_coverage":
        if item.get("is_source_observation") is True:
            return "source_observation"
        if item.get("is_source_observation") is False and published_at:
            return "published_update"
        if fetch_method not in {"hn_algolia", "stack_exchange_api", "github_releases_api"}:
            return "source_observation"
    if published_at:
        return "published_update"
    return "source_observation"


def _brief_value_score(
    *,
    activity_kind: str,
    title: str,
    summary: str,
    is_reply: bool,
) -> float:
    if activity_kind != "x_post":
        return 0.75 if activity_kind != "source_observation" else 0.0
    parts: list[str] = []
    for part in (title, summary):
        normalized = " ".join(str(part or "").split()).strip()
        if normalized and normalized not in parts:
            parts.append(normalized)
    text = " ".join(parts).strip()
    lowered = text.casefold()
    keywords = (
        "paper",
        "research",
        "model",
        "agent",
        "benchmark",
        "release",
        "open source",
        "training",
        "inference",
        "world model",
        "robot",
        "software engineering",
        "security",
        "reasoning",
        "dataset",
        "study",
        "scientific",
    )
    has_url = "http://" in lowered or "https://" in lowered
    has_research_signal = any(keyword in lowered for keyword in keywords)
    score = min(len(text) / 400.0, 0.4)
    score += -0.05 if is_reply else 0.3
    if has_url:
        score += 0.15
    if has_research_signal:
        score += 0.2
    if len(text) < 30:
        score -= 0.4
    if title.lstrip().startswith("@") and len(text) < 120:
        score -= 0.25
    if is_reply and not has_url and len(text) < 160:
        score = min(score, 0.45)
    if is_reply and not (has_url or has_research_signal or len(text) >= 280):
        score = min(score, 0.35)
    social_noise = (
        "followers",
        "happy birthday",
        "thank you",
        "thanks!",
        "nice article",
        "personalized comic",
        "comic book",
        "birthday this year",
        "lightning fast",
    )
    if any(phrase in lowered for phrase in social_noise) and not has_url:
        score = min(score, 0.45)
    return round(max(0.0, min(1.0, score)), 3)


def _activity_class(role: str) -> str:
    normalized = role.strip().lower()
    if normalized in OFFICIAL_ACTIVITY_ROLES:
        return "official"
    if normalized in MENTION_ACTIVITY_ROLES:
        return "mentions"
    if normalized in {"discovery", "discovery_only", "candidate"}:
        return "discovery"
    return "mentions"


def _capture_is_rejected(
    raw_payload: dict[str, Any],
    provenance: dict[str, Any],
) -> bool:
    if provenance.get("quarantined") is True:
        return True
    item = raw_payload.get("item")
    page = item.get("raw") if isinstance(item, dict) else None
    validation = page.get("fetch_validation") if isinstance(page, dict) else None
    return isinstance(validation, dict) and validation.get("status") == "reject"


def _activity_rows(connection: sqlite3.Connection, entity_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT raw.id, raw.source_id, raw.url, raw.title, raw.fetched_at,
               raw.provenance_json, raw.raw_json, normalized.normalized_json,
               binding.role, binding.confidence, binding.evidence,
               COALESCE(universe.display_name, source.name, raw.source_id, '') AS source_name,
               COALESCE(universe.source_type, source.type, '') AS source_type
        FROM event_entities binding
        JOIN raw_events raw ON raw.id=binding.event_id
        LEFT JOIN normalized_events normalized ON normalized.raw_event_id=raw.id
        LEFT JOIN source_universe_sources universe ON universe.id=raw.source_id
        LEFT JOIN sources source ON source.id=raw.source_id
        WHERE binding.entity_id=?
        """,
        (entity_id,),
    ).fetchall()
    items: list[dict[str, Any]] = []
    for row in rows:
        raw_payload = _loads(row["raw_json"], {})
        provenance = _loads(row["provenance_json"], {})
        if _capture_is_rejected(raw_payload, provenance):
            continue
        normalized_payload = _loads(row["normalized_json"], {})
        published_at = _published_at(normalized_payload, raw_payload)
        effective = _parse_datetime(published_at) or _parse_datetime(row["fetched_at"])
        if effective is None:
            continue
        role = str(row["role"])
        source_id = str(row["source_id"] or "")
        source_type = str(row["source_type"] or "")
        raw_item = raw_payload.get("item") if isinstance(raw_payload.get("item"), dict) else {}
        title = str(row["title"] or normalized_payload.get("text") or "Untitled update")
        summary = str(
            normalized_payload.get("summary")
            or normalized_payload.get("content_excerpt")
            or normalized_payload.get("text")
            or raw_item.get("full_text")
            or raw_payload.get("summary")
            or ""
        )[:4000]
        activity_kind = _activity_kind(
            source_id=source_id,
            source_type=source_type.casefold(),
            provenance=provenance,
            raw_payload=raw_payload,
            normalized_payload=normalized_payload,
            published_at=published_at,
        )
        is_reply = bool(raw_item.get("is_reply"))
        value_score = _brief_value_score(
            activity_kind=activity_kind,
            title=title,
            summary=summary,
            is_reply=is_reply,
        )
        items.append(
            {
                "id": str(row["id"]),
                "sourceId": source_id,
                "sourceName": str(row["source_name"] or ""),
                "sourceType": source_type,
                "url": str(row["url"] or ""),
                "title": title,
                "summary": summary,
                "role": role,
                "scope": _activity_class(role),
                "confidence": float(row["confidence"] or 0),
                "bindingEvidence": str(row["evidence"] or ""),
                "publishedAt": published_at,
                "observedAt": str(row["fetched_at"]),
                "timestampBasis": "published_at" if published_at else "fetched_at",
                "activityKind": activity_kind,
                "isReply": is_reply,
                "briefValueScore": value_score,
                "briefEligible": bool(published_at) and value_score >= 0.5,
                "_effectiveAt": effective,
            }
        )
    items.sort(key=lambda item: item["_effectiveAt"], reverse=True)
    return items


def _public_activity(item: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in item.items() if not key.startswith("_")}


def _is_published_on(
    activity: dict[str, Any],
    *,
    target_date: date,
    timezone: ZoneInfo,
) -> bool:
    if activity.get("activityKind") == "source_observation":
        return False
    published = _parse_datetime(str(activity.get("publishedAt") or ""))
    return published is not None and published.astimezone(timezone).date() == target_date


def _target_bucket(connection: sqlite3.Connection, entity_id: str) -> str:
    row = connection.execute(
        "SELECT entity_type, raw_json FROM entities WHERE id=?",
        (entity_id,),
    ).fetchone()
    if row is None:
        return "other"
    if str(row["entity_type"]) == "person":
        return "person"
    raw = _loads(row["raw_json"], {})
    family_id = str(raw.get("family_id") or "") if isinstance(raw, dict) else ""
    return TARGET_BUCKET_LABELS.get(family_id, "other_lab")


def _personalized_following_target_ids(
    connection: sqlite3.Connection,
) -> set[str]:
    rows = connection.execute(
        """
        SELECT DISTINCT candidate.target_entity_id
        FROM source_discovery_candidates_v2 candidate
        JOIN entity_profiles_v2 profile
          ON profile.entity_id=candidate.target_entity_id
        WHERE candidate.edge_type='user_public_following'
          AND candidate.status='matched_existing'
          AND candidate.parent_entity_id LIKE 'user_x_%'
        """
    ).fetchall()
    return {str(row[0]) for row in rows}


def build_target_radar_daily_snapshot(
    connection: sqlite3.Connection,
    *,
    now: str | None = None,
    selection_limit: int = 20,
    selection_minimum: int = 15,
    recent_window_days: int = 30,
) -> dict[str, Any]:
    """Build a dated-signal brief while leaving observations in target history."""

    connection.row_factory = sqlite3.Row
    current = _parse_datetime(now or datetime.now(tz=ZoneInfo("Asia/Shanghai")).isoformat())
    if current is None:
        raise ValueError("now must be an ISO-8601 datetime")
    shanghai = ZoneInfo("Asia/Shanghai")
    current_date = current.astimezone(shanghai).date()
    window_days = max(1, min(int(recent_window_days), 90))
    recent_start = current_date - timedelta(days=window_days - 1)
    targets = list_target_radar_targets(connection, now=current.isoformat())
    target_by_id = {str(item["id"]): item for item in targets["items"]}
    today_by_event: dict[str, dict[str, Any]] = {}
    recent_by_event: dict[str, dict[str, Any]] = {}
    source_observation_ids: set[str] = set()
    low_value_ids: set[str] = set()
    for entity_id, target in target_by_id.items():
        bucket = _target_bucket(connection, entity_id)
        for activity in _activity_rows(connection, entity_id):
            observed = _parse_datetime(activity["observedAt"])
            if observed is None or observed.astimezone(shanghai).date() != current_date:
                continue
            event_id = str(activity["id"])
            if activity["activityKind"] == "source_observation":
                source_observation_ids.add(event_id)
                continue
            published = _parse_datetime(activity["publishedAt"])
            if published is None:
                source_observation_ids.add(event_id)
                continue
            published_date = published.astimezone(shanghai).date()
            if not recent_start <= published_date <= current_date:
                continue
            if not activity["briefEligible"]:
                low_value_ids.add(event_id)
                continue
            recency_class = "today" if published_date == current_date else "recent"
            item = {
                **_public_activity(activity),
                "targetId": entity_id,
                "targetName": str(target["displayName"]),
                "targetType": str(target["type"]),
                "targetBucket": bucket,
                "targetUrl": f"/?page=target&id={entity_id}",
                "recencyClass": recency_class,
                "personalizedFollowingSeed": bool(
                    target.get("personalizedFollowingSeed")
                ),
            }
            destination = today_by_event if recency_class == "today" else recent_by_event
            previous = destination.get(event_id)
            if previous is None or (
                item["scope"] == "official" and previous["scope"] != "official"
            ):
                destination[event_id] = item

    def rank(items: list[dict[str, Any]]) -> None:
        items.sort(
            key=lambda item: (
                item["scope"] == "official",
                bool(item.get("personalizedFollowingSeed")),
                float(item["briefValueScore"]),
                float(item["confidence"]),
                _parse_datetime(item["publishedAt"])
                or datetime.min.replace(tzinfo=ZoneInfo("UTC")),
            ),
            reverse=True,
        )

    today = list(today_by_event.values())
    recent = list(recent_by_event.values())
    rank(today)
    rank(recent)
    qualified = [*today, *recent]
    qualified.sort(
        key=lambda item: (
            item["recencyClass"] == "today",
            item["scope"] == "official",
            bool(item.get("personalizedFollowingSeed")),
            float(item["briefValueScore"]),
            float(item["confidence"]),
            _parse_datetime(item["publishedAt"])
            or datetime.min.replace(tzinfo=ZoneInfo("UTC")),
        ),
        reverse=True,
    )
    capped_limit = max(1, min(int(selection_limit), 20))
    minimum = max(1, min(int(selection_minimum), capped_limit))
    bucket_order = (
        "person",
        "frontier_lab",
        "emerging_lab",
        "academic_public_lab",
        "other_lab",
        "other",
    )
    queues = {
        bucket: [item for item in qualified if item["targetBucket"] == bucket]
        for bucket in bucket_order
    }
    selected: list[dict[str, Any]] = []
    while len(selected) < capped_limit:
        progressed = False
        for bucket in bucket_order:
            if queues[bucket] and len(selected) < capped_limit:
                selected.append(queues[bucket].pop(0))
                progressed = True
        if not progressed:
            break
    return {
        "status": "pass" if len(selected) >= minimum else "insufficient_activity",
        "date": current_date.isoformat(),
        "timezone": "Asia/Shanghai",
        "targetCount": int(targets["summary"]["targetCount"]),
        "personalizedTargetCount": int(
            targets["summary"].get("personalizedTargetCount") or 0
        ),
        "todayPublishedActivityCount": len(today),
        "recentCarryoverActivityCount": len(recent),
        "sourceObservationCount": len(source_observation_ids),
        "lowValueActivityCount": len(low_value_ids),
        "qualifiedActivityCount": len(qualified),
        "selectedActivityCount": len(selected),
        "selectedTodayCount": sum(
            item["recencyClass"] == "today" for item in selected
        ),
        "selectedRecentCount": sum(
            item["recencyClass"] == "recent" for item in selected
        ),
        "retainedOutsideBriefCount": max(0, len(qualified) - len(selected)),
        "selectionMinimum": minimum,
        "selectionLimit": capped_limit,
        "selectionWindowDays": window_days,
        "selectedActivity": selected,
        "diagnostics": {
            "selectionComplete": len(selected) >= minimum,
            "message": (
                "Selected dated activity meets the daily brief minimum."
                if len(selected) >= minimum
                else "Too few verified dated activities; undated source observations were not used to fill the brief."
            ),
        },
    }


def list_target_activity(
    connection: sqlite3.Connection,
    *,
    entity_id: str,
    scope: str = "all",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    if scope not in {"official", "mentions", "all"}:
        raise ValueError("scope must be official, mentions, or all")
    rows = _activity_rows(connection, entity_id)
    if scope != "all":
        rows = [item for item in rows if item["scope"] == scope]
    total = len(rows)
    start = max(0, offset)
    page = rows[start : start + max(1, min(limit, 200))]
    return {
        "entityId": entity_id,
        "scope": scope,
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [_public_activity(item) for item in page],
    }


def get_target_radar_target(
    connection: sqlite3.Connection,
    *,
    entity_id: str,
    now: str | None = None,
    window_days: int = 30,
) -> dict[str, Any]:
    targets = list_target_radar_targets(connection, now=now)
    try:
        target = next(item for item in targets["items"] if item["id"] == entity_id)
    except StopIteration as exc:
        raise KeyError(entity_id) from exc
    current = _parse_datetime(now or datetime.now(tz=ZoneInfo("Asia/Shanghai")).isoformat())
    if current is None:
        raise ValueError("now must be an ISO-8601 datetime")
    shanghai = ZoneInfo("Asia/Shanghai")
    current = current.astimezone(shanghai)
    start = current - timedelta(days=max(1, min(window_days, 3650)))
    rows = [
        item
        for item in _activity_rows(connection, entity_id)
        if item["_effectiveAt"].astimezone(shanghai) >= start
    ]
    today = [
        item
        for item in rows
        if _is_published_on(item, target_date=current.date(), timezone=shanghai)
    ]
    official = [item for item in rows if item["scope"] == "official"]
    mentions = [item for item in rows if item["scope"] == "mentions"]
    return {
        **target,
        "windowDays": window_days,
        "todayActivityCount": len(today),
        "todayActivity": [_public_activity(item) for item in today],
        "officialActivity": [_public_activity(item) for item in official],
        "mentionActivity": [_public_activity(item) for item in mentions],
        "recentActivity": [_public_activity(item) for item in rows],
        "sources": _target_sources(connection, entity_id),
        "profileSections": _profile_sections(connection, entity_id, rows),
        "relationships": _target_relationships(connection, entity_id),
        "diagnostics": {
            "missingChannels": [
                item["channelType"]
                for item in target["sourceMatrix"]
                if item["status"] == "missing"
            ],
            "sourceFailureCount": sum(
                source["failureCount"] for source in _target_sources(connection, entity_id)
            ),
        },
    }


def list_target_radar_targets(
    connection: sqlite3.Connection,
    *,
    now: str | None = None,
) -> dict[str, Any]:
    connection.row_factory = sqlite3.Row
    current = _parse_datetime(now or datetime.now(tz=ZoneInfo("Asia/Shanghai")).isoformat())
    if current is None:
        raise ValueError("now must be an ISO-8601 datetime")
    shanghai = ZoneInfo("Asia/Shanghai")
    current_date = current.astimezone(shanghai).date()
    rows = connection.execute(
        """
        SELECT profile.entity_id, profile.entity_type, profile.display_name,
               profile.canonical_url, profile.why_tracked,
               profile.research_topics_json, profile.unresolved_gaps_json,
               COALESCE(entity.status, 'candidate') AS status,
               COALESCE(entity.priority, 'p1') AS priority,
               entity.trust_score, profile.updated_at
        FROM entity_profiles_v2 profile
        LEFT JOIN entities entity ON entity.id=profile.entity_id
        WHERE profile.entity_type IN ('person', 'lab')
        ORDER BY CASE profile.entity_type WHEN 'person' THEN 0 ELSE 1 END,
                 profile.display_name
        """
    ).fetchall()
    personalized_target_ids = _personalized_following_target_ids(connection)
    items: list[dict[str, Any]] = []
    for row in rows:
        entity_id = str(row["entity_id"])
        entity_type = str(row["entity_type"])
        matrix = _source_matrix(
            connection,
            entity_id=entity_id,
            entity_type=entity_type,
        )
        freshness, last_captured = _capture_health(connection, entity_id)
        available = sum(1 for entry in matrix if entry["status"] == "available")
        today_count = sum(
            1
            for activity in _activity_rows(connection, entity_id)
            if _is_published_on(activity, target_date=current_date, timezone=shanghai)
        )
        items.append(
            {
                "id": entity_id,
                "type": entity_type,
                "displayName": str(row["display_name"]),
                "canonicalUrl": str(row["canonical_url"] or ""),
                "whyTracked": str(row["why_tracked"]),
                "researchTopics": _loads(row["research_topics_json"], []),
                "unresolvedGaps": _loads(row["unresolved_gaps_json"], []),
                "status": str(row["status"]),
                "priority": str(row["priority"]),
                "trustScore": row["trust_score"],
                "sourceMatrix": matrix,
                "sourceCoverage": round(available / max(1, len(matrix)), 3),
                "freshnessStatus": freshness,
                "lastCapturedAt": last_captured,
                "todayActivityCount": today_count,
                "personalizedFollowingSeed": entity_id in personalized_target_ids,
                "updatedAt": str(row["updated_at"]),
            }
        )
    person_count = sum(1 for item in items if item["type"] == "person")
    lab_count = sum(1 for item in items if item["type"] == "lab")
    today_activity_count = sum(int(item["todayActivityCount"]) for item in items)
    captured_target_count = sum(
        1 for item in items if item["freshnessStatus"] == "captured"
    )
    personalized_target_count = sum(
        1 for item in items if item["personalizedFollowingSeed"]
    )
    average_source_coverage = (
        round(
            sum(float(item["sourceCoverage"]) for item in items)
            / max(1, len(items))
            * 100
        )
        if items
        else 0
    )
    latest_failures = connection.execute(
        """
        SELECT COUNT(*)
        FROM source_universe_sources source
        JOIN source_capture_receipts_v2 receipt ON receipt.source_id=source.id
        WHERE source.parent_entity_id IS NOT NULL
          AND receipt.success=0
          AND receipt.captured_at=(
            SELECT MAX(candidate.captured_at)
            FROM source_capture_receipts_v2 candidate
            WHERE candidate.source_id=source.id
          )
        """
    ).fetchone()
    return {
        "date": current_date.isoformat(),
        "timezone": "Asia/Shanghai",
        "summary": {
            "targetCount": len(items),
            "personCount": person_count,
            "labCount": lab_count,
            "personalizedTargetCount": personalized_target_count,
            "todayActivityCount": today_activity_count,
            "capturedTargetCount": captured_target_count,
            "averageSourceCoverage": average_source_coverage,
            "sourceFailureCount": int(latest_failures[0] or 0),
        },
        "items": items,
    }
