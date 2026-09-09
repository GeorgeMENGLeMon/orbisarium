#!/usr/bin/env python3
"""Collect detail pages for high-value Zhihu personal feed items.

The first implementation uses Safari Accessibility, so it can reuse the user's
already logged-in Safari session without reading cookies, passwords, or browser
storage. The database writes are intentionally adapter-neutral: a future Zhihu
OpenAPI detail fetcher can write the same tables.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

try:
    from ApplicationServices import AXUIElementCopyAttributeValue, AXUIElementCreateApplication
except ImportError:  # pragma: no cover - non-macOS development environments
    AXUIElementCopyAttributeValue = None
    AXUIElementCreateApplication = None

from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.source_documents.page_avail import apply_notice
from getinfo.utils import utc_now

FOREGROUND_BROWSER_FETCHERS = {"safari_ax", "chrome_ax", "chrome_js"}


def require_foreground_browser_permission(fetcher: str) -> None:
    if fetcher not in FOREGROUND_BROWSER_FETCHERS:
        return
    if os.environ.get("GETINFO_ALLOW_FOREGROUND_BROWSER", "0") == "1":
        return
    raise RuntimeError(
        "foreground Safari/Chrome control is disabled; set "
        "GETINFO_ALLOW_FOREGROUND_BROWSER=1 only for an explicit interactive recovery flow"
    )


NOISE_TEXT = {
    "知乎",
    "首页",
    "会员",
    "发现",
    "等你来答",
    "登录",
    "注册",
    "关注",
    "推荐",
    "热榜",
    "专栏",
    "写回答",
    "发布",
    "赞同",
    "添加评论",
    "分享",
    "收藏",
    "喜欢",
    "收起",
    "更多",
    "举报",
}

ZH_LINK_RE = re.compile(r"https?://[^\s)）>\"]+")
DEFAULT_ZHIHU_OPENAPI_BASE_URL = "https://developer.zhihu.com"
DEFAULT_PLAYWRIGHT_PROFILE_DIR = Path(".secrets/browser-profiles/zhihu")


@dataclass(frozen=True)
class AxNode:
    role: str
    title: str
    value: str
    description: str
    url: str


def digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("\u200b", " ")).strip()


def canonical_zhihu_url(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/")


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


def safari_close_current_tab() -> None:
    run_osascript(
        """
        tell application "Safari"
          try
            close current tab of front window
          end try
        end tell
        """,
        timeout=10,
    )


def chrome_create_working_tab(url: str, wait_seconds: float) -> str:
    script = f"""
    tell application "Google Chrome"
      if (count of windows) is 0 then make new window
      set newTab to make new tab at end of tabs of front window with properties {{URL:{json.dumps(url)}}}
      set active tab index of front window to (count of tabs of front window)
      delay {wait_seconds}
      return id of newTab
    end tell
    """
    return run_osascript(script, timeout=max(15, int(wait_seconds) + 10))


def chrome_create_blank_working_tab() -> None:
    run_osascript(
        """
        tell application "Google Chrome"
          if (count of windows) is 0 then make new window
          set newTab to make new tab at end of tabs of front window with properties {URL:"about:blank"}
          set active tab index of front window to (count of tabs of front window)
        end tell
        """,
        timeout=10,
    )


def chrome_open(url: str, wait_seconds: float) -> None:
    run_osascript(
        f"""
        tell application "Google Chrome"
          activate
          if (count of windows) is 0 then make new window
          set URL of active tab of front window to {json.dumps(url)}
        end tell
        """,
        timeout=10,
    )
    time.sleep(wait_seconds)


def chrome_close_active_tab() -> None:
    try:
        run_osascript(
            """
            tell application "Google Chrome"
              close active tab of front window
            end tell
            """,
            timeout=10,
        )
    except RuntimeError:
        pass


def chrome_execute_detail_js() -> dict[str, Any]:
    js = r"""
    (() => {
      const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
      const article =
        document.querySelector('.Post-RichTextContainer') ||
        document.querySelector('.RichContent-inner') ||
        document.querySelector('.RichText') ||
        document.querySelector('article') ||
        document.body;
      const links = Array.from(article.querySelectorAll('a[href]')).map(a => ({
        text: clean(a.innerText || a.textContent || ''),
        href: a.href
      }));
      const images = Array.from(article.querySelectorAll('img[src]')).map(img => ({
        src: img.currentSrc || img.src,
        alt: clean(img.alt || '')
      }));
      return JSON.stringify({
        title: clean(document.querySelector('h1')?.innerText || document.title || ''),
        bodyText: clean(article.innerText || article.textContent || ''),
        url: location.href,
        links,
        images
      });
    })()
    """
    script = f"""
    tell application "Google Chrome"
      return execute active tab of front window javascript {json.dumps(js)}
    end tell
    """
    raw = run_osascript(script, timeout=30)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Chrome returned non-JSON detail payload: {raw[:200]}") from exc
    return data if isinstance(data, dict) else {}


def chrome_fetch_detail(url: str, wait_seconds: float) -> dict[str, Any]:
    chrome_create_working_tab(url, wait_seconds)
    return chrome_execute_detail_js()


def playwright_script_path() -> Path:
    return Path(__file__).resolve().with_name("zhihu_playwright_detail.mjs")


def ensure_playwright_ready(repo_root: Path) -> None:
    if (repo_root / "node_modules" / "playwright-core").exists():
        return
    raise RuntimeError(
        "playwright-core is not installed. Run `npm install` in the repo root first. "
        "The collector uses system Chrome plus a dedicated profile, so no browser cookies "
        "are read from your daily browser."
    )


def playwright_profile_fetch_detail(
    url: str,
    *,
    profile_dir: Path,
    browser: str,
    headless: bool,
    timeout_ms: int,
    screenshot_path: Path | None,
) -> dict[str, Any]:
    repo_root = Path(__file__).resolve().parents[1]
    ensure_playwright_ready(repo_root)
    profile_dir.mkdir(parents=True, exist_ok=True)
    command = [
        "node",
        str(playwright_script_path()),
        "--url",
        url,
        "--profile-dir",
        str(profile_dir),
        "--browser",
        browser,
        "--timeout-ms",
        str(timeout_ms),
        "--headless" if headless else "--headed",
    ]
    if screenshot_path is not None:
        command.extend(["--screenshot", str(screenshot_path)])
    env = os.environ.copy()
    result = subprocess.run(
        command,
        cwd=repo_root,
        text=True,
        capture_output=True,
        timeout=max(30, int(timeout_ms / 1000) + 20),
        check=False,
        env=env,
    )
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip()[:2000])
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Playwright returned non-JSON detail payload: {result.stdout[:500]}") from exc
    return payload if isinstance(payload, dict) else {}


def zhihu_search_endpoint() -> str:
    import os

    explicit = os.getenv("ZHIHU_ZHIHU_SEARCH_URL", "").strip()
    if explicit:
        return explicit
    base_url = os.getenv("ZHIHU_OPENAPI_BASE_URL", DEFAULT_ZHIHU_OPENAPI_BASE_URL).strip()
    return f"{base_url.rstrip('/')}/api/v1/content/zhihu_search"


def zhihu_search_api(query: str, count: int = 10) -> dict[str, Any]:
    import os

    secret = os.getenv("ZHIHU_ACCESS_SECRET", "").strip()
    if not secret:
        raise RuntimeError("Set ZHIHU_ACCESS_SECRET first")
    params = urlencode({"Query": query, "Count": str(max(1, min(10, count)))})
    req = Request(
        url=f"{zhihu_search_endpoint()}?{params}",
        method="GET",
        headers={
            "Authorization": f"Bearer {secret}",
            "X-Request-Timestamp": str(int(time.time())),
            "Content-Type": "application/json",
        },
    )
    try:
        with urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Zhihu search API HTTP {exc.code}: {body[:500]}") from exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"Zhihu search API request failed: {exc}") from exc
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Zhihu search API returned non-JSON: {body[:200]}") from exc
    return parsed if isinstance(parsed, dict) else {}


def select_best_zhihu_search_item(api_resp: dict[str, Any], item: sqlite3.Row) -> dict[str, Any] | None:
    data = api_resp.get("Data") if isinstance(api_resp.get("Data"), dict) else {}
    items = data.get("Items") if isinstance(data.get("Items"), list) else []
    target_url = canonical_zhihu_url(item["item_url"] or "")
    target_author = clean_text(item["author_name"] or "").lower()
    target_title = clean_text(item["title"] or "").replace(" - 知乎", "")
    target_chars = set(target_title.lower())
    best: tuple[float, dict[str, Any]] | None = None
    for candidate in items:
        if not isinstance(candidate, dict):
            continue
        url = canonical_zhihu_url(str(candidate.get("Url") or ""))
        title = clean_text(str(candidate.get("Title") or "")).replace(" - 知乎", "")
        author = clean_text(str(candidate.get("AuthorName") or "")).lower()
        score = 0.0
        if url and target_url and url == target_url:
            score += 100
        if target_author and author == target_author:
            score += 20
        if target_title and (target_title in title or title in target_title):
            score += 15
        elif target_title and title:
            title_chars = set(title.lower())
            overlap = len(target_chars & title_chars) / max(1, min(len(target_chars), len(title_chars)))
            if overlap >= 0.55:
                score += 8 * overlap
        try:
            score += min(5.0, float(candidate.get("RankingScore") or 0))
        except (TypeError, ValueError):
            pass
        if best is None or score > best[0]:
            best = (score, candidate)
    if best is None:
        return None
    # URL matches are strong. Otherwise require at least a useful title/author agreement.
    return best[1] if best[0] >= 6 else None


def zhihu_search_fetch_detail(item: sqlite3.Row) -> dict[str, Any]:
    queries = [
        " ".join(part for part in [item["title"], item["author_name"]] if part),
        str(item["title"] or ""),
    ]
    api_resp: dict[str, Any] | None = None
    best: dict[str, Any] | None = None
    used_query = ""
    for query in [q for q in queries if q.strip()]:
        api_resp = zhihu_search_api(query, count=10)
        best = select_best_zhihu_search_item(api_resp, item)
        used_query = query
        if best is not None:
            break
    if best is None:
        raise RuntimeError("Zhihu search API returned no sufficiently matching item")
    return {
        "query": used_query,
        "api_response": api_resp,
        "item": best,
    }


def safari_pid() -> int:
    raw = subprocess.check_output(["pgrep", "-x", "Safari"], text=True)
    return int(raw.splitlines()[0])


def chrome_pid() -> int:
    raw = subprocess.check_output(["pgrep", "-x", "Google Chrome"], text=True)
    return int(raw.splitlines()[0])


def ax_attr(element: Any, name: str) -> Any:
    if AXUIElementCopyAttributeValue is None:
        raise RuntimeError("Safari Accessibility collection requires macOS ApplicationServices.")
    try:
        err, value = AXUIElementCopyAttributeValue(element, name, None)
    except Exception:
        return None
    return value if err == 0 else None


def flatten_safari_ax(max_depth: int = 34) -> list[AxNode]:
    if AXUIElementCreateApplication is None:
        raise RuntimeError("Safari Accessibility collection requires macOS ApplicationServices.")
    app = AXUIElementCreateApplication(safari_pid())
    return flatten_ax_app(app, max_depth=max_depth)


def flatten_chrome_ax(max_depth: int = 34) -> list[AxNode]:
    if AXUIElementCreateApplication is None:
        raise RuntimeError("Chrome Accessibility collection requires macOS ApplicationServices.")
    app = AXUIElementCreateApplication(chrome_pid())
    return flatten_ax_app(app, max_depth=max_depth)


def flatten_ax_app(app: Any, max_depth: int = 34) -> list[AxNode]:
    windows = ax_attr(app, "AXWindows") or ax_attr(app, "AXChildren") or []
    nodes: list[AxNode] = []

    def walk(element: Any, depth: int) -> None:
        role = str(ax_attr(element, "AXRole") or "")
        title = str(ax_attr(element, "AXTitle") or "")
        value = str(ax_attr(element, "AXValue") or "")
        description = str(ax_attr(element, "AXDescription") or "")
        url = str(ax_attr(element, "AXURL") or "")
        if role in {"AXLink", "AXHeading", "AXStaticText", "AXButton", "AXImage", "AXTextArea"} or url:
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


def visible_name(node: AxNode) -> str:
    return clean_text(node.title or node.value or node.description)


def extract_detail(nodes: list[AxNode], fallback_title: str, fallback_author: str) -> dict[str, Any]:
    text_parts: list[str] = []
    links: dict[str, str] = {}
    image_labels: list[str] = []
    seen_text: set[str] = set()

    for node in nodes:
        name = visible_name(node)
        if node.url and node.role == "AXLink":
            links[node.url] = name
        if node.role == "AXImage" and name:
            image_labels.append(name)
        if node.role not in {"AXStaticText", "AXHeading", "AXTextArea"}:
            continue
        if not name or name in NOISE_TEXT or len(name) < 2:
            continue
        if name in seen_text:
            continue
        seen_text.add(name)
        text_parts.append(name)

    joined = "\n\n".join(text_parts)
    title = fallback_title
    for part in text_parts[:12]:
        if len(part) >= 6 and part not in NOISE_TEXT:
            title = fallback_title or part
            break
    outbound_links = sorted(
        {
            url
            for url in links
            if "zhihu.com" not in url and not url.startswith("javascript:")
        }
    )
    zhihu_links = sorted(url for url in links if "zhihu.com" in url)
    return {
        "title": title,
        "author_name": fallback_author,
        "content_text": joined,
        "text_length": len(joined),
        "outbound_links": outbound_links,
        "zhihu_links": zhihu_links,
        "image_labels": image_labels,
        "node_count": len(nodes),
        "link_count": len(links),
    }


def detail_from_chrome_payload(payload: dict[str, Any], fallback_title: str, fallback_author: str) -> dict[str, Any]:
    body = clean_text(str(payload.get("bodyText") or ""))
    links = payload.get("links") if isinstance(payload.get("links"), list) else []
    images = payload.get("images") if isinstance(payload.get("images"), list) else []
    outbound_links = sorted(
        {
            str(item.get("href"))
            for item in links
            if isinstance(item, dict)
            and item.get("href")
            and "zhihu.com" not in str(item.get("href"))
            and not str(item.get("href")).startswith("javascript:")
        }
    )
    zhihu_links = sorted(
        {
            str(item.get("href"))
            for item in links
            if isinstance(item, dict) and item.get("href") and "zhihu.com" in str(item.get("href"))
        }
    )
    image_labels = [
        clean_text(str(item.get("alt") or item.get("src") or ""))
        for item in images
        if isinstance(item, dict)
    ]
    return {
        "title": clean_text(str(payload.get("title") or "")) or fallback_title,
        "author_name": fallback_author,
        "content_text": body,
        "text_length": len(body),
        "outbound_links": outbound_links,
        "zhihu_links": zhihu_links,
        "image_labels": image_labels,
        "node_count": 0,
        "link_count": len(links),
    }


def detail_from_playwright_payload(
    payload: dict[str, Any], fallback_title: str, fallback_author: str
) -> dict[str, Any]:
    detail = detail_from_chrome_payload(payload, fallback_title, fallback_author)
    diagnostics = payload.get("diagnostics") if isinstance(payload.get("diagnostics"), dict) else {}
    needs_login = bool(diagnostics.get("needsLogin"))
    captcha_likely = bool(diagnostics.get("captchaLikely"))
    actual_url = str(payload.get("url", ""))
    blocked_by_verification = (
        needs_login
        or captcha_likely
        or "/account/unhuman" in actual_url
        or "signin" in actual_url
    )
    detail["browser_metadata"] = {
        "actual_url": actual_url,
        "body_selector": payload.get("bodySelector", ""),
        "screenshot_path": payload.get("screenshotPath", ""),
        "needs_login": needs_login,
        "captcha_likely": captcha_likely,
        "blocked_by_verification": blocked_by_verification,
        "page_text_length": diagnostics.get("pageTextLength", 0),
        "primary_text_length": diagnostics.get("primaryTextLength", detail["text_length"]),
        "selected_region_count": diagnostics.get("selectedRegionCount", 0),
    }
    return detail


def detail_from_zhihu_search_payload(payload: dict[str, Any], fallback_title: str, fallback_author: str) -> dict[str, Any]:
    item = payload.get("item") if isinstance(payload.get("item"), dict) else {}
    body = clean_text(str(item.get("ContentText") or ""))
    comments = item.get("CommentInfoList") if isinstance(item.get("CommentInfoList"), list) else []
    comment_text = "\n\n".join(
        clean_text(str(comment.get("Content") or ""))
        for comment in comments
        if isinstance(comment, dict) and comment.get("Content")
    )
    combined = body if not comment_text else f"{body}\n\n精选评论:\n\n{comment_text}"
    return {
        "title": clean_text(str(item.get("Title") or "")) or fallback_title,
        "author_name": clean_text(str(item.get("AuthorName") or "")) or fallback_author,
        "content_text": combined,
        "text_length": len(combined),
        "outbound_links": [],
        "zhihu_links": [str(item.get("Url"))] if item.get("Url") else [],
        "image_labels": [str(item.get("AuthorAvatar"))] if item.get("AuthorAvatar") else [],
        "node_count": 0,
        "link_count": 1 if item.get("Url") else 0,
        "api_metadata": {
            "query": payload.get("query"),
            "content_type": item.get("ContentType", ""),
            "content_id": item.get("ContentID", ""),
            "url": item.get("Url", ""),
            "vote_up_count": item.get("VoteUpCount", 0),
            "comment_count": item.get("CommentCount", 0),
            "edit_time": item.get("EditTime", 0),
            "authority_level": item.get("AuthorityLevel", ""),
            "ranking_score": item.get("RankingScore", 0),
            "author_avatar": item.get("AuthorAvatar", ""),
            "author_badge": item.get("AuthorBadge", ""),
            "author_badge_text": item.get("AuthorBadgeText", ""),
        },
    }


def markdown_for_detail(item: sqlite3.Row, detail: dict[str, Any]) -> str:
    links = "\n".join(f"- {url}" for url in detail["outbound_links"][:40])
    api_metadata = detail.get("api_metadata") if isinstance(detail.get("api_metadata"), dict) else {}
    browser_metadata = detail.get("browser_metadata") if isinstance(detail.get("browser_metadata"), dict) else {}
    api_lines = "\n".join(
        f"- {key}: {value}"
        for key, value in api_metadata.items()
        if value is not None and value != "" and value != []
    )
    browser_lines = "\n".join(
        f"- {key}: {value}"
        for key, value in browser_metadata.items()
        if value is not None and value != "" and value != []
    )
    return "\n".join(
        [
            f"# {item['title']}",
            "",
            f"- URL: {item['item_url']}",
            f"- Author: {item['author_name'] or ''}",
            f"- Source ID: {item['source_id']}",
            f"- Feed Item ID: {item['id']}",
            f"- Extracted text length: {detail['text_length']}",
            "",
            "## API Metadata",
            "",
            api_lines,
            "",
            "## Browser Metadata",
            "",
            browser_lines,
            "",
            "## Extracted Text",
            "",
            detail["content_text"],
            "",
            "## Outbound Links",
            "",
            links,
            "",
        ]
    )


def select_items(
    conn: sqlite3.Connection,
    limit: int,
    min_score: int,
    include_existing: bool,
    retry_non_fetched: bool,
) -> list[sqlite3.Row]:
    if retry_non_fetched:
        where_existing = "AND (d.feed_item_id IS NULL OR d.detail_status <> 'fetched')"
    else:
        where_existing = "" if include_existing else "AND d.feed_item_id IS NULL"
    return conn.execute(
        f"""
        SELECT
          i.*,
          CAST(COALESCE(json_extract(i.judgment, '$.value_score'), 0) AS INTEGER) AS value_score,
          json_extract(i.judgment, '$.tags') AS tags_json
        FROM personal_feed_items i
        LEFT JOIN personal_feed_item_details d ON d.feed_item_id = i.id
        WHERE i.item_url IS NOT NULL
          AND i.item_status IN ('valuable', 'review')
          AND CAST(COALESCE(json_extract(i.judgment, '$.value_score'), 0) AS INTEGER) >= ?
          {where_existing}
        ORDER BY value_score DESC, i.title
        LIMIT ?
        """,
        (min_score, limit),
    ).fetchall()


def write_artifact(
    conn: sqlite3.Connection,
    *,
    artifact_id: str,
    artifact_type: str,
    uri: Path,
    media_type: str,
    raw_event_id: str | None,
    created_at: str,
    raw: dict[str, Any],
) -> str:
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
           size_bytes, created_at, raw_json)
        VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          uri=excluded.uri,
          content_sha256=excluded.content_sha256,
          size_bytes=excluded.size_bytes,
          raw_json=excluded.raw_json
        """,
        (
            artifact_id,
            raw_event_id,
            artifact_type,
            str(uri),
            sha256_file(uri),
            media_type,
            uri.stat().st_size,
            created_at,
            json.dumps(raw, ensure_ascii=False, sort_keys=True),
        ),
    )
    return artifact_id


