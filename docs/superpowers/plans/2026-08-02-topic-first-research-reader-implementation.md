# Topic-First Research Reader Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the local r15 private AI daily HTML into a topic-first research reader with a quiet Flash strip, source-linked events, visible facts, collapsed deep-reading modules, honest empty states, and verified desktop/mobile/print rendering.

**Architecture:** Keep the canonical Markdown and report composition unchanged. Add a focused `reader_structure.py` view-model parser that maps the existing private-daily heading outline into semantic reader objects; `reader.py` renders those objects only for `ai_daily_brief_obsidian_private`, while all other products retain the generic Markdown renderer. This is a local Reader prototype: it does not resume schedules, mutate PostgreSQL, deploy to VPS, or invent live hiring/opportunity records.

**Tech Stack:** Python 3.11+, dataclasses, `markdown-it-py`, pytest, Playwright visual QA, existing report-family interfaces.

## Global Constraints

- Preserve the source Markdown and frontmatter byte-for-byte; topic-first restructuring is an HTML presentation layer.
- Use one blue accent for navigable source titles; do not use gradients, decorative orbs, nested cards, or oversized card headings.
- Show event judgment, provenance, and `事件与背景` by default; put evidence, mechanisms, learning, people, invention, and experiment material in closed `<details>` groups.
- Render `Paper Radar`, `Talent and Resource Allocation`, and `Opportunities` as honest empty states when this snapshot has no typed records; never synthesize current jobs or opportunities.
- Keep the paused production automation paused and perform no remote production operations.

---

### Task 1: Parse the Existing Daily Brief into a Focused View Model

**Files:**
- Create: `src/getinfo/reporting/reader_structure.py`
- Create: `tests/test_reader_structure.py`

**Interfaces:**
- Consumes: private daily Markdown with `## Flash Layer`, `## Recent Signals`, numbered `###` events, and `####` dossier fields.
- Produces: `parse_topic_first_daily(markdown: str) -> TopicFirstDailyDocument | None` plus immutable `ReaderEvent`, `ReaderSubsection`, and `ReaderSection` values.

- [ ] **Step 1: Write failing parser tests**

```python
def test_parse_topic_first_daily_preserves_event_source_and_dossier_boundaries():
    document = parse_topic_first_daily(PRIVATE_DAILY_MARKDOWN)
    assert document is not None
    assert document.flash_markdown.startswith("- 一句话判断")
    assert document.events[0].category == "Research"
    assert document.events[0].title == "Evidence-grounded systems"
    assert document.events[0].source_url == "https://example.com/research"
    assert [part.title for part in document.events[0].subsections] == ["原文内容读取", "事件与背景", "技术 / 论文 / 机制讲解"]
```

- [ ] **Step 2: Run the parser test and verify RED**

Run: `pytest -q tests/test_reader_structure.py`

Expected: collection fails because `getinfo.reporting.reader_structure` does not exist.

- [ ] **Step 3: Implement the heading-outline parser**

```python
@dataclass(frozen=True)
class ReaderSubsection:
    title: str
    markdown: str

@dataclass(frozen=True)
class ReaderEvent:
    number: str
    title: str
    category: str
    lead_markdown: str
    source_url: str | None
    subsections: tuple[ReaderSubsection, ...]

def parse_topic_first_daily(markdown: str) -> TopicFirstDailyDocument | None:
    """Return a typed presentation model only for the known private-daily outline."""
```

The parser must split only on independent Markdown headings, track category labels separately from numbered events, extract a matching title link as the canonical source, and retain unmapped top-level sections for later routing.

- [ ] **Step 4: Run the parser tests and verify GREEN**

Run: `pytest -q tests/test_reader_structure.py`

Expected: all parser tests pass.

### Task 2: Render the Topic-First Semantic Reader

**Files:**
- Modify: `src/getinfo/reporting/reader.py`
- Modify: `tests/test_reader_structure.py`

