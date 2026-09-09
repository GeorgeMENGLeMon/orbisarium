#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def key_for(item: dict[str, Any]) -> str:
    return str(item.get("key") or item.get("url") or item.get("post_id") or item.get("author_url") or item.get("title") or json.dumps(item, ensure_ascii=False)[:200])


def text_len(item: dict[str, Any]) -> int:
    detail = item.get("detail") or {}
    return len(str(detail.get("body_text") or detail.get("main", {}).get("text") or item.get("body_text") or item.get("excerpt") or ""))


def merge_items(*lists: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for rows in lists:
        for item in rows or []:
            if not isinstance(item, dict):
                continue
            key = key_for(item)
            if key not in merged:
                merged[key] = item
                order.append(key)
                continue
            prev = merged[key]
            if text_len(item) >= text_len(prev):
                merged[key] = {**prev, **item}
            else:
                merged[key] = {**item, **prev}
    return [merged[key] for key in order]


def merge_zhihu(payloads: list[dict[str, Any]]) -> dict[str, Any]:
    base = payloads[0]
    following_by_block: dict[str, dict[str, Any]] = {}
    seen_following_urls = set()
    for payload in payloads:
        for part in payload.get("following") or []:
            block_key = str(part.get("url") or part.get("title") or json.dumps({k: v for k, v in part.items() if k != "accounts"}, ensure_ascii=False)[:200])
            block = following_by_block.setdefault(block_key, {**part, "accounts": []})
            accounts = []
            for account in part.get("accounts") or []:
                key = account.get("url") or account.get("name") or json.dumps(account, ensure_ascii=False)
                if key in seen_following_urls:
                    continue
                seen_following_urls.add(key)
                accounts.append(account)
            if accounts:
                block["accounts"] = [*(block.get("accounts") or []), *accounts]
    following = [block for block in following_by_block.values() if block.get("accounts")]
    collection_blocks = [payload.get("collection") or {} for payload in payloads]
    home_blocks = [payload.get("home_feed") or {} for payload in payloads]
    return {
        **base,
        "merge_source_count": len(payloads),
        "following": following,
        "home_feed": {
            **(home_blocks[0] if home_blocks else {}),
            "items": merge_items(*[block.get("items") or [] for block in home_blocks]),
            "detail_items": merge_items(*[block.get("detail_items") or [] for block in home_blocks]),
        },
        "collection": {
            **(collection_blocks[0] if collection_blocks else {}),
            "items": merge_items(*[block.get("items") or [] for block in collection_blocks]),
            "detail_items": merge_items(*[block.get("detail_items") or [] for block in collection_blocks]),
        },
    }


def merge_x(payloads: list[dict[str, Any]]) -> dict[str, Any]:
    base = payloads[0]
    following_blocks = [payload.get("following") or {} for payload in payloads]
    home_blocks = [payload.get("home_feed") or {} for payload in payloads]
    bookmark_blocks = [payload.get("bookmarks") or {} for payload in payloads]
    return {
        **base,
        "merge_source_count": len(payloads),
        "following": {
            **(following_blocks[0] if following_blocks else {}),
            "accounts": merge_items(*[block.get("accounts") or [] for block in following_blocks]),
        },
        "home_feed": {
            **(home_blocks[0] if home_blocks else {}),
            "items": merge_items(*[block.get("items") or [] for block in home_blocks]),
            "detail_items": merge_items(*[block.get("detail_items") or [] for block in home_blocks]),
        },
        "bookmarks": {
            **(bookmark_blocks[0] if bookmark_blocks else {}),
            "items": merge_items(*[block.get("items") or [] for block in bookmark_blocks]),
            "detail_items": merge_items(*[block.get("detail_items") or [] for block in bookmark_blocks]),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inputs", nargs="+", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    payloads = [load(Path(path)) for path in args.inputs if Path(path).exists()]
    if not payloads:
        raise SystemExit("no input payloads")
    platform = payloads[0].get("platform")
    merged = merge_x(payloads) if platform == "x" else merge_zhihu(payloads)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    if platform == "x":
        summary = {
            "platform": "x",
            "following_accounts": len((merged.get("following") or {}).get("accounts") or []),
            "home_feed_items": len((merged.get("home_feed") or {}).get("items") or []),
            "home_feed_details": len((merged.get("home_feed") or {}).get("detail_items") or []),
            "bookmark_items": len((merged.get("bookmarks") or {}).get("items") or []),
            "bookmark_details": len((merged.get("bookmarks") or {}).get("detail_items") or []),
            "output": str(out),
        }
    else:
        summary = {
            "platform": "zhihu",
            "following_sets": len(merged.get("following") or []),
            "following_accounts": sum(len((part or {}).get("accounts") or []) for part in merged.get("following") or []),
            "home_feed_items": len((merged.get("home_feed") or {}).get("items") or []),
            "home_feed_details": len((merged.get("home_feed") or {}).get("detail_items") or []),
            "collection_items": len((merged.get("collection") or {}).get("items") or []),
            "collection_details": len((merged.get("collection") or {}).get("detail_items") or []),
            "output": str(out),
        }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
