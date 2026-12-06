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

NOTICE = "这是我拥有版权或已获授权的文本，仅用于我的个人研究、笔记和本地分析。"


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def stable_id(prefix: str, *parts: str) -> str:
    raw = "|".join(str(part or "") for part in parts)
    return f"{prefix}_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]}"


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def chunk_text(text: str, *, chunk_size: int = 1800, overlap: int = 180) -> list[str]:
    text = text.strip()
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = min(len(text), start + chunk_size)
        chunks.append(text[start:end].strip())
        if end == len(text):
            break
        start = max(0, end - overlap)
    return [chunk for chunk in chunks if chunk]


def score_text(text: str) -> tuple[float, list[str]]:
    lower = text.lower()
    tags = []
    score = 30.0
    groups = {
        "ai_research": ["paper", "arxiv", "llm", "reasoning", "agent", "model", "论文", "模型", "推理", "智能体", "研究"],
        "systems_infra": ["gpu", "cuda", "kernel", "compiler", "infra", "serving", "芯片", "系统", "推理服务", "编译"],
        "agent_workflow": ["codex", "claude code", "cursor", "mcp", "workflow", "harness", "automation", "工作流", "自动化"],
        "finance_ai": ["crypto", "web3", "trading", "market", "stock", "nvidia", "finance", "金融", "交易", "美股"],
        "career_opportunity": ["course", "cs", "phd", "competition", "grant", "student", "课程", "博士", "比赛", "申请"],
    }
    for tag, words in groups.items():
        hits = sum(1 for word in words if word in lower)
        if hits:
            tags.append(tag)
            score += min(18, hits * 4)
    if re.search(r"https?://|github|arxiv|论文|代码|课程", lower):
        score += 8
    if len(text) >= 1200:
        score += 6
    return min(100.0, round(score, 1)), tags


def topic_for_tags(tags: list[str]) -> str:
    if "agent_workflow" in tags:
        return "topic_agent_runtime"
    if "systems_infra" in tags:
        return "topic_ai_infra_systems"
    if "finance_ai" in tags:
        return "topic_ai_finance_market"
    if "career_opportunity" in tags:
        return "topic_developer_research_opportunities"
    if "ai_research" in tags:
        return "topic_ai_research_methods"
    return "topic_personal_feed"


TOPIC_TITLES = {
    "topic_agent_runtime": "Agent Runtime / Workflow Intelligence",
    "topic_ai_infra_systems": "AI Infrastructure, GPU Systems, and Model Serving",
    "topic_ai_finance_market": "AI-linked Finance, Markets, and Capital Allocation",
    "topic_developer_research_opportunities": "Developer, Research, Student, and Grant Opportunities",
    "topic_ai_research_methods": "AI Research Methods and Frontier Papers",
    "topic_personal_feed": "Personal Feed Intelligence",
}


