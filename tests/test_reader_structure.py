from __future__ import annotations

from getinfo.reporting.reader import render_research_reader_html
from getinfo.reporting.reader_structure import parse_topic_first_daily


PRIVATE_DAILY_MARKDOWN = """---
title: AI Daily Brief
date: 2026-08-02
tags:
  - intelligence/daily
---

# AI Daily Brief — 2026-08-02

## Flash Layer

- 一句话判断：真正重要的是证据如何进入可执行研究。
- 今日 Top signals：见下方 `Recent Signals`。
- 已采信号数：2

## Deep Intelligence Layer

## Recent Signals

### Research

### 1. Evidence-grounded systems

评论：这是一条需要继续验证的研究信号。

#### 原文内容读取

- 原始主张一。
- 原始主张二。

#### 事件与背景

事实：官方来源描述了一个可审计科研工作流。

#### 技术 / 论文 / 机制讲解

机制：候选生成之后必须回到证据、执行和验证。

#### 学习前置知识

- scientific workflow design
- evidence evaluation

#### 人物、机构、论文、项目和市场联系

需要继续补齐作者与实验室关系。

#### Lab strategy

观察发布者是否形成稳定路线。

#### Paper lineage

连接前置论文与独立复现。

#### Research invention mining

- 假设：审计结构减少返工。

#### Experiment blueprints

- baseline：自由对话。
- metric：纠错时间。

#### 验证状态与待补证据

- 尚无本轮实测结果。

#### 研究落点

把问题收束为结构化协作是否降低总研究成本。

[Evidence-grounded systems](https://example.com/research)

> [!info]- English snapshot
> **Original title:** Evidence-grounded systems
> **Source:** Official research source

### AI / Platform

### 2. Runtime trace release

评论：这是平台执行层信号。

#### 事件与背景

事实：官方发布了新的运行轨迹能力。

#### 原文内容读取

- 原始发布片段。

[Runtime trace release](https://example.com/runtime)

## Topic Research Digests

### Research OS

研究问题：如何让证据、实验和复盘形成闭环？

#### 可验证假设

- 固定验收指标能降低自我欺骗。

## Topic Timelines

### Research OS

- 2026-08-02：新增证据链。

## Analysis Findings

### Research OS remains provisional

实验闭环仍未完成。

## Watchlist

- 跟踪独立复现。

## Feedback / Next Actions

- 补齐 domain-specific benchmark。

## Source Index

- [Official research source](https://example.com/research)
"""


def test_parse_topic_first_daily_preserves_source_and_dossier_boundaries() -> None:
    document = parse_topic_first_daily(PRIVATE_DAILY_MARKDOWN)

    assert document is not None
    assert document.title == "AI Daily Brief — 2026-08-02"
    assert document.flash_markdown.startswith("- 一句话判断")
    assert len(document.events) == 2
    assert document.events[0].category == "Research"
    assert document.events[0].number == "1"
    assert document.events[0].title == "Evidence-grounded systems"
    assert document.events[0].source_url == "https://example.com/research"
    assert [part.title for part in document.events[0].subsections] == [
        "原文内容读取",
        "事件与背景",
        "技术 / 论文 / 机制讲解",
        "学习前置知识",
        "人物、机构、论文、项目和市场联系",
        "Lab strategy",
        "Paper lineage",
        "Research invention mining",
        "Experiment blueprints",
        "验证状态与待补证据",
        "研究落点",
        "English snapshot",
    ]
    assert "English snapshot" not in document.events[0].subsections[-2].markdown
    assert "Original title" in document.events[0].subsections[-1].markdown
    assert document.events[1].category == "AI / Platform"
    assert "如何让证据、实验和复盘形成闭环" in document.research_programs_markdown
    assert "跟踪独立复现" in document.watchlist_markdown
    assert "Official research source" in document.source_index_markdown


def test_parse_topic_first_daily_rejects_unrelated_markdown() -> None:
    assert parse_topic_first_daily("# Research Brief\n\n## Core Judgment\n\nEvidence.") is None