def record_failure(conn: sqlite3.Connection, item: sqlite3.Row, method: str, error: str, fetched_at: str) -> None:
    conn.execute(
        """
        INSERT INTO personal_feed_item_details
          (feed_item_id, detail_status, fetch_method, canonical_url, text_length,
           image_count, outbound_link_count, last_fetched_at, error_message, raw_json)
        VALUES (?, 'failed', ?, ?, 0, 0, 0, ?, ?, ?)
        ON CONFLICT(feed_item_id) DO UPDATE SET
          detail_status=CASE
            WHEN personal_feed_item_details.detail_status='fetched'
            THEN personal_feed_item_details.detail_status
            ELSE 'failed'
          END,
          fetch_method=CASE
            WHEN personal_feed_item_details.detail_status='fetched'
            THEN personal_feed_item_details.fetch_method
            ELSE excluded.fetch_method
          END,
          last_fetched_at=excluded.last_fetched_at,
          error_message=excluded.error_message,
          raw_json=CASE
            WHEN personal_feed_item_details.detail_status='fetched'
            THEN personal_feed_item_details.raw_json
            ELSE excluded.raw_json
          END
        """,
        (
            item["id"],
            method,
            item["item_url"],
            fetched_at,
            error[:1000],
            json.dumps({"error": error}, ensure_ascii=False, sort_keys=True),
        ),
    )


