#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

ACTIONABLE_REVIEW_REASONS = {
    "capture_failed",
    "cleaner_hard_check_failed",
}


NOTICE = "这是我拥有版权或已获授权的文本，仅用于我的个人研究、笔记和本地分析。"

VALUE_TERMS = [
    "paper",
    "arxiv",
    "github",
    "code",
    "benchmark",
    "dataset",
    "model",
    "reasoning",
    "agent",
    "harness",
    "workflow",
    "gpu",
    "cuda",
    "kernel",
    "compiler",
    "inference",
    "openai",
    "anthropic",
    "deepmind",
    "world model",
    "论文",
    "代码",
    "模型",
    "推理",
    "智能体",
    "系统",
    "算力",
    "课程",
    "比赛",
    "奖学金",
    "开发者",
]

LOW_VALUE_REPLY_TERMS = [
    "awesome news",
    "sounds promising",
    "skill set of tomorrow",
    "definitely worth a deeper look",
    "wild",
    "can't wait",
    "generational talent",
]


def normalize_x_route(route: str) -> str:
    value = clean(route).lower()
    if value in {"bookmarks", "bookmark"}:
        return "bookmark"
    if value in {"home_feed", "home"}:
        return "home_feed"
    return value or "bookmark"


def normalize_x_author_name(name: Any, handle: Any = "") -> str:
    text = clean(name)
    handle_text = clean(handle)
    if not text:
        return ""
    if " @" in text:
        text = text.split(" @", 1)[0].strip()
    if handle_text and text.endswith(f"@{handle_text}"):
        text = text[: -(len(handle_text) + 1)].strip()
    text = re.sub(r"\s+·\s+.*$", "", text)
    return text.strip()


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def clean_markdown(value: Any) -> str:
    text = str(value or "").replace("\u200b", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"(https?://)\s+([^\s]+)", r"\1\2", text)
    return text.strip()


def stable_id(prefix: str, *parts: str) -> str:
    raw = "|".join(str(part or "") for part in parts)
    return f"{prefix}_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]}"


def slugify(text: str, max_len: int = 80) -> str:
    text = clean(text)
    text = re.sub(r"[\\/:*?\"<>|#\[\]\n\r\t]", "-", text)
    text = re.sub(r"\s+", "-", text).strip("-")
    return (text[:max_len].strip("-") or "untitled")


def yaml_scalar(value: Any) -> str:
    return '"' + str(value or "").replace('"', '\\"') + '"'


def item_text(item: dict[str, Any]) -> str:
    cleaning = item.get("cleaning") or {}
    if cleaning.get("clean_markdown"):
        return clean_markdown(cleaning.get("clean_markdown"))
    detail = item.get("detail") or {}
    main = detail.get("main") or {}
    return clean_markdown(main.get("text") or item.get("body_text") or item.get("title") or "")


def item_replies(item: dict[str, Any]) -> list[dict[str, Any]]:
    detail = item.get("detail") or {}
    replies = detail.get("replies") or []
    out = []
    for reply in replies:
        if isinstance(reply, dict) and clean(reply.get("text")):
            out.append(reply)
    return out


def value_score(item: dict[str, Any], text: str, replies: list[dict[str, Any]]) -> tuple[int, list[str]]:
    haystack = " ".join([
        item.get("title") or "",
        item.get("author_name") or "",
        text,
        json.dumps(replies, ensure_ascii=False)[:3000],
    ]).lower()
    hits = sorted({term for term in VALUE_TERMS if term.lower() in haystack})
    score = 30 + min(42, len(hits) * 5)
    if len(text) >= 240:
        score += 8
    if len(text) >= 1000:
        score += 8
    if item.get("route") == "bookmarks" or item.get("privacy_level") == "private_personalized":
        score += 12
    if replies:
        score += min(10, len(replies) * 2)
    if item.get("external_links"):
        score += 8
    return max(0, min(100, score)), hits


