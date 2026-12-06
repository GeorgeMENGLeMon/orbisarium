#!/usr/bin/env python3
"""Snapshot logged-in Zhihu collections through Safari Accessibility.

This collector reads the accessibility tree of Safari. It does not read cookies,
passwords, local browser profile files, or Safari storage. Safari must already
be logged in to Zhihu.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ApplicationServices import AXUIElementCopyAttributeValue, AXUIElementCreateApplication

if os.environ.get("GETINFO_ALLOW_FOREGROUND_BROWSER", "0") != "1":
    raise SystemExit(
        "[getinfo] zhihu_safari_ax_collection_snapshot.py is disabled by default because it can control foreground Safari. "
        "Set GETINFO_ALLOW_FOREGROUND_BROWSER=1 only for an explicit interactive recovery flow."
    )


CONTENT_URL_RE = re.compile(
    r"(zhihu\.com/question/\d+/answer/\d+|zhuanlan\.zhihu\.com/p/\d+|zhihu\.com/pin/\d+)"
)
AUTHOR_URL_RE = re.compile(r"zhihu\.com/(people|org)/")
NOISE_TITLES = {
    "知乎",
    "关注",
    "推荐",
    "热榜",
    "专栏",
    "圈子 New",
    "付费咨询",
    "知学堂",
    "直答",
    "创作中心",
    "查看全部",
    "我的收藏",
    "学习",
    "科普学习",
    "大牛科普",
    "cpp",
    "留学",
}


@dataclass(frozen=True)
class AxNode:
    role: str
    title: str
    value: str
    description: str
    url: str


def run_osascript(script: str, *, timeout: int = 30) -> str:
    result = subprocess.run(
        ["osascript"],
        input=script,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())
    return result.stdout.strip()


def frontmost_bundle_id() -> str:
    try:
        return run_osascript(
            """
            tell application "System Events"
              set frontApp to first application process whose frontmost is true
              return bundle identifier of frontApp
            end tell
            """,
            timeout=5,
        )
    except RuntimeError:
        return ""


def restore_frontmost_app(bundle_id: str) -> None:
    if not bundle_id or bundle_id == "com.apple.Safari":
        return
    try:
        run_osascript(f'tell application id "{bundle_id}" to activate', timeout=5)
    except RuntimeError:
        pass


def safari_create_working_tab() -> None:
    run_osascript(
        """
        tell application "Safari"
          if (count of windows) is 0 then
            make new document with properties {URL:"about:blank"}
          else
            tell front window
              set current tab to (make new tab with properties {URL:"about:blank"})
            end tell
          end if
        end tell
        """,
        timeout=10,
    )


def safari_open(url: str, wait_seconds: float) -> None:
    run_osascript(
        f"""
        tell application "Safari"
          set URL of current tab of front window to "{url}"
        end tell
        """,
        timeout=10,
    )
    time.sleep(wait_seconds)


def safari_close_if_collection(collection_url: str) -> None:
    marker = collection_url.replace("https://", "").replace("http://", "")
    run_osascript(
        f"""
        tell application "Safari"
          try
            set currentUrl to URL of current tab of front window
            if currentUrl contains "{marker}" then close current tab of front window
          end try
        end tell
        """,
        timeout=10,
    )


def ax_attr(element: Any, name: str) -> Any:
    try:
        err, value = AXUIElementCopyAttributeValue(element, name, None)
    except Exception:
        return None
    return value if err == 0 else None


def safari_pid() -> int:
    raw = subprocess.check_output(["pgrep", "-x", "Safari"], text=True)
    return int(raw.splitlines()[0])


def flatten_safari_ax(max_depth: int = 28) -> list[AxNode]:
    app = AXUIElementCreateApplication(safari_pid())
    windows = ax_attr(app, "AXWindows") or ax_attr(app, "AXChildren") or []
    nodes: list[AxNode] = []

    def walk(element: Any, depth: int) -> None:
        role = str(ax_attr(element, "AXRole") or "")
        title = str(ax_attr(element, "AXTitle") or "")
        value = str(ax_attr(element, "AXValue") or "")
        description = str(ax_attr(element, "AXDescription") or "")
        url = str(ax_attr(element, "AXURL") or "")
        if role in {"AXLink", "AXHeading", "AXStaticText", "AXButton", "AXImage"} or url:
            nodes.append(
                AxNode(
                    role=role,
                    title=clean_text(title),
                    value=clean_text(value),
                    description=clean_text(description),
                    url=url,
                )
            )
        if depth >= max_depth:
            return
        for child in ax_attr(element, "AXChildren") or []:
            walk(child, depth + 1)

    for window in windows[:1]:
        walk(window, 0)
    return nodes


def clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("\u200b", " ")).strip()


def visible_name(node: AxNode) -> str:
    return clean_text(node.title or node.value or node.description)


def is_content_link(node: AxNode) -> bool:
    name = visible_name(node)
    return node.role == "AXLink" and bool(name) and bool(CONTENT_URL_RE.search(node.url))


def extract_page_items(nodes: list[AxNode], page: int) -> list[dict[str, Any]]:
    starts = [idx for idx, node in enumerate(nodes) if is_content_link(node)]
    items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for pos, start in enumerate(starts):
        link = nodes[start]
        title = visible_name(link)
        if title in NOISE_TITLES or link.url in seen_urls:
            continue
        end = starts[pos + 1] if pos + 1 < len(starts) else len(nodes)
        segment = nodes[start:end]
        author_name = ""
        author_url = ""
        for node in segment[1:8]:
            if node.role == "AXLink" and AUTHOR_URL_RE.search(node.url):
                author_name = visible_name(node)
                author_url = node.url
                break
        text_parts = [
            visible_name(node)
            for node in segment
            if node.role in {"AXStaticText", "AXHeading"} and visible_name(node)
        ]
        segment_text = clean_text(" ".join(text_parts))
        # Drop duplicated title/author prefix noise while keeping the answer excerpt.
        answer_excerpt = segment_text
        for prefix in [title, author_name]:
            if prefix:
                answer_excerpt = clean_text(answer_excerpt.replace(prefix, " ", 1))
        vote_match = re.search(r"(?:赞同|已赞同)\s*([0-9.万]+)", segment_text)
        comment_match = re.search(r"([0-9.万]+)\s*条评论", segment_text)
        seen_urls.add(link.url)
        items.append(
            {
                "collection_page": page,
                "title": title,
                "url": link.url,
                "author_name": author_name,
                "author_url": author_url,
                "answer_excerpt": answer_excerpt[:1500],
                "vote_up": vote_match.group(1) if vote_match else "",
                "comments": comment_match.group(1) if comment_match else "",
                "privacy_level": "private_personalized",
                "publishable": False,
            }
        )
    return items


def score_item(item: dict[str, Any]) -> dict[str, Any]:
    text = f"{item.get('title', '')} {item.get('answer_excerpt', '')}".lower()
    tags: list[str] = []
    score = 0
    rules = [
        (18, "ai_infra", ("cuda", "gpu", "kernel", "vllm", "sglang", "kv cache", "flashattention", "mlsys", "推理", "算子")),
        (16, "agent_workflow", ("agent", "react", "智能体", "claude", "codex", "workflow", "harness")),
        (14, "research_learning", ("论文", "paper", "arxiv", "课程", "cs336", "cmu", "stanford", "数学", "数值分析", "optimization")),
        (12, "lab_admissions", ("phd", "博士", "招生", "申请", "cmu", "berkeley", "清华", "mit", "deepmind", "实验室")),
        (10, "finance_quant", ("量化", "finance", "two sigma", "kronos", "金融", "交易")),
        (8, "software_systems", ("typescript", "rust", "go", "编译", "数据库", "c++", "算法竞赛")),
    ]
    for points, tag, keywords in rules:
        if any(keyword in text for keyword in keywords):
            score += points
            tags.append(tag)
    if item.get("vote_up"):
        score += 4
    if item.get("author_name") in {"陈天奇", "苏剑林", "李博杰", "张景昭", "钱辰Chen Qian"}:
        score += 8
        tags.append("intelligence_person")
    status = "valuable" if score >= 16 else "review" if score >= 8 else "low_priority"
    return {"value_score": score, "tags": sorted(set(tags)), "status": status}


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def write_markdown(path: Path, collection_url: str, rows: list[dict[str, Any]]) -> None:
    valuable = [row for row in rows if row.get("status") == "valuable"]
    people: dict[str, dict[str, Any]] = {}
    for row in valuable:
        if row.get("author_name") and row.get("author_url"):
            person = people.setdefault(
                row["author_url"],
                {"name": row["author_name"], "url": row["author_url"], "count": 0, "tags": set()},
            )
            person["count"] += 1
            person["tags"].update(row.get("tags", []))

    lines = [
        "# Zhihu Collection Intelligence Snapshot",
        "",
        f"Source: `{collection_url}`",
        f"Captured at: `{datetime.now(timezone.utc).isoformat()}`",
        f"Total unique items: `{len(rows)}`",
        f"Valuable items: `{len(valuable)}`",
        "",
        "Privacy: `private_personalized`",
        "",
        "## Intelligence People Candidates",
        "",
    ]
    for person in sorted(people.values(), key=lambda x: (-x["count"], x["name"]))[:80]:
        tags = ", ".join(sorted(person["tags"]))
        lines.append(f"- [{person['name']}]({person['url']}) · items: {person['count']} · tags: {tags}")
    lines.extend(["", "## Valuable Items", ""])
    for idx, item in enumerate(valuable, start=1):
        tags = ", ".join(item.get("tags", []))
        lines.extend(
            [
                f"### {idx}. {item['title']}",
                "",
                f"- URL: {item['url']}",
                f"- Author: [{item.get('author_name', '')}]({item.get('author_url', '')})",
                f"- Page: {item['collection_page']}",
                f"- Score: {item['value_score']}",
                f"- Tags: {tags}",
                f"- Votes: {item.get('vote_up', '')}",
                f"- Comments: {item.get('comments', '')}",
                f"- Excerpt: {item.get('answer_excerpt', '')}",
                "",
            ]
        )
    path.write_text("\n".join(lines), encoding="utf-8")


def capture_collection(
    collection_url: str,
    start_page: int,
    pages: int,
    wait_seconds: float,
    *,
    restore_bundle_id: str,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    end_page = start_page + pages - 1
    for page in range(start_page, end_page + 1):
        url = f"{collection_url}?page={page}"
        print(f"capturing page {page}/{end_page}: {url}", flush=True)
        safari_open(url, wait_seconds)
        restore_frontmost_app(restore_bundle_id)
        nodes = flatten_safari_ax()
        page_items = extract_page_items(nodes, page)
        print(f"  items: {len(page_items)}", flush=True)
        rows.extend(page_items)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--collection-url", required=True)
    parser.add_argument("--start-page", type=int, default=1)
    parser.add_argument("--pages", type=int, required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--wait-seconds", type=float, default=3.5)
    parser.add_argument("--keep-tab", action="store_true")
    parser.add_argument("--no-restore-front-app", action="store_true")
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    original_front_app = frontmost_bundle_id()
    safari_create_working_tab()
    try:
        rows = capture_collection(
            args.collection_url,
            args.start_page,
            args.pages,
            args.wait_seconds,
            restore_bundle_id="" if args.no_restore_front_app else original_front_app,
        )
    finally:
        if not args.keep_tab:
            try:
                safari_close_if_collection(args.collection_url)
            except RuntimeError as exc:
                print(f"warning: failed to close Safari working tab: {exc}", flush=True)
        if not args.no_restore_front_app:
            restore_frontmost_app(original_front_app)

    by_url: dict[str, dict[str, Any]] = {}
    for row in rows:
        row.update(score_item(row))
        by_url.setdefault(row["url"], row)
    deduped = list(by_url.values())
    write_jsonl(output_dir / "items.jsonl", deduped)
    write_jsonl(
        output_dir / "valuable-items.jsonl",
        [row for row in deduped if row.get("status") == "valuable"],
    )
    write_markdown(output_dir / "intelligence-summary.md", args.collection_url, deduped)
    print(f"saved {len(deduped)} unique items to {output_dir}")


if __name__ == "__main__":
    main()
