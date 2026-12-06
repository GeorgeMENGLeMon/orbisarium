#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from getinfo.intelligence.exploration_loop import run_exploration_loop  # noqa: E402


PRIVATE_SOURCE_TASK_TYPES = {
    "zhihu_private_item_deep_research",
    "zhihu_private_content_deep_research",
    "x_private_item_deep_research",
    "x_private_content_deep_research",
    "zhihu_person_profile_backfill",
    "zhihu_author_channel_expansion",
    "zhihu_commenter_channel_expansion",
    "public_x_person_backfill",
    "x_private_author_backfill",
    "x_person_channel_expansion",
    "linked_article_fetch_and_analyze",
}


def _loads(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def prepare_private_source_tasks(conn: sqlite3.Connection, *, limit: int, generated_by: str) -> int:
    rows = conn.execute(
        """
        SELECT id, task_type, task_json
        FROM exploration_tasks
        WHERE status IN ('candidate', 'queued')
          AND privacy_scope IN ('private_personalized', 'personalized_timeline', 'public')
          AND task_type IN ({})
        ORDER BY
          CASE priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 WHEN 'p2' THEN 2 ELSE 3 END,
          CASE
            WHEN task_type='zhihu_private_item_deep_research' THEN 0
            WHEN task_type='x_private_item_deep_research' THEN 1
            WHEN task_type='linked_article_fetch_and_analyze' THEN 2
            ELSE 3
          END,
          updated_at DESC
        LIMIT ?
        """.format(",".join("?" for _ in PRIVATE_SOURCE_TASK_TYPES)),
        (*sorted(PRIVATE_SOURCE_TASK_TYPES), max(limit * 4, limit)),
    ).fetchall()
    selected = []
    for row in rows:
        if row["task_type"] not in PRIVATE_SOURCE_TASK_TYPES:
            continue
        selected.append(row)
        if len(selected) >= limit:
            break
    for row in selected:
        payload = _loads(row["task_json"])
        payload["generated_by"] = generated_by
        payload["selected_by"] = "run_private_exploration_tasks"
        conn.execute(
            "UPDATE exploration_tasks SET status='queued', task_json=?, updated_at=datetime('now') WHERE id=?",
            (json.dumps(payload, ensure_ascii=False, sort_keys=True), row["id"]),
        )
    conn.commit()
    return len(selected)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime-db", default="data/runtime.sqlite")
    parser.add_argument("--artifact-dir", default="")
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--max-rounds", type=int, default=2)
    parser.add_argument("--max-results-per-provider", type=int, default=3)
    parser.add_argument("--max-wall-seconds", type=int, default=180)
    parser.add_argument("--require-queued", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--ai-mode", default="dynamic")
    parser.add_argument("--policy-path", default="config/exploration-depth-policy.yaml")
    parser.add_argument("--generated-by", default="private_source_consumer")
    parser.add_argument("--select-private-source-tasks", action="store_true", default=True)
    args = parser.parse_args()

    run_id = f"private_exploration_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}"
    artifact_dir = Path(args.artifact_dir or f"artifacts/private-exploration/{run_id}")
    artifact_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(args.runtime_db, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    try:
        prepared = 0
        if args.select_private_source_tasks:
            prepared = prepare_private_source_tasks(conn, limit=args.limit, generated_by=args.generated_by)
        result = run_exploration_loop(
            conn,
            artifact_dir=artifact_dir,
            run_id=run_id,
            limit=args.limit,
            max_rounds=args.max_rounds,
            max_results_per_provider=args.max_results_per_provider,
            policy_path=args.policy_path,
            ai_mode=args.ai_mode,
            require_queued=True if args.select_private_source_tasks else args.require_queued,
            execute_private=True,
            dry_run=args.dry_run,
            max_wall_seconds=args.max_wall_seconds,
            artifact_slug="private-source",
            generated_by=args.generated_by if args.select_private_source_tasks else None,
        )
        result["prepared_private_source_tasks"] = prepared
        conn.commit()
    finally:
        conn.close()
    out = artifact_dir / "private-exploration-result.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": result.get("status"), "artifact_dir": str(artifact_dir), **result}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