**Interfaces:**
- Consumes: `TopicFirstDailyDocument` from Task 1 and `_render_markdown_fragment(markdown: str) -> str`.
- Produces: `_render_topic_first_daily(document: TopicFirstDailyDocument) -> tuple[str, list[ReaderHeading]]` and selects it when `product_id == "ai_daily_brief_obsidian_private"`.

- [ ] **Step 1: Write failing semantic HTML tests**

```python
def test_private_daily_uses_topic_first_semantics_and_closed_dossiers():
    rendered = render_research_reader_html(
        "ai_daily_brief_obsidian_private", "AI Daily Brief", PRIVATE_DAILY_MARKDOWN
    )
    assert '<section class="reader-flash"' in rendered
    assert '>AI Frontier Signals<' in rendered
    assert "Deep Intelligence Layer" not in rendered
    assert "Recent Signals" not in rendered
    assert '<a class="event-source-title" href="https://example.com/research">' in rendered
    assert '<details class="dossier-group">' in rendered
    assert '<div class="event-facts">' in rendered
    assert 'data-state="prototype-no-live-data"' in rendered
```

- [ ] **Step 2: Run the semantic test and verify RED**

Run: `pytest -q tests/test_reader_structure.py::test_private_daily_uses_topic_first_semantics_and_closed_dossiers`

Expected: assertions fail against the current generic Markdown output.

- [ ] **Step 3: Implement topic-first rendering**

Render this order:

```text
Flash
AI Frontier Signals
Paper Radar
Research Programs
Talent and Resource Allocation
Opportunities
Watchlist
Source Index
```

Each event is an unframed `<section class="reader-event">` separated by a rule. Its linked heading, category/source metadata, lead judgment, and `事件与背景` are visible. The renderer groups subsections into closed dossiers named `原文与证据`, `机制与学习路径`, `人物、机构与论文谱系`, `研究发明`, and `实验与实施`; `验证状态与待补证据` remains a visible status band. Empty typed streams render explicit copy such as `本期没有独立的 Paper Radar 条目` and `尚未接入实时招聘数据`.

- [ ] **Step 4: Run semantic and generic-reader regression tests**

Run: `pytest -q tests/test_reader_structure.py tests/test_report_family.py::test_report_html_wrapper_renders_a_standalone_research_reader`

Expected: topic-first and generic rendering both pass.

### Task 3: Apply the Quiet Research-Publication Visual System

**Files:**
- Modify: `src/getinfo/reporting/reader.py`
- Modify: `tests/test_reader_structure.py`

**Interfaces:**
- Consumes: semantic classes emitted by Task 2.
- Produces: responsive CSS for `.reader-flash`, `.reader-event`, `.event-source-title`, `.event-facts`, `.dossier-group`, `.reader-empty-state`, and `.reader-status`.

- [ ] **Step 1: Add failing style-contract assertions**

```python
assert ".reader-flash" in rendered
assert "backdrop-filter: blur(12px)" in rendered
assert ".event-source-title" in rendered
assert ".dossier-group > summary" in rendered
assert "@media print" in rendered
assert "linear-gradient" not in rendered
```

- [ ] **Step 2: Run the style test and verify RED**

Run: `pytest -q tests/test_reader_structure.py::test_private_daily_reader_exposes_visual_contract`

Expected: missing semantic style rules.

- [ ] **Step 3: Implement the styles**

Use a warm neutral light surface, charcoal dark surface, blue link accent, a translucent Flash strip, stable event spacing, compact summaries with disclosure markers, and responsive constraints that prevent horizontal overflow at 390px. Print must expand dossier groups through CSS and remove sticky navigation.

- [ ] **Step 4: Run tests and verify GREEN**

Run: `pytest -q tests/test_reader_structure.py tests/test_report_family.py::test_report_html_wrapper_renders_a_standalone_research_reader`

Expected: all tests pass.

### Task 4: Regenerate the r15 Local Prototype