def test_private_daily_uses_topic_first_semantics_and_closed_dossiers() -> None:
    rendered = render_research_reader_html(
        "ai_daily_brief_obsidian_private",
        "AI Daily Brief",
        PRIVATE_DAILY_MARKDOWN,
    )

    assert '<section class="reader-flash"' in rendered
    assert ">AI Frontier Signals<" in rendered
    assert ">Paper Radar<" in rendered
    assert ">Research Programs<" in rendered
    assert ">Talent and Resource Allocation<" in rendered
    assert ">Opportunities<" in rendered
    assert "Deep Intelligence Layer" not in rendered
    assert "Recent Signals" not in rendered
    assert "AI Frontier Signals</code>" in rendered
    assert (
        '<a class="event-source-title" href="https://example.com/research"'
        in rendered
    )
    assert '<details class="dossier-group">' in rendered
    assert '<div class="event-facts">' in rendered
    assert "官方来源描述了一个可审计科研工作流。" in rendered
    assert "事实：官方来源描述了一个可审计科研工作流。" not in rendered
    assert '<div class="event-commentary">' in rendered
    assert '<details class="event-judgment-qa">' in rendered
    assert '<div class="event-commentary-role">提问</div>' in rendered
    assert '<div class="event-commentary-role">研究回复</div>' in rendered
    assert "它真正说明了什么，哪些结论仍不能成立" in rendered
    assert rendered.index('<div class="event-facts">') < rendered.index(
        '<div class="event-commentary">'
    )
    assert rendered.index('<div class="event-dossier">') < rendered.index(
        '<div class="event-commentary">'
    )
    assert "机制：候选生成之后必须回到证据、执行和验证。" in rendered
    assert '<h4>English snapshot</h4>' in rendered
    assert "[!info]-" not in rendered
    assert '<div class="reader-status"' not in rendered
    first_evidence_group = rendered.split("<summary>原文与证据</summary>", 1)[1].split(
        "</details>", 1
    )[0]
    assert "验证状态与待补证据" in first_evidence_group
    assert "尚无本轮实测结果" in first_evidence_group
    assert '<span class="event-number">01</span>' in rendered
    assert '<span class="event-number">02</span>' in rendered
    assert (
        rendered.count(
            '<div class="reader-empty-state" data-state="prototype-no-live-data">'
        )
        == 2
    )
    assert "尚未接入实时招聘数据" in rendered
    assert "本期没有独立的 Paper Radar 条目" in rendered


def test_private_daily_places_explicit_commentary_after_research_material() -> None:
    markdown = PRIVATE_DAILY_MARKDOWN.replace(
        "评论：这是一条需要继续验证的研究信号。\n\n#### 原文内容读取",
        "#### 原文内容读取",
    ).replace(
        "#### 验证状态与待补证据\n\n- 尚无本轮实测结果。",
        (
            "#### 验证状态与待补证据\n\n- 尚无本轮实测结果。\n\n"
            "#### 评论与判断\n\n这是一条需要继续验证的研究信号。"
        ),
        1,
    )

    rendered = render_research_reader_html(
        "ai_daily_brief_obsidian_private",
        "AI Daily Brief",
        markdown,
    )

    assert rendered.count('<div class="event-commentary">') == 2
    assert rendered.count('<details class="event-judgment-qa">') == 2
    first_event = rendered.split('<section class="reader-event"', 2)[1]
    assert first_event.index("事实与背景") < first_event.index("评论与判断")
    assert first_event.index("原文与证据") < first_event.index("评论与判断")


def test_private_daily_renders_structured_commentary_as_multiple_question_answer_turns() -> None:
    markdown = PRIVATE_DAILY_MARKDOWN.replace(
        "#### 验证状态与待补证据\n\n- 尚无本轮实测结果。",
        (
            "#### 验证状态与待补证据\n\n- 尚无本轮实测结果。\n\n"
            "#### 评论与判断\n\n"
            "##### 提问 1\n\n这条事件真正说明了什么？\n\n"
            "##### 研究回复 1\n\n它证明了证据链可以被组织，但没有证明总体生产率提升。\n\n"
            "##### 提问 2\n\n接下来最值得验证什么？\n\n"
            "##### 研究回复 2\n\n应比较无模型、普通模型和带验证器流程的纠错时间。"
        ),
        1,
    )

    rendered = render_research_reader_html(
        "ai_daily_brief_obsidian_private",
        "AI Daily Brief",
        markdown,
    )
    first_event = rendered.split('<section class="reader-event"', 2)[1]

    assert first_event.count("event-commentary-question") == 2
    assert first_event.count("event-commentary-answer") == 2
    assert "这条事件真正说明了什么" in first_event
    assert "接下来最值得验证什么" in first_event
    assert "它真正说明了什么，哪些结论仍不能成立" not in first_event


