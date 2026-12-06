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


TRACK_KEYWORDS = {
    "ai_research": [
        "paper", "arxiv", "research", "benchmark", "dataset", "eval", "llm", "model",
        "reasoning", "rl", "world model", "agent", "alignment", "inference", "训练",
        "论文", "模型", "推理", "智能体", "强化学习", "评测", "数据集", "世界模型",
    ],
    "systems_infra": [
        "gpu", "cuda", "kernel", "compiler", "inference", "serving", "cluster",
        "infra", "latency", "throughput", "vllm", "triton", "芯片", "算力", "系统",
        "编译器", "推理服务", "集群", "性能",
    ],
    "agent_workflow": [
        "codex", "claude code", "cursor", "kiro", "agent", "workflow", "harness",
        "tool use", "playwright", "mcp", "automation", "自动化", "工作流",
    ],
    "finance_ai": [
        "nvidia", "nvda", "amd", "asml", "tsmc", "market", "stock", "crypto",
        "web3", "rate", "fed", "earnings", "capex", "金融", "美股", "税法", "利率",
        "财报", "算力资本开支",
    ],
    "career_opportunity": [
        "competition", "hackathon", "grant", "scholarship", "fellowship", "intern",
        "student", "developer program", "credits", "比赛", "奖学金", "学生", "开发者",
        "赠金", "申请", "活动",
    ],
}

TOPIC_BY_TAG = {
    "agent_workflow": "topic_agent_runtime",
    "ai_research": "topic_ai_research_methods",
    "systems_infra": "topic_ai_infra_systems",
    "finance_ai": "topic_ai_finance_market",
    "career_opportunity": "topic_developer_research_opportunities",
}

TOPIC_TITLES = {
    "topic_agent_runtime": "Agent Runtime / Workflow Intelligence",
    "topic_ai_research_methods": "AI Research Methods and Frontier Papers",
    "topic_ai_infra_systems": "AI Infrastructure, GPU Systems, and Model Serving",
    "topic_ai_finance_market": "AI-linked Finance, Markets, and Capital Allocation",
    "topic_developer_research_opportunities": "Developer, Research, Student, and Grant Opportunities",
    "topic_personal_feed": "Personal Feed Intelligence",
}


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def stable_id(prefix: str, *parts: str) -> str:
    h = hashlib.sha256("|".join(p or "" for p in parts).encode("utf-8")).hexdigest()[:16]
    return f"{prefix}_{h}"


def clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def score_text(text: str, base: float = 30.0) -> tuple[float, list[str]]:
    lower = text.lower()
    tags: list[str] = []
    score = base
    for tag, words in TRACK_KEYWORDS.items():
        hits = sum(1 for word in words if word.lower() in lower)
        if hits:
            tags.append(tag)
            score += min(18.0, hits * 4.5)
    if re.search(r"https?://|arxiv|github|paper|论文|代码|课程|gitbook|note", lower):
        score += 8
    if len(text) > 800:
        score += 5
    return min(100.0, round(score, 1)), tags


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_x_items(input_dir: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    items: list[dict[str, Any]] = []
    account_hints: list[dict[str, Any]] = []
    private_warmup = input_dir / "x-private-warmup.cleaned.json"
    if not private_warmup.exists():
        private_warmup = input_dir / "x-private-warmup.json"
    if private_warmup.exists():
        payload = load_json(private_warmup)
        following = payload.get("following") or {}
        for account in following.get("accounts") or []:
            account_hints.append({
                "handle": account.get("handle") or "",
                "url": account.get("url") or "",
                "text_samples": [account.get("display_text") or account.get("bio") or account.get("name") or ""],
                "count": 1,
                "source_file": str(private_warmup),
                "route": "following",
            })
        for section in ("bookmarks", "home_feed"):
            block = payload.get(section) or {}
            for item in block.get("detail_items") or block.get("items") or []:
                item = dict(item)
                item["source_file"] = str(private_warmup)
                item["route"] = item.get("route") or section
                items.append(item)
    for path in sorted(input_dir.glob("x-cdp-*.json")):
        if path.name == "x-cdp-summary.json":
            continue
        payload = load_json(path)
        route = payload.get("route") or path.stem.replace("x-cdp-", "")
        for item in payload.get("items", []):
            item = dict(item)
            item["source_file"] = str(path)
            item["route"] = item.get("route") or route
            items.append(item)
        for hint in payload.get("account_hints", []):
            hint = dict(hint)
            hint["source_file"] = str(path)
            hint["route"] = route
            account_hints.append(hint)
    return items, account_hints


def load_zhihu_candidates(input_dir: Path) -> list[dict[str, Any]]:
    preferred = input_dir / "personal-account-candidates.zhihu-x-warmup.json"
    fallback = input_dir / "zhihu-account-candidates.json"
    path = preferred if preferred.exists() else fallback
    generated: dict[str, dict[str, Any]] = {}
    warmup_paths = sorted(input_dir.glob("zhihu*-warmup.cleaned.json"))
    primary_warmup = input_dir / "zhihu-private-warmup.cleaned.json"
    if primary_warmup.exists() and primary_warmup not in warmup_paths:
        warmup_paths.insert(0, primary_warmup)
    for warmup in warmup_paths:
        payload = load_json(warmup)
        for part in payload.get("following") or []:
            for account in part.get("accounts") or []:
                name = clean(account.get("name") or account.get("display_text") or "")
                url = clean(account.get("url") or "")
                text = " ".join([name, url, clean(account.get("display_text") or "")])
                score, tags = score_text(text, base=38)
                key = url or name
                if key:
                    generated[key] = {
                        "platform": "zhihu",
                        "account_name": name or url,
                        "account_url": url,
                        "account_candidate_score": score,
                        "score": score,
                        "interest_tags": tags,
                        "tracking_decision": "candidate_track" if score >= 72 else "watch" if score >= 58 else "archive_context",
                        "privacy_scope": "private_personalized",
                        "discovered_from": "zhihu_following",
                        "source_title": "Zhihu following",
                        "source_item_url": url,
                        "source_file": str(warmup),
                    }
        for section in ("collection", "home_feed"):
            block = payload.get(section) or {}
            for item in block.get("detail_items") or block.get("items") or []:
                author_name = clean(item.get("author_name"))
                author_url = clean(item.get("author_url"))
                body = clean((item.get("cleaning") or {}).get("clean_text") or (item.get("detail") or {}).get("body_text") or item.get("body_text") or item.get("excerpt") or "")
                text = " ".join([author_name, author_url, item.get("title") or "", body[:2000]])
                score, tags = score_text(text, base=44)
                key = author_url or author_name
                if key:
                    prev = generated.get(key, {})
                    generated[key] = {
                        "platform": "zhihu",
                        "account_name": author_name or prev.get("account_name") or key,
                        "account_url": author_url or prev.get("account_url") or "",
                        "account_candidate_score": max(score, float(prev.get("account_candidate_score") or 0)),
                        "score": max(score, float(prev.get("score") or 0)),
                        "interest_tags": sorted(set(tags) | set(prev.get("interest_tags") or [])),
                        "tracking_decision": "candidate_track" if max(score, float(prev.get("score") or 0)) >= 72 else "watch" if max(score, float(prev.get("score") or 0)) >= 58 else "archive_context",
                        "privacy_scope": "private_personalized",
                        "discovered_from": section,
                        "source_title": item.get("title") or prev.get("source_title") or "",
                        "source_item_url": item.get("url") or prev.get("source_item_url") or "",
                        "source_file": str(warmup),
                    }
    if not path.exists():
        return sorted(generated.values(), key=lambda row: -float(row.get("account_candidate_score") or 0))
    data = load_json(path)
    if not isinstance(data, list):
        data = []
    merged = {clean(row.get("account_url") or row.get("account_name")): row for row in data if isinstance(row, dict)}
    merged.update(generated)
    return sorted(merged.values(), key=lambda row: -float(row.get("account_candidate_score") or 0))


def load_zhihu_items(input_dir: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for path in sorted(input_dir.glob("zhihu*-warmup.cleaned.json")):
        payload = load_json(path)
        for section in ("collection", "home_feed"):
            block = payload.get(section) or {}
            for item in block.get("detail_items") or []:
                url = clean(item.get("url") or (item.get("detail") or {}).get("actual_url"))
                key = url or clean(item.get("title"))
                if not key or key in seen:
                    continue
                seen.add(key)
                item = dict(item)
                item["source_file"] = str(path)
                item["route"] = section
                items.append(item)
    return items


def load_public_people_warmup(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    payload = load_json(path)
    people = payload.get("people", []) if isinstance(payload, dict) else []
    out = []
    for person in people:
        handle = (person.get("handles") or {}).get("x", "")
        if not handle:
            continue
        priority = person.get("priority") or "p2"
        trust = float(person.get("trust_score") or 6)
        score = min(100.0, round(50 + trust * 5 + (10 if priority == "p0" else 4), 1))
        watch_reason = person.get("watch_reason") or person.get("notes") or "core public expert/source candidate"
        tags = []
        branch_text = " ".join(person.get("primary_branch") or []) + " " + watch_reason
        _, inferred_tags = score_text(branch_text, base=0)
        tags.extend(inferred_tags)
        if not tags:
            tags = ["ai_research"]
        out.append({
            "platform": "x",
            "handle": handle,
            "account_name": person.get("display_name") or handle,
            "account_url": f"https://x.com/{handle}",
            "score": score,
            "account_candidate_score": score,
            "interest_tags": sorted(set(tags)),
            "tracking_decision": "candidate_track" if priority in {"p0", "p1"} else "watch",
            "privacy_scope": "public",
            "discovered_from": "people_registry_public_warmup",
            "reason": watch_reason,
            "person_registry_id": person.get("id"),
            "evidence_count": 1,
            "source_items": [f"https://x.com/{handle}"],
        })
    out.sort(key=lambda v: (-float(v.get("account_candidate_score", 0)), v.get("handle") or ""))
    return out


def upsert_topics(conn: sqlite3.Connection) -> None:
    ts = now_iso()
    for topic_id, title in TOPIC_TITLES.items():
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES (?, ?, 'active', ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              title=excluded.title,
              updated_at=excluded.updated_at
            """,
            (
                topic_id,
                title,
                "p1" if topic_id != "topic_personal_feed" else "p2",
                json.dumps({"created_by": "build_private_source_research_queue"}, ensure_ascii=False),
                ts,
                ts,
            ),
        )


def topic_for_tags(tags: list[str]) -> str:
    for tag in ["agent_workflow", "ai_research", "systems_infra", "finance_ai", "career_opportunity"]:
        if tag in tags:
            return TOPIC_BY_TAG[tag]
    return "topic_personal_feed"


def write_people_and_sources(conn: sqlite3.Connection, candidates: list[dict[str, Any]]) -> None:
    ts = now_iso()
    for cand in candidates:
        platform = cand.get("platform") or ("x" if cand.get("author_handle") else "zhihu")
        name = clean(cand.get("account_name") or cand.get("author_name") or cand.get("handle") or cand.get("author_handle"))
        handle = clean(cand.get("handle") or cand.get("author_handle") or "")
        url = clean(cand.get("account_url") or cand.get("author_url") or (f"https://x.com/{handle}" if handle else ""))
        if not name and not handle:
            continue
        score = float(cand.get("account_candidate_score") or cand.get("score") or 50.0)
        decision = cand.get("tracking_decision") or ("candidate_track" if score >= 72 else "watch" if score >= 58 else "archive_context")
        if decision == "archive_context":
            continue
        person_id = stable_id(f"person_{platform}", url or handle or name)
        raw = dict(cand)
        raw.setdefault("privacy_scope", cand.get("privacy_scope") or cand.get("privacy_level") or "private_personalized")
        raw.setdefault("created_by", "build_private_source_research_queue")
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
                name or handle,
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
            ON CONFLICT(id) DO UPDATE SET
              handle=excluded.handle,
              url=excluded.url,
              raw_json=excluded.raw_json
            """,
            (channel_id, person_id, platform, handle, url, json.dumps(raw, ensure_ascii=False)),
        )
        source_id = stable_id("source_personal", platform, url or handle or name)
        conn.execute(
            """
            INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
            VALUES (?, ?, ?, ?, 'candidate', ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              name=excluded.name,
              tier=excluded.tier,
              parent_person_id=excluded.parent_person_id,
              raw_json=excluded.raw_json
            """,
            (
                source_id,
                name or handle,
                f"{platform}_personal_account",
                platform,
                "p1" if score >= 72 else "p2",
                person_id,
                "private_source_research_queue",
                json.dumps(raw, ensure_ascii=False),
            ),
        )


def write_exploration_tasks(conn: sqlite3.Connection, tasks: list[dict[str, Any]]) -> int:
    ts = now_iso()
    count = 0
    for task in tasks:
        query = clean(task["query"])
        if not query:
            continue
        topic_id = task.get("topic_id") or "topic_personal_feed"
        task_type = task.get("task_type") or "private_source_deep_research"
        task_id = stable_id("explore", topic_id, task_type, query)
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope, query, rationale, task_json, created_at, updated_at)
            VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
              priority=excluded.priority,
              privacy_scope=excluded.privacy_scope,
              rationale=excluded.rationale,
              task_json=excluded.task_json,
              updated_at=excluded.updated_at
            """,
            (
                task_id,
                topic_id,
                task_type,
                task.get("status", "candidate"),
                task.get("priority", "p2"),
                task.get("privacy_scope", "private_personalized"),
                query,
                task.get("rationale", ""),
                json.dumps(task, ensure_ascii=False),
                ts,
                ts,
            ),
        )
        count += 1
    return count


def build_x_candidates(items: list[dict[str, Any]], hints: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    accounts: dict[str, dict[str, Any]] = {}
    tasks: list[dict[str, Any]] = []
    for item in items:
        text = clean(" ".join([
            item.get("author_name", ""),
            item.get("body_text", ""),
            ((item.get("detail") or {}).get("main") or {}).get("text", ""),
            (item.get("cleaning") or {}).get("clean_text", ""),
            " ".join(link.get("text", "") + " " + link.get("href", "") for link in item.get("external_links", [])),
        ]))
        score, tags = score_text(text, base=48 if item.get("route") == "bookmarks" else 36)
        route = item.get("route") or "x"
        if item.get("author_handle"):
            key = item["author_handle"].lower()
            prev = accounts.get(key) or {
                "platform": "x",
                "handle": item.get("author_handle"),
                "account_name": item.get("author_name") or item.get("author_handle"),
                "account_url": item.get("author_url") or f"https://x.com/{item.get('author_handle')}",
                "score": 0.0,
                "interest_tags": [],
                "evidence_count": 0,
                "source_items": [],
                "privacy_scope": item.get("privacy_level") or "personalized_timeline",
                "discovered_from": f"x_{route}",
            }
            prev["score"] = max(prev["score"], score)
            prev["interest_tags"] = sorted(set(prev["interest_tags"]) | set(tags))
            prev["evidence_count"] += 1
            if item.get("url") and len(prev["source_items"]) < 12:
                prev["source_items"].append(item["url"])
            accounts[key] = prev
        if item.get("url") and (score >= 62 or route == "bookmarks"):
            title = clean(item.get("title") or item.get("body_text", ""))[:180]
            tasks.append({
                "task_type": "x_private_item_deep_research",
                "topic_id": topic_for_tags(tags),
                "status": "candidate",
                "priority": "p1" if score >= 75 else "p2",
                "privacy_scope": item.get("privacy_level") or "personalized_timeline",
                "query": f"{title} {item.get('url')}",
                "rationale": "User-visible X item/bookmark scored as high-value; fetch public corroboration, author context, related papers/code, and research opportunity map.",
                "score": score,
                "interest_tags": tags,
                "source_item": item,
            })
        for link in item.get("external_links", []):
            href = link.get("href")
            if not href:
                continue
            link_score, link_tags = score_text(f"{link.get('text','')} {href} {text}", base=42)
            if link_score >= 60:
                tasks.append({
                    "task_type": "linked_article_fetch_and_analyze",
                    "topic_id": topic_for_tags(link_tags or tags),
                    "status": "candidate",
                    "priority": "p1" if link_score >= 74 else "p2",
                    "privacy_scope": item.get("privacy_level") or "personalized_timeline",
                    "query": href,
                    "rationale": "External link surfaced from user's X feed/bookmarks; retrieve source document, chunk it, and connect it to people/topics.",
                    "score": link_score,
                    "interest_tags": sorted(set(link_tags) | set(tags)),
                    "source_item_url": item.get("url"),
                    "external_link": link,
                })
    for hint in hints:
        handle = clean(hint.get("handle"))
        if not handle:
            continue
        key = handle.lower()
        text = " ".join(hint.get("text_samples", []))
        score, tags = score_text(f"{handle} {text}", base=32 + min(18, hint.get("count", 0)))
        prev = accounts.get(key)
        if prev:
            prev["score"] = max(prev["score"], score)
            prev["interest_tags"] = sorted(set(prev["interest_tags"]) | set(tags))
            continue
        if score >= 58:
            accounts[key] = {
                "platform": "x",
                "handle": handle,
                "account_name": text or handle,
                "account_url": hint.get("url") or f"https://x.com/{handle}",
                "score": score,
                "interest_tags": tags,
                "evidence_count": hint.get("count", 1),
                "source_items": [],
                "privacy_scope": "personalized_timeline",
                "discovered_from": f"x_{hint.get('route','page')}_account_hint",
            }
    out = []
    for cand in accounts.values():
        score = cand.get("score", 0.0)
        cand["account_candidate_score"] = score
        cand["tracking_decision"] = "candidate_track" if score >= 72 else "watch" if score >= 58 else "archive_context"
        cand["reason"] = "from_user_x_feed_or_bookmarks; public validation still needed"
        out.append(cand)
    out.sort(key=lambda v: (-float(v.get("account_candidate_score", 0)), v.get("handle") or ""))
    return out, tasks


def build_zhihu_tasks(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    for cand in candidates[:80]:
        score = float(cand.get("account_candidate_score") or 0)
        if score < 65:
            continue
        tags = cand.get("interest_tags") or []
        name = clean(cand.get("account_name"))
        url = clean(cand.get("account_url"))
        source_title = clean(cand.get("source_title"))
        query = f"{name} {url} {source_title}".strip()
        tasks.append({
            "task_type": "zhihu_person_profile_backfill",
            "topic_id": topic_for_tags(tags),
            "status": "candidate",
            "priority": "p1" if score >= 78 else "p2",
            "privacy_scope": "private_personalized",
            "query": query,
            "rationale": "High-value account from user's Zhihu collection/follow graph; verify public identity, collect public writings, and map research/learning relevance.",
            "score": score,
            "interest_tags": tags,
            "source_candidate": cand,
        })
    return tasks


def build_zhihu_item_tasks(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    for item in items:
        cleaning = item.get("cleaning") or {}
        text = clean(
            " ".join(
                [
                    item.get("title") or "",
                    item.get("author_name") or "",
                    item.get("author_url") or "",
                    cleaning.get("clean_text") or "",
                    (item.get("detail") or {}).get("body_text") or "",
                    item.get("body_text") or "",
                    item.get("excerpt") or "",
                ]
            )
        )
        score, tags = score_text(text, base=46 if item.get("route") == "home_feed" else 42)
        if score < 62:
            continue
        title = clean(item.get("title") or (item.get("detail") or {}).get("title") or text[:120])
        url = clean(item.get("url") or (item.get("detail") or {}).get("actual_url"))
        tasks.append(
            {
                "task_type": "zhihu_private_item_deep_research",
                "topic_id": topic_for_tags(tags),
                "status": "candidate",
                "priority": "p1" if score >= 76 else "p2",
                "privacy_scope": "private_personalized",
                "query": f"{title} {url}",
                "rationale": "High-value Zhihu private item/detail captured from collection or recommendation feed; connect author identity, source document chunks, related papers/code, and research opportunity map.",
                "score": score,
                "interest_tags": tags,
                "source_item_url": url,
                "source_title": title,
                "source_file": item.get("source_file"),
                "route": item.get("route"),
            }
        )
    return tasks


def build_public_person_tasks(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    for cand in candidates:
        score = float(cand.get("account_candidate_score") or cand.get("score") or 0)
        if score < 70:
            continue
        tags = cand.get("interest_tags") or ["ai_research"]
        handle = cand.get("handle")
        name = cand.get("account_name") or handle
        tasks.append({
            "task_type": "public_x_person_backfill",
            "topic_id": topic_for_tags(tags),
            "status": "candidate",
            "priority": "p1" if score >= 85 else "p2",
            "privacy_scope": "public",
            "query": f"{name} https://x.com/{handle} blog scholar github recent papers talks",
            "rationale": "Public warmup source from people registry; collect profile, official channels, recent posts, papers, blogs, and graph edges before X private feed becomes available.",
            "score": score,
            "interest_tags": tags,
            "source_candidate": cand,
        })
    return tasks


def render_md(path: Path, x_accounts: list[dict[str, Any]], public_accounts: list[dict[str, Any]], zhihu_accounts: list[dict[str, Any]], tasks: list[dict[str, Any]]) -> None:
    report_date = now_iso()[:10]
    lines = [
        f"# Private Source Research Queue — {report_date}",
        "",
        "本文件来自本机登录态可见内容的后台采集结果。它只作为私人研究队列，不等同于公开事实来源。",
        "",
        "## X 高价值账号候选",
        "",
    ]
    for idx, cand in enumerate(x_accounts[:30], 1):
        lines += [
            f"### {idx}. @{cand.get('handle') or cand.get('account_name')}",
            f"- Score: {cand.get('account_candidate_score')}",
            f"- Decision: {cand.get('tracking_decision')}",
            f"- Tags: {', '.join(cand.get('interest_tags') or []) or 'uncategorized'}",
            f"- URL: {cand.get('account_url')}",
            f"- Evidence count: {cand.get('evidence_count')}",
            "",
        ]
    lines += ["## 公共拓展 Warmup 账号候选", ""]
    for idx, cand in enumerate(public_accounts[:30], 1):
        lines += [
            f"### {idx}. {cand.get('account_name')} · @{cand.get('handle')}",
            f"- Score: {cand.get('account_candidate_score')}",
            f"- Decision: {cand.get('tracking_decision')}",
            f"- Tags: {', '.join(cand.get('interest_tags') or []) or 'uncategorized'}",
            f"- URL: {cand.get('account_url')}",
            f"- Why: {cand.get('reason')}",
            "",
        ]
    lines += ["## 知乎高价值账号候选", ""]
    for idx, cand in enumerate(zhihu_accounts[:30], 1):
        lines += [
            f"### {idx}. {cand.get('account_name')}",
            f"- Score: {cand.get('account_candidate_score')}",
            f"- Decision: {cand.get('tracking_decision')}",
            f"- Tags: {', '.join(cand.get('interest_tags') or []) or 'uncategorized'}",
            f"- URL: {cand.get('account_url')}",
            f"- Evidence: {cand.get('source_title') or ''} {cand.get('source_item_url') or ''}",
            "",
        ]
    lines += ["## 已加入探索队列的任务", ""]
    for idx, task in enumerate(sorted(tasks, key=lambda t: (t.get("priority") != "p1", -float(t.get("score", 0))))[:80], 1):
        lines += [
            f"### {idx}. {task.get('task_type')} · {task.get('priority')}",
            f"- Topic: {task.get('topic_id')}",
            f"- Query: {task.get('query')}",
            f"- Why: {task.get('rationale')}",
            f"- Tags: {', '.join(task.get('interest_tags') or []) or 'uncategorized'}",
            "",
        ]
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", default="artifacts/personal-feeds/account-pools/2026-06-22")
    parser.add_argument("--runtime-db", default="data/runtime.sqlite")
    parser.add_argument("--output-dir", default="artifacts/personal-feeds/account-pools/2026-06-22")
    parser.add_argument("--people-registry", default="config/people-registry.yaml")
    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    x_items, x_hints = load_x_items(input_dir)
    x_accounts, x_tasks = build_x_candidates(x_items, x_hints)
    public_accounts = load_public_people_warmup(Path(args.people_registry))
    zhihu_accounts = load_zhihu_candidates(input_dir)
    zhihu_items = load_zhihu_items(input_dir)
    zhihu_accounts = [cand for cand in zhihu_accounts if cand.get("tracking_decision") in {"candidate_track", "watch"}]
    zhihu_tasks = build_zhihu_tasks(zhihu_accounts)
    zhihu_item_tasks = build_zhihu_item_tasks(zhihu_items)
    public_tasks = build_public_person_tasks(public_accounts)
    tasks = x_tasks + zhihu_tasks + zhihu_item_tasks + public_tasks

    conn = sqlite3.connect(args.runtime_db)
    try:
        upsert_topics(conn)
        write_people_and_sources(conn, x_accounts + public_accounts + zhihu_accounts)
        task_count = write_exploration_tasks(conn, tasks)
        conn.commit()
    finally:
        conn.close()

    queue_json = {
        "generated_at": now_iso(),
        "input_dir": str(input_dir),
        "x_items": len(x_items),
        "x_account_candidates": x_accounts,
        "public_warmup_account_candidates": public_accounts,
        "zhihu_account_candidates": zhihu_accounts,
        "zhihu_items": len(zhihu_items),
        "exploration_tasks": tasks,
        "db_task_upserts": task_count,
    }
    (output_dir / "private-source-research-queue.json").write_text(json.dumps(queue_json, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "private-source-research-queue.jsonl").write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in tasks) + ("\n" if tasks else ""),
        encoding="utf-8",
    )
    render_md(output_dir / "private-source-research-queue.md", x_accounts, public_accounts, zhihu_accounts, tasks)
    print(json.dumps({
        "status": "ok",
        "x_items": len(x_items),
        "x_accounts": len(x_accounts),
        "public_warmup_accounts": len(public_accounts),
        "zhihu_accounts": len(zhihu_accounts),
        "zhihu_items": len(zhihu_items),
        "exploration_tasks": len(tasks),
        "db_task_upserts": task_count,
        "output": str(output_dir / "private-source-research-queue.md"),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
