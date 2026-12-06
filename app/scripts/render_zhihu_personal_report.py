#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path


TAG_LABELS = {
    "ai_infra": "AI Infra / MLSys / 推理系统",
    "agent_workflow": "Agent / Workflow / Skill",
    "research_learning": "研究学习 / 课程 / 论文方法",
    "lab_admissions": "PhD / 实验室 / 升学路径",
    "finance_quant": "Quant / Finance / AI+金融",
    "software_systems": "软件系统 / CS 基础",
    "intelligence_person": "高价值人物线索",
}


def load_items(conn: sqlite3.Connection, limit: int) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT
          i.id,
          i.title,
          i.item_url,
          i.author_name,
          i.excerpt,
          i.source_id,
          i.item_status,
          CAST(COALESCE(json_extract(i.judgment, '$.value_score'), 0) AS INTEGER) AS value_score,
          json_extract(i.judgment, '$.tags') AS tags_json,
          COALESCE(d.detail_status, 'not_requested') AS detail_status,
          COALESCE(d.text_length, 0) AS text_length,
          a.uri AS content_uri,
          n.normalized_json AS normalized_json
        FROM personal_feed_items i
        LEFT JOIN personal_feed_item_details d ON d.feed_item_id = i.id
        LEFT JOIN artifacts a ON a.id = d.content_artifact_id
        LEFT JOIN normalized_events n ON n.id = d.normalized_event_id
        WHERE i.item_status IN ('valuable', 'review')
        ORDER BY value_score DESC, i.title
        LIMIT ?
        """,
        (limit,),
    ).fetchall()


def parse_tags(row: sqlite3.Row) -> list[str]:
    try:
        data = json.loads(row["tags_json"] or "[]")
    except json.JSONDecodeError:
        return []
    return [tag for tag in data if isinstance(tag, str)]


def short_excerpt(value: str | None, limit: int = 260) -> str:
    value = " ".join((value or "").split())
    if len(value) <= limit:
        return value
    return value[:limit].rstrip() + "..."


def normalized_payload(row: sqlite3.Row) -> dict:
    raw = row["normalized_json"] if "normalized_json" in row.keys() else None
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def best_excerpt(row: sqlite3.Row) -> str:
    normalized = normalized_payload(row)
    api_excerpt = normalized.get("content_excerpt")
    return short_excerpt(api_excerpt or row["excerpt"])


def detail_note(detail_counts: dict[str, int]) -> str:
    if detail_counts.get("api_text_snapshot"):
        return (
            "Top items now include Zhihu OpenAPI `ContentText` snapshots and official metadata. "
            "These are useful for triage and reporting, but they remain search-result text snapshots, "
            "not guaranteed complete original answers. Browser/profile detail capture is still needed "
            "for full-text archival."
        )
    if detail_counts.get("needs_browser_text"):
        return (
            "The current database is strong enough for ranking, topic discovery, people discovery, and "
            "learning-path planning. Full answer text is not complete yet: the Safari AX detail fetcher "
            "could open pages, but Zhihu detail pages did not expose body text through that accessibility path."
        )
    return "The current database is ready for ranking, topic discovery, people discovery, and learning-path planning."


def render_report(db_path: Path, output_path: Path, *, limit: int) -> None:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    items = load_items(conn, limit)
    all_valuable = conn.execute(
        "SELECT COUNT(*) FROM personal_feed_items WHERE item_status='valuable'"
    ).fetchone()[0]
    all_items = conn.execute("SELECT COUNT(*) FROM personal_feed_items").fetchone()[0]
    detail_status_rows = conn.execute(
        """
        SELECT detail_status, COUNT(*)
        FROM personal_feed_item_details
        GROUP BY detail_status
        ORDER BY detail_status
        """
    ).fetchall()
    detail_counts = {row[0]: row[1] for row in detail_status_rows}

    tag_counter: Counter[str] = Counter()
    grouped: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for item in items:
        tags = parse_tags(item)
        for tag in tags:
            tag_counter[tag] += 1
            grouped[tag].append(item)

    lines = [
        "# Zhihu Personal Intelligence Report",
        "",
        "Date: 2026-05-25",
        "Privacy: `private_personalized`",
        "",
        "## Executive Summary",
        "",
        f"- Indexed Zhihu collection items: `{all_items}`",
        f"- Valuable items: `{all_valuable}`",
        f"- Items included in this report: `{len(items)}`",
        f"- Detail capture status: `{json.dumps(detail_counts, ensure_ascii=False)}`",
        "",
        detail_note(detail_counts),
        "",
        "## Main Clusters",
        "",
    ]
    for tag, count in tag_counter.most_common():
        lines.append(f"- {TAG_LABELS.get(tag, tag)}: `{count}`")

    lines.extend(
        [
            "",
            "## Highest-Value Items",
            "",
        ]
    )
    for idx, item in enumerate(items[:30], start=1):
        tags = ", ".join(TAG_LABELS.get(tag, tag) for tag in parse_tags(item))
        excerpt = best_excerpt(item)
        normalized = normalized_payload(item)
        api_metadata = normalized.get("api_metadata") if isinstance(normalized.get("api_metadata"), dict) else {}
        api_url = api_metadata.get("url")
        lines.extend(
            [
                f"### {idx}. {item['title']}",
                "",
                f"- Author: {item['author_name'] or ''}",
                f"- URL: {item['item_url']}",
                f"- Score: `{item['value_score']}`",
                f"- Tags: {tags}",
                f"- Detail status: `{item['detail_status']}`",
                f"- API/source URL: {api_url or ''}",
                f"- Text snapshot: {excerpt}",
                "",
            ]
        )

    lines.extend(["## Topic Reports", ""])
    for tag in ["ai_infra", "agent_workflow", "lab_admissions", "research_learning", "finance_quant", "software_systems", "intelligence_person"]:
        rows = grouped.get(tag, [])
        if not rows:
            continue
        lines.extend([f"### {TAG_LABELS.get(tag, tag)}", ""])
        for item in rows[:12]:
            lines.append(
                f"- [{item['title']}]({item['item_url']}) · {item['author_name'] or ''} · score `{item['value_score']}` · `{item['detail_status']}`"
            )
        lines.append("")

    people = conn.execute(
        """
        SELECT e.display_name, e.canonical_url, COUNT(*) AS hits
        FROM candidate_items c
        JOIN entities e ON e.id = c.ref_id
        WHERE c.candidate_type='person'
        GROUP BY e.id
        ORDER BY hits DESC, e.display_name
        LIMIT 40
        """
    ).fetchall()
    lines.extend(["## People To Track", ""])
    for row in people:
        lines.append(f"- [{row['display_name']}]({row['canonical_url']}) · candidate hits `{row['hits']}`")

    lines.extend(
        [
            "",
            "## Recommended Actions",
            "",
            "1. Enable a dedicated detail fetcher path before treating this as a full-text knowledge base.",
            "2. Prefer Chrome/Playwright with a dedicated logged-in profile for future detail collection; avoid using daily Safari tabs.",
            "3. Promote selected authors into `people-registry.yaml` only after checking their non-Zhihu channels.",
            "4. Convert AI Infra / MLSys items into a learning path first; this is the strongest cluster.",
            "5. Treat Quant and PhD/admissions items as separate report products, not as daily AI research facts.",
            "",
            "## Detail Collector Note",
            "",
            "The schema is ready: `personal_feed_item_details` links each saved item to detail status, raw event, normalized event, and artifacts. The current blocked piece is browser text extraction for Zhihu detail pages. Once Chrome `Allow JavaScript from Apple Events` or a dedicated Playwright login profile is available, the same table can be filled without changing downstream report logic.",
            "",
        ]
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Render a report from personal Zhihu intelligence data.")
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=80)
    args = parser.parse_args()
    render_report(args.db, args.output, limit=args.limit)
    print(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