def record_success(
    conn: sqlite3.Connection,
    *,
    item: sqlite3.Row,
    detail: dict[str, Any],
    nodes_path: Path,
    markdown_path: Path,
    method: str,
    fetched_at: str,
) -> None:
    if method == "zhihu_search_api":
        detail_status = "api_text_snapshot" if detail["text_length"] > 0 else "api_metadata_only"
        status_error = None if detail["text_length"] > 0 else "Zhihu search API returned metadata but no ContentText."
    elif method == "playwright_profile" and (
        isinstance(detail.get("browser_metadata"), dict)
        and detail["browser_metadata"].get("blocked_by_verification")
    ):
        detail_status = "blocked_verification"
        status_error = "Browser profile reached a Zhihu login, unhuman, captcha, or verification page."
    else:
        detail_status = "fetched" if detail["text_length"] >= 100 else "needs_browser_text"
        status_error = None if detail_status == "fetched" else "Detail page text was not exposed by the active fetcher."
    raw_event_id = "raw_zhihu_detail_" + digest(item["item_url"], fetched_at)
    normalized_event_id = "norm_zhihu_detail_" + digest(item["item_url"])
    content_artifact_id = "art_zhihu_detail_md_" + digest(markdown_path)
    raw_artifact_id = "art_zhihu_detail_ax_" + digest(nodes_path)
    browser_metadata = detail.get("browser_metadata", {})
    screenshot_path_raw = (
        browser_metadata.get("screenshot_path") if isinstance(browser_metadata, dict) else ""
    )
    screenshot_path = Path(str(screenshot_path_raw)) if screenshot_path_raw else None
    screenshot_artifact_id = None
    fingerprint = hashlib.sha256(str(item["item_url"]).encode("utf-8")).hexdigest()
    raw_payload = {
        "platform": "zhihu",
        "fetch_method": method,
        "feed_item_id": item["id"],
        "node_count": detail["node_count"],
        "link_count": detail["link_count"],
        "text_length": detail["text_length"],
        "api_metadata": detail.get("api_metadata", {}),
        "browser_metadata": browser_metadata,
    }
    conn.execute(
        """
        INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          raw_json=excluded.raw_json
        """,
        (
            raw_event_id,
            item["source_id"],
            item["item_url"],
            item["title"],
            fetched_at,
            json.dumps(
                {
                    "collector": "zhihu_detail_collect",
                    "feed_item_id": item["id"],
                    "privacy_level": item["privacy_level"],
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            json.dumps(raw_payload, ensure_ascii=False, sort_keys=True),
        ),
    )
    write_artifact(
        conn,
        artifact_id=raw_artifact_id,
        artifact_type="zhihu_detail_ax_nodes",
        uri=nodes_path,
        media_type="application/json",
        raw_event_id=raw_event_id,
        created_at=fetched_at,
        raw={"fetch_method": method},
    )
    write_artifact(
        conn,
        artifact_id=content_artifact_id,
        artifact_type="zhihu_detail_markdown",
        uri=markdown_path,
        media_type="text/markdown",
        raw_event_id=raw_event_id,
        created_at=fetched_at,
        raw={"fetch_method": method},
    )
    if screenshot_path is not None and screenshot_path.exists():
        screenshot_artifact_id = "art_zhihu_detail_screenshot_" + digest(screenshot_path)
        write_artifact(
            conn,
            artifact_id=screenshot_artifact_id,
            artifact_type="zhihu_detail_screenshot",
            uri=screenshot_path,
            media_type="image/png",
            raw_event_id=raw_event_id,
            created_at=fetched_at,
            raw={"fetch_method": method},
        )
    normalized = {
        "platform": "zhihu",
        "content_type": "answer_or_article",
        "canonical_url": item["item_url"],
        "title": item["title"],
        "author_name": item["author_name"],
        "source_id": item["source_id"],
        "feed_item_id": item["id"],
        "value_score": item["value_score"],
        "tags": json.loads(item["tags_json"] or "[]"),
        "content_artifact_id": content_artifact_id,
        "raw_artifact_id": raw_artifact_id,
        "content_excerpt": detail["content_text"][:2000],
        "text_length": detail["text_length"],
        "outbound_links": detail["outbound_links"],
        "zhihu_links": detail["zhihu_links"][:80],
        "image_labels": detail["image_labels"][:80],
        "api_metadata": detail.get("api_metadata", {}),
        "browser_metadata": browser_metadata,
        "privacy_level": "private_personalized",
        "publishable": False,
        "fetched_at": fetched_at,
    }
    conn.execute(
        """
        INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          raw_event_id=excluded.raw_event_id,
          normalized_json=excluded.normalized_json
        """,
        (
            normalized_event_id,
            raw_event_id,
            item["item_url"],
            fingerprint,
            json.dumps(normalized, ensure_ascii=False, sort_keys=True),
        ),
    )
    conn.execute(
        """
        INSERT INTO personal_feed_item_details
          (feed_item_id, detail_status, fetch_method, canonical_url, raw_event_id,
           normalized_event_id, content_artifact_id, raw_artifact_id, screenshot_artifact_id,
           text_length, image_count, outbound_link_count, last_fetched_at, error_message, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(feed_item_id) DO UPDATE SET
          detail_status=CASE
            WHEN personal_feed_item_details.detail_status='fetched' AND excluded.detail_status!='fetched'
            THEN personal_feed_item_details.detail_status
            ELSE excluded.detail_status
          END,
          fetch_method=CASE
            WHEN personal_feed_item_details.detail_status='fetched' AND excluded.detail_status!='fetched'
            THEN personal_feed_item_details.fetch_method
            ELSE excluded.fetch_method
          END,
          raw_event_id=CASE
            WHEN personal_feed_item_details.detail_status='fetched' AND excluded.detail_status!='fetched'
            THEN personal_feed_item_details.raw_event_id
            ELSE excluded.raw_event_id
          END,
          normalized_event_id=CASE
            WHEN personal_feed_item_details.detail_status='fetched' AND excluded.detail_status!='fetched'
            THEN personal_feed_item_details.normalized_event_id
            ELSE excluded.normalized_event_id
          END,
          content_artifact_id=CASE
            WHEN personal_feed_item_details.detail_status='fetched' AND excluded.detail_status!='fetched'
            THEN personal_feed_item_details.content_artifact_id
            ELSE excluded.content_artifact_id
          END,
          raw_artifact_id=CASE
            WHEN personal_feed_item_details.detail_status='fetched' AND excluded.detail_status!='fetched'
            THEN personal_feed_item_details.raw_artifact_id
            ELSE excluded.raw_artifact_id
          END,
          screenshot_artifact_id=CASE
            WHEN personal_feed_item_details.detail_status='fetched' AND excluded.detail_status!='fetched'
            THEN personal_feed_item_details.screenshot_artifact_id
            ELSE excluded.screenshot_artifact_id
          END,
          text_length=MAX(personal_feed_item_details.text_length, excluded.text_length),
          image_count=CASE
            WHEN personal_feed_item_details.detail_status='fetched' AND excluded.detail_status!='fetched'
            THEN personal_feed_item_details.image_count
            ELSE excluded.image_count
          END,
          outbound_link_count=CASE
            WHEN personal_feed_item_details.detail_status='fetched' AND excluded.detail_status!='fetched'
            THEN personal_feed_item_details.outbound_link_count
            ELSE excluded.outbound_link_count
          END,
          last_fetched_at=excluded.last_fetched_at,
          error_message=excluded.error_message,
          raw_json=CASE
            WHEN personal_feed_item_details.detail_status='fetched' AND excluded.detail_status!='fetched'
            THEN personal_feed_item_details.raw_json
            ELSE excluded.raw_json
          END
        """,
        (
            item["id"],
            detail_status,
            method,
            item["item_url"],
            raw_event_id,
            normalized_event_id,
            content_artifact_id,
            raw_artifact_id,
            screenshot_artifact_id,
            detail["text_length"],
            len(detail["image_labels"]),
            len(detail["outbound_links"]),
            fetched_at,
            status_error,
            json.dumps(raw_payload, ensure_ascii=False, sort_keys=True),
        ),
    )
    conn.execute(
        """
        INSERT INTO personal_feed_item_details
          (feed_item_id, detail_status, fetch_method, canonical_url, raw_event_id,
           normalized_event_id, content_artifact_id, raw_artifact_id, screenshot_artifact_id,
           text_length, image_count, outbound_link_count, last_fetched_at, error_message, raw_json)
        SELECT
          sibling.id, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
        FROM personal_feed_items sibling
        WHERE sibling.item_url = ?
          AND sibling.id <> ?
        ON CONFLICT(feed_item_id) DO UPDATE SET
          detail_status=CASE
            WHEN personal_feed_item_details.detail_status = 'fetched' AND excluded.detail_status <> 'fetched'
            THEN personal_feed_item_details.detail_status
            ELSE excluded.detail_status
          END,
          fetch_method=excluded.fetch_method,
          raw_event_id=excluded.raw_event_id,
          normalized_event_id=excluded.normalized_event_id,
          content_artifact_id=excluded.content_artifact_id,
          raw_artifact_id=excluded.raw_artifact_id,
          screenshot_artifact_id=excluded.screenshot_artifact_id,
          text_length=MAX(personal_feed_item_details.text_length, excluded.text_length),
          image_count=excluded.image_count,
          outbound_link_count=excluded.outbound_link_count,
          last_fetched_at=excluded.last_fetched_at,
          error_message=excluded.error_message,
          raw_json=excluded.raw_json
        """,
        (
            detail_status,
            method,
            item["item_url"],
            raw_event_id,
            normalized_event_id,
            content_artifact_id,
            raw_artifact_id,
            screenshot_artifact_id,
            detail["text_length"],
            len(detail["image_labels"]),
            len(detail["outbound_links"]),
            fetched_at,
            status_error,
            json.dumps({**raw_payload, "propagated_by_url": True}, ensure_ascii=False, sort_keys=True),
            item["item_url"],
            item["id"],
        ),
    )


def collect_details(
    db_path: Path,
    output_dir: Path,
    *,
    limit: int,
    min_score: int,
    wait_seconds: float,
    keep_tab: bool,
    include_existing: bool,
    no_restore_front_app: bool,
    fetcher: str,
    playwright_profile_dir: Path,
    playwright_browser: str,
    playwright_headless: bool,
    playwright_timeout_ms: int,
    playwright_screenshot: bool,
    retry_non_fetched: bool,
) -> dict[str, Any]:
    require_foreground_browser_permission(fetcher)
    init_sqlite(db_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        items = select_items(conn, limit, min_score, include_existing, retry_non_fetched)

    original_front_app = frontmost_bundle_id()
    if fetcher == "safari_ax":
        safari_create_working_tab()
    elif fetcher == "chrome_ax":
        chrome_create_blank_working_tab()
    results: list[dict[str, Any]] = []
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            for idx, item in enumerate(items, start=1):
                fetched_at = utc_now()
                item_dir = output_dir / f"{idx:03d}-{digest(item['item_url'])}"
                item_dir.mkdir(parents=True, exist_ok=True)
                print(f"[{idx}/{len(items)}] {item['value_score']} {item['title']}", flush=True)
                try:
                    if fetcher == "chrome_js":
                        payload = chrome_fetch_detail(item["item_url"], wait_seconds)
                        nodes = []
                        detail = detail_from_chrome_payload(payload, item["title"], item["author_name"] or "")
                    elif fetcher == "zhihu_search_api":
                        payload = zhihu_search_fetch_detail(item)
                        nodes = []
                        detail = detail_from_zhihu_search_payload(payload, item["title"], item["author_name"] or "")
                    elif fetcher == "playwright_profile":
                        screenshot_path = item_dir / "screenshot.png" if playwright_screenshot else None
                        payload = playwright_profile_fetch_detail(
                            item["item_url"],
                            profile_dir=playwright_profile_dir,
                            browser=playwright_browser,
                            headless=playwright_headless,
                            timeout_ms=playwright_timeout_ms,
                            screenshot_path=screenshot_path,
                        )
                        nodes = []
                        detail = detail_from_playwright_payload(payload, item["title"], item["author_name"] or "")
                    elif fetcher == "chrome_ax":
                        chrome_open(item["item_url"], wait_seconds)
                        nodes = flatten_chrome_ax()
                        detail = extract_detail(nodes, item["title"], item["author_name"] or "")
                        if not no_restore_front_app:
                            restore_frontmost_app(original_front_app)
                    else:
                        safari_open(item["item_url"], wait_seconds)
                        if not no_restore_front_app:
                            restore_frontmost_app(original_front_app)
                        nodes = flatten_safari_ax()
                        detail = extract_detail(nodes, item["title"], item["author_name"] or "")
                    nodes_path = item_dir / "ax-nodes.json"
                    markdown_path = item_dir / "content.md"
                    nodes_path.write_text(
                        json.dumps(
                            payload
                            if fetcher in {"zhihu_search_api", "playwright_profile"}
                            else [asdict(node) for node in nodes],
                            ensure_ascii=False,
                            indent=2,
                        ),
                        encoding="utf-8",
                    )
                    markdown_path.write_text(markdown_for_detail(item, detail), encoding="utf-8")
                    apply_notice(markdown_path)
                    record_success(
                        conn,
                        item=item,
                        detail=detail,
                        nodes_path=nodes_path,
                        markdown_path=markdown_path,
                        method=fetcher,
                        fetched_at=fetched_at,
                    )
                    conn.commit()
                    results.append(
                        {
                            "feed_item_id": item["id"],
                            "title": item["title"],
                            "url": item["item_url"],
                            "status": (
                                "api_text_snapshot"
                                if fetcher == "zhihu_search_api" and detail["text_length"] > 0
                                else "api_metadata_only"
                                if fetcher == "zhihu_search_api"
                                else "blocked_verification"
                                if fetcher == "playwright_profile"
                                and isinstance(detail.get("browser_metadata"), dict)
                                and detail["browser_metadata"].get("blocked_by_verification")
                                else "fetched"
                                if fetcher == "playwright_profile" and detail["text_length"] >= 100
                                else "needs_browser_text"
                                if fetcher == "playwright_profile"
                                else "fetched"
                                if detail["text_length"] >= 100
                                else "needs_browser_text"
                            ),
                            "value_score": item["value_score"],
                            "text_length": detail["text_length"],
                            "content_path": str(markdown_path),
                        }
                    )
                except Exception as exc:
                    record_failure(conn, item, fetcher, str(exc), fetched_at)
                    conn.commit()
                    results.append(
                        {
                            "feed_item_id": item["id"],
                            "title": item["title"],
                            "url": item["item_url"],
                            "status": "failed",
                            "error": str(exc),
                        }
                    )
    finally:
        if fetcher == "chrome_js" and not keep_tab:
            chrome_close_active_tab()
        if fetcher == "chrome_ax" and not keep_tab:
            chrome_close_active_tab()
        if fetcher == "safari_ax" and not keep_tab:
            try:
                safari_close_current_tab()
            except RuntimeError as exc:
                print(f"warning: failed to close Safari tab: {exc}", flush=True)
        if not no_restore_front_app:
            restore_frontmost_app(original_front_app)

    summary = {
        "db_path": str(db_path),
        "output_dir": str(output_dir),
        "fetcher": fetcher,
        "requested_limit": limit,
        "min_score": min_score,
        "selected": len(results),
        "fetched": sum(1 for row in results if row["status"] == "fetched"),
        "api_text_snapshot": sum(1 for row in results if row["status"] == "api_text_snapshot"),
        "api_metadata_only": sum(1 for row in results if row["status"] == "api_metadata_only"),
        "blocked_verification": sum(1 for row in results if row["status"] == "blocked_verification"),
        "needs_browser_text": sum(1 for row in results if row["status"] == "needs_browser_text"),
        "failed": sum(1 for row in results if row["status"] == "failed"),
        "results": results,
    }
    (output_dir / "detail-collect-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect detail pages for high-value Zhihu feed items.")
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--min-score", type=int, default=30)
    parser.add_argument("--wait-seconds", type=float, default=4.5)
    parser.add_argument("--keep-tab", action="store_true")
    parser.add_argument("--include-existing", action="store_true")
    parser.add_argument("--retry-non-fetched", action="store_true")
    parser.add_argument("--no-restore-front-app", action="store_true")
    parser.add_argument(
        "--fetcher",
        choices=["safari_ax", "chrome_ax", "chrome_js", "zhihu_search_api", "playwright_profile"],
        default="safari_ax",
    )
    parser.add_argument("--playwright-profile-dir", type=Path, default=DEFAULT_PLAYWRIGHT_PROFILE_DIR)
    parser.add_argument("--playwright-browser", choices=["chrome", "chromium"], default="chrome")
    parser.add_argument("--playwright-headed", action="store_true")
    parser.add_argument("--playwright-timeout-ms", type=int, default=30000)
    parser.add_argument("--playwright-screenshot", action="store_true")
    args = parser.parse_args()
    summary = collect_details(
        args.db,
        args.output_dir,
        limit=args.limit,
        min_score=args.min_score,
        wait_seconds=args.wait_seconds,
        keep_tab=args.keep_tab,
        include_existing=args.include_existing,
        no_restore_front_app=args.no_restore_front_app,
        fetcher=args.fetcher,
        playwright_profile_dir=args.playwright_profile_dir,
        playwright_browser=args.playwright_browser,
        playwright_headless=not args.playwright_headed,
        playwright_timeout_ms=args.playwright_timeout_ms,
        playwright_screenshot=args.playwright_screenshot,
        retry_non_fetched=args.retry_non_fetched,
    )
    print(json.dumps({k: v for k, v in summary.items() if k != "results"}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