def test_private_daily_reader_exposes_visual_contract() -> None:
    rendered = render_research_reader_html(
        "ai_daily_brief_obsidian_private",
        "AI Daily Brief",
        PRIVATE_DAILY_MARKDOWN,
    )

    assert ".reader-flash" in rendered
    assert "backdrop-filter: blur(12px)" in rendered
    assert ".event-source-title" in rendered
    assert ".dossier-group > summary" in rendered
    assert ".event-source-reading" in rendered
    assert ".event-source-reading blockquote" in rendered
    assert "border-left: 3px solid var(--accent)" in rendered
    event_facts_css = rendered.split(".event-facts {", 1)[1].split("}", 1)[0]
    assert "border-left" not in event_facts_css
    assert "padding: 0" in event_facts_css
    assert "overflow-wrap: anywhere" in rendered
    assert "beforeprint" in rendered
    assert "data-reader-print-opened" in rendered
    assert "@media print" in rendered
    assert "linear-gradient" not in rendered
    assert "font-size: clamp(" not in rendered


def test_private_daily_keeps_canonical_markdown_out_of_custom_html() -> None:
    rendered = render_research_reader_html(
        "ai_daily_brief_obsidian_private",
        "AI Daily Brief",
        PRIVATE_DAILY_MARKDOWN,
    )

    assert "## Flash Layer" not in rendered
    assert "### 1. Evidence-grounded systems" not in rendered
    assert rendered.count('<section class="reader-event"') == 2
    assert rendered.count('<a class="event-source-title"') == 2


def test_single_event_dossier_uses_reader_event_without_daily_shell_sections() -> None:
    markdown = """---
title: Karpathy long-horizon world artifact
date: 2026-08-02
tags:
  - research/dossier
---

# Karpathy long-horizon world artifact

## Flash Layer

- 单事件研究样本。

## Recent Signals

### AI / Agentic Systems

### 1. From pelican tests to a 92-second procedural world artifact

#### 事件与背景

作者公开了原帖、可运行制品和源码。

#### 原文内容读取

- 原帖与制品均可核查。

#### 原文逐句精读

精读覆盖：1 个已核验段落；原文总段数待核验。

> [!warning] 原文仍需补抓
> 原文完整性仍待核验；不会根据摘要或模型记忆补写。

##### 01 · 主帖 · [原帖末段](https://x.com/karpathy/status/2083749667410727319)

The key missing raw capability is multimodal gameplay review.

###### 中文翻译

> 当前缺少的关键基础能力，是对实际游玩过程进行多模态审查。

###### 语境解释

这句话把瓶颈从生成转向连续感知和自我检查。

##### 02 · 作者跟帖 · [后续说明](https://x.com/karpathy/status/2083756186663551388)

Audio was generated separately.

###### 中文翻译

> 音频是单独生成的。

#### 证据强度与结论边界

- **强证据**：公开制品可以运行，源码可以检查。
- **中等证据**：运行预算和耗时来自作者自述。

#### 有价值回帖

- [Researcher Name (@researcher)](https://x.com/researcher) · [查看回帖](https://x.com/researcher/status/789) · 价值分 `78.0`
  > The public trace and baseline are in the linked repository.

#### 评论与判断

这不是完整游戏，但它把评测对象从单图推进到长程制品。

[From pelican tests to a 92-second procedural world artifact](https://x.com/karpathy/status/2083749667410727319)
"""

    rendered = render_research_reader_html(
        "single_event_research_dossier",
        "Karpathy long-horizon world artifact",
        markdown,
    )

    assert rendered.count('<section class="reader-event"') == 1
    assert ">Research Dossier<" in rendered
    assert 'class="reader-intro"' not in rendered
    assert 'class="section-deck"' not in rendered
    assert "一条信号的完整研究单元" not in rendered
    assert "正文只保留这一条事件" not in rendered
    assert '<div class="event-facts">' in rendered
    assert '<details class="event-source-reading" open>' in rendered
    assert '<summary id="source-reading-1">' in rendered
    assert "原文精读" in rendered
    source_reading = rendered.split('<details class="event-source-reading"', 1)[1].split(
        "</details>", 1
    )[0]
    assert "The key missing raw capability" in source_reading
    assert "Audio was generated separately" in source_reading
    assert "原文完整性仍待核验" in source_reading
    assert rendered.index('class="event-source-embed"') < rendered.index(
        '<div class="event-facts">'
    )
    assert rendered.index('<div class="event-facts">') < rendered.index(
        '<details class="event-source-reading"'
    )
    embed = rendered.split('<div class="event-source-embed">', 1)[1].split(
        '<div class="event-facts">', 1
    )[0]
    assert '<details class="event-source-reading"' not in embed
    assert '<details class="dossier-group">' in rendered
    evidence_group = rendered.split("<summary>原文与证据</summary>", 1)[1].split(
        "</details>", 1
    )[0]
    assert "原文逐句精读" not in evidence_group
    assert "证据强度与结论边界" in evidence_group
    assert "公开制品可以运行" in evidence_group
    assert "有价值回帖" in evidence_group
    assert "Researcher Name (@researcher)" in evidence_group
    assert '<div class="event-commentary">' in rendered
    assert 'class="event-source-embed"' in rendered
    assert (
        'src="https://platform.twitter.com/embed/Tweet.html?dnt=true&amp;id=2083749667410727319"'
        in rendered
    )
    assert 'loading="lazy"' in rendered
    assert "原帖组件无法加载时，直接打开 X" in rendered
    assert (
        'src="https://platform.twitter.com/embed/Tweet.html?dnt=true&amp;id=789"'
        in rendered
    )
    assert ">Flash<" not in rendered
    assert ">Paper Radar<" not in rendered
    assert ">Research Programs<" not in rendered
    assert ">Talent and Resource Allocation<" not in rendered
    assert ">Opportunities<" not in rendered


