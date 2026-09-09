from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.utils import load_data, utc_now


def sync_sources(conn: sqlite3.Connection, path: str | Path) -> int:
    data = load_data(path)
    count = 0
    for src in data.get("sources", []):
        conn.execute(
            """
            INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              name=excluded.name,
              type=excluded.type,
              platform=excluded.platform,
              status=excluded.status,
              tier=excluded.tier,
              parent_person_id=excluded.parent_person_id,
              collector=excluded.collector,
              raw_json=excluded.raw_json
            """,
            (
                src["id"],
                src.get("name", src["id"]),
                src.get("type"),
                src.get("platform"),
                src.get("status", "candidate"),
                src.get("tier"),
                src.get("parent_person_id"),
                src.get("collector"),
                json.dumps(src, ensure_ascii=False, sort_keys=True),
            ),
        )
        conn.execute(
            """
            INSERT INTO source_health (source_id, updated_at)
            VALUES (?, ?)
            ON CONFLICT(source_id) DO NOTHING
            """,
            (src["id"], utc_now()),
        )
        count += 1
    conn.commit()
    return count


def sync_people(conn: sqlite3.Connection, path: str | Path) -> int:
    data = load_data(path)
    count = 0
    for person in data.get("people", []):
        conn.execute(
            """
            INSERT INTO people (id, display_name, priority, status, trust_score, raw_json)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              display_name=excluded.display_name,
              priority=excluded.priority,
              status=excluded.status,
              trust_score=excluded.trust_score,
              raw_json=excluded.raw_json
            """,
            (
                person["id"],
                person.get("display_name", person["id"]),
                person.get("priority"),
                person.get("status", "candidate"),
                person.get("trust_score"),
                json.dumps(person, ensure_ascii=False, sort_keys=True),
            ),
        )
        handles = person.get("handles", {})
        if isinstance(handles, dict):
            for platform, handle in handles.items():
                channel_id = f"{person['id']}_{platform}"
                conn.execute(
                    """
                    INSERT INTO person_channels
                      (id, parent_person_id, platform, handle, url, verification_status, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                      handle=excluded.handle,
                      url=excluded.url,
                      raw_json=excluded.raw_json
                    """,
                    (
                        channel_id,
                        person["id"],
                        platform,
                        handle,
                        f"https://x.com/{handle}" if platform == "x" else None,
                        "needs_url_check",
                        json.dumps({"platform": platform, "handle": handle}, sort_keys=True),
                    ),
                )
        count += 1
    conn.commit()
    return count
