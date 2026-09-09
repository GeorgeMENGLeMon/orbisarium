#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import shutil
import sqlite3
import urllib.request
from pathlib import Path
from typing import Any


NOTICE = "这是我拥有版权或已获授权的文本，仅用于我的个人研究、笔记和本地分析。"
ACTIONABLE_REVIEW_REASONS = {
    "mismatched_answer_route",
    "cleaner_hard_check_failed",
}

HIGH_TRUST_IDENTITY_TERMS = [
    "中国科学院",
    "中科院",
    "中国科学技术大学",
    "中科大",
    "清华",
    "北大",
    "上海交通大学",
    "浙江大学",
    "南京大学",
    "复旦",
    "MIT",
    "CMU",
    "Stanford",
    "Princeton",
    "Berkeley",
    "NUS",
    "THU",
    "PKU",
    "ZJU",
    "NJU",
    "研究员",
    "博士",
    "PhD",
    "professor",
    "Google",
    "DeepMind",
    "OpenAI",
    "Anthropic",
    "NVIDIA",
    "微软亚洲研究院",
    "MSRA",
]

PROFESSIONAL_CONTENT_TERMS = [
    "论文",
    "paper",
    "arxiv",
    "github",
    "代码",
    "复现",
    "实验",
    "benchmark",
    "dataset",
    "GPU",
    "CUDA",
    "kernel",
    "Triton",
    "MLSys",
    "vLLM",
    "SGLang",
    "Flash Attention",
    "architecture",
    "芯片",
    "系统",
    "强化学习",
    "world model",
    "VLM",
    "LLM",
    "agent",
    "Codex",
    "课程",
    "seminar",
    "FAI",
]

LOW_VALUE_TERMS = [
    "带货",
    "广告",
    "割韭菜",
    "私域",
    "营销",
    "机构测评",
    "免费领取",
    "加微领取",
    "一对一规划",
    "名额",
    "资料只开放",
    "点击下方卡片",
    "宝子",
    "报班",
    "情绪价值",
    "鸡汤",
    "博主",
    "知识付费",
]

LOW_SIGNAL_TITLE_TERMS = [
    "财务自由",
    "生活吗",
    "后来都怎么样了",
    "最大的感受",
    "性价比在下降",
    "意愿减弱",
    "不要入坑",
    "科研潜力",
]

MENTION_PATTERNS = [
    ("戴言", "Dai Yan / Princeton / FAI Seminar candidate"),
    ("FAI SEMINAR", "FAI Seminar research community"),
    ("FAI Seminar", "FAI Seminar research community"),
    ("姚班", "Tsinghua Yao Class candidate network"),
    ("普林斯顿", "Princeton research network"),
    ("Princeton", "Princeton research network"),
    ("韩松", "Song Han / MIT Han Lab"),
    ("MIT Han Lab", "MIT Han Lab"),
]


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def stable_id(prefix: str, *parts: str) -> str:
    raw = "|".join(str(part or "") for part in parts)
    return f"{prefix}_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]}"


def clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def clean_markdown(value: Any) -> str:
    text = str(value or "").replace("\u200b", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def rewrite_inline_media(text: str, media_assets: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    out = str(text or "")
    used_paths: set[str] = set()
    src_to_rel: dict[str, str] = {}
    for asset in media_assets:
        src = clean(asset.get("src"))
        rel = clean(asset.get("relative_path"))
        if src and rel:
            src_to_rel[src] = rel

    for src, rel in src_to_rel.items():
        pattern = re.escape(src)
        out = re.sub(rf"!\[[^\]]*\]\({pattern}\)", f"![[{rel}]]", out)
        if f"![[{rel}]]" in out:
            used_paths.add(rel)

    remaining = [
        asset for asset in media_assets
        if clean(asset.get("relative_path")) not in used_paths
    ]
    return out, remaining


def preferred_title(item: dict[str, Any]) -> str:
    detail = item.get("detail") or {}
    def normalize_title(value: Any) -> str:
        text = clean(value)
        if not text:
            return ""
        match = re.match(r"^(.{6,160}?)(?:\s+[一二三四五六七八九十]+、|\s+\d+\.\s+|\s+引言\s+|\s+Summary\s+\d+\.)", text)
        if match:
            text = match.group(1)
        return text[:180].strip()
    for value in (
        detail.get("page_heading"),
        detail.get("title"),
        item.get("title"),
        detail.get("actual_url"),
    ):
        text = normalize_title(value)
        if text and not text.startswith("https://"):
            return text
    return "Untitled Zhihu Capture"


def yaml_scalar(value: Any) -> str:
    text = str(value or "").replace('"', '\\"')
    return f'"{text}"'


def slugify(text: str, max_len: int = 80) -> str:
    text = clean(text)
    text = re.sub(r"[\\/:*?\"<>|#\[\]\n\r\t]", "-", text)
    text = re.sub(r"\s+", "-", text).strip("-")
    return (text[:max_len].strip("-") or "untitled")


def item_text(item: dict[str, Any]) -> str:
    cleaning = item.get("cleaning") or {}
    if cleaning.get("clean_markdown"):
        return clean_markdown(cleaning.get("clean_markdown"))
    detail = item.get("detail") or {}
    return clean(detail.get("body_text") or item.get("body_text") or item.get("excerpt") or "")


def has_effective_detail_text(item: dict[str, Any], min_chars: int = 280) -> bool:
    detail = item.get("detail") or {}
    text = clean(
        detail.get("body_markdown")
        or detail.get("body_text")
        or item.get("body_text")
        or item.get("excerpt")
        or ""
    )
    return len(text) >= min_chars


def clean_hard_failures(item: dict[str, Any]) -> list[str]:
    cleaning = item.get("cleaning") or {}
    quality = cleaning.get("quality_report") or {}
    failures = quality.get("hard_check_failures") or []
    return [str(failure) for failure in failures if str(failure).strip()]


def item_comments(item: dict[str, Any]) -> list[dict[str, Any]]:
    cleaning = item.get("cleaning") or {}
    if isinstance(cleaning.get("cleaned_comments"), list):
        return [
            {**comment, "text": clean(comment.get("text"))}
            for comment in cleaning.get("cleaned_comments")
            if isinstance(comment, dict) and clean(comment.get("text"))
        ]
    detail = item.get("detail") or {}
    comments = detail.get("comments") or []
    normalized = []
    for comment in comments:
        if isinstance(comment, dict):
            text = clean(comment.get("text"))
            if text:
                normalized.append({**comment, "text": text})
        else:
            text = clean(comment)
            if text:
                normalized.append({"text": text})
    return normalized


def item_images(item: dict[str, Any]) -> list[dict[str, Any]]:
    detail = item.get("detail") or {}
    images = detail.get("images") or item.get("images") or []
    return [img for img in images if isinstance(img, dict) and str(img.get("src") or "").startswith("http")]


def image_extension(url: str, content_type: str = "") -> str:
    base = url.lower().split("?")[0]
    for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
        if base.endswith(ext) or ext in base:
            return ".jpg" if ext == ".jpeg" else ext
    if "png" in content_type:
        return ".png"
    if "webp" in content_type:
        return ".webp"
    if "gif" in content_type:
        return ".gif"
    return ".jpg"


def download_images(images: list[dict[str, Any]], out_dir: Path, doc_id: str, *, max_images: int = 30) -> list[dict[str, Any]]:
    if not images:
        return []
    asset_dir = out_dir / "assets" / doc_id
    asset_dir.mkdir(parents=True, exist_ok=True)
    assets = []
    for idx, image in enumerate(images[:max_images], 1):
        url = str(image.get("src") or "")
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0 GetInformation private research clipper",
                    "Referer": "https://www.zhihu.com/",
                },
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = resp.read()
                content_type = resp.headers.get("content-type", "")
            if len(body) < 256:
                continue
            ext = image_extension(url, content_type)
            filename = f"image-{idx:02d}{ext}"
            path = asset_dir / filename
            path.write_bytes(body)
            assets.append({
                **image,
                "relative_path": f"assets/{doc_id}/{filename}",
                "local_path": str(path),
                "bytes": len(body),
                "placement": image.get("placement") or "unknown",
            })
        except Exception as exc:
            assets.append({**image, "download_error": str(exc), "placement": image.get("placement") or "unknown"})
    return assets


def identity_signals(item: dict[str, Any], text: str) -> list[str]:
    raw = " ".join([
        item.get("author_name") or "",
        item.get("title") or "",
        text[:3000],
        json.dumps(item.get("detail") or {}, ensure_ascii=False)[:2000],
    ])
    return [term for term in HIGH_TRUST_IDENTITY_TERMS if term.lower() in raw.lower()]


def content_terms(text: str) -> list[str]:
    lower = text.lower()
    return [term for term in PROFESSIONAL_CONTENT_TERMS if term.lower() in lower]


def low_value_hits(text: str) -> list[str]:
    return [term for term in LOW_VALUE_TERMS if term in text]


def quality_score(item: dict[str, Any], text: str, comments: list[dict[str, Any]]) -> tuple[int, list[str], list[str], list[str]]:
    ids = identity_signals(item, text)
    terms = content_terms(" ".join([item.get("title") or "", text, json.dumps(comments, ensure_ascii=False)[:3000]]))
    low = low_value_hits(" ".join([item.get("title") or "", text[:2000]]))
    score = 25
    score += min(30, len(set(terms)) * 4)
    score += min(25, len(set(ids)) * 5)
    if len(text) >= 1500:
        score += 10
    if len(text) >= 8000:
        score += 10
    if comments:
        score += min(10, len(comments) * 2)
    if re.search(r"https?://|github|arxiv|论文|代码|课程|专利|seminar", text, re.I):
        score += 8
    score -= min(35, len(low) * 12)
    score = max(0, min(100, score))
    tags = []
    if any(t.lower() in " ".join(terms).lower() for t in ["gpu", "cuda", "kernel", "triton", "芯片", "mlsys"]):
        tags.append("ai-infra")
    if any(t.lower() in " ".join(terms).lower() for t in ["paper", "论文", "arxiv", "benchmark", "dataset"]):
        tags.append("research-paper")
    if any(t.lower() in " ".join(terms).lower() for t in ["agent", "codex"]):
        tags.append("agent-workflow")
    if any(t.lower() in " ".join(terms).lower() for t in ["world model", "vlm", "强化学习"]):
        tags.append("frontier-ai")
    if any(t.lower() in " ".join(terms).lower() for t in ["课程", "seminar"]):
        tags.append("learning-path")
    return score, tags or ["private-source"], ids, low


def track_decision(score: int, ids: list[str], terms: list[str], low: list[str]) -> str:
    if low and score < 65:
        return "reject_low_value_or_marketing"
    if score >= 78 and ids:
        return "track_author_and_expand_channels"
    if score >= 70:
        return "track_content_and_verify_author"
    if score >= 55 and terms:
        return "keep_as_topic_evidence"
    return "watchlist_only"


def should_export_private_note(
    *,
    title: str,
    text: str,
    score: int,
    ids: list[str],
    terms: list[str],
    low: list[str],
    decision: str,
    min_score: int,
    include_watchlist: bool,
) -> tuple[bool, str]:
    if decision == "reject_low_value_or_marketing":
        return include_watchlist, "rejected_low_value_or_marketing"
    if score < min_score:
        return include_watchlist, "below_min_score"
    if decision == "watchlist_only" and not include_watchlist:
        return False, "watchlist_only"

    lower_title = title.lower()
    lower_text = text.lower()
    professional_term_count = len(set(terms))
    identity_count = len(set(ids))
    low_signal_title_hit = any(term.lower() in lower_title for term in LOW_SIGNAL_TITLE_TERMS)
    strong_research_markers = bool(re.search(r"arxiv|github|benchmark|dataset|cuda|kernel|triton|mlsys|seminar|论文|代码|复现|实验|推理|系统|架构", lower_text, re.I))

    if score < 80 and identity_count == 0 and professional_term_count < 5:
        return False, "insufficient_identity_or_professional_density"
    if low_signal_title_hit and not strong_research_markers and score < 85:
        return False, "low_signal_title_without_strong_research_markers"
    if low and score < 78:
        return False, "low_value_hits_present"
    return True, "accepted"


def item_author_profile(item: dict[str, Any]) -> dict[str, Any]:
    detail = item.get("detail") or {}
    cleaning = item.get("cleaning") or {}
    profile = {}
    for source in (item, detail, cleaning.get("author_profile") or {}, detail.get("author_profile") or {}):
        if not isinstance(source, dict):
            continue
        for key in ("author_name", "author_url", "author_headline", "author_badge", "author_bio", "author_profile_text"):
            value = clean(source.get(key))
            if value and not profile.get(key):
                profile[key] = value
    return profile


def upsert_person_candidate(
    conn: sqlite3.Connection,
    *,
    platform: str,
    name: str,
    url: str,
    score: int,
    priority: str,
    raw: dict[str, Any],
) -> str | None:
    if not (name or url):
        return None
    person_id = stable_id(f"person_{platform}", url or name)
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
            name or url,
            priority,
            min(100, score),
            json.dumps(raw, ensure_ascii=False),
        ),
    )
    if url:
        conn.execute(
            """
            INSERT INTO person_channels (id, parent_person_id, platform, handle, url, verification_status, raw_json)
            VALUES (?, ?, ?, ?, ?, 'needs_url_check', ?)
            ON CONFLICT(id) DO UPDATE SET
              handle=excluded.handle,
              url=excluded.url,
              raw_json=excluded.raw_json
            """,
            (
                stable_id("person_channel", person_id, platform, url),
                person_id,
                platform,
                name,
                url,
                json.dumps(raw, ensure_ascii=False),
            ),
        )
    return person_id