def reply_value_score(reply: dict[str, Any]) -> int:
    text = clean(reply.get("text"))
    hits = len([term for term in VALUE_TERMS if term.lower() in text.lower()])
    base_quality = int(reply.get("quality_score") or 0)
    link_count = len(reply.get("links") or [])
    score = 24 + min(32, hits * 7)
    score += min(22, max(0, base_quality - 40) // 2)
    if len(text) >= 180:
        score += 10
    if len(text) >= 320:
        score += 6
    if link_count >= 2:
        score += 6
    if clean(reply.get("author_url")):
        score += 6
    lower = text.lower()
    if any(term in lower for term in LOW_VALUE_REPLY_TERMS):
        score -= 18
    return max(0, min(100, score))


def select_high_value_replies(replies: list[dict[str, Any]], *, min_score: int = 58, limit: int = 8) -> list[dict[str, Any]]:
    ranked: list[tuple[int, dict[str, Any]]] = []
    for reply in replies:
        score = reply_value_score(reply)
        if score < min_score:
            continue
        ranked.append((score, {**reply, "_reply_score": score}))
    ranked.sort(key=lambda pair: (pair[0], len(clean(pair[1].get("text")))), reverse=True)
    return [reply for _, reply in ranked[:limit]]


def write_person_task(conn: sqlite3.Connection, *, platform: str, name: str, handle: str, url: str, source_url: str, score: int, reason: str) -> str | None:
    if not (name or handle or url):
        return None
    ts = now_iso()
    person_id = stable_id(f"person_{platform}", url or handle or name)
    raw = {
        "platform": platform,
        "name": name,
        "handle": handle,
        "url": url,
        "source_url": source_url,
        "source": "export_x_to_studyos",
        "reason": reason,
    }
    conn.execute(
        """
        INSERT INTO people (id, display_name, priority, status, trust_score, raw_json)
        VALUES (?, ?, ?, 'candidate', ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          display_name=excluded.display_name,
          priority=excluded.priority,
          trust_score=max(people.trust_score, excluded.trust_score),
          raw_json=excluded.raw_json
        """,
        (
            person_id,
            name or handle or url,
            "p1" if score >= 75 else "p2",
            min(1.0, max(0.0, score / 100.0)),
            json.dumps(raw, ensure_ascii=False),
        ),
    )
    if url:
        conn.execute(
            """
            INSERT INTO person_channels (id, parent_person_id, platform, handle, url, verification_status, raw_json)
            VALUES (?, ?, ?, ?, ?, 'needs_url_check', ?)
            ON CONFLICT(id) DO UPDATE SET handle=excluded.handle, url=excluded.url, raw_json=excluded.raw_json
            """,
            (stable_id("person_channel", person_id, platform, url), person_id, platform, handle, url, json.dumps(raw, ensure_ascii=False)),
        )
    query = f"{name or handle} {url} blog github google scholar recent posts papers talks"
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope, query, rationale, task_json, created_at, updated_at)
        VALUES (?, 'topic_personal_feed', NULL, ?, 'candidate', ?, 'private_personalized', ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
          priority=excluded.priority,
          rationale=excluded.rationale,
          task_json=excluded.task_json,
          updated_at=excluded.updated_at
        """,
        (
            stable_id("explore", "x_person_channel_expansion", query),
            "x_person_channel_expansion",
            "p1" if score >= 75 else "p2",
            query,
            "High-value X author/commenter surfaced from private feed/bookmarks. Verify public identity and expand official/blog/GitHub/Scholar channels before promotion.",
            json.dumps(raw, ensure_ascii=False),
            ts,
            ts,
        ),
    )
    return person_id


def render_note(item: dict[str, Any], text: str, replies: list[dict[str, Any]], score: int, hits: list[str]) -> str:
    title = clean(item.get("title") or text[:120] or "Untitled X Capture")
    url = clean(item.get("url") or (item.get("detail") or {}).get("actual_url"))
    route = normalize_x_route(item.get("route") or "bookmark")
    author_handle = clean(item.get("author_handle"))
    author_name = normalize_x_author_name(item.get("author_name"), author_handle)
    if not author_name:
        author_name = normalize_x_author_name(((item.get("detail") or {}).get("main") or {}).get("author_name"), author_handle)
    author_handle = clean(item.get("author_handle"))
    author_url = clean(item.get("author_url") or (f"https://x.com/{author_handle}" if author_handle else ""))
    doc_id = stable_id("doc_private", "x", url, title)
    feed_item_id = stable_id("pfeed", "x", url, title, author_handle)
    today = dt.date.today().isoformat()
    lines = [
        "---",
        f"title: {yaml_scalar(title)}",
        "tags:",
        "  - getinformation/private-source",
        "  - x",
        f"  - x/{route}",
        f"created: {today}",
        "platform: x",
        "privacy_scope: private_personalized",
        f"source_url: {yaml_scalar(url)}",
        f"author_name: {yaml_scalar(author_name)}",
        f"author_handle: {yaml_scalar(author_handle)}",
        f"author_url: {yaml_scalar(author_url)}",
        f"quality_score: {score}",
        f"source_document_id: {doc_id}",
        f"feed_item_id: {feed_item_id}",
        "publishable: false",
        "---",
        "",
        f"# {title}",
        "",
        "> [!warning]- Private Source Scope",
        f"> {NOTICE}",
        "> 这份笔记来自你的本机登录态/收藏/推荐，只进入私人研究；公开输出前必须用公开来源交叉验证。",
        "",
        "## Source",
        "",
        f"- 原文: {url or '(missing URL)'}",
        f"- 作者: {author_name or author_handle or '(unknown)'}" + (f" ({author_url})" if author_url else ""),
        f"- 质量分: {score}",
        f"- 价值命中: {', '.join(hits) if hits else 'needs review'}",
        "",
        "## Original",
        "",
        text,
        "",
    ]
    external_links = item.get("external_links") or []
    if external_links:
        lines += ["## External Links", ""]
        for link in external_links:
            href = link.get("href")
            label = clean(link.get("text")) or href
            if href:
                lines.append(f"- [{label}]({href})")
        lines.append("")
    visible_replies = select_high_value_replies(replies)
    if visible_replies:
        lines += ["## High-Value Replies / Context", ""]
        for idx, reply in enumerate(visible_replies, 1):
            rtext = clean(reply.get("text"))
            if not rtext:
                continue
            rhandle = clean(reply.get("author_handle"))
            rname = normalize_x_author_name(reply.get("author_name"), rhandle) or clean(reply.get("author_name"))
            rurl = clean(reply.get("author_url"))
            lines += [f"### Reply {idx} — {rname or rhandle or 'unknown'}", ""]
            if rurl:
                lines += [f"- 用户: [{rname or rhandle}]({rurl})", ""]
            else:
                lines += ["- 用户链接: missing; needs profile expansion", ""]
            lines += [rtext, ""]
    lines += [
        "## Follow-Up Tasks",
        "",
        "- [ ] 验证作者身份、主页、博客、GitHub、Scholar、论文/项目。",
        "- [ ] 追踪外链原文，转成 source_document 并 chunk。",
        "- [ ] 判断这条 X 只是 commentary，还是能被官方/论文/代码交叉验证。",
        "- [ ] 如果有研究价值，进入 deep research / research invention。",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--vault", default="/Users/mengqingliu/StudyOS")
    parser.add_argument("--dropzone", default="_Inbox/Dropzone/x")
    parser.add_argument("--runtime-db", default="data/runtime.sqlite")
    parser.add_argument("--min-score", type=int, default=50)
    args = parser.parse_args()

    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    items = []
    for section in ("bookmarks", "home_feed"):
        block = payload.get(section) or {}
        source_items = block.get("detail_items") or []
        for item in source_items:
            items.append({**item, "route": normalize_x_route(item.get("route") or section)})
    out_dir = Path(args.vault) / args.dropzone / dt.date.today().isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(args.runtime_db, timeout=30)
    conn.execute("PRAGMA busy_timeout=30000")
    exported = []
    review_queue = []
    try:
        for item in items:
            text = item_text(item)
            replies = item_replies(item)
            score, hits = value_score(item, text, replies)
            if score < args.min_score:
                continue
            title = clean(item.get("title") or text[:120] or "Untitled X Capture")
            note_path = out_dir / f"{slugify(title)}.md"
            note_path.write_text(render_note(item, text, replies, score, hits), encoding="utf-8")
            author_person_id = write_person_task(
                conn,
                platform="x",
                name=normalize_x_author_name(item.get("author_name"), item.get("author_handle")),
                handle=clean(item.get("author_handle")),
                url=clean(item.get("author_url")),
                source_url=clean(item.get("url")),
                score=score,
                reason="x_author_from_private_bookmark_or_feed",
            )
            for reply in replies:
                reply_score = reply_value_score(reply)
                if reply_score >= 58:
                    commenter_person_id = write_person_task(
                        conn,
                        platform="x",
                        name=normalize_x_author_name(reply.get("author_name"), reply.get("author_handle")),
                        handle=clean(reply.get("author_handle")),
                        url=clean(reply.get("author_url")),
                        source_url=clean(item.get("url")),
                        score=reply_score,
                        reason="x_reply_author_from_private_bookmark_context",
                    )
                    if author_person_id and commenter_person_id and author_person_id != commenter_person_id:
                        ts = now_iso()
                        edge_evidence = {
                            "source": "export_x_to_studyos",
                            "source_title": title,
                            "source_url": clean(item.get("url")),
                            "reply_url": clean(reply.get("url")),
                            "reply_author": normalize_x_author_name(reply.get("author_name"), reply.get("author_handle")),
                            "reply_text": clean(reply.get("text")),
                            "studyos_note": str(note_path),
                        }
                        conn.execute(
                            """
                            INSERT INTO person_edges
                              (id, from_person_id, to_person_id, edge_type, confidence, evidence, first_seen_at, last_seen_at)
                            VALUES (?, ?, ?, 'replied_in_private_x_context', ?, ?, ?, ?)
                            ON CONFLICT(id) DO UPDATE SET
                              confidence=max(person_edges.confidence, excluded.confidence),
                              evidence=excluded.evidence,
                              last_seen_at=excluded.last_seen_at
                            """,
                            (
                                stable_id("person_edge", author_person_id, commenter_person_id, clean(item.get("url")), "replied_in_private_x_context"),
                                author_person_id,
                                commenter_person_id,
                                min(0.95, 0.45 + (reply_score / 200)),
                                json.dumps(edge_evidence, ensure_ascii=False),
                                ts,
                                ts,
                            ),
                        )
            exported.append({
                "title": title,
                "path": str(note_path),
                "score": score,
                "url": item.get("url"),
                "route": item.get("route"),
                "tags": ["getinformation/private-source", "x", f"x/{normalize_x_route(item.get('route'))}"],
            })
        conn.commit()
    finally:
        conn.close()

    manifest = out_dir / "_manifest.json"
    existing_exported = []
    existing_review = []
    existing_inputs = []
    if manifest.exists():
        try:
            existing = json.loads(manifest.read_text(encoding="utf-8"))
            existing_exported = existing.get("exported") or []
            existing_review = existing.get("review_queue") or []
            old_input = existing.get("input")
            if old_input:
                existing_inputs.append(old_input)
            existing_inputs.extend(existing.get("inputs") or [])
        except Exception:
            existing_exported = []
            existing_review = []
            existing_inputs = []
    merged_exported_by_url: dict[str, dict[str, Any]] = {}
    for row in [*existing_exported, *exported]:
        key = row.get("url") or row.get("path") or row.get("title")
        if key:
            merged_exported_by_url[str(key)] = row
    exported_keys = set(merged_exported_by_url)
    merged_review_by_url: dict[str, dict[str, Any]] = {}
    for row in [*existing_review, *review_queue]:
        key = row.get("url") or row.get("title")
        reason = clean(row.get("reason"))
        if key and reason in ACTIONABLE_REVIEW_REASONS and str(key) not in exported_keys:
            merged_review_by_url[str(key)] = row
    merged_exported = list(merged_exported_by_url.values())
    merged_review = list(merged_review_by_url.values())
    exported_paths = {Path(row["path"]).resolve() for row in merged_exported if row.get("path")}
    stale_files = [str(path) for path in sorted(out_dir.glob("*.md")) if path.resolve() not in exported_paths]
    manifest.write_text(
        json.dumps(
            {
                "input": args.input,
                "inputs": sorted({args.input, *existing_inputs}),
                "exported": merged_exported,
                "review_queue": merged_review,
                "stale_files": stale_files,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(json.dumps({"status": "ok", "out_dir": str(out_dir), "exported": len(exported), "review_queue": len(review_queue), "manifest": str(manifest)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