def test_private_daily_keeps_source_reading_inside_closed_evidence_group() -> None:
    markdown = PRIVATE_DAILY_MARKDOWN.replace(
        "#### 原文内容读取\n\n- 原始主张一。",
        (
            "#### 原文逐句精读\n\n"
            "##### 01 · 主来源\n\nSource sentence.\n\n"
            "###### 中文翻译\n\n> 来源句。\n\n"
            "#### 原文内容读取\n\n- 原始主张一。"
        ),
        1,
    )

    rendered = render_research_reader_html(
        "ai_daily_brief_obsidian_private",
        "AI Daily Brief",
        markdown,
    )

    assert '<section class="event-source-reading"' not in rendered
    evidence_group = rendered.split("<summary>原文与证据</summary>", 1)[1].split(
        "</details>", 1
    )[0]
    assert "原文逐句精读" in evidence_group
    assert "Source sentence." in evidence_group


def test_reader_exposes_compact_appearance_toggle_with_semantic_quick_styles() -> None:
    rendered = render_research_reader_html(
        "ai_daily_brief_obsidian_private",
        "AI Daily Brief",
        PRIVATE_DAILY_MARKDOWN,
    )

    assert 'data-reader-appearance-toggle' in rendered
    assert 'aria-label="Reading appearance"' in rendered
    assert '<span aria-hidden="true">Aa</span>' in rendered
    assert 'aria-controls="reader-primary-theme-popover"' in rendered
    assert 'aria-expanded="false"' in rendered
    assert 'id="reader-primary-theme-popover"' in rendered
    assert 'class="reader-primary-theme-track" role="radiogroup"' in rendered
    assert 'aria-label="Quick reading styles"' in rendered
    for theme_id, label in (
        ("user-default", "Default"),
        ("claude", "Essay"),
        ("readwise", "Focus"),
    ):
        assert f'data-reader-primary-theme="{theme_id}"' in rendered
        assert f'title="{label}">{label}</button>' in rendered
    assert 'data-reader-appearance-more' in rendered
    assert 'class="reader-primary-theme-indicator"' in rendered
    assert 'data-reader-primary-theme="apple"' not in rendered
    assert 'data-reader-primary-theme="deepmind"' not in rendered
    assert 'data-reader-primary-theme="notion"' not in rendered
    assert 'data-reader-primary-theme="openai"' not in rendered
    assert 'id="reader-appearance-panel"' in rendered
    assert 'aria-label="Reader appearance"' in rendered
    for theme_id in (
        "apple",
        "deepmind",
        "notion",
        "openai",
        "nature",
        "custom",
    ):
        assert f'data-reader-theme-option="{theme_id}"' in rendered
    assert 'data-reader-theme-option="readwise"' not in rendered
    assert 'data-reader-theme-option="tao"' not in rendered


