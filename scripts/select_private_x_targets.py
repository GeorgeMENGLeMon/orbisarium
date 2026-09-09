#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


HIGH_VALUE_TERMS = [
    "AI",
    "LLM",
    "agent",
    "workflow",
    "harness",
    "reasoning",
    "benchmark",
    "paper",
    "arxiv",
    "github",
    "openai",
    "anthropic",
    "deepmind",
    "world model",
    "inference",
    "serving",
    "vllm",
    "sglang",
    "cuda",
    "gpu",
    "kernel",
    "compiler",
    "research",
    "course",
    "seminar",
    "finance",
    "crypto",
    "web3",
]

LOW_VALUE_TERMS = [
    "giveaway",
    "follow me",
    "subscribe",
    "promo",
    "marketing",
    "airdrop",
    "discount",
    "coach",
    "newsletter",
]


def load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def item_text(item: dict[str, Any]) -> str:
    return "\n".join(
        str(part or "")
        for part in (
            item.get("title"),
            item.get("url"),
            item.get("author_name"),
            item.get("body_text"),
            item.get("excerpt"),
            (item.get("cleaning") or {}).get("clean_text"),
        )
    )


def score_item(item: dict[str, Any]) -> tuple[int, list[str], list[str]]:
    text = item_text(item)
    lower = text.lower()
    hits = [term for term in HIGH_VALUE_TERMS if term.lower() in lower]
    low_hits = [term for term in LOW_VALUE_TERMS if term.lower() in lower]
    length = len(str(item.get("body_text") or item.get("excerpt") or ""))
    score = 24 + min(48, len(set(hits)) * 6) + min(18, length // 500)
    if item.get("external_links"):
        score += 10
    if item.get("media_assets"):
        score += 6
    score -= min(42, len(set(low_hits)) * 14)
    return max(0, min(100, score)), hits, low_hits


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--report", default="")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--min-score", type=int, default=55)
    parser.add_argument("--fallback-top", type=int, default=3)
    args = parser.parse_args()

    payload = load(Path(args.input))
    rows = []
    seen = set()
    for item in (payload.get("home_feed") or {}).get("items") or []:
        url = str(item.get("url") or "")
        if not url or url in seen:
            continue
        seen.add(url)
        score, hits, low_hits = score_item(item)
        rows.append({**item, "_selection_score": score, "_selection_hits": hits, "_selection_low_hits": low_hits})

    rows.sort(key=lambda row: (row.get("_selection_score") or 0, len(str(row.get("body_text") or ""))), reverse=True)
    selected = [row for row in rows if int(row.get("_selection_score") or 0) >= args.min_score][: args.limit]
    selection_mode = "threshold"
    if not selected and rows:
        fallback_pool = [
            row
            for row in rows
            if not row.get("_selection_low_hits")
            and int(row.get("_selection_score") or 0) >= max(36, args.min_score - 20)
        ]
        selected = fallback_pool[: min(args.limit, max(1, args.fallback_top))]
        selection_mode = "fallback_top" if selected else "none"

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"items": selected}, ensure_ascii=False, indent=2), encoding="utf-8")
    report = {
        "input": args.input,
        "selected": len(selected),
        "selection_mode": selection_mode,
        "total_home_items": len(rows),
        "limit": args.limit,
        "min_score": args.min_score,
        "fallback_top": args.fallback_top,
        "top": [
            {
                "score": row.get("_selection_score"),
                "title": row.get("title"),
                "url": row.get("url"),
                "hits": row.get("_selection_hits"),
                "low_hits": row.get("_selection_low_hits"),
            }
            for row in rows[: max(args.limit, 20)]
        ],
    }
    if args.report:
        Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": "ok", **{k: report[k] for k in ("selected", "total_home_items", "limit", "min_score")}, "output": str(out)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
