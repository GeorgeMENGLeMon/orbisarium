#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any


UI_PATTERNS = [
    r"赞同\s+\d+\s+\d*\s*条评论\s+收藏\s+喜欢\s+分享\s+收起",
    r"赞同\s+\d+\s+添加评论\s+收藏\s+喜欢\s+分享\s+收起",
    r"理性发言，友善互动\s+\d+\s+条评论\s+默认\s+最新",
    r"点击查看全部评论\s+理性发言，友善互动",
    r"展开其他\s+\d+\s+条回复",
    r"(?:赞同|收藏|喜欢|分享|收起)(?:\s+(?:赞同|收藏|喜欢|分享|收起))*\s*$",
]

CODE_HINTS = [
    "import ",
    "def ",
    "class ",
    "torch.",
    "cuda",
    "__global__",
    "```",
]

PROMPT_HINTS = [
    "Task Contract",
    "Validation command",
    "Promotion criteria",
    "Create a separate implementation workspace",
    "You are working in a task implementation workspace",
]

MATH_HINTS = [
    r"\\frac",
    r"\\sum",
    r"\\int",
    r"\\log",
    r"\\theta",
    r"\\alpha",
    r"\\beta",
    r"O\([^)]+\)",
    r"[A-Za-z][A-Za-z0-9_]*\s*=\s*[-+*/^A-Za-z0-9_{}().\\]+",
]

URL_PATTERN = re.compile(r"https?://[^\s)）]+")
RESIDUAL_UI_PATTERNS = [
    ("action_bar_with_count", re.compile(r"赞同\s*\d+.*?(?:条评论|添加评论).*?收藏.*?喜欢.*?分享")),
    ("tail_action_bar", re.compile(r"(?:赞同|收藏|喜欢|分享|收起)(?:\s+(?:赞同|收藏|喜欢|分享|收起)){2,}\s*$")),
    ("comment_container", re.compile(r"理性发言，友善互动|默认\s+最新|展开其他\s+\d+\s+条回复")),
    ("collapse_button", re.compile(r"(?:^|\s)收起(?:\s|$)")),
]

PROMOTIONAL_LINE_PATTERNS = [
    re.compile(r"不加班神"),
    re.compile(r"(?:关注|添加|扫码|私信|领取|加我|微信|公众号|知识星球|小报童|训练营|课程|咨询).{0,24}(?:资料|福利|课程|报价|优惠|内推|群|二维码|链接)"),
    re.compile(r"(?:广告|推广|赞助|商务合作).{0,40}(?:微信|公众号|二维码|课程|咨询|链接|报名)"),
]

ACTION_TRAIL_PATTERN = re.compile(
    r"((?:编辑于|发布于)\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}(?:\s+赞同\s+\d+)?|赞同\s+\d+)"
    r"(?:\s+(?:\d+\s*条评论|添加评论))?"
    r"\s+(?:收藏|喜欢|分享|收起)(?:\s+(?:收藏|喜欢|分享|收起))*"
)