def ensure_topics(conn: sqlite3.Connection) -> None:
    ts = now_iso()
    for topic_id, title in TOPIC_TITLES.items():
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES (?, ?, 'active', 'p1', ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET title=excluded.title, updated_at=excluded.updated_at
            """,
            (topic_id, title, json.dumps({"created_by": "ingest_private_social_full_crawl"}, ensure_ascii=False), ts, ts),
        )


def write_person(conn: sqlite3.Connection, *, platform: str, name: str, handle: str, url: str, raw: dict[str, Any], score: float) -> str:
    person_id = stable_id(f"person_{platform}", url or handle or name)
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
            "p1" if score >= 72 else "p2",
            max(0.0, min(1.0, score / 100.0)),
            json.dumps(raw, ensure_ascii=False),
        ),
    )
    channel_id = stable_id("person_channel", person_id, platform, url or handle)
    conn.execute(
        """
        INSERT INTO person_channels (id, parent_person_id, platform, handle, url, verification_status, raw_json)
        VALUES (?, ?, ?, ?, ?, 'needs_url_check', ?)
        ON CONFLICT(id) DO UPDATE SET handle=excluded.handle, url=excluded.url, raw_json=excluded.raw_json
        """,
        (channel_id, person_id, platform, handle, url, json.dumps(raw, ensure_ascii=False)),
    )
    source_id = stable_id("source_personal", platform, url or handle or name)
    conn.execute(
        """
        INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
        VALUES (?, ?, ?, ?, 'candidate', ?, ?, 'private_social_full_crawl', ?)
        ON CONFLICT(id) DO UPDATE SET
          name=excluded.name,
          tier=excluded.tier,
          parent_person_id=excluded.parent_person_id,
          raw_json=excluded.raw_json
        """,
        (
            source_id,
            name or handle or url,
            f"{platform}_private_account",
            platform,
            "p1" if score >= 72 else "p2",
            person_id,
            json.dumps(raw, ensure_ascii=False),
        ),
    )
    return person_id


def write_person_edge(
    conn: sqlite3.Connection,
    *,
    from_person_id: str,
    to_person_id: str,
    edge_type: str,
    confidence: float,
    evidence: dict[str, Any],
) -> None:
    if not from_person_id or not to_person_id or from_person_id == to_person_id:
        return
    ts = now_iso()
    edge_id = stable_id("edge", from_person_id, to_person_id, edge_type)
    conn.execute(
        """
        INSERT INTO person_edges
          (id, from_person_id, to_person_id, edge_type, confidence, evidence, first_seen_at, last_seen_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          confidence=max(person_edges.confidence, excluded.confidence),
          evidence=excluded.evidence,
          last_seen_at=excluded.last_seen_at
        """,
        (
            edge_id,
            from_person_id,
            to_person_id,
            edge_type,
            confidence,
            json.dumps(evidence, ensure_ascii=False),
            ts,
            ts,
        ),
    )


def is_zhihu_profile_url(url: str) -> bool:
    return bool(re.search(r"zhihu\.com/(people|org)/", clean(url)))


def is_x_profile_url(url: str) -> bool:
    return bool(re.search(r"x\.com/[A-Za-z0-9_]+/?$", clean(url)))


def normalize_private_person(platform: str, name: Any, url: Any, handle: Any = "") -> tuple[str, str, str]:
    person_name = clean(name)
    person_url = clean(url)
    person_handle = clean(handle)
    if platform == "zhihu":
        if not person_handle and is_zhihu_profile_url(person_url):
            person_handle = person_url.rstrip("/").split("/")[-1]
        if person_name.isdigit():
            person_name = ""
        if not is_zhihu_profile_url(person_url):
            person_url = ""
    elif platform == "x":
        if not person_handle and person_url:
            person_handle = person_url.rstrip("/").split("/")[-1]
        if not person_url and person_handle:
            person_url = f"https://x.com/{person_handle}"
        if not is_x_profile_url(person_url):
            person_url = ""
    return person_name, person_url, person_handle


def write_task(conn: sqlite3.Connection, *, topic_id: str, task_type: str, query: str, rationale: str, raw: dict[str, Any], priority: str, privacy_scope: str) -> None:
    ts = now_iso()
    task_id = stable_id("explore", topic_id, task_type, query)
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope, query, rationale, task_json, created_at, updated_at)
        VALUES (?, ?, NULL, ?, 'candidate', ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
          priority=excluded.priority,
          privacy_scope=excluded.privacy_scope,
          rationale=excluded.rationale,
          task_json=excluded.task_json,
          updated_at=excluded.updated_at
        """,
        (task_id, topic_id, task_type, priority, privacy_scope, query, rationale, json.dumps(raw, ensure_ascii=False), ts, ts),
    )


def persist_item_people(
    conn: sqlite3.Connection,
    *,
    platform: str,
    item: dict[str, Any],
    detail: dict[str, Any] | None,
    topic_id: str,
    privacy_scope: str,
    score: float,
) -> dict[str, Any]:
    detail = detail or {}
    author_profile = detail.get("author_profile") or {}
    author_name, author_url, author_handle = normalize_private_person(
        platform,
        author_profile.get("author_name") or detail.get("author_name") or item.get("author_name"),
        author_profile.get("author_url") or detail.get("author_url") or item.get("author_url"),
        item.get("author_handle") or "",
    )
    author_person_id = ""
    if author_name or author_url or author_handle:
        author_person_id = write_person(
            conn,
            platform=platform,
            name=author_name,
            handle=author_handle,
            url=author_url,
            raw={
                "platform": platform,
                "source": "ingest_private_social_full_crawl",
                "role": "content_author",
                "author_name": author_name,
                "author_url": author_url,
                "author_handle": author_handle,
                "detail_author_profile": author_profile,
            },
            score=max(score, 68.0 if platform == "zhihu" else 72.0),
        )
        query = " ".join(part for part in [author_name, author_url, "blog GitHub Google Scholar LinkedIn recent posts papers"] if part).strip()
        if query:
            write_task(
                conn,
                topic_id=topic_id,
                task_type=f"{platform}_author_profile_expansion",
                query=query,
                rationale="Private-source author appeared in a captured high-value item; expand public profile, channels, and graph links.",
                raw={"platform": platform, "author_name": author_name, "author_url": author_url, "author_handle": author_handle, "score": score},
                priority="p1" if score >= 72 else "p2",
                privacy_scope=privacy_scope,
            )
    comment_people = 0
    for comment in detail.get("comments") or detail.get("replies") or []:
        if not isinstance(comment, dict):
            continue
        commenter_name, commenter_url, commenter_handle = normalize_private_person(
            platform,
            comment.get("author_name"),
            comment.get("author_url"),
            comment.get("author_handle") or "",
        )
        if not (commenter_name or commenter_url or commenter_handle):
            continue
        commenter_person_id = write_person(
            conn,
            platform=platform,
            name=commenter_name,
            handle=commenter_handle,
            url=commenter_url,
            raw={
                "platform": platform,
                "source": "ingest_private_social_full_crawl",
                "role": "comment_author",
                **comment,
            },
            score=max(float(comment.get("quality_score") or 0), 55.0),
        )
        comment_people += 1
        if author_person_id:
            write_person_edge(
                conn,
                from_person_id=commenter_person_id,
                to_person_id=author_person_id,
                edge_type=f"{platform}_commented_on",
                confidence=min(0.95, 0.45 + min(0.45, float(comment.get("quality_score") or 0) / 200.0)),
                evidence={
                    "platform": platform,
                    "item_url": item.get("url"),
                    "item_title": item.get("title"),
                    "comment_excerpt": clean(comment.get("text"))[:400],
                },
            )
    return {"author_person_id": author_person_id, "comment_people": comment_people}


def write_item_document(
    conn: sqlite3.Connection,
    *,
    platform: str,
    snapshot_id: str,
    source_id: str,
    item: dict[str, Any],
    detail: dict[str, Any] | None,
    artifact_root: Path,
) -> dict[str, Any]:
    url = clean(item.get("url") or detail.get("actual_url") if detail else item.get("url"))
    title = clean(item.get("title") or (detail or {}).get("title") or url)
    author_name = clean(item.get("author_name") or item.get("author_handle") or "")
    excerpt = clean(item.get("excerpt") or item.get("body_text") or "")
    cleaning = item.get("cleaning") or {}
    body = clean(cleaning.get("clean_text") or (detail or {}).get("body_text") or ((detail or {}).get("main") or {}).get("text") or item.get("body_text") or item.get("excerpt") or "")
    blocked_body = (
        "您当前请求存在异常" in body
        or '"code":40362' in body
        or "安全验证" in body
        or "稍后重试" in body
    )
    comments = (detail or {}).get("comments") or (detail or {}).get("replies") or []
    raw = dict(item)
    if detail:
        raw["detail"] = detail
    score, tags = score_text(" ".join([title, author_name, excerpt, body, json.dumps(comments, ensure_ascii=False)[:2000]]))
    item_id = stable_id("pfeed", platform, url, title, author_name)
    ts = now_iso()
    conn.execute(
        """
        INSERT INTO personal_feed_items
          (id, snapshot_id, source_id, item_url, title, author_name, excerpt, collected_at, item_status, judgment, privacy_level, publishable, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'candidate', ?, ?, 0, ?)
        ON CONFLICT(id) DO UPDATE SET
          title=excluded.title,
          author_name=excluded.author_name,
          excerpt=excluded.excerpt,
          collected_at=excluded.collected_at,
          judgment=excluded.judgment,
          raw_json=excluded.raw_json
        """,
        (
            item_id,
            snapshot_id,
            source_id,
            url,
            title,
            author_name,
            excerpt[:1200],
            ts,
            json.dumps({"value_score": score, "interest_tags": tags}, ensure_ascii=False),
            item.get("privacy_level") or "private_personalized",
            json.dumps(raw, ensure_ascii=False),
        ),
    )

    detail_status = "blocked_verification" if blocked_body else (item.get("detail_status") or ("fetched" if body else "summary_only"))
    if not blocked_body and body:
        if not url:
            detail_status = "fetched_missing_url"
        elif len(body) < 500:
            detail_status = "fetched_suspect_short"
    doc_id = stable_id("doc_private", platform, url, title)
    doc_dir = artifact_root / platform / doc_id
    doc_dir.mkdir(parents=True, exist_ok=True)
    original_path = doc_dir / "original.md"
    if body and not blocked_body:
        blocks = [NOTICE, "", f"# {title}", "", body]
        if comments:
            blocks += ["", "## High-value comments / replies", ""]
            for idx, comment in enumerate(comments[:15], 1):
                text = comment.get("text") if isinstance(comment, dict) else str(comment)
                author = comment.get("author_name") or comment.get("author_handle") if isinstance(comment, dict) else ""
                blocks += [f"### Comment {idx} {author}".strip(), "", clean(text), ""]
        original_path.write_text("\n".join(blocks), encoding="utf-8")
    conn.execute(
        """
        INSERT INTO personal_feed_item_details
          (feed_item_id, detail_status, fetch_method, canonical_url, raw_event_id, normalized_event_id, content_artifact_id, raw_artifact_id, screenshot_artifact_id, text_length, image_count, outbound_link_count, last_fetched_at, error_message, raw_json)
        VALUES (?, ?, 'private_social_full_crawl', ?, NULL, NULL, ?, ?, NULL, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(feed_item_id) DO UPDATE SET
          detail_status=excluded.detail_status,
          canonical_url=excluded.canonical_url,
          content_artifact_id=excluded.content_artifact_id,
          raw_artifact_id=excluded.raw_artifact_id,
          text_length=excluded.text_length,
          image_count=excluded.image_count,
          outbound_link_count=excluded.outbound_link_count,
          last_fetched_at=excluded.last_fetched_at,
          error_message=excluded.error_message,
          raw_json=excluded.raw_json
        """,
        (
            item_id,
            detail_status,
            url,
            str(original_path) if body else "",
            str(original_path) if body else "",
            len(body),
            len((detail or {}).get("images") or item.get("media_assets") or []),
            len((detail or {}).get("links") or item.get("links") or []),
            ts,
            item.get("detail_error", ""),
            json.dumps(raw, ensure_ascii=False),
        ),
    )
    if body and not blocked_body:
        conn.execute(
            """
            INSERT INTO source_documents
              (id, normalized_event_id, raw_event_id, source_url, title, source_type, privacy_scope, license_status, extraction_method, original_artifact_id, original_path, raw_json, created_at, updated_at)
            VALUES (?, NULL, NULL, ?, ?, ?, ?, 'private_review_required', 'private_social_full_crawl', ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              title=excluded.title,
              original_path=excluded.original_path,
              raw_json=excluded.raw_json,
              updated_at=excluded.updated_at
            """,
            (
                doc_id,
                url,
                title,
                f"{platform}_private_document",
                item.get("privacy_level") or "private_personalized",
                str(original_path),
                str(original_path),
                json.dumps(raw, ensure_ascii=False),
                ts,
                ts,
            ),
        )
        for idx, chunk in enumerate(chunk_text(body)):
            conn.execute(
                """
                INSERT INTO document_chunks
                  (id, document_id, chunk_index, block_ids_json, text, char_count, content_hash, raw_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(document_id, chunk_index) DO UPDATE SET
                  text=excluded.text,
                  char_count=excluded.char_count,
                  content_hash=excluded.content_hash,
                  raw_json=excluded.raw_json
                """,
                (
                    stable_id("chunk", doc_id, str(idx)),
                    doc_id,
                    idx,
                    json.dumps([f"body:{idx}"], ensure_ascii=False),
                    chunk,
                    len(chunk),
                    hashlib.sha256(chunk.encode("utf-8")).hexdigest(),
                    json.dumps({"source": "private_social_full_crawl", "item_id": item_id}, ensure_ascii=False),
                    ts,
                ),
            )
    people_summary = persist_item_people(
        conn,
        platform=platform,
        item=item,
        detail=detail,
        topic_id=topic_for_tags(tags),
        privacy_scope=item.get("privacy_level") or "private_personalized",
        score=score,
    )
    if url or (body and not blocked_body):
        query = f"{title} {url}".strip()
        write_task(
            conn,
            topic_id=topic_for_tags(tags),
            task_type=f"{platform}_private_content_deep_research",
            query=query,
            rationale="Private saved/followed content with original text or discussion; analyze author, source, related public evidence, and research/learning opportunities.",
            raw={"item_id": item_id, "document_id": doc_id if body else None, "score": score, "tags": tags, "url": url},
            priority="p1" if score >= 72 else "p2",
            privacy_scope=item.get("privacy_level") or "private_personalized",
        )
    return {
        "item_id": item_id,
        "document_id": doc_id if body and not blocked_body else "",
        "score": score,
        "tags": tags,
        "text_length": 0 if blocked_body else len(body),
        "blocked": blocked_body,
        **people_summary,
    }


def ingest_x(conn: sqlite3.Connection, payload: dict[str, Any], artifact_root: Path) -> dict[str, Any]:
    snapshot_id = stable_id("snapshot_x", payload.get("captured_at", now_iso()))
    accounts = payload.get("following", {}).get("accounts", [])
    written_accounts = 0
    for account in accounts:
        text = " ".join([account.get("name", ""), account.get("handle", ""), account.get("bio", ""), account.get("display_text", "")])
        score, tags = score_text(text)
        write_person(conn, platform="x", name=account.get("name", ""), handle=account.get("handle", ""), url=account.get("url", ""), raw=account, score=score)
        if score >= 55:
            write_task(
                conn,
                topic_id=topic_for_tags(tags),
                task_type="x_following_person_backfill",
                query=f"{account.get('name') or account.get('handle')} {account.get('url')} blog scholar github recent posts",
                rationale="Account appears in user's X following list; verify public identity, recent research/posts, papers/code, and graph relevance.",
                raw={"account": account, "score": score, "tags": tags},
                priority="p1" if score >= 72 else "p2",
                privacy_scope="private_personalized",
            )
        written_accounts += 1
    source_id = "src_x_private_bookmarks"
    detail_items = payload.get("bookmarks", {}).get("detail_items") or payload.get("bookmarks", {}).get("items", [])
    written_items = 0
    docs = 0
    for item in detail_items:
        detail = item.get("detail") or {}
        main = detail.get("main") or {}
        normalized_detail = {
            "title": detail.get("title"),
            "body_text": main.get("text") or item.get("body_text"),
            "comments": detail.get("replies") or [],
            "links": main.get("links") or item.get("links") or [],
            "images": item.get("media_assets") or [],
            "actual_url": detail.get("actual_url") or item.get("url"),
        }
        result = write_item_document(conn, platform="x", snapshot_id=snapshot_id, source_id=source_id, item=item, detail=normalized_detail, artifact_root=artifact_root)
        written_items += 1
        docs += 1 if result.get("document_id") else 0
    return {"x_accounts": written_accounts, "x_items": written_items, "x_documents": docs}


def ingest_zhihu(conn: sqlite3.Connection, payload: dict[str, Any], artifact_root: Path) -> dict[str, Any]:
    snapshot_id = stable_id("snapshot_zhihu", payload.get("captured_at", now_iso()))
    account_map: dict[str, dict[str, Any]] = {}
    for part in payload.get("following", []):
        for account in part.get("accounts", []):
            account_map[account.get("url") or account.get("name") or json.dumps(account, ensure_ascii=False)] = account
    written_accounts = 0
    for account in account_map.values():
        text = " ".join([account.get("name", ""), account.get("display_text", "")])
        score, tags = score_text(text)
        write_person(conn, platform="zhihu", name=account.get("name", ""), handle="", url=account.get("url", ""), raw=account, score=score)
        if score >= 55:
            write_task(
                conn,
                topic_id=topic_for_tags(tags),
                task_type="zhihu_following_person_backfill",
                query=f"{account.get('name')} {account.get('url')}",
                rationale="Account appears in user's Zhihu following/follow feed; collect public writings and map learning/research relevance.",
                raw={"account": account, "score": score, "tags": tags},
                priority="p1" if score >= 72 else "p2",
                privacy_scope="private_personalized",
            )
        written_accounts += 1
    source_id = "src_zhihu_collection_747285069"
    detail_items = payload.get("collection", {}).get("detail_items") or payload.get("collection", {}).get("items", [])
    written_items = 0
    docs = 0
    for item in detail_items:
        result = write_item_document(conn, platform="zhihu", snapshot_id=snapshot_id, source_id=source_id, item=item, detail=item.get("detail") or {}, artifact_root=artifact_root)
        written_items += 1
        docs += 1 if result.get("document_id") else 0
    home_items = payload.get("home_feed", {}).get("detail_items") or payload.get("home_feed", {}).get("items", [])
    home_docs = 0
    for item in home_items:
        item = {**item, "privacy_level": "private_personalized"}
        result = write_item_document(conn, platform="zhihu", snapshot_id=snapshot_id, source_id="src_zhihu_home_recommendations", item=item, detail=item.get("detail") or {}, artifact_root=artifact_root)
        written_items += 1
        home_docs += 1 if result.get("document_id") else 0
    docs += home_docs
    return {"zhihu_accounts": written_accounts, "zhihu_items": written_items, "zhihu_collection_documents": docs - home_docs, "zhihu_home_documents": home_docs, "zhihu_documents": docs}


def render_summary(path: Path, summaries: list[dict[str, Any]]) -> None:
    lines = ["# Private Social Full Crawl Summary", "", f"- Generated: {now_iso()}", ""]
    for summary in summaries:
        lines.append("## " + summary.get("platform", "unknown"))
        for key, value in summary.items():
            if key != "platform":
                lines.append(f"- {key}: {value}")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inputs", nargs="+", required=True)
    parser.add_argument("--runtime-db", default="data/runtime.sqlite")
    parser.add_argument("--artifact-root", default="artifacts/private-social-full-crawl/2026-06-22")
    args = parser.parse_args()

    artifact_root = Path(args.artifact_root)
    artifact_root.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(args.runtime_db, timeout=30)
    conn.execute("PRAGMA busy_timeout=30000")
    summaries: list[dict[str, Any]] = []
    try:
        ensure_topics(conn)
        for input_path in args.inputs:
            path = Path(input_path)
            payload = load_json(path)
            platform = payload.get("platform")
            if platform == "x":
                summary = {"platform": "x", **ingest_x(conn, payload, artifact_root)}
            elif platform == "zhihu":
                summary = {"platform": "zhihu", **ingest_zhihu(conn, payload, artifact_root)}
            else:
                summary = {"platform": platform or "unknown", "error": "unsupported_platform", "input": str(path)}
            summaries.append(summary)
        conn.commit()
    finally:
        conn.close()
    render_summary(artifact_root / "summary.md", summaries)
    print(json.dumps({"status": "ok", "summaries": summaries, "summary_path": str(artifact_root / "summary.md")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
