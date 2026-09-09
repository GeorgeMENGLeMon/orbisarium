#!/usr/bin/env python3
"""Snapshot a logged-in Zhihu collection through Safari DOM read-only JavaScript.

This script requires Safari -> Develop -> Allow JavaScript from Apple Events.
It does not read cookies or browser profile files; Safari uses the already logged-in session.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

if os.environ.get("GETINFO_ALLOW_FOREGROUND_BROWSER", "0") != "1":
    raise SystemExit(
        "[getinfo] zhihu_safari_collection_snapshot.py is disabled by default because it can control foreground Safari. "
        "Set GETINFO_ALLOW_FOREGROUND_BROWSER=1 only for an explicit interactive recovery flow."
    )


EXTRACT_JS = r"""
JSON.stringify((() => {
  const anchors = Array.from(document.querySelectorAll('a[href]'));
  const candidates = anchors
    .map((a) => {
      const href = a.href || '';
      const title = (a.innerText || a.textContent || '').trim().replace(/\s+/g, ' ');
      return { a, href, title };
    })
    .filter((x) =>
      x.title.length > 3 &&
      (
        /zhihu\.com\/question\/\d+\/answer\/\d+/.test(x.href) ||
        /zhuanlan\.zhihu\.com\/p\/\d+/.test(x.href) ||
        /zhihu\.com\/pin\/\d+/.test(x.href)
      )
    );

  const seen = new Set();
  const items = [];
  for (const x of candidates) {
    const key = x.href;
    if (seen.has(key)) continue;
    seen.add(key);
    const root =
      x.a.closest('.List-item') ||
      x.a.closest('.ContentItem') ||
      x.a.closest('article') ||
      x.a.closest('div');
    const text = root ? (root.innerText || '').trim().replace(/\s+/g, ' ') : '';
    const authorAnchor = root
      ? Array.from(root.querySelectorAll('a[href*="/people/"], a[href*="/org/"]'))[0]
      : null;
    const authorName = authorAnchor
      ? (authorAnchor.innerText || authorAnchor.textContent || '').trim().replace(/\s+/g, ' ')
      : '';
    const voteMatch = text.match(/(?:赞同|已赞同)\s*([0-9.万]+)/);
    const commentMatch = text.match(/([0-9.万]+)\s*条评论/);
    items.push({
      title: x.title,
      url: x.href,
      author_name: authorName,
      visible_text: text.slice(0, 1200),
      vote_up: voteMatch ? voteMatch[1] : '',
      comments: commentMatch ? commentMatch[1] : ''
    });
  }
  return {
    title: document.title,
    url: location.href,
    item_count: items.length,
    items
  };
})())
"""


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
        run_osascript(
            f"""
            tell application id "{bundle_id}" to activate
            """,
            timeout=5,
        )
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


def safari_close_working_tab(collection_url: str) -> None:
    host_marker = collection_url.replace("https://", "").replace("http://", "")
    run_osascript(
        f"""
        tell application "Safari"
          try
            set currentUrl to URL of current tab of front window
            if currentUrl contains "{host_marker}" then
              close current tab of front window
            end if
          end try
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


def safari_extract() -> dict[str, Any]:
    escaped_js = EXTRACT_JS.replace("\\", "\\\\").replace('"', '\\"')
    raw = run_osascript(
        f"""
        tell application "Safari"
          return do JavaScript "{escaped_js}" in current tab of front window
        end tell
        """,
        timeout=30,
    )
    return json.loads(raw)


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def write_markdown(path: Path, collection_url: str, rows: list[dict[str, Any]]) -> None:
    lines = [
        f"# Zhihu Collection Snapshot",
        "",
        f"Source: `{collection_url}`",
        f"Captured at: `{datetime.now(timezone.utc).isoformat()}`",
        f"Items: `{len(rows)}`",
        "",
        "Privacy: `private_personalized`",
        "",
    ]
    for index, item in enumerate(rows, start=1):
        lines.extend(
            [
                f"## {index}. {item['title']}",
                "",
                f"- URL: {item['url']}",
                f"- Author: {item.get('author_name', '')}",
                f"- Page: {item['page']}",
                f"- Votes: {item.get('vote_up', '')}",
                f"- Comments: {item.get('comments', '')}",
                f"- Visible text: {item.get('visible_text', '')}",
                "",
            ]
        )
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--collection-url", required=True)
    parser.add_argument("--pages", type=int, required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--wait-seconds", type=float, default=3.5)
    parser.add_argument(
        "--keep-tab",
        action="store_true",
        help="Leave the temporary Safari tab open after capture. Default closes it.",
    )
    parser.add_argument(
        "--no-restore-front-app",
        action="store_true",
        help="Do not reactivate the app that was frontmost before capture.",
    )
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    raw_pages_dir = output_dir / "dom-pages"
    rows: list[dict[str, Any]] = []
    original_front_app = frontmost_bundle_id()
    safari_create_working_tab()
    try:
        for page in range(1, args.pages + 1):
            url = f"{args.collection_url}?page={page}"
            print(f"capturing page {page}/{args.pages}: {url}", flush=True)
            safari_open(url, args.wait_seconds)
            if not args.no_restore_front_app:
                restore_frontmost_app(original_front_app)
            page_data = safari_extract()
            (raw_pages_dir / f"page-{page:03d}.json").parent.mkdir(parents=True, exist_ok=True)
            (raw_pages_dir / f"page-{page:03d}.json").write_text(
                json.dumps(page_data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            for item in page_data.get("items", []):
                item["page"] = page
                item["privacy_level"] = "private_personalized"
                item["publishable"] = False
                rows.append(item)
    finally:
        if not args.keep_tab:
            try:
                safari_close_working_tab(args.collection_url)
            except RuntimeError as exc:
                print(f"warning: failed to close Safari working tab: {exc}", flush=True)
        if not args.no_restore_front_app:
            restore_frontmost_app(original_front_app)

    by_url: dict[str, dict[str, Any]] = {}
    for row in rows:
        by_url.setdefault(row["url"], row)
    deduped = list(by_url.values())
    write_jsonl(output_dir / "items.jsonl", deduped)
    write_markdown(output_dir / "items.md", args.collection_url, deduped)
    print(f"saved {len(deduped)} unique items to {output_dir}")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as exc:
        message = str(exc)
        if "Allow JavaScript from Apple Events" in message:
            raise SystemExit(
                "Safari permission required: open Safari -> Develop -> "
                "Allow JavaScript from Apple Events, then rerun this command."
            ) from None
        raise