def stable_digest(*parts: str) -> str:
    raw = "|".join(str(part or "") for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def clean_space(text: str) -> str:
    text = str(text or "").replace("\u200b", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def normalize_match_text(text: str) -> str:
    text = str(text or "").lower()
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"[_\-—–|/\\:：·.,，。!！?？()\[\]【】#]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def strip_clipper_markdown(markdown: str) -> str:
    text = markdown.replace("\r\n", "\n")
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            text = text[end + 5 :]
    text = text.strip()
    # The StudyOS exporter already writes the item title; keep the clipper body
    # as the Original section to avoid a duplicated H1.
    text = re.sub(r"^#\s+.+\n+", "", text, count=1).strip()
    return text


def markdown_to_plain_text(markdown: str) -> str:
    text = re.sub(r"```.*?```", " ", markdown, flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]+\)", " ", text)
    text = re.sub(r"\[[^\]]+\]\(([^)]+)\)", r"\1", text)
    text = re.sub(r"^[#>\-\*\s]+", "", text, flags=re.M)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    return clean_space(text)


def clipper_candidate_score(item: dict[str, Any], path: Path) -> float:
    title = clean_space(item.get("title") or (item.get("detail") or {}).get("title") or "")
    normalized_title = normalize_match_text(title)
    normalized_name = normalize_match_text(path.stem)
    if not normalized_title or not normalized_name:
        return 0.0
    score = 0.0
    if normalized_name in normalized_title or normalized_title in normalized_name:
        score += 10.0
    title_tokens = set(normalized_title.split())
    name_tokens = set(normalized_name.split())
    if title_tokens and name_tokens:
        score += 6.0 * len(title_tokens & name_tokens) / len(title_tokens | name_tokens)
    if "kernel design agent" in normalized_title and "kernel design agent" in normalized_name:
        score += 8.0
    # Prefer files close to the dropzone root over generated exports.
    score -= max(0, len(path.parts) - 8) * 0.05
    return score


def find_clipper_markdown(item: dict[str, Any], clipper_root: str | Path | None) -> tuple[Path | None, str]:
    if not clipper_root:
        return None, ""
    root = Path(clipper_root).expanduser()
    if not root.exists():
        return None, ""
    best: tuple[float, Path | None] = (0.0, None)
    for path in root.rglob("*.md"):
        try:
            head = path.read_text(encoding="utf-8", errors="ignore")[:1200]
        except OSError:
            continue
        # Do not let GetInformation's own generated StudyOS exports become
        # structure oracles. That creates a circular clean -> export -> clean
        # feedback path and hides raw capture quality problems.
        if "getinformation/private-source" in head or "source_document_id:" in head:
            continue
        score = clipper_candidate_score(item, path)
        if score > best[0]:
            best = (score, path)
    if not best[1] or best[0] < 4.0:
        return None, ""
    try:
        return best[1], strip_clipper_markdown(best[1].read_text(encoding="utf-8"))
    except UnicodeDecodeError:
        return best[1], strip_clipper_markdown(best[1].read_text(errors="ignore"))


def remove_ui_noise(text: str) -> tuple[str, list[str]]:
    removed = []
    out = text
    if ACTION_TRAIL_PATTERN.search(out):
        removed.append("action_trail_preserved_metadata")
        out = ACTION_TRAIL_PATTERN.sub(r"\1", out)
    for pattern in UI_PATTERNS:
        matches = re.findall(pattern, out)
        if matches:
            removed.append(pattern)
            out = re.sub(pattern, " ", out)
    lines = []
    for line in re.split(r"\n+", out):
        stripped = clean_space(line)
        if not stripped:
            continue
        if any(pattern.search(stripped) for pattern in PROMOTIONAL_LINE_PATTERNS):
            removed.append("promotional_line")
            continue
        lines.append(stripped)
    out = "\n".join(lines)
    out = re.sub(r"\s+", " ", out).strip()
    return out, removed


def remove_markdown_ui_noise(markdown: str) -> tuple[str, list[str]]:
    """Remove action/promo noise from structured markdown without flattening it."""
    removed: list[str] = []
    cleaned_lines: list[str] = []
    in_fence = False
    for raw_line in str(markdown or "").replace("\r\n", "\n").splitlines():
        line = raw_line.rstrip()
        if line.strip().startswith("```"):
            in_fence = not in_fence
            cleaned_lines.append(line)
            continue
        if in_fence:
            cleaned_lines.append(line)
            continue
        stripped = clean_space(line)
        if stripped and any(pattern.search(stripped) for pattern in PROMOTIONAL_LINE_PATTERNS):
            removed.append("promotional_line")
            continue
        next_line = ACTION_TRAIL_PATTERN.sub(r"\1", line)
        if next_line != line:
            removed.append("action_trail_preserved_metadata")
        for pattern in UI_PATTERNS:
            if re.search(pattern, next_line):
                removed.append(pattern)
                next_line = re.sub(pattern, " ", next_line)
        cleaned_lines.append(next_line.rstrip())
    out = "\n".join(cleaned_lines)
    out = re.sub(r"\n{4,}", "\n\n\n", out).strip()
    return out, removed


def residual_ui_noise(text: str) -> dict[str, int]:
    """Detect remaining UI chrome without treating ordinary words as noise.

    Words such as "喜欢" and "分享" often occur in normal Chinese prose. They
    should not fail a capture unless they appear in an action-bar pattern.
    """
    out: dict[str, int] = {}
    for name, pattern in RESIDUAL_UI_PATTERNS:
        count = len(pattern.findall(text))
        if count:
            out[name] = count
    return out


def has_math_hint(text: str) -> bool:
    return any(re.search(pattern, text) for pattern in MATH_HINTS)


def has_strong_math_hint(text: str) -> bool:
    return bool(re.search(r"\\(?:frac|sum|int|theta|alpha|beta|log)|\$\$?[^$\n]+\$\$?", text))


def has_strong_code_hint(text: str) -> bool:
    return bool(
        re.search(
            r"\b(import|from)\s+\w+|def\s+\w+\(|class\s+\w+|__global__|#include|```|\{\s*\"[^\"]+\"\s*:|(^|\s)(git|python3?|pip|pytest|curl|mkdir|cd|export)\s+[-\w./]",
            text,
            flags=re.M,
        )
    )


def mostly_math(text: str) -> bool:
    stripped = text.strip()
    if not stripped or len(stripped) > 360:
        return False
    if not has_math_hint(stripped):
        return False
    chinese_chars = len(re.findall(r"[\u4e00-\u9fff]", stripped))
    if chinese_chars > 20 and not has_strong_math_hint(stripped):
        return False
    math_chars = sum(1 for ch in stripped if ch in "\\{}_^=+-*/()[]<>|$0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ ")
    return math_chars / max(1, len(stripped)) > 0.72


def format_inline_math(text: str) -> str:
    text = re.sub(r"(?<![$`])\bO\(([^)]+)\)", r"$O(\1)$", text)
    return text


def format_inline_code_terms(text: str) -> str:
    """Mark compact technical tokens as inline code without touching fenced blocks."""
    replacements = [
        r"ratio_i\s*=\s*baseline_latency_i\s*/\s*candidate_latency_i",
        r"avg_speedup\s*=\s*mean_i\(ratio_i\)",
        r"/humanize:gen-plan",
        r"/humanize:start-rlcr-loop",
        r"docs/draft\.md",
        r"docs/plan\.md",
        r"prompts/basic-flow\.md",
        r"eval_config\.yaml",
        r"benchmark\.csv",
        r"candidates\.jsonl",
        r"timing\.py",
        r"lowbit\.py",
        r"sampling\.py",
        r"flashinfer_wrapper_[A-Za-z0-9_]+",
        r"speedup_factor",
        r"baseline_latency_i",
        r"candidate_latency_i",
        r"reference_latency_ms",
        r"latency_ms",
        r"avg_speedup",
        r"fast_p",
        r"ratio_i",
    ]

    def wrap(match: re.Match[str]) -> str:
        value = match.group(0)
        start, end = match.span()
        if text[:start].count("`") % 2 == 1:
            return value
        if (start > 0 and text[start - 1] == "`") or (end < len(text) and text[end:end + 1] == "`"):
            return value
        return f"`{value}`"

    for pattern in replacements:
        text = re.sub(rf"(?<!`)\b{pattern}\b(?!`)" if not pattern.startswith("/") else rf"(?<!`){pattern}(?!`)", wrap, text)
    return text


def looks_like_tree(text: str) -> bool:
    if "工作区" not in text and "\n" not in text:
        return False
    tokens = re.findall(r"[\w.-]+/|[\w.-]+\.(?:md|jsonl|json|csv|py|yaml|toml|sh)", text)
    return len(tokens) >= 4 and any(token.endswith("/") for token in tokens)


def looks_like_code_or_config(text: str) -> tuple[bool, str]:
    stripped = text.strip()
    lowered = stripped.lower()
    if not stripped:
        return False, ""
    chinese_chars = len(re.findall(r"[\u4e00-\u9fff]", stripped))
    if chinese_chars > 30 and not stripped.startswith(("{", "#", "import ", "from ", "def ", "class ")):
        return False, ""
    if stripped.startswith("{") and re.search(r'"\w+"\s*:', stripped):
        return True, "json"
    if re.match(r"^(import|from)\s+\w+", stripped) or re.match(r"^(def|class)\s+\w+", stripped):
        return True, "python"
    if "__global__" in stripped or "#include" in stripped:
        return True, "cpp"
    command_line_pattern = re.compile(
        r"(?m)^\s*(?:"
        r"git\s+(?:clone|status|add|commit|pull|push|diff|checkout|switch|branch|merge|rebase|log|show|remote|fetch|reset)\b"
        r"|python3?\s+[-\w./]"
        r"|pip\s+(?:install|uninstall|show|freeze|list)\b"
        r"|pytest(?:\s+[-\w./]|$)"
        r"|curl\s+[-\w./:]"
        r"|mkdir\s+[-\w./]"
        r"|cd\s+[-\w./]"
        r"|export\s+[A-Za-z_][A-Za-z0-9_]*="
        r"|cat\s+[-\w./]"
        r")"
    )
    if command_line_pattern.search(stripped):
        return True, "bash"
    if re.search(r"^[A-Za-z_][\w.-]*:\s+.+", stripped) and len(re.findall(r"[A-Za-z_][\w.-]*:\s+", stripped)) >= 3:
        return True, "yaml"
    return False, ""


def split_pseudo_sections(text: str) -> list[str]:
    # Conservative section recovery. Short technical words such as Definition,
    # Workload, Baseline, Input, and Output are not headings unless they appear
    # in a strong section boundary; otherwise they often occur inside prose.
    strong_markers = [
        "写在前面",
        "背景：",
        "数据格式",
        "评估",
        "Harness 框架",
        "工作流",
        "Stage 1",
        "Stage 2",
        "Stage 3",
        "两个 Skills",
        "KernelWiki",
        "实验结果",
        "Agent设计发展趋势",
        "总结",
    ]
    escaped = "|".join(re.escape(m) for m in sorted(strong_markers, key=len, reverse=True))
    text = re.sub(rf"(?<![#\w])\s+({escaped})\s+", r"\n\n## \1\n\n", text)
    text = re.sub(r"(## 数据格式\s+)(Definition)(\s+定义输入输出)", r"\1\n\n### \2\n\n\3", text)
    text = re.sub(r"(?<=\n)(Definition)(\s+定义输入输出)", r"### \1\n\n\2", text)
    text = re.sub(r"(?<=\n)(Workload)(\s+所有变量的具体值)", r"### \1\n\n\2", text)
    text = re.sub(r"(?<=\n)(Baseline)(\s+[^。\n]{2,80})", r"### \1\n\n\2", text)
    return [part.strip() for part in text.split("\n\n") if part.strip()]


def fence_structured_blocks(markdown: str) -> str:
    # Keep this conservative: only fence obvious prompt/template/json/python blocks.
    replacements = [
        (
            r"(Create a separate implementation workspace for the target task\..*?Record candidates, benchmark or evaluation results, profiling evidence, and final promotion decisions\.)",
            "text",
        ),
        (
            r"(# Kernel Design Agents Basic Flow Prompt.*?Do not start implementation until the draft exists\.)",
            "markdown",
        ),
        (
            r"(工作区[:：]\s*.*?(?:`?candidates\.jsonl`?))",
            "text",
        ),
        (
            r"((?:一个\s+)?Definition\s+示例[:：]?\s*|示例[:：]\s*)(\{\s*\"name\":\s*\"[^\n]+?\".*?\"reference\"\s*:\s*\})\s*(?=一个 reference 示例)",
            "json_prefixed",
        ),
        (
            r"(Workload 所有变量的具体值.*?)(\{\s*\"definition\"\s*:\s*\"[^\n]+?\".*?\})\s*(?=Baseline|## Baseline|评估)",
            "json_prefixed",
        ),
        (
            r"(^|\s)(\{\s*\"name\"\s*:\s*\"[^\"\n]+\"[^{}]*\}\s*)",
            "json_simple",
        ),
        (
            r"(import torch.*?return [^\n]+)",
            "python",
        ),
    ]
    out = markdown
    for pattern, lang in replacements:
        if lang == "json_prefixed":
            out = re.sub(pattern, lambda m: f"{m.group(1).strip()}\n\n```json\n{m.group(2).strip()}\n```\n\n", out, flags=re.S)
        elif lang == "json_simple":
            out = re.sub(pattern, lambda m: f"{m.group(1)}\n\n```json\n{m.group(2).strip()}\n```\n\n", out, flags=re.S)
        else:
            out = re.sub(pattern, lambda m: f"\n\n```{lang}\n{m.group(1).strip()}\n```\n\n", out, flags=re.S)
    return out


def split_zhihu_comment_container(text: str, links: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    body = re.sub(r"^理性发言，友善互动\s+\d+\s+条评论\s+默认\s+最新\s+", "", text).strip()
    body = re.sub(r"\s+展开其他\s+\d+\s+条回复\s+", " ", body)
    body = re.sub(r"\s+点击查看全部评论\s+理性发言，友善互动\s*$", "", body).strip()
    name_to_urls: dict[str, list[str]] = {}
    ordered_names: list[str] = []
    for link in links or []:
        if not isinstance(link, dict):
            continue
        name = clean_space(link.get("text") or "")
        href = clean_space(link.get("href") or "")
        if not name or not href or ("/people/" not in href and "/org/" not in href):
            continue
        name_to_urls.setdefault(name, [])
        if href not in name_to_urls[name]:
            name_to_urls[name].append(href)
        if name not in ordered_names:
            ordered_names.append(name)

    def clean_comment_tail(value: str) -> str:
        out = clean_space(value)
        out = re.sub(r"\s+\d{4}-\d{2}-\d{2}\s+·\s+\S+\s+回复(?:\s+\d+|\s+喜欢)?\s*$", "", out)
        out = re.sub(r"\s+\d{2}-\d{2}\s+·\s+\S+\s+回复(?:\s+\d+|\s+喜欢)?\s*$", "", out)
        out = re.sub(r"\s+喜欢\s*$", "", out)
        return clean_space(out)

    comments = []
    matches: list[tuple[int, int, str]] = []
    for name in ordered_names:
        for match in re.finditer(re.escape(name), body):
            start = match.start()
            end = match.end()
            if matches and abs(start - matches[-1][0]) < 2:
                continue
            matches.append((start, end, name))
            break
    matches.sort(key=lambda item: item[0])
    if matches:
        for idx, (start, end, author) in enumerate(matches):
            next_start = matches[idx + 1][0] if idx + 1 < len(matches) else len(body)
            comment_text = clean_comment_tail(body[end:next_start])
            if not author or not comment_text or len(comment_text) < 6:
                continue
            comments.append({
                "author_name": author,
                "author_url": (name_to_urls.get(author) or [""])[0],
                "text": comment_text,
                "source": "parsed_comment_container",
                "links": links or [],
            })
    if comments:
        return comments

    pattern = re.compile(
        r"(?P<author>[\u4e00-\u9fffA-Za-z0-9_·.-]{1,28})(?:\s+作者)?\s+"
        r"(?P<text>.*?)(?:\s+\d{2}-\d{2}\s+·\s+[^ ]+\s+回复(?:\s+\d+|\s+喜欢|))",
        flags=re.S,
    )
    for match in pattern.finditer(body):
        author = clean_space(match.group("author"))
        comment_text = clean_comment_tail(match.group("text"))
        if not author or not comment_text or len(comment_text) < 6:
            continue
        comments.append({
            "author_name": author,
            "author_url": (name_to_urls.get(author) or [""])[0],
            "text": comment_text,
            "source": "parsed_comment_container_fallback",
            "links": links or [],
        })
    deduped = []
    seen = set()
    for comment in comments:
        key = (comment["author_name"], comment["text"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(comment)
    return deduped


def choose_item_title(item: dict[str, Any]) -> str:
    detail = item.get("detail") or {}
    def normalize_title(value: str) -> str:
        text = clean_space(value or "")
        if not text:
            return ""
        match = re.match(r"^(.{6,160}?)(?:\s+[一二三四五六七八九十]+、|\s+\d+\.\s+|\s+引言\s+|\s+Summary\s+\d+\.)", text)
        if match:
            text = match.group(1)
        return text[:180].strip()
    candidates = [
        normalize_title(detail.get("page_heading") or ""),
        clean_space(detail.get("title") or ""),
        clean_space(item.get("title") or ""),
        clean_space(detail.get("actual_url") or ""),
    ]
    for candidate in candidates:
        if not candidate:
            continue
        if candidate.startswith("https://"):
            continue
        return normalize_title(candidate)
    return ""


def render_part(part: str) -> str:
    part = part.strip()
    if not part:
        return ""
    if part.startswith("## "):
        return part
    is_code, lang = looks_like_code_or_config(part)
    if is_code:
        return f"```{lang or 'text'}\n{part}\n```"
    if part.lstrip().startswith(("工作区", "task-workspace/")) and looks_like_tree(part):
        return f"```text\n{part}\n```"
    if mostly_math(part):
        return f"$$\n{part}\n$$"
    return format_inline_code_terms(format_inline_math(part))


def render_markdown(clean_text: str) -> str:
    parts = split_pseudo_sections(clean_text)
    rendered = [render_part(part) for part in parts if part.strip()]
    markdown = "\n\n".join(part for part in rendered if part)
    markdown = fence_structured_blocks(markdown)
    markdown = re.sub(r"\n{3,}", "\n\n", markdown)
    return markdown.strip()


def extract_structure_blocks(markdown: str) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for match in re.finditer(r"```([A-Za-z0-9_-]*)\n(.*?)\n```", markdown, flags=re.S):
        lang = match.group(1) or "text"
        body = match.group(2).strip()
        block_type = "tree" if looks_like_tree(body) else "code"
        blocks.append({
            "type": block_type,
            "language": lang,
            "start": match.start(),
            "end": match.end(),
            "preview": body[:240],
        })
    for match in re.finditer(r"\$\$\n(.*?)\n\$\$|\$([^$\n]+)\$", markdown, flags=re.S):
        body = (match.group(1) or match.group(2) or "").strip()
        blocks.append({
            "type": "math",
            "start": match.start(),
            "end": match.end(),
            "preview": body[:240],
        })
    for match in re.finditer(r"^##\s+(.+)$", markdown, flags=re.M):
        blocks.append({
            "type": "heading",
            "start": match.start(),
            "end": match.end(),
            "text": match.group(1).strip(),
        })
    for match in URL_PATTERN.finditer(markdown):
        blocks.append({
            "type": "link_list",
            "start": match.start(),
            "end": match.end(),
            "url": match.group(0),
        })
    blocks.sort(key=lambda block: int(block.get("start", 0)))
    return blocks


def summarize_structure(blocks: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for block in blocks:
        key = str(block.get("type") or "unknown")
        counts[key] = counts.get(key, 0) + 1
        if key == "code":
            lang = str(block.get("language") or "text")
            counts[f"code:{lang}"] = counts.get(f"code:{lang}", 0) + 1
    return counts


def source_quality_score(
    *,
    source_type: str,
    markdown: str,
    clean_text: str,
    removed_ui_patterns: list[str] | None = None,
) -> tuple[int, dict[str, Any]]:
    blocks = extract_structure_blocks(markdown)
    counts = summarize_structure(blocks)
    residual_noise = residual_ui_noise(clean_text)
    image_count = len(re.findall(r"!\[[^\]]*\]\([^)]+\)|!\[\[[^\]]+\]\]", markdown))
    heading_count = counts.get("heading", 0)
    code_count = counts.get("code", 0) + counts.get("tree", 0)
    link_count = counts.get("link_list", 0)
    score = 20
    score += min(20, len(clean_text) // 900)
    score += min(18, heading_count * 3)
    score += min(16, code_count * 4)
    score += min(12, link_count)
    score += min(10, image_count * 2)
    if source_type == "web_clipper":
        score += 10
    if source_type == "playwright_raw" and len(clean_text) > 3000:
        score += 4
    if removed_ui_patterns:
        score -= min(12, len(removed_ui_patterns) * 2)
    score -= min(25, sum(residual_noise.values()) * 2)
    if len(clean_text) < 500:
        score -= 16
    score = max(0, min(100, score))
    metrics = {
        "score": score,
        "source_type": source_type,
        "clean_chars": len(clean_text),
        "markdown_chars": len(markdown),
        "heading_count": heading_count,
        "code_or_tree_count": code_count,
        "link_count": link_count,
        "image_count": image_count,
        "residual_ui_noise": residual_noise,
        "removed_ui_pattern_count": len(removed_ui_patterns or []),
        "structure_block_counts": counts,
    }
    return score, metrics


def item_media_assets(item: dict[str, Any]) -> list[dict[str, Any]]:
    detail = item.get("detail") or {}
    assets = []
    for key in ("images", "media_assets", "screenshots"):
        for value in detail.get(key) or item.get(key) or []:
            if isinstance(value, dict):
                assets.append(value)
            elif value:
                assets.append({"src": str(value), "source_field": key})
    for key in ("screenshot_path", "screenshot_artifact_id"):
        value = detail.get(key) or item.get(key)
        if value:
            assets.append({"src": str(value), "source_field": key, "asset_type": "screenshot"})
    return assets


def item_author_profile(item: dict[str, Any]) -> dict[str, Any]:
    detail = item.get("detail") or {}
    profile = {}
    for key in ("author_name", "author_url", "author_headline", "author_badge", "author_bio"):
        value = item.get(key) or detail.get(key)
        if value:
            profile[key] = value
    nested = detail.get("author_profile") or item.get("author_profile")
    if isinstance(nested, dict):
        profile.update({k: v for k, v in nested.items() if v})
    return profile


def make_capture_source(
    *,
    source_type: str,
    markdown: str,
    clean_text: str,
    raw_text: str = "",
    path: str = "",
    removed_ui_patterns: list[str] | None = None,
) -> dict[str, Any]:
    score, metrics = source_quality_score(
        source_type=source_type,
        markdown=markdown,
        clean_text=clean_text,
        removed_ui_patterns=removed_ui_patterns or [],
    )
    return {
        "source_id": f"{source_type}_{stable_digest(path, markdown[:500], clean_text[:500])}",
        "source_type": source_type,
        "path": path,
        "raw_chars": len(raw_text),
        "clean_text": clean_text,
        "markdown": markdown,
        "removed_ui_patterns": removed_ui_patterns or [],
        "score": score,
        "metrics": metrics,
    }


def build_capture_bundle(
    item: dict[str, Any],
    *,
    raw_text: str,
    clean_text: str,
    raw_markdown: str,
    removed_ui_patterns: list[str],
    clipper_path: Path | None,
    clipper_markdown: str,
) -> dict[str, Any]:
    sources: list[dict[str, Any]] = []
    if raw_text or raw_markdown:
        sources.append(
            make_capture_source(
                source_type="playwright_raw",
                markdown=raw_markdown,
                clean_text=clean_text,
                raw_text=raw_text,
                removed_ui_patterns=removed_ui_patterns,
            )
        )
    if clipper_markdown:
        clean_clipper_markdown, clipper_removed = remove_markdown_ui_noise(clipper_markdown)
        sources.append(
            make_capture_source(
                source_type="web_clipper",
                markdown=clean_clipper_markdown,
                clean_text=markdown_to_plain_text(clean_clipper_markdown),
                raw_text=clipper_markdown,
                path=str(clipper_path or ""),
                removed_ui_patterns=clipper_removed,
            )
        )
    if not sources:
        sources.append(
            make_capture_source(
                source_type="empty_fallback",
                markdown="",
                clean_text="",
            )
        )
    selected = max(sources, key=lambda source: (int(source.get("score", 0)), 1 if source.get("source_type") == "web_clipper" else 0))
    for source in sources:
        source["selected"] = source["source_id"] == selected["source_id"]
    return {
        "version": "capture-bundle-v1",
        "bundle_id": f"capture_bundle_{stable_digest(item.get('url') or '', item.get('title') or '', raw_text[:500])}",
        "selected_source_id": selected["source_id"],
        "selected_source_type": selected["source_type"],
        "selection_reason": "highest_structure_score",
        "sources": sources,
        "comments": item_comments(item),
        "author_profile": item_author_profile(item),
        "media_assets": item_media_assets(item),
    }


def extract_quality(
    text: str,
    clean_text: str,
    comments: list[dict[str, Any]],
    removed: list[str],
    structure_blocks: list[dict[str, Any]],
    metadata_text: str = "",
) -> dict[str, Any]:
    scoring_text = f"{metadata_text}\n{clean_text}".strip()
    scoring_lower = scoring_text.lower()
    prompt_hits = [h for h in PROMPT_HINTS if h in clean_text]
    code_hits = [h for h in CODE_HINTS if h.lower() in clean_text.lower()]
    residual_noise = residual_ui_noise(clean_text)
    structure_counts = summarize_structure(structure_blocks)
    format_warnings = []
    hard_check_failures = []
    residual_total = sum(residual_noise.values())
    if residual_total > 0:
        hard_check_failures.append("residual_ui_noise")
    elif residual_noise:
        format_warnings.append("minor_residual_ui_noise")
    if has_strong_code_hint(clean_text) and not any(block.get("type") == "code" for block in structure_blocks):
        format_warnings.append("strong_code_or_config_not_fenced")
    elif code_hits and not any(block.get("type") == "code" for block in structure_blocks):
        format_warnings.append("code_terms_without_fenced_block")
    if has_strong_math_hint(clean_text) and not any(block.get("type") == "math" for block in structure_blocks):
        format_warnings.append("strong_math_hint_not_formatted")
    elif has_math_hint(clean_text) and not any(block.get("type") == "math" for block in structure_blocks):
        format_warnings.append("math_terms_without_math_block")
    if any(
        "理性发言，友善互动" in str(comment.get("text") or "")
        or "展开其他" in str(comment.get("text") or "")
        or "默认 最新" in str(comment.get("text") or "")
        for comment in comments
    ):
        hard_check_failures.append("comment_container_noise")
    value_terms = [
        "paper",
        "论文",
        "arxiv",
        "scholar",
        "github",
        "代码",
        "CUDA",
        "GPU",
        "kernel",
        "Triton",
        "PyTorch",
        "benchmark",
        "dataset",
        "实验",
        "复现",
        "MLSys",
        "NeurIPS",
        "ICML",
        "ICLR",
        "ACL",
        "CVPR",
        "vLLM",
        "SGLang",
        "FlashInfer",
        "Flash Attention",
        "Codex",
        "Claude",
        "OpenAI",
        "Anthropic",
        "DeepMind",
        "World Labs",
        "agent",
        "agents",
        "harness",
        "autoresearch",
        "workflow",
        "reasoning",
        "inference",
        "RL",
        "PhD",
        "博士",
        "实习",
        "科研",
        "课程",
        "MIT",
        "CMU",
        "清华",
        "北大",
        "中科大",
        "中国科学院",
        "AI Infra",
        "税法",
        "crypto",
        "web3",
        "Uniswap",
        "LLM",
        "world model",
    ]
    trusted_people_terms = [
        "karpathy",
        "drfeifei",
        "fei-fei",
        "satyanadella",
        "mvanhorn",
        "trq212",
        "omarsar0",
        "dair_ai",
        "goodside",
        "simonw",
        "fchollet",
        "ylecun",
        "shunyu",
        "sutton",
        "kaiming",
    ]
    source_signal_terms = [
        "x.com/",
        "zhihu.com/",
        "zhuanlan.zhihu.com/",
        "github.com/",
        "openai.com/",
        "anthropic.com/",
        "deepmind.google/",
    ]
    value_hits = [term for term in value_terms if term.lower() in scoring_lower]
    trusted_hits = [term for term in trusted_people_terms if term.lower() in scoring_lower]
    source_hits = [term for term in source_signal_terms if term.lower() in scoring_lower]
    short_signal_bonus = 0
    if len(clean_text) < 1200 and (trusted_hits or len(set(value_hits)) >= 2):
        short_signal_bonus = 8
    if len(clean_text) < 500 and trusted_hits and source_hits:
        short_signal_bonus += 5
    score = (
        35
        + min(35, len(set(value_hits)) * 4)
        + min(12, len(set(trusted_hits)) * 6)
        + min(8, len(set(source_hits)) * 2)
        + min(15, len(clean_text) // 3000)
        + min(10, len(comments) * 2)
        + short_signal_bonus
    )
    score -= min(25, sum(residual_noise.values()) * 2)
    score = max(0, min(100, score))
    return {
        "raw_chars": len(text),
        "clean_chars": len(clean_text),
        "removed_ui_patterns": removed,
        "residual_ui_noise": residual_noise,
        "prompt_or_template_blocks": prompt_hits,
        "code_or_structured_blocks": code_hits,
        "structure_block_counts": structure_counts,
        "format_warnings": format_warnings,
        "hard_check_failures": hard_check_failures,
        "value_terms": value_hits,
        "trusted_people_terms": trusted_hits,
        "source_signal_terms": source_hits,
        "comment_count": len(comments),
        "content_value_score": score,
        "needs_human_review": bool(hard_check_failures) or score < 55,
    }


def item_body(item: dict[str, Any]) -> str:
    detail = item.get("detail") or {}
    main = detail.get("main") or {}
    return clean_space(
        detail.get("body_text")
        or main.get("text")
        or item.get("body_text")
        or item.get("excerpt")
        or ""
    )


def item_raw_markdown(item: dict[str, Any]) -> str:
    detail = item.get("detail") or {}
    markdown = detail.get("body_markdown") or item.get("body_markdown") or ""
    return str(markdown or "").strip()


def item_comments(item: dict[str, Any]) -> list[dict[str, Any]]:
    detail = item.get("detail") or {}
    return [c for c in detail.get("comments") or [] if isinstance(c, dict) and str(c.get("text") or "").strip()]


def clean_comment(comment: dict[str, Any]) -> dict[str, Any] | None:
    raw_text = clean_space(comment.get("text") or "")
    if any(term in raw_text for term in ("理性发言，友善互动", "默认 最新", "展开其他")):
        return None
    clean_text, removed = remove_ui_noise(raw_text)
    clean_text = re.sub(r"^(理性发言，友善互动|默认|最新)\s+", "", clean_text).strip()
    clean_text = re.sub(r"\s+回复(?:\s+\d+)?(?:\s+喜欢)?\s*$", "", clean_text).strip()
    if not clean_text:
        return None
    if "理性发言，友善互动" in clean_text or "展开其他" in clean_text:
        return None
    if len(clean_text) > 450 and any(term in clean_text for term in ("条评论", "默认 最新", "展开其他")):
        return None
    return {
        **comment,
        "author_name": clean_space(comment.get("author_name") or ""),
        "author_url": clean_space(comment.get("author_url") or ""),
        "text": clean_text,
        "cleaning": {
            "removed_ui_patterns": removed,
            "raw_chars": len(raw_text),
            "clean_chars": len(clean_text),
        },
    }


def clean_item(item: dict[str, Any], clipper_root: str | Path | None = None) -> dict[str, Any]:
    raw_text = item_body(item)
    clean_text, removed = remove_ui_noise(raw_text)
    clean_text = clean_space(clean_text)
    title = choose_item_title(item)
    item_author_name = clean_space(item.get("author_name") or "")
    item_author_url = clean_space(item.get("author_url") or "")
    clipper_path, clipper_markdown = find_clipper_markdown(item, clipper_root)
    raw_markdown = item_raw_markdown(item) or render_markdown(clean_text)
    capture_bundle = build_capture_bundle(
        item,
        raw_text=raw_text,
        clean_text=clean_text,
        raw_markdown=raw_markdown,
        removed_ui_patterns=removed,
        clipper_path=clipper_path,
        clipper_markdown=clipper_markdown,
    )
    selected_source = next(
        source for source in capture_bundle["sources"]
        if source.get("source_id") == capture_bundle["selected_source_id"]
    )
    markdown = str(selected_source.get("markdown") or raw_markdown)
    selected_clean_text = str(selected_source.get("clean_text") or clean_text)
    markdown_recovered = False
    if len(selected_clean_text.strip()) >= 600:
        markdown_len = len(markdown.strip())
        clean_len = len(selected_clean_text.strip())
        if markdown_len <= max(40, int(clean_len * 0.08)):
            markdown = render_markdown(selected_clean_text)
            markdown_recovered = True
    structure_blocks = extract_structure_blocks(markdown)
    comments = item_comments(item)
    expanded_comments: list[dict[str, Any]] = []
    for comment in comments:
        raw_comment_text = str(comment.get("text") or "")
        if "理性发言，友善互动" in raw_comment_text and "默认 最新" in raw_comment_text:
            expanded_comments.extend(split_zhihu_comment_container(raw_comment_text, comment.get("links") or []))
        else:
            expanded_comments.append(comment)
    seen_comment_texts = set()
    cleaned_comments = []
    for cleaned_comment in (clean_comment(comment) for comment in expanded_comments):
        if not cleaned_comment:
            continue
        if item_author_url and clean_space(cleaned_comment.get("author_name") or "") == item_author_name:
            cleaned_comment["author_url"] = item_author_url
        key = clean_space(cleaned_comment.get("text") or "")
        if key in seen_comment_texts:
            continue
        seen_comment_texts.add(key)
        cleaned_comments.append(cleaned_comment)
    capture_bundle["cleaned_comments"] = cleaned_comments
    capture_bundle["comment_profile_expansion_candidates"] = [
        {
            "author_name": clean_space(comment.get("author_name") or ""),
            "author_url": clean_space(comment.get("author_url") or ""),
            "reason": "missing_comment_author_url",
            "source": "cleaned_comment",
        }
        for comment in cleaned_comments
        if clean_space(comment.get("author_name") or "") and not clean_space(comment.get("author_url") or "")
    ]
    detail = item.get("detail") or {}
    main = detail.get("main") or {}
    metadata_text = "\n".join(
        str(part or "")
        for part in (
            title,
            item.get("url"),
            item_author_name,
            item_author_url,
            item.get("author_handle"),
            detail.get("title"),
            main.get("author_name"),
            main.get("author_handle"),
            main.get("author_url"),
        )
    )
    quality = extract_quality(raw_text, selected_clean_text, cleaned_comments, removed, structure_blocks, metadata_text)
    if markdown_recovered:
        quality.setdefault("format_warnings", []).append("markdown_recovered_from_clean_text")
    quality["capture_bundle"] = {
        "bundle_id": capture_bundle["bundle_id"],
        "selected_source_id": capture_bundle["selected_source_id"],
        "selected_source_type": capture_bundle["selected_source_type"],
        "source_scores": [
            {
                "source_id": source.get("source_id"),
                "source_type": source.get("source_type"),
                "score": source.get("score"),
                "selected": source.get("selected"),
                "metrics": source.get("metrics"),
                "path": source.get("path"),
            }
            for source in capture_bundle["sources"]
        ],
    }
    if clipper_path:
        quality["structure_oracle"] = {
            "status": "matched",
            "path": str(clipper_path),
            "heading_count": sum(1 for block in structure_blocks if block.get("type") == "heading"),
        }
    else:
        quality["structure_oracle"] = {"status": "not_found"}
    return {
        **item,
        "cleaning": {
            "version": "private-source-cleaner-v2.3",
            "title": title,
            "raw_text": raw_text,
            "clean_text": clean_text,
            "clean_markdown": markdown,
            "selected_source_id": capture_bundle["selected_source_id"],
            "selected_source_type": capture_bundle["selected_source_type"],
            "selection_reason": capture_bundle.get("selection_reason") or "",
            "capture_bundle": capture_bundle,
            "structure_blocks": structure_blocks,
            "cleaned_comments": cleaned_comments,
            "quality_report": quality,
        },
    }


def clean_payload(payload: dict[str, Any], clipper_root: str | Path | None = None) -> dict[str, Any]:
    out = json.loads(json.dumps(payload, ensure_ascii=False))
    for section in ("collection", "home_feed"):
        block = out.get(section) or {}
        for key in ("detail_items", "items"):
            if key in block and isinstance(block[key], list):
                block[key] = [clean_item(item, clipper_root=clipper_root) for item in block[key]]
    # X private captures use bookmarks/detail_items. Keep the same cleaning
    # contract so downstream ingestion can prefer clean_markdown over raw text.
    for section in ("bookmarks", "likes", "home_feed"):
        block = out.get(section) or {}
        for key in ("detail_items", "items"):
            if key in block and isinstance(block[key], list):
                block[key] = [clean_item(item, clipper_root=clipper_root) for item in block[key]]
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--quality-report", default="")
    parser.add_argument("--bundle-output", default="")
    parser.add_argument("--clipper-root", default=os.environ.get("GETINFO_CLIPPER_ROOT", ""))
    args = parser.parse_args()

    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    default_clipper_root = Path("/Users/mengqingliu/StudyOS/_Inbox/Dropzone")
    clipper_root = args.clipper_root or (str(default_clipper_root) if default_clipper_root.exists() else "")
    cleaned = clean_payload(payload, clipper_root=clipper_root)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8")
    reports = []
    bundles = []
    for section in ("collection", "home_feed", "bookmarks", "likes"):
        for item in (cleaned.get(section) or {}).get("detail_items") or (cleaned.get(section) or {}).get("items") or []:
            c = item.get("cleaning") or {}
            if c.get("capture_bundle"):
                bundles.append({
                    "section": section,
                    "title": c.get("title") or item.get("title"),
                    "url": item.get("url"),
                    **c.get("capture_bundle"),
                })
            reports.append({
                "section": section,
                "title": c.get("title") or item.get("title"),
                "url": item.get("url"),
                **(c.get("quality_report") or {}),
            })
    if args.quality_report:
        qpath = Path(args.quality_report)
        qpath.parent.mkdir(parents=True, exist_ok=True)
        qpath.write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.bundle_output:
        bpath = Path(args.bundle_output)
        bpath.parent.mkdir(parents=True, exist_ok=True)
        bpath.write_text(json.dumps(bundles, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "status": "ok",
        "output": str(out_path),
        "items": len(reports),
        "quality_report": args.quality_report,
        "bundle_output": args.bundle_output,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