def write_person_and_tasks(conn: sqlite3.Connection, item: dict[str, Any], text: str, score: int, ids: list[str], terms: list[str], note_path: Path) -> None:
    author_profile = item_author_profile(item)
    author_name = clean(author_profile.get("author_name") or item.get("author_name"))
    author_url = clean(author_profile.get("author_url") or item.get("author_url"))
    url = clean(item.get("url") or (item.get("detail") or {}).get("actual_url"))
    title = preferred_title(item)
    ts = now_iso()
    author_person_id = None
    if author_name or author_url:
        raw = {
            "platform": "zhihu",
            "author_name": author_name,
            "author_url": author_url,
            "author_profile": author_profile,
            "source_item_url": url,
            "identity_signals": ids,
            "professional_terms": terms,
            "studyos_note": str(note_path),
            "source": "export_zhihu_to_studyos",
        }
        author_person_id = upsert_person_candidate(
            conn,
            platform="zhihu",
            name=author_name,
            url=author_url,
            score=score,
            priority="p1" if score >= 78 and ids else "p2",
            raw=raw,
        )
        if score >= 65:
            query = f"{author_name} {author_url} blog GitHub Google Scholar LinkedIn 论文 实验室"
            conn.execute(
                """
                INSERT INTO exploration_tasks
                  (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope, query, rationale, task_json, created_at, updated_at)
                VALUES (?, 'topic_personal_feed', NULL, 'zhihu_author_channel_expansion', 'candidate', ?, 'private_personalized', ?, ?, ?, ?, ?)
                ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
                  priority=excluded.priority,
                  rationale=excluded.rationale,
                  task_json=excluded.task_json,
                  updated_at=excluded.updated_at
                """,
                (
                    stable_id("explore", "zhihu_author_channel_expansion", query),
                    "p1" if score >= 78 and ids else "p2",
                    query,
                    "High-value Zhihu author or commenter candidate. Verify identity, filter marketing/impersonation, and discover blog/GitHub/Scholar/LinkedIn/lab channels before promotion.",
                    json.dumps(raw, ensure_ascii=False),
                    ts,
                    ts,
                ),
            )

    for comment in item_comments(item):
        comment_text = clean(comment.get("text"))
        commenter_name = clean(comment.get("author_name"))
        commenter_url = clean(comment.get("author_url"))
        comment_terms = content_terms(comment_text)
        comment_ids = [term for term in HIGH_TRUST_IDENTITY_TERMS if term.lower() in " ".join([commenter_name, comment_text]).lower()]
        comment_score = min(100, 20 + len(set(comment_terms)) * 6 + len(set(comment_ids)) * 8 + (15 if commenter_url else 0) + (10 if len(comment_text) >= 160 else 0))
        if comment_score < 58 or not (commenter_name or commenter_url or comment_terms):
            continue
        comment_raw = {
            "commenter_name": commenter_name,
            "commenter_url": commenter_url,
            "comment_score": comment_score,
            "comment_terms": comment_terms,
            "comment_identity_signals": comment_ids,
            "comment_text": comment_text,
            "comment_meta_text": clean(comment.get("meta_text")),
            "source_title": title,
            "source_url": url,
            "studyos_note": str(note_path),
            "source": "export_zhihu_to_studyos",
        }
        commenter_person_id = upsert_person_candidate(
            conn,
            platform="zhihu",
            name=commenter_name,
            url=commenter_url,
            score=comment_score,
            priority="p1" if comment_score >= 75 else "p2",
            raw={"platform": "zhihu", **comment_raw},
        )
        if author_person_id and commenter_person_id and author_person_id != commenter_person_id:
            conn.execute(
                """
                INSERT INTO person_edges
                  (id, from_person_id, to_person_id, edge_type, confidence, evidence, first_seen_at, last_seen_at)
                VALUES (?, ?, ?, 'commented_on_private_source', ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  confidence=max(person_edges.confidence, excluded.confidence),
                  evidence=excluded.evidence,
                  last_seen_at=excluded.last_seen_at
                """,
                (
                    stable_id("person_edge", author_person_id, commenter_person_id, url, "commented_on_private_source"),
                    author_person_id,
                    commenter_person_id,
                    min(0.95, 0.45 + (comment_score / 200)),
                    json.dumps(comment_raw, ensure_ascii=False),
                    ts,
                    ts,
                ),
            )
        query = f"{commenter_name} {commenter_url} {comment_text[:80]} blog GitHub Google Scholar LinkedIn"
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope, query, rationale, task_json, created_at, updated_at)
            VALUES (?, 'topic_personal_feed', NULL, 'zhihu_commenter_channel_expansion', 'candidate', ?, 'private_personalized', ?, ?, ?, ?, ?)
            ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
              priority=excluded.priority,
              rationale=excluded.rationale,
              task_json=excluded.task_json,
              updated_at=excluded.updated_at
            """,
                (
                    stable_id("explore", "zhihu_commenter_channel_expansion", query),
                    "p1" if comment_score >= 75 else "p2",
                    query,
                    "High-value Zhihu commenter candidate. Verify identity and discover public channels only if the comment contains technical/research/build evidence.",
                    json.dumps(comment_raw, ensure_ascii=False),
                    ts,
                    ts,
                ),
        )

    for mention, reason in MENTION_PATTERNS:
        if mention.lower() not in text.lower():
            continue
        query = f"{mention} {reason} Google Scholar GitHub homepage lab papers talks"
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope, query, rationale, task_json, created_at, updated_at)
            VALUES (?, 'topic_personal_feed', NULL, 'mentioned_person_or_org_expansion', 'candidate', 'p1', 'private_personalized', ?, ?, ?, ?, ?)
            ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
              rationale=excluded.rationale,
              task_json=excluded.task_json,
              updated_at=excluded.updated_at
            """,
            (
                stable_id("explore", "mentioned_person_or_org_expansion", query),
                query,
                "High-value person/org mentioned inside private Zhihu evidence. Expand public channels and verify through official/scholar/lab sources.",
                json.dumps({"mention": mention, "reason": reason, "source_title": title, "source_url": url, "studyos_note": str(note_path)}, ensure_ascii=False),
                ts,
                ts,
            ),
        )


