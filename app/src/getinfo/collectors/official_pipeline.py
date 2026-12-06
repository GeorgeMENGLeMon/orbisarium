from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from getinfo.collectors.common import insert_event_entity, insert_raw_normalized_event, record_source_markdown_artifact
from getinfo.collectors.official_sources import collect_official_plan
from getinfo.utils import append_jsonl, utc_now


def _media_id(owner_type: str, owner_id: str, storage_path: str) -> str:
    raw = f"{owner_type}:{owner_id}:{storage_path}".encode("utf-8")
    return "media_" + hashlib.sha256(raw).hexdigest()[:16]


def _record_evidence_asset(
    conn: sqlite3.Connection,
    *,
    normalized_id: str,
    source_url: str,
    image_path: str | None,
    title: str,
    extraction_method: str | None,
) -> None:
    if not image_path:
        return
    now = utc_now()
    conn.execute(
        """
        INSERT INTO media_assets
          (id, owner_type, owner_id, media_type, source_url, storage_path, storage_url,
           width, height, mime_type, alt_text, caption, license_status, extraction_method,
           content_sha256, created_at, raw_json)
        VALUES (?, 'normalized_event', ?, 'evidence_asset', ?, ?, NULL, NULL, NULL, NULL,
                ?, ?, 'private_review_required', ?, NULL, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          source_url=excluded.source_url,
          storage_path=excluded.storage_path,
          alt_text=excluded.alt_text,
          caption=excluded.caption,
          extraction_method=excluded.extraction_method,
          raw_json=excluded.raw_json
        """,
        (
            _media_id("normalized_event", normalized_id, image_path),
            normalized_id,
            source_url,
            image_path,
            title,
            title,
            extraction_method or "official_plan",
            now,
            json.dumps({"asset_type": "evidence_asset", "collector": "official_plan"}, ensure_ascii=False),
        ),
    )


def collect_official_plan_events(
    conn: sqlite3.Connection,
    *,
    artifact_dir: Path,
    plan_path: Path,
    dry_run: bool = False,
) -> dict[str, object]:
    trace_path = artifact_dir / "collector-official.jsonl"
    if dry_run:
        append_jsonl(trace_path, {"event": "collector.dry_run", "collector": "official_plan", "plan": str(plan_path), "at": utc_now()})
        return {"status": "pass", "collector": "official_plan", "event_count": 0}

    collected = collect_official_plan(plan_path, artifact_root=artifact_dir / "official-plan")
    event_count = 0
    results: list[dict[str, object]] = []
    for item in collected.get("items", []):
        plan = item["plan"]
        normalized = {
            "title": item["title"],
            "summary": item.get("summary") or item.get("excerpt") or item["title"],
            "section": plan["section"],
            "priority": "p0" if plan.get("priority") == "critical" else "p1",
            "commentary_source": bool(item.get("commentary_source", False)),
            "topic_ids": list(plan.get("topic_ids", [])),
            "org_ids": list(plan.get("org_ids", [])),
            "history": [
                {
                    "date": str(point.get("published_at") or "unknown")[:10],
                    "title": point.get("title") or point.get("url") or "history",
                    "url": point.get("url") or item["source_url"],
                }
                for point in item.get("history", [])
            ],
            "published_at": item.get("published_at"),
            "image_path": item.get("image_path"),
            "fingerprint": item["source_url"],
        }
        provenance = {
            "collector": "official_source_collectors",
            "source_id": plan["source_id"],
            "source_url": item["source_url"],
            "fetch_method": item.get("fetch_method"),
            "plan_path": str(plan_path),
        }
        raw_payload = {"plan": plan, "collected": item}
        _raw_id, normalized_id = insert_raw_normalized_event(
            conn,
            source_id=plan["source_id"],
            url=item["source_url"],
            title=item["title"],
            normalized=normalized,
            raw_payload=raw_payload,
            provenance=provenance,
            canonical_url=item["source_url"],
            event_key=item["source_url"],
        )
        for org_id in plan.get("org_ids", []):
            insert_event_entity(conn, event_id=normalized_id, entity_id=org_id, role="organization", evidence=item["source_url"])
        for topic_id in plan.get("topic_ids", []):
            insert_event_entity(conn, event_id=normalized_id, entity_id=topic_id, role="topic", evidence=item["source_url"])
        _record_evidence_asset(
            conn,
            normalized_id=normalized_id,
            source_url=item["source_url"],
            image_path=item.get("image_path"),
            title=item["title"],
            extraction_method=item.get("fetch_method"),
        )
        record_source_markdown_artifact(
            conn,
            artifact_dir=artifact_dir,
            raw_event_id=_raw_id,
            normalized_event_id=normalized_id,
            title=item["title"],
            source_url=item["source_url"],
            summary=item.get("summary"),
            body=item.get("excerpt"),
            raw={"collector": "official_plan", "fetch_method": item.get("fetch_method")},
        )
        if item.get("published_at"):
            results.append({"id": plan["id"], "published_at": item["published_at"], "url": item["source_url"]})
        else:
            results.append({"id": plan["id"], "url": item["source_url"]})
        event_count += 1
    append_jsonl(trace_path, {"event": "collector.completed", "collector": "official_plan", "event_count": event_count, "at": utc_now()})
    conn.commit()
    return {"status": "pass", "collector": "official_plan", "event_count": event_count, "items": results}
