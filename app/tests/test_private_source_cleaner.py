from __future__ import annotations

import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CLEANER_PATH = ROOT / ".codex/skills/getinfo-private-source-cleaner/scripts/clean_private_source_capture.py"


def load_cleaner():
    spec = importlib.util.spec_from_file_location("clean_private_source_capture", CLEANER_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_private_source_cleaner_v2_preserves_raw_and_detects_structures() -> None:
    cleaner = load_cleaner()
    body = """
    作者 123 人赞同了该文章
    这是一段解释。复杂度是 O(n log n)，参考 https://github.com/example/repo。
    Create a separate implementation workspace for the target task. Define the task contract: objective, constraints, validation command, and promotion criteria. Start an agent session in the implementation workspace. Give the agent prompts/basic-flow.md, filled in with the task-specific details. Ask the agent to write a short plan draft to docs/draft.md in the implementation workspace. Convert the draft into an executable plan, either manually or with a planning tool such as Humanize. Implement in small iterations, verifying after each meaningful change. Record candidates, benchmark or evaluation results, profiling evidence, and final promotion decisions.
    工作区： task-workspace/ docs/ draft.md plan.md runs/ outputs/ profile/ benchmark.csv candidates.jsonl
    {"name": "workload", "shape": [1, 2, 3]}
    编辑于2026-06-22 12:00 赞同 10 收藏 喜欢 分享 收起
    """
    payload = {
        "collection": {
            "detail_items": [
                {
                    "title": "Kernel Design Agent 测试",
                    "url": "https://zhuanlan.zhihu.com/p/test",
                    "detail": {
                        "body_text": body,
                        "comments": [
                            {"text": "理性发言，友善互动 3 条评论 默认 最新 A 很好 展开其他 2 条回复"},
                            {"author_name": "Lyken", "text": "这个 workload trace 能否公开？我想复现实验。"},
                        ],
                    },
                }
            ]
        }
    }

    cleaned = cleaner.clean_payload(payload)
    item = cleaned["collection"]["detail_items"][0]
    cleaning = item["cleaning"]

    assert cleaning["version"].startswith("private-source-cleaner-v2")
    assert "raw_text" in cleaning
    assert "clean_markdown" in cleaning
    assert "structure_blocks" in cleaning
    assert "123 人赞同" in cleaning["clean_markdown"]
    assert "编辑于2026-06-22 12:00 赞同 10" in cleaning["clean_text"]
    assert "收藏 喜欢 分享 收起" not in cleaning["clean_text"]
    assert "```text" in cleaning["clean_markdown"]
    assert "```json" in cleaning["clean_markdown"]
    assert "$O(n log n)$" in cleaning["clean_markdown"]
    assert any(block["type"] == "code" and block["language"] == "json" for block in cleaning["structure_blocks"])
    assert any(block["type"] == "tree" for block in cleaning["structure_blocks"])
    assert any(block["type"] == "math" for block in cleaning["structure_blocks"])
    assert any(block["type"] == "link_list" for block in cleaning["structure_blocks"])
    assert len(cleaning["cleaned_comments"]) == 1
    assert cleaning["cleaned_comments"][0]["author_name"] == "Lyken"


def test_private_source_cleaner_marks_residual_ui_noise_for_review() -> None:
    cleaner = load_cleaner()
    quality = cleaner.extract_quality(
        "raw",
        "正文 理性发言，友善互动",
        [],
        [],
        [],
    )
    assert "residual_ui_noise" in quality["hard_check_failures"]
    assert quality["needs_human_review"] is True


def test_kda_regression_uses_clipper_oracle_and_keeps_inline_code(tmp_path: Path) -> None:
    cleaner = load_cleaner()
    clipper = tmp_path / "Kernel Design Agent方案解析.md"
    clipper.write_text(
        """# Kernel Design Agent方案解析

### 数据格式

### Definition

定义输入输出数据类型、shape 约束、dtype 和 reference 语义。

- **speedup_factor：相对 torch reference 的加速比**
- **baseline ratio：相对 FlashInfer/PyTorch baseline 的 workload 加速比**
- `ratio_i = baseline_latency_i / candidate_latency_i`
- `avg_speedup = mean_i(ratio_i)`

Humanize 提供两条核心 slash command：

- `/humanize:gen-plan`
- `/humanize:start-rlcr-loop`

```json
{"name": "moe", "inputs": {"x": {"dtype": "float16"}}}
```

```python
import torch
def run(x):
    return x
```
""",
        encoding="utf-8",
    )
    payload = {
        "collection": {
            "detail_items": [
                {
                    "title": "MIT-Han-Lab Kernel Design Agent方案解析",
                    "url": "https://zhuanlan.zhihu.com/p/kda",
                    "detail": {
                        "body_text": (
                            "数据格式 Definition 定义输入输出数据类型。"
                            "Definition 里那段 torch reference 的延迟。"
                            "Workload 的实际运行时间 ratio_i = baseline_latency_i / candidate_latency_i "
                            "avg_speedup = mean_i(ratio_i)。"
                            "Humanize 提供 /humanize:gen-plan 和 /humanize:start-rlcr-loop。"
                        ),
                        "comments": [],
                    },
                }
            ]
        }
    }

    cleaned = cleaner.clean_payload(payload, clipper_root=tmp_path)
    markdown = cleaned["collection"]["detail_items"][0]["cleaning"]["clean_markdown"]
    quality = cleaned["collection"]["detail_items"][0]["cleaning"]["quality_report"]
    bundle = cleaned["collection"]["detail_items"][0]["cleaning"]["capture_bundle"]

    assert quality["structure_oracle"]["status"] == "matched"
    assert bundle["version"] == "capture-bundle-v1"
    assert bundle["selected_source_type"] == "web_clipper"
    assert {source["source_type"] for source in bundle["sources"]} == {"playwright_raw", "web_clipper"}
    assert "## Definition\n\n里那段" not in markdown
    assert "## Workload\n\n$$" not in markdown
    assert "`/humanize:gen-plan`" in markdown
    assert "`/humanize:start-rlcr-loop`" in markdown
    assert "`ratio_i = baseline_latency_i / candidate_latency_i`" in markdown
    assert "`avg_speedup = mean_i(ratio_i)`" in markdown
    assert "```json" in markdown
    assert "```python" in markdown


def test_capture_bundle_keeps_comments_media_and_author_profile() -> None:
    cleaner = load_cleaner()
    payload = {
        "collection": {
            "detail_items": [
                {
                    "title": "高价值文章",
                    "url": "https://zhuanlan.zhihu.com/p/bundle",
                    "author_name": "研究员A",
                    "author_url": "https://www.zhihu.com/people/researcher-a",
                    "author_headline": "THU / AI infra",
                    "detail": {
                        "body_text": "这是一篇关于 CUDA kernel、benchmark 和 agent harness 的文章。",
                        "images": [{"src": "https://example.com/figure.png", "alt": "figure"}],
                        "screenshot_path": "/tmp/screenshot.png",
                        "comments": [
                            {"author_name": "评论者B", "author_url": "https://example.com/b", "text": "这个 trace 值得继续复现实验。"}
                        ],
                    },
                }
            ]
        }
    }

    cleaned = cleaner.clean_payload(payload)
    bundle = cleaned["collection"]["detail_items"][0]["cleaning"]["capture_bundle"]

    assert bundle["selected_source_type"] == "playwright_raw"
    assert bundle["author_profile"]["author_name"] == "研究员A"
    assert bundle["author_profile"]["author_url"] == "https://www.zhihu.com/people/researcher-a"
    assert bundle["comments"][0]["author_name"] == "评论者B"
    assert bundle["cleaned_comments"][0]["author_name"] == "评论者B"
    assert bundle["comment_profile_expansion_candidates"] == []
    assert any(asset["src"] == "https://example.com/figure.png" for asset in bundle["media_assets"])
    assert any(asset["src"] == "/tmp/screenshot.png" for asset in bundle["media_assets"])


def test_capture_bundle_tracks_missing_commenter_profiles() -> None:
    cleaner = load_cleaner()
    payload = {
        "collection": {
            "detail_items": [
                {
                    "title": "评论人物线索",
                    "url": "https://zhuanlan.zhihu.com/p/comments",
                    "detail": {
                        "body_text": "关于 agent workflow 和 benchmark 的短文。",
                        "comments": [
                            {"author_name": "Lyken", "text": "我是作者，想看 workload trace。"}
                        ],
                    },
                }
            ]
        }
    }
    bundle = cleaner.clean_payload(payload)["collection"]["detail_items"][0]["cleaning"]["capture_bundle"]
    assert bundle["cleaned_comments"][0]["author_name"] == "Lyken"
    assert bundle["comment_profile_expansion_candidates"][0]["author_name"] == "Lyken"
    assert bundle["comment_profile_expansion_candidates"][0]["reason"] == "missing_comment_author_url"


def test_private_source_cleaner_removes_promotional_lines_and_matches_zhihu_dropzone(tmp_path: Path) -> None:
    cleaner = load_cleaner()
    zhihu_dir = tmp_path / "Zhihu" / "2026-07-05"
    zhihu_dir.mkdir(parents=True)
    clipper = zhihu_dir / "高价值知乎文章.md"
    clipper.write_text(
        """# 高价值知乎文章

## 正文

这是 Web Clipper 版本的结构化正文。
""",
        encoding="utf-8",
    )
    payload = {
        "collection": {
            "detail_items": [
                {
                    "title": "高价值知乎文章",
                    "url": "https://zhuanlan.zhihu.com/p/promo",
                    "detail": {
                        "body_text": (
                            "这是一段有价值正文。\n"
                            "不加班神 关注公众号领取资料。\n"
                            "编辑于2026-07-05 12:30 赞同 42 收藏 喜欢 分享 收起"
                        ),
                        "comments": [],
                    },
                }
            ]
        }
    }

    cleaning = cleaner.clean_payload(payload, clipper_root=tmp_path)["collection"]["detail_items"][0]["cleaning"]

    assert cleaning["capture_bundle"]["selected_source_type"] == "web_clipper"
    assert "不加班神" not in cleaning["clean_text"]
    assert "领取资料" not in cleaning["clean_text"]
    assert "编辑于2026-07-05 12:30 赞同 42" in cleaning["clean_text"]
    assert "收藏 喜欢 分享 收起" not in cleaning["clean_text"]


def test_playwright_body_markdown_beats_flat_body_text() -> None:
    cleaner = load_cleaner()
    payload = {
        "collection": {
            "detail_items": [
                {
                    "title": "结构化 Playwright Raw",
                    "url": "https://zhuanlan.zhihu.com/p/structured",
                    "detail": {
                        "body_text": "标题 一段正文 item one item two import torch def run(x): return x",
                        "body_markdown": (
                            "## 标题\n\n"
                            "一段正文。\n\n"
                            "- item one\n"
                            "- item two\n\n"
                            "```python\nimport torch\ndef run(x):\n    return x\n```\n\n"
                            "![figure](https://example.com/figure.png)"
                        ),
                        "comments": [],
                    },
                }
            ]
        }
    }
    cleaning = cleaner.clean_payload(payload)["collection"]["detail_items"][0]["cleaning"]
    markdown = cleaning["clean_markdown"]
    assert cleaning["capture_bundle"]["selected_source_type"] == "playwright_raw"
    assert "## 标题" in markdown
    assert "- item one" in markdown
    assert "```python" in markdown
    assert "![figure](https://example.com/figure.png)" in markdown


def test_kda_fallback_does_not_split_definition_inside_sentence() -> None:
    cleaner = load_cleaner()
    markdown = cleaner.render_markdown(
        "数据格式 Definition 定义输入输出数据类型。"
        "Definition 里那段 torch reference 的延迟。"
        "Workload 的实际运行时间 ratio_i = baseline_latency_i / candidate_latency_i。"
    )
    assert "## Definition\n\n里那段" not in markdown
    assert "## Workload\n\n$$" not in markdown
    assert "`ratio_i = baseline_latency_i / candidate_latency_i`" in markdown