def render_note(item: dict[str, Any], text: str, comments: list[dict[str, Any]], media_assets: list[dict[str, Any]], score: int, tags: list[str], ids: list[str], low: list[str], decision: str) -> str:
    detail = item.get("detail") or {}
    author_profile = item_author_profile(item)
    title = preferred_title(item)
    url = clean(item.get("url") or detail.get("actual_url"))
    author_name = clean(author_profile.get("author_name") or item.get("author_name"))
    author_url = clean(author_profile.get("author_url") or item.get("author_url"))
    doc_id = stable_id("doc_private", "zhihu", url, title)
    feed_item_id = stable_id("pfeed", "zhihu", url, title, author_name)
    now = dt.date.today().isoformat()
    text, remaining_media_assets = rewrite_inline_media(text, media_assets)
    properties = [
        "---",
        f"title: {yaml_scalar(title)}",
        "tags:",
        "  - getinformation/private-source",
        "  - zhihu",
        *[f"  - {tag}" for tag in tags],
        f"created: {now}",
        "platform: zhihu",
        "privacy_scope: private_personalized",
        f"source_url: {yaml_scalar(url)}",
        f"author_name: {yaml_scalar(author_name)}",
        f"author_url: {yaml_scalar(author_url)}",
        f"author_headline: {yaml_scalar(author_profile.get('author_headline') or '')}",
        f"author_badge: {yaml_scalar(author_profile.get('author_badge') or '')}",
        f"quality_score: {score}",
        f"track_decision: {decision}",
        f"source_document_id: {doc_id}",
        f"feed_item_id: {feed_item_id}",
        "publishable: false",
        "---",
        "",
    ]
    lines = properties
    lines += [
        f"# {title}",
        "",
        "> [!warning]- Private Source Scope",
        f"> {NOTICE}",
        "> 这份笔记来自你的本机登录态/收藏夹，只进入私人研究与 StudyOS dropzone；公开输出前必须重新用公开来源交叉验证。",
        "",
        "## Source",
        "",
        f"- 原文: {url or '(missing URL)'}",
        f"- 作者: {author_name or '(unknown)'}" + (f" ({author_url})" if author_url else ""),
        f"- 作者画像: {author_profile.get('author_headline') or author_profile.get('author_badge') or author_profile.get('author_bio') or 'needs profile expansion'}",
        f"- 质量分: {score}",
        f"- 跟踪决策: `{decision}`",
        f"- 身份线索: {', '.join(ids) if ids else 'needs verification'}",
        f"- 低价值/营销风险: {', '.join(low) if low else 'none detected'}",
        "",
    ]
    if remaining_media_assets:
        lines += ["## Media Assets", ""]
        for asset in remaining_media_assets:
            rel = asset.get("relative_path")
            src = asset.get("src")
            if rel:
                lines += [f"![[{rel}]]", "", f"- Source image: {src}", ""]
            else:
                lines += [f"- Image URL: {src} ({asset.get('download_error', 'not downloaded')})"]
        lines.append("")
    lines += [
        "## Why It Matters",
        "",
        "- 这条内容被保存为私人兴趣证据；系统会继续验证作者身份、外部来源、相关论文/项目和可复现实验价值。",
        "- 如果作者/评论者显示出高校、实验室、论文、代码、硬核系统经验，会进入人物图谱候选和多渠道追踪任务。",
        "",
        "## Original",
        "",
        text,
        "",
    ]
    if comments:
        lines += ["## High-Value Comments", ""]
        for idx, comment in enumerate(comments[:12], 1):
            ctext = clean(comment.get("text"))
            if not ctext:
                continue
            commenter_name = clean(comment.get("author_name")) or "unknown commenter"
            commenter_url = clean(comment.get("author_url"))
            heading = f"### Comment {idx} — {commenter_name}"
            lines += [heading, ""]
            if commenter_url:
                lines += [f"- 用户: [{commenter_name}]({commenter_url})", ""]
            else:
                lines += ["- 用户链接: missing; needs profile expansion", ""]
            meta_text = clean(comment.get("meta_text"))
            if meta_text:
                lines += [f"- 元信息: {meta_text}", ""]
            if comment.get("like_count"):
                lines += [f"- 互动强度: like_or_reply_count={comment.get('like_count')}", ""]
            lines += [ctext, ""]
    lines += [
        "## Follow-Up Tasks",
        "",
        "- [ ] 验证作者身份：学校/实验室/公司/论文/GitHub/LinkedIn/个人博客。",
        "- [ ] 查找本文中出现的人名、课程、seminar、项目和论文。",
        "- [ ] 如果是技术文章，生成 reproduction / experiment blueprint。",
        "- [ ] 如果是人物线索，加入 candidate people graph，等待多来源验证后 promotion。",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--vault", default="/Users/mengqingliu/StudyOS")
    parser.add_argument("--dropzone", default="_Inbox/Dropzone/zhihu")
    parser.add_argument("--runtime-db", default="data/runtime.sqlite")
    parser.add_argument("--min-score", type=int, default=55)
    parser.add_argument("--include-watchlist", action="store_true")
    args = parser.parse_args()

    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    items = []
    observed_keys: set[str] = set()
    seen_export_candidates: set[str] = set()
    for source_name in ("collection", "home_feed"):
        block = payload.get(source_name, {}) or {}
        for raw_item in block.get("items") or []:
            item = {**raw_item, "source_kind": raw_item.get("source_kind") or source_name}
            item_key = clean(item.get("url") or (item.get("detail") or {}).get("actual_url") or item.get("title"))
            if item_key:
                observed_keys.add(item_key)
            if not has_effective_detail_text(item):
                continue
            dedupe_key = item_key or stable_id("zhihu_export_candidate", source_name, preferred_title(item))
            if dedupe_key in seen_export_candidates:
                continue
            seen_export_candidates.add(dedupe_key)
            items.append(item)
        for raw_item in block.get("detail_items") or []:
            item = {**raw_item, "source_kind": raw_item.get("source_kind") or source_name}
            item_key = clean(item.get("url") or (item.get("detail") or {}).get("actual_url") or item.get("title"))
            if item_key:
                observed_keys.add(item_key)
            dedupe_key = item_key or stable_id("zhihu_export_candidate", source_name, preferred_title(item))
            if dedupe_key in seen_export_candidates:
                continue
            seen_export_candidates.add(dedupe_key)
            items.append(item)
    out_dir = Path(args.vault) / args.dropzone / dt.date.today().isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(args.runtime_db, timeout=30)
    conn.execute("PRAGMA busy_timeout=30000")
    exported = []
    review_queue = []
    processed_keys: set[str] = set()
    try:
        for item in items:
            title = preferred_title(item)
            item_url = clean(item.get("url") or (item.get("detail") or {}).get("actual_url"))
            item_key = item_url or title
            if item_key:
                processed_keys.add(str(item_key))
            if clean(item.get("detail_status")) == "mismatched_answer_route" and not has_effective_detail_text(item):
                review_queue.append({
                    "title": title,
                    "url": item_url,
                    "reason": "mismatched_answer_route",
                    "detail": (item.get("detail") or {}).get("route_mismatch") or {},
                })
                continue
            hard_failures = clean_hard_failures(item)
            if hard_failures:
                review_queue.append({
                    "title": title,
                    "url": item_url,
                    "reason": "cleaner_hard_check_failed",
                    "hard_check_failures": hard_failures,
                })
                continue
            text = item_text(item)
            comments = item_comments(item)
            score, tags, ids, low = quality_score(item, text, comments)
            terms = content_terms(" ".join([item.get("title") or "", text]))
            decision = track_decision(score, ids, terms, low)
            allow_export, reject_reason = should_export_private_note(
                title=title,
                text=text,
                score=score,
                ids=ids,
                terms=terms,
                low=low,
                decision=decision,
                min_score=args.min_score,
                include_watchlist=args.include_watchlist,
            )
            if not allow_export:
                review_queue.append({
                    "title": title,
                    "url": item_url,
                    "reason": reject_reason,
                    "score": score,
                    "decision": decision,
                })
                continue
            note_path = out_dir / f"{slugify(title)}.md"
            doc_id = stable_id("doc_private", "zhihu", item_url, title)
            media_assets = download_images(item_images(item), out_dir, doc_id)
            note_path.write_text(render_note(item, text, comments, media_assets, score, tags, ids, low, decision), encoding="utf-8")
            write_person_and_tasks(conn, item, text, score, ids, terms, note_path)
            exported.append({
                "title": title,
                "url": item_url,
                "path": str(note_path),
                "score": score,
                "decision": decision,
                "media_assets": len([asset for asset in media_assets if asset.get("relative_path")]),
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
    for row in existing_exported:
        key = row.get("url") or row.get("path") or row.get("title")
        if key and str(key) not in processed_keys:
            merged_exported_by_url[str(key)] = row
    for row in exported:
        key = row.get("url") or row.get("path") or row.get("title")
        if key:
            merged_exported_by_url[str(key)] = row
    exported_keys = set(merged_exported_by_url)
    merged_review_by_url: dict[str, dict[str, Any]] = {}
    for row in existing_review:
        key = row.get("url") or row.get("title")
        reason = clean(row.get("reason"))
        if (
            key
            and reason in ACTIONABLE_REVIEW_REASONS
            and str(key) in observed_keys
            and str(key) not in processed_keys
            and str(key) not in exported_keys
        ):
            merged_review_by_url[str(key)] = row
    for row in review_queue:
        key = row.get("url") or row.get("title")
        if key and str(key) not in exported_keys:
            merged_review_by_url[str(key)] = row
    merged_exported = list(merged_exported_by_url.values())
    merged_review = list(merged_review_by_url.values())
    exported_paths = {Path(row["path"]).resolve() for row in merged_exported if row.get("path")}
    stale_paths = [
        path
        for path in sorted(out_dir.glob("*.md"))
        if path.resolve() not in exported_paths
    ]
    stale_dir = out_dir / "_stale"
    archived_stale: list[str] = []
    if stale_paths:
        stale_dir.mkdir(parents=True, exist_ok=True)
        for path in stale_paths:
            target = stale_dir / path.name
            if target.exists():
                stem = target.stem
                suffix = target.suffix
                counter = 2
                while True:
                    alt = stale_dir / f"{stem}--{counter}{suffix}"
                    if not alt.exists():
                        target = alt
                        break
                    counter += 1
            shutil.move(str(path), str(target))
            archived_stale.append(str(target))
    manifest.write_text(
        json.dumps(
            {
                "input": args.input,
                "inputs": sorted(set([*existing_inputs, args.input])),
                "exported": merged_exported,
                "entries": merged_exported,
                "review_queue": merged_review,
                "stale_files": archived_stale,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(json.dumps({"status": "ok", "out_dir": str(out_dir), "exported": len(exported), "review_queue": len(review_queue), "manifest": str(manifest)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
