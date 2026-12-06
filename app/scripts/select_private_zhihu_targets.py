#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any


HIGH_VALUE_TERMS = [
    "AI",
    "LLM",
    "大模型",
    "推理",
    "inference",
    "vllm",
    "sglang",
    "cuda",
    "gpu",
    "kernel",
    "triton",
    "flash attention",
    "mlsys",
    "systems",
    "分布式",
    "网络",
    "paper",
    "论文",
    "phd",
    "博士",
    "科研",
    "课程",
    "mit",
    "cmu",
    "berkeley",
    "harvard",
    "清华",
    "北大",
    "中科大",
    "uc davis",
    "meta",
    "xai",
    "openai",
    "anthropic",
    "deepmind",
    "agent",
    "agentic",
    "rl",
    "reinforcement learning",
    "harness",
    "codex",
    "claude",
    "研究",
    "实验",
    "复现",
    "benchmark",
    "ablation",
    "compiler",
    "编译",
    "kv cache",
    "vla",
    "world model",
    "moe",
    "nvlink",
    "flashinfer",
    "flashattention",
    "sgl",
    "infra",
    "mlsys",
    "neurips",
    "icml",
    "iclr",
    "acl",
    "finance",
    "金融",
    "税法",
    "crypto",
    "web3",
    "llvm",
    "编译器",
    "xpu",
    "hpc",
]

LOW_VALUE_TERMS = [
    "挽回",
    "前任",
    "恋爱",
    "保险",
    "医疗险",
    "鼻炎",
    "湿疹",
    "助听器",
    "降噪耳机",
    "电视",
    "领取",
    "咨询",
    "名额",
    "一对一",
    "测评",
    "润色机构",
    "宝子",
    "点击下面卡片",
    "岗位",
    "校招",
    "秋招",
    "offer",
    "专硕",
    "本科",
    "读书",
    "后悔吗",
    "值不值得",
    "怎么成为",
    "怎么知道",
    "一年挣",
    "感受是什么",
    "后来都怎么样了",
    "选算法岗还是后端开发",
    "最难过的一个瞬间",
    "值不值得去",
    "怎么出国",
]

RESEARCH_TITLE_TERMS = [
    "harness engineering",
    "llvm",
    "编译器",
    "agentic",
    "rl",
    "行为崩塌",
    "大模型",
    "推理",
    "moe",
    "vla",
    "world model",
    "编译",
    "kernel",
    "gpu",
    "xpu",
    "hpc",
    "flash",
    "benchmark",
    "论文",
    "复现",
    "infra",
    "nvlink",
    "mlsys",
    "neurips",
    "icml",
    "iclr",
    "acl",
]

IDENTITY_SIGNAL_TERMS = [
    "博士",
    "phd",
    "研究员",
    "实验室",
    "mit",
    "cmu",
    "berkeley",
    "stanford",
    "清华",
    "北大",
    "中科大",
    "中国科学院",
    "上交",
    "浙大",
    "南大",
    "thu",
    "pku",
    "nju",
]


def load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def item_text(item: dict[str, Any]) -> str:
    cleaning = item.get("cleaning") or {}
    return "\n".join(
        str(part or "")
        for part in (
            item.get("title"),
            item.get("url"),
            item.get("author_name"),
            item.get("body_text"),
            item.get("excerpt"),
            cleaning.get("clean_text"),
        )
    )


def title_text(item: dict[str, Any]) -> str:
    return str(item.get("title") or "")


ASCII_TERM_RE = re.compile(r"[A-Za-z0-9]")


def term_matches(text: str, term: str) -> bool:
    if not text or not term:
        return False
    if ASCII_TERM_RE.search(term):
        pattern = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(term)}(?![A-Za-z0-9_])", re.IGNORECASE)
        return bool(pattern.search(text))
    return term.lower() in text.lower()


def score_item(item: dict[str, Any]) -> tuple[int, list[str], list[str]]:
    text = item_text(item)
    title = title_text(item)
    hits = [term for term in HIGH_VALUE_TERMS if term_matches(text, term)]
    low_hits = [term for term in LOW_VALUE_TERMS if term_matches(text, term)]
    research_title_hits = [term for term in RESEARCH_TITLE_TERMS if term_matches(title, term)]
    identity_hits = [term for term in IDENTITY_SIGNAL_TERMS if term_matches(text, term)]
    length = len(str(item.get("body_text") or item.get("excerpt") or ""))
    author = str(item.get("author_name") or "")
    score = 12 + min(42, len(set(hits)) * 5) + min(18, length // 900)
    score += min(18, len(set(research_title_hits)) * 8)
    if len(set(research_title_hits)) >= 2:
        score += 10
    if str(item.get("url") or "").startswith("https://zhuanlan.zhihu.com/") and research_title_hits:
        score += 6
    score += min(12, len(set(identity_hits)) * 4)
    if author and identity_hits:
        score += 8
    score -= min(60, len(set(low_hits)) * 14)
    if research_title_hits and low_hits:
        score += 8
    return max(0, min(100, score)), hits, low_hits


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--report", default="")
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--min-score", type=int, default=55)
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
        title_lower = title_text(item).lower()
        title_hits = [term for term in RESEARCH_TITLE_TERMS if term.lower() in title_lower]
        rows.append(
            {
                **item,
                "_selection_score": score,
                "_selection_hits": hits,
                "_selection_title_hits": title_hits,
                "_selection_low_hits": low_hits,
            }
        )

    rows.sort(key=lambda row: (row.get("_selection_score") or 0, len(str(row.get("body_text") or ""))), reverse=True)
    selected = [row for row in rows if int(row.get("_selection_score") or 0) >= args.min_score][: args.limit]

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"items": selected}, ensure_ascii=False, indent=2), encoding="utf-8")
    report = {
        "input": args.input,
        "selected": len(selected),
        "total_home_items": len(rows),
        "limit": args.limit,
        "min_score": args.min_score,
        "top": [
            {
                "score": row.get("_selection_score"),
                "title": row.get("title"),
                    "url": row.get("url"),
                    "hits": row.get("_selection_hits"),
                    "title_hits": row.get("_selection_title_hits"),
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