def test_reader_appearance_is_tokenized_and_restored_before_paint() -> None:
    rendered = render_research_reader_html(
        "ai_daily_brief_obsidian_private",
        "AI Daily Brief",
        PRIVATE_DAILY_MARKDOWN,
    )

    storage_key = "getinfo.reader.appearance.v1"
    assert rendered.index(storage_key) < rendered.index("<style>")
    assert "document.documentElement.dataset.readerTheme" in rendered
    assert '--reader-font-body' in rendered
    assert '--reader-font-heading' in rendered
    assert '--reader-column' in rendered
    assert '--reader-font-size' in rendered
    assert '--reader-line-height' in rendered
    assert '--reader-paragraph-space' in rendered
    for theme_id in (
        "apple",
        "claude",
        "deepmind",
        "openai",
        "notion",
        "readwise",
        "nature",
    ):
        assert f'html[data-reader-theme="{theme_id}"]' in rendered
    assert '<script src=' not in rendered
    assert '<link rel="stylesheet"' not in rendered


def test_reader_migrates_legacy_tao_selection_to_claude() -> None:
    rendered = render_research_reader_html(
        "ai_daily_brief_obsidian_private",
        "AI Daily Brief",
        PRIVATE_DAILY_MARKDOWN,
    )

    assert 'saved?.theme === "tao" ? "claude"' in rendered


def test_reader_custom_appearance_controls_have_bounded_values() -> None:
    rendered = render_research_reader_html(
        "ai_daily_brief_obsidian_private",
        "AI Daily Brief",
        PRIVATE_DAILY_MARKDOWN,
    )

    assert 'id="reader-custom-font"' in rendered
    assert 'id="reader-custom-width"' in rendered
    assert 'min="620" max="920" step="10"' in rendered
    assert 'id="reader-custom-font-size"' in rendered
    assert 'min="14" max="24" step="1"' in rendered
    assert 'id="reader-custom-line-height"' in rendered
    assert 'min="1.4" max="2" step="0.05"' in rendered
    assert 'id="reader-custom-paragraph-space"' in rendered
    assert 'min="10" max="28" step="1"' in rendered
    for control_id in (
        "reader-custom-page",
        "reader-custom-paper",
        "reader-custom-ink",
        "reader-custom-accent",
    ):
        assert f'id="{control_id}"' in rendered
    assert 'data-reader-appearance-reset' in rendered
    assert "localStorage.setItem" in rendered
    assert "localStorage.removeItem" in rendered


def test_reader_custom_palette_derives_readable_supporting_colors() -> None:
    rendered = render_research_reader_html(
        "ai_daily_brief_obsidian_private",
        "AI Daily Brief",
        PRIVATE_DAILY_MARKDOWN,
    )

    for property_name in (
        "--muted",
        "--line",
        "--line-strong",
        "--accent-soft",
        "--code",
        "--code-ink",
        "--reader-rule-color",
    ):
        assert property_name in rendered
    assert "--muted: color-mix(in srgb, var(--ink) 64%, var(--paper));" in rendered
    assert "--accent-soft: color-mix(in srgb, var(--accent) 12%, var(--paper));" in rendered
    assert "customColorScheme" in rendered


def test_reader_appearance_panel_has_mobile_and_print_guards() -> None:
    rendered = render_research_reader_html(
        "ai_daily_brief_obsidian_private",
        "AI Daily Brief",
        PRIVATE_DAILY_MARKDOWN,
    )

    assert ".reader-appearance-panel" in rendered
    assert "max-height: calc(100vh - 76px)" in rendered
    assert "width: min(360px, calc(100vw - 24px))" in rendered
    assert "Escape" in rendered
    assert "reader-appearance-panel[hidden]" in rendered
    assert ".reader-appearance-panel" in rendered.split("@media print", 1)[1]
    assert "color: black" in rendered.split("@media print", 1)[1]


def test_topic_first_reader_promotes_mermaid_field_map_to_a_visual_diagram() -> None:
    markdown = """# AI Daily Brief

## Flash Layer

Nothing urgent.

## Recent Signals

### AI

### 1. AI as a Scientific Collaborator

#### 事件与背景

OpenAI published the report.

#### 研究领域图谱

```mermaid
flowchart LR
  A[Adoption] -.-> B[Validated outcomes]
```

[AI as a Scientific Collaborator](https://example.com/report)
"""

    rendered = render_research_reader_html(
        "ai_daily_brief_obsidian_private",
        "AI Daily Brief",
        markdown,
    )

    assert '<div class="mermaid">flowchart LR' in rendered
    assert 'class="language-mermaid"' not in rendered
    assert "mermaid.esm.min.mjs" in rendered
