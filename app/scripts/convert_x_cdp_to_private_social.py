#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def clean(value: Any) -> str:
    return " ".join(str(value or "").replace("\u200b", " ").split())


def normalize_item(item: dict[str, Any], route: str) -> dict[str, Any]:
    body = clean(item.get("body_text") or item.get("excerpt") or "")
    author_handle = clean(item.get("author_handle") or "")
    author_url = clean(item.get("author_url") or (f"https://x.com/{author_handle}" if author_handle else ""))
    url = clean(item.get("url") or "")
    return {
        "platform": "x",
        "url": url,
        "post_id": clean(item.get("post_id") or ""),
        "title": clean(item.get("title") or body[:140] or url),
        "author_name": clean(item.get("author_name") or author_handle),
        "author_handle": author_handle,
        "author_url": author_url,
        "excerpt": body[:1000],
        "body_text": body,
        "article_text": "",
        "thread_items": [],
        "reply_items": [],
        "quote_items": [],
        "repost_context": "",
        "comments": [],
        "links": item.get("links") or [],
        "external_links": item.get("external_links") or [],
        "images": item.get("media_assets") or item.get("images") or [],
        "media_assets": item.get("media_assets") or item.get("images") or [],
        "source_mode": "chrome_cdp_logged_in_profile",
        "privacy_level": "private_personalized" if route == "bookmarks" else "personalized_timeline",
        "provenance_json": {
            "source_mode": "chrome_cdp_logged_in_profile",
            "route": route,
            "x_only": True,
            "private_personalized": route == "bookmarks",
        },
        "diagnostics": {
            "source": "x_chrome_cdp_collect",
            "route": route,
            "item_index": item.get("item_index"),
        },
    }


def account_from_hint(hint: dict[str, Any], route: str) -> dict[str, Any]:
    handle = clean(hint.get("handle") or "")
    return {
        "platform": "x",
        "handle": handle,
        "url": clean(hint.get("url") or (f"https://x.com/{handle}" if handle else "")),
        "display_name": clean((hint.get("text_samples") or [""])[0] if isinstance(hint.get("text_samples"), list) else ""),
        "evidence_count": int(hint.get("count") or 0),
        "source_mode": "chrome_cdp_logged_in_profile",
        "route": route,
        "privacy_level": "private_personalized" if route == "bookmarks" else "personalized_timeline",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert x_chrome_cdp_collect output into private_social_full_crawl X schema.")
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    summary = load_json(input_dir / "x-cdp-summary.json")
    home = load_json(input_dir / "x-cdp-home.json")
    bookmarks = load_json(input_dir / "x-cdp-bookmarks.json")

    accounts_by_handle: dict[str, dict[str, Any]] = {}
    for route_name, payload in (("home", home), ("bookmarks", bookmarks)):
        for hint in payload.get("account_hints") or []:
            account = account_from_hint(hint, route_name)
            handle = account.get("handle")
            if not handle:
                continue
            previous = accounts_by_handle.get(handle, {})
            if int(account.get("evidence_count") or 0) >= int(previous.get("evidence_count") or 0):
                accounts_by_handle[handle] = account

    home_items = [normalize_item(item, "home") for item in (home.get("items") or [])]
    bookmark_items = [normalize_item(item, "bookmarks") for item in (bookmarks.get("items") or [])]

    payload = {
        "platform": "x",
        "capture_mode": "chrome_cdp_clone",
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "profile": {
            "handle": "",
            "url": "",
            "source_mode": "chrome_cdp_logged_in_profile",
        },
        "following": {
            "status": "candidate_account_hints",
            "url": "",
            "diagnostics": {
                "source": "x_chrome_cdp_collect",
                "note": "CDP route does not mutate account state; account_hints are candidate profiles from visible pages.",
            },
            "accounts": list(accounts_by_handle.values()),
        },
        "home_feed": {
            "status": "blocked" if home.get("blocked_login_required") else "pass",
            "url": "https://x.com/home",
            "diagnostics": {
                "actual_url": home.get("actual_url"),
                "blocked_login_required": bool(home.get("blocked_login_required")),
                "blocked_verification": bool(home.get("blocked_verification")),
                "page_text_length": home.get("page_text_length"),
                "source": str(input_dir / "x-cdp-home.json"),
            },
            "items": home_items,
        },
        "bookmarks": {
            "status": "blocked" if bookmarks.get("blocked_login_required") else "pass",
            "url": "https://x.com/i/bookmarks",
            "diagnostics": {
                "actual_url": bookmarks.get("actual_url"),
                "blocked_login_required": bool(bookmarks.get("blocked_login_required")),
                "blocked_verification": bool(bookmarks.get("blocked_verification")),
                "page_text_length": bookmarks.get("page_text_length"),
                "source": str(input_dir / "x-cdp-bookmarks.json"),
            },
            "items": bookmark_items,
            "detail_items": bookmark_items,
        },
        "blocked_diagnostics": [],
        "cdp_summary": summary,
    }

    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    with Path(args.output).open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    print(json.dumps({
        "status": "ok",
        "output": args.output,
        "home_items": len(home_items),
        "bookmark_items": len(bookmark_items),
        "accounts": len(accounts_by_handle),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