**Files:**
- Read: `output/reader-r15-snapshot/reports/2026-07-29/ai-daily-brief.obsidian-private.zh.md`
- Create: `output/reader-topic-first-preview/ai-daily-brief.topic-first.zh.html`

**Interfaces:**
- Consumes: the existing r15 Markdown snapshot and `render_research_reader_html`.
- Produces: a standalone local HTML preview without changing the baseline snapshot.

- [ ] **Step 1: Render the existing snapshot through the new Reader**

Run:

```bash
python -c 'from pathlib import Path; from getinfo.reporting.reader import render_research_reader_html; src=Path("output/reader-r15-snapshot/reports/2026-07-29/ai-daily-brief.obsidian-private.zh.md"); dst=Path("output/reader-topic-first-preview/ai-daily-brief.topic-first.zh.html"); dst.parent.mkdir(parents=True, exist_ok=True); dst.write_text(render_research_reader_html("ai_daily_brief_obsidian_private", "AI Daily Brief", src.read_text(encoding="utf-8")), encoding="utf-8")'
```

- [ ] **Step 2: Inspect structural invariants**

Run: `rg -n "reader-flash|AI Frontier Signals|event-source-title|dossier-group|prototype-no-live-data" output/reader-topic-first-preview/ai-daily-brief.topic-first.zh.html`

Expected: all semantic markers are present and the source Markdown remains unchanged.

### Task 5: Perform Desktop, Mobile, and Print Visual QA

**Files:**
- Create: `output/reader-topic-first-preview/qa/desktop.png`
- Create: `output/reader-topic-first-preview/qa/mobile.png`
- Create: `output/reader-topic-first-preview/qa/print.pdf`

**Interfaces:**
- Consumes: the standalone HTML from Task 4.
- Produces: visual acceptance evidence and browser measurements.

- [ ] **Step 1: Capture 1440x1000 desktop and 390x844 mobile screenshots**

Use Playwright against the local file and capture full-page screenshots after fonts and layout settle.

- [ ] **Step 2: Measure overflow and disclosure state**

Evaluate:

```javascript
({
  horizontalOverflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
  detailsClosed: [...document.querySelectorAll('details')].every((node) => !node.open),
  eventCount: document.querySelectorAll('.reader-event').length,
  linkedEventCount: document.querySelectorAll('.event-source-title[href]').length,
})
```

Expected: no horizontal overflow, all dossier groups closed on screen, three events, and three linked event titles for the r15 snapshot.

- [ ] **Step 3: Export and inspect print output**

Use Playwright PDF output with print media. Confirm navigation is absent, text is not clipped, and dossier content is printable.

- [ ] **Step 4: Run the complete focused verification**

Run: `pytest -q tests/test_reader_structure.py tests/test_report_family.py::test_report_html_wrapper_renders_a_standalone_research_reader`

Expected: all focused tests pass after visual QA changes.

### Task 6: Final Scope and Evidence Review

**Files:**
- Inspect: `src/getinfo/reporting/reader_structure.py`
- Inspect: `src/getinfo/reporting/reader.py`
- Inspect: `tests/test_reader_structure.py`
- Inspect: `output/reader-topic-first-preview/`

**Interfaces:**
- Consumes: code, tests, and rendered artifacts from Tasks 1-5.
- Produces: an evidence-based completion report with direct local links.

- [ ] **Step 1: Confirm no production automation or VPS state changed**

Verify this change set contains only local Reader code, tests, plan/spec documentation, and generated preview artifacts.

- [ ] **Step 2: Review diff for accidental claims**

Ensure the hiring and opportunity panels are labeled as unconnected prototype states and contain no fabricated company, role, deadline, or recommendation.

- [ ] **Step 3: Report exact verification evidence**

Provide clickable links to the HTML, desktop screenshot, mobile screenshot, and implementation files; distinguish implemented Reader behavior from future live hiring/opportunity collection.
