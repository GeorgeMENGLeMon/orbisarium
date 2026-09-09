from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from markdown_it import MarkdownIt
import yaml

from getinfo.reporting.reader_appearance import (
    render_reader_appearance_bootstrap,
    render_reader_appearance_css,
    render_reader_appearance_panel,
    render_reader_appearance_script,
    render_reader_appearance_trigger,
)
from getinfo.reporting.reader_structure import (
    ReaderEvent,
    ReaderSubsection,
    TopicFirstDailyDocument,
    parse_topic_first_daily,
)


@dataclass(frozen=True)
class ReaderHeading:
    level: int
    title: str
    anchor: str


def _extract_frontmatter(markdown: str) -> tuple[str, dict[str, Any]]:
    if not markdown.startswith("---\n"):
        return markdown, {}
    end = markdown.find("\n---\n", 4)
    if end < 0:
        return markdown, {}
    raw = markdown[4:end]
    try:
        loaded = yaml.safe_load(raw)
    except yaml.YAMLError:
        return markdown, {}
    if not isinstance(loaded, dict):
        return markdown, {}
    return markdown[end + 5 :].lstrip(), loaded


def _render_metadata(frontmatter: dict[str, Any]) -> str:
    values: list[str] = []
    if frontmatter.get("date"):
        values.append(str(frontmatter["date"]))
    tags = frontmatter.get("tags")
    if isinstance(tags, str) and tags.strip():
        values.append(tags.strip())
    elif isinstance(tags, list):
        values.extend(str(tag).strip() for tag in tags if str(tag).strip())
    if not values:
        return ""
    rendered = "".join(f"<span>{html.escape(value)}</span>" for value in values)
    return f'<div class="reader-meta">{rendered}</div>'


def _slugify(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).strip().lower()
    slug = "".join(character if character.isalnum() else "-" for character in normalized)
    slug = re.sub(r"-+", "-", slug).strip("-")
    return slug or "section"


def _markdown_renderer() -> MarkdownIt:
    return MarkdownIt(
        "commonmark",
        {
            "html": False,
            "linkify": False,
            "typographer": False,
        },
    ).enable("table")


def _wrap_tables(rendered: str) -> str:
    rendered = rendered.replace("<table>", '<div class="table-wrap"><table>')
    return rendered.replace("</table>", "</table></div>")


def _promote_mermaid_blocks(rendered: str) -> str:
    return re.sub(
        r'<pre><code class="language-mermaid">(.*?)</code></pre>',
        r'<div class="mermaid">\1</div>',
        rendered,
        flags=re.DOTALL,
    )


def _render_markdown_fragment(markdown: str) -> str:
    if not markdown.strip():
        return ""
    renderer = _markdown_renderer()
    return _promote_mermaid_blocks(_wrap_tables(renderer.render(markdown)))


def _render_markdown(markdown: str) -> tuple[str, list[ReaderHeading]]:
    renderer = _markdown_renderer()
    tokens = renderer.parse(markdown)
    headings: list[ReaderHeading] = []
    used_anchors: dict[str, int] = {}
    for index, token in enumerate(tokens):
        if token.type != "heading_open" or index + 1 >= len(tokens):
            continue
        inline = tokens[index + 1]
        if inline.type != "inline":
            continue
        title = inline.content.strip()
        base = _slugify(title)
        count = used_anchors.get(base, 0) + 1
        used_anchors[base] = count
        anchor = base if count == 1 else f"{base}-{count}"
        token.attrSet("id", anchor)
        headings.append(ReaderHeading(level=int(token.tag[1:]), title=title, anchor=anchor))
    rendered = renderer.renderer.render(tokens, renderer.options, {})
    return _promote_mermaid_blocks(_wrap_tables(rendered)), headings


_VISIBLE_EVENT_SECTIONS = {
    "事件与背景",
    "研究落点",
    "评论与判断",
}

_DOSSIER_GROUPS: tuple[tuple[str, frozenset[str]], ...] = (
    (
        "原文与证据",
        frozenset(
            {
                "原文逐句精读",
                "原文精读",
                "原文内容读取",
                "有价值回帖",
                "来源附件",
                "证据强度与结论边界",
                "验证状态与待补证据",
                "Source Index",
                "English snapshot",
            }
        ),
    ),
    (
        "机制与学习路径",
        frozenset({"技术 / 论文 / 机制讲解", "学习前置知识"}),
    ),
    (
        "人物、机构与论文谱系",
        frozenset({"人物、机构、论文、项目和市场联系", "Lab strategy", "Paper lineage", "研究领域图谱"}),
    ),
    (
        "研究发明",
        frozenset({"研究弱点与证据缺口", "Research invention mining", "潜在联系与机会", "下一轮探索任务"}),
    ),
    (
        "实验与实施",
        frozenset(
            {
                "Experiment blueprints",
                "Implementation architecture",
                "Personal action path",
                "Failure modes / falsification",
                "Next build tasks",
                "Reproduction / experiment plan",
                "我会直接这样学习、复现、实验或拓展",
            }
        ),
    ),
)


def _next_anchor(title: str, used: dict[str, int]) -> str:
    base = _slugify(title)
    count = used.get(base, 0) + 1
    used[base] = count
    return base if count == 1 else f"{base}-{count}"


def _render_dossier_parts(parts: list[ReaderSubsection]) -> str:
    rendered: list[str] = []
    for part in parts:
        if not part.markdown.strip():
            continue
        reply_embeds = ""
        if part.title == "有价值回帖":
            urls = list(
                dict.fromkeys(
                    match.group(0)
                    for match in re.finditer(
                        r"https?://(?:www\.)?(?:x|twitter)\.com/[^\s)]+/status/\d+[^\s)]*",
                        part.markdown,
                        flags=re.IGNORECASE,
                    )
                )
            )
            reply_embeds = "".join(_render_event_source_embed(url) for url in urls[:3])
        rendered.append(
            '<section class="dossier-part">'
            f"<h4>{html.escape(part.title)}</h4>"
            f"{_render_markdown_fragment(part.markdown)}{reply_embeds}"
            "</section>"
        )
    return "".join(rendered)


def _group_dossier_parts(
    event: ReaderEvent,
    *,
    additionally_visible: frozenset[str] = frozenset(),
) -> list[tuple[str, list[ReaderSubsection]]]:
    grouped: dict[str, list[ReaderSubsection]] = {title: [] for title, _ in _DOSSIER_GROUPS}
    remainder: list[ReaderSubsection] = []
    for part in event.subsections:
        if part.title in _VISIBLE_EVENT_SECTIONS or part.title in additionally_visible:
            continue
        destination = next(
            (group_title for group_title, titles in _DOSSIER_GROUPS if part.title in titles),
            None,
        )
        if destination is None:
            remainder.append(part)
        else:
            grouped[destination].append(part)
    result = [(title, grouped[title]) for title, _ in _DOSSIER_GROUPS if grouped[title]]
    if remainder:
        result.append(("更多研究材料", remainder))
    return result


def _subsection(event: ReaderEvent, title: str) -> ReaderSubsection | None:
    return next((part for part in event.subsections if part.title == title), None)


def _strip_redundant_section_prefix(markdown: str, *prefixes: str) -> str:
    clean = markdown.strip()
    for prefix in prefixes:
        clean = re.sub(
            rf"\A(?:\*\*|__)?{re.escape(prefix)}(?:\*\*|__)?\s*[：:]\s*",
            "",
            clean,
            count=1,
        )
    return clean


def _render_structured_commentary_turns(markdown: str) -> str:
    heading_pattern = re.compile(r"(?m)^#####\s+(.+?)\s*$")
    matches = list(heading_pattern.finditer(markdown))
    if not matches:
        return ""
    turns: list[tuple[str, str]] = []
    for index, match in enumerate(matches):
        title = match.group(1).strip()
        body_start = match.end()
        if markdown[body_start : body_start + 1] == "\n":
            body_start += 1
        body_end = matches[index + 1].start() if index + 1 < len(matches) else len(markdown)
        body = markdown[body_start:body_end].strip()
        if not body:
            continue
        if re.match(r"^(?:提问|问题|question|q)\b", title, re.IGNORECASE):
            role = "question"
        elif re.match(r"^(?:研究回复|回复|回答|answer|a)\b", title, re.IGNORECASE):
            role = "answer"
        else:
            return ""
        turns.append((role, body))
    if not turns or sum(role == "question" for role, _ in turns) != sum(
        role == "answer" for role, _ in turns
    ):
        return ""
    rendered: list[str] = []
    for role, body in turns:
        label = "提问" if role == "question" else "研究回复"
        rendered.append(
            f'<div class="event-commentary-turn event-commentary-{role}">'
            f'<div class="event-commentary-role">{label}</div>'
            f"{_render_markdown_fragment(body)}"
            "</div>"
        )
    return "".join(rendered)


def _render_event_source_embed(source_url: str | None) -> str:
    if not source_url:
        return ""
    match = re.fullmatch(
        r"https?://(?:www\.)?(?:x|twitter)\.com/([^/?#]+)/status/(\d+)(?:[/?#].*)?",
        source_url.strip(),
        flags=re.IGNORECASE,
    )
    if match is None:
        return ""
    handle, post_id = match.groups()
    safe_url = html.escape(source_url, quote=True)
    safe_handle = html.escape(handle, quote=True)
    return (
        '<div class="event-source-embed">'
        '<iframe '
        f'src="https://platform.twitter.com/embed/Tweet.html?dnt=true&amp;id={post_id}" '
        f'title="X post by {safe_handle}" loading="lazy" '
        'referrerpolicy="no-referrer-when-downgrade"></iframe>'
        '<p class="event-source-embed-fallback">'
        f'<a href="{safe_url}" target="_blank" rel="noopener noreferrer">'
        '原帖组件无法加载时，直接打开 X ↗</a>'
        "</p>"
        "</div>"
    )


def _render_reader_event(
    event: ReaderEvent,
    *,
    used_anchors: dict[str, int],
    display_number: int,
    expand_source_reading: bool = False,
) -> tuple[str, ReaderHeading]:
    anchor = _next_anchor(event.title, used_anchors)
    safe_title = html.escape(event.title)
    if event.source_url:
        source_title = (
            f'<a class="event-source-title" href="{html.escape(event.source_url, quote=True)}" '
            'target="_blank" rel="noopener noreferrer">'
            f"{safe_title}</a>"
        )
        source_action = (
            f'<a class="event-source-action" href="{html.escape(event.source_url, quote=True)}" '
            'target="_blank" rel="noopener noreferrer">打开原始来源 ↗</a>'
        )
    else:
        source_title = f'<span class="event-source-title event-source-missing">{safe_title}</span>'
        source_action = '<span class="event-source-action event-source-missing">原始来源待补</span>'

    facts = _subsection(event, "事件与背景")
    research_point = _subsection(event, "研究落点")
    explicit_commentary = _subsection(event, "评论与判断")
    source_reading = _subsection(event, "原文逐句精读") or _subsection(event, "原文精读")
    commentary_markdown = (
        explicit_commentary.markdown.strip()
        if explicit_commentary and explicit_commentary.markdown.strip()
        else _strip_redundant_section_prefix(event.lead_markdown, "评论", "判断")
    )
    dossier_groups: list[str] = []
    visible_source_sections = (
        frozenset({"原文逐句精读", "原文精读"}) if expand_source_reading else frozenset()
    )
    for group_title, parts in _group_dossier_parts(
        event,
        additionally_visible=visible_source_sections,
    ):
        source_embed = (
            _render_event_source_embed(event.source_url)
            if group_title == "原文与证据" and not expand_source_reading
            else ""
        )
        dossier_groups.append(
            '<details class="dossier-group">'
            f"<summary>{html.escape(group_title)}</summary>"
            f'<div class="dossier-content">{source_embed}{_render_dossier_parts(parts)}</div>'
            "</details>"
        )
    dossier_html = "".join(dossier_groups)
    facts_html = (
        '<div class="event-facts">'
        '<div class="event-block-label">事实与背景</div>'
        f"{_render_markdown_fragment(_strip_redundant_section_prefix(facts.markdown, '事实', '背景'))}"
        "</div>"
        if facts and facts.markdown.strip()
        else ""
    )
    primary_source_html = (
        _render_event_source_embed(event.source_url) if expand_source_reading else ""
    )
    source_reading_html = (
        '<details class="event-source-reading" open>'
        f'<summary id="source-reading-{display_number}">'
        '<span class="source-reading-indicator" aria-hidden="true"></span>'
        '<span class="source-reading-summary-copy"><strong>原文精读</strong>'
        '<small>逐句原文、中文翻译与语境说明</small></span>'
        '<span class="source-reading-state" data-source-reading-state>已展开</span>'
        "</summary>"
        '<div class="event-source-reading-clip">'
        '<div class="event-source-reading-content">'
        f"{_render_markdown_fragment(source_reading.markdown)}"
        "</div></div></details>"
        if expand_source_reading and source_reading and source_reading.markdown.strip()
        else ""
    )
    research_point_html = (
        '<div class="event-research-point">'
        '<div class="event-block-label">研究落点</div>'
        f"{_render_markdown_fragment(research_point.markdown)}"
        "</div>"
        if research_point and research_point.markdown.strip()
        else ""
    )
    structured_commentary = _render_structured_commentary_turns(commentary_markdown)
    if commentary_markdown:
        if not structured_commentary:
            structured_commentary = (
                '<div class="event-commentary-turn event-commentary-question">'
                '<div class="event-commentary-role">提问</div>'
                f"<p>关于「{safe_title}」，它真正说明了什么，哪些结论仍不能成立？</p>"
                "</div>"
                '<div class="event-commentary-turn event-commentary-answer">'
                '<div class="event-commentary-role">研究回复</div>'
                f"{_render_markdown_fragment(commentary_markdown)}"
                "</div>"
            )
        commentary_html = (
            '<details class="event-judgment-qa">'
            '<summary><span>评论与判断</span><small>问题驱动的研究回复</small></summary>'
            f'<div class="event-commentary">{structured_commentary}</div>'
            "</details>"
        )
    else:
        commentary_html = ""
    event_html = (
        f'<section class="reader-event" id="{html.escape(anchor, quote=True)}">'
        '<header class="event-header">'
        '<div class="event-context">'
        f'<span class="event-number">{display_number:02d}</span>'
        f'<span class="event-category">{html.escape(event.category)}</span>'
        "</div>"
        f"<h3>{source_title}</h3>"
        "</header>"
        f"{primary_source_html}{facts_html}{source_reading_html}"
        f'<div class="event-dossier">{dossier_html}</div>'
        f"{research_point_html}{commentary_html}"
        f'<footer class="event-footer">{source_action}</footer>'
        "</section>"
    )
    return event_html, ReaderHeading(level=3, title=event.title, anchor=anchor)


def _render_empty_state(message: str, *, state: str = "empty") -> str:
    return (
        f'<div class="reader-empty-state" data-state="{html.escape(state, quote=True)}">'
        f"<p>{html.escape(message)}</p>"
        "</div>"
    )


def _render_topic_section(
    title: str,
    content: str,
    *,
    used_anchors: dict[str, int],
    headings: list[ReaderHeading],
    class_name: str = "reader-topic-section",
) -> str:
    anchor = _next_anchor(title, used_anchors)
    headings.append(ReaderHeading(level=2, title=title, anchor=anchor))
    return (
        f'<section class="{html.escape(class_name, quote=True)}" '
        f'id="{html.escape(anchor, quote=True)}">'
        f"<h2>{html.escape(title)}</h2>"
        f"{content}"
        "</section>"
    )


def _render_topic_first_daily(
    document: TopicFirstDailyDocument,
) -> tuple[str, list[ReaderHeading]]:
    headings: list[ReaderHeading] = []
    used_anchors: dict[str, int] = {}
    title_anchor = _next_anchor(document.title, used_anchors)

    flash_anchor = _next_anchor("Flash", used_anchors)
    headings.append(ReaderHeading(level=2, title="Flash", anchor=flash_anchor))
    flash_markdown = document.flash_markdown.replace("`Recent Signals`", "`AI Frontier Signals`")
    flash_html = (
        f'<section class="reader-flash" id="{html.escape(flash_anchor, quote=True)}">'
        '<h2><span aria-hidden="true">01</span> Flash</h2>'
        f'<div class="reader-flash-content">{_render_markdown_fragment(flash_markdown)}</div>'
        "</section>"
    )

    event_parts: list[str] = []
    event_headings: list[ReaderHeading] = []
    for display_number, event in enumerate(document.events, start=1):
        rendered, heading = _render_reader_event(
            event,
            used_anchors=used_anchors,
            display_number=display_number,
        )
        event_parts.append(rendered)
        event_headings.append(heading)
    event_content = "".join(event_parts) or _render_empty_state("本期没有达到证据门槛的前沿信号。")
    frontier_html = _render_topic_section(
        "AI Frontier Signals",
        '<p class="section-deck">'
        "人物、实验室与官方发布触发的高价值动态，先读事实，再按需展开研究 dossier。"
        "</p>"
        + event_content,
        used_anchors=used_anchors,
        headings=headings,
    )
    headings.extend(event_headings)

    paper_content = (
        _render_markdown_fragment(document.paper_radar_markdown)
        if document.paper_radar_markdown
        else _render_empty_state(
            "本期没有独立的 Paper Radar 条目；论文只在被人物、实验室或研究议题触发时随事件呈现。"
        )
    )
    paper_html = _render_topic_section(
        "Paper Radar",
        paper_content,
        used_anchors=used_anchors,
        headings=headings,
    )

    programs_content = (
        _render_markdown_fragment(document.research_programs_markdown)
        if document.research_programs_markdown
        else _render_empty_state("本期没有通过质量门的持续研究议题。")
    )
    programs_html = _render_topic_section(
        "Research Programs",
        programs_content,
        used_anchors=used_anchors,
        headings=headings,
    )

    talent_content = (
        _render_markdown_fragment(document.talent_markdown)
        if document.talent_markdown
        else _render_empty_state(
            "尚未接入实时招聘数据。本区只保留架构位置，"
            "后续由企业官网与正式职位页提供可核查信号。",
            state="prototype-no-live-data",
        )
    )
    talent_html = _render_topic_section(
        "Talent and Resource Allocation",
        talent_content,
        used_anchors=used_anchors,
        headings=headings,
    )

    opportunities_content = (
        _render_markdown_fragment(document.opportunities_markdown)
        if document.opportunities_markdown
        else _render_empty_state(
            "本期尚无已投影的 opportunity_event；不会用普通新闻或静态入口冒充可报名机会。",
            state="prototype-no-live-data",
        )
    )
    opportunities_html = _render_topic_section(
        "Opportunities",
        opportunities_content,
        used_anchors=used_anchors,
        headings=headings,
    )

    watchlist_content = (
        _render_markdown_fragment(document.watchlist_markdown)
        if document.watchlist_markdown
        else _render_empty_state("本期没有新增观察项。")
    )
    watchlist_html = _render_topic_section(
        "Watchlist",
        watchlist_content,
        used_anchors=used_anchors,
        headings=headings,
    )

    source_content = (
        _render_markdown_fragment(document.source_index_markdown)
        if document.source_index_markdown
        else _render_empty_state("本期来源索引为空。")
    )
    source_html = _render_topic_section(
        "Source Index",
        source_content,
        used_anchors=used_anchors,
        headings=headings,
    )

    body_html = (
        f'<h1 id="{html.escape(title_anchor, quote=True)}">{html.escape(document.title)}</h1>'
        '<p class="reader-intro">'
        "一份以原始证据为入口、以研究问题和可执行验证为落点的私人研究读物。"
        "</p>"
        f"{flash_html}{frontier_html}{paper_html}{programs_html}{talent_html}"
        f"{opportunities_html}{watchlist_html}{source_html}"
    )
    return body_html, headings


def _render_single_event_dossier(
    document: TopicFirstDailyDocument,
) -> tuple[str, list[ReaderHeading]]:
    headings: list[ReaderHeading] = []
    used_anchors: dict[str, int] = {}
    title_anchor = _next_anchor(document.title, used_anchors)
    section_anchor = _next_anchor("Research Dossier", used_anchors)
    headings.append(ReaderHeading(level=2, title="Research Dossier", anchor=section_anchor))

    event_parts: list[str] = []
    for display_number, event in enumerate(document.events, start=1):
        rendered, heading = _render_reader_event(
            event,
            used_anchors=used_anchors,
            display_number=display_number,
            expand_source_reading=True,
        )
        event_parts.append(rendered)
        headings.append(heading)

    event_content = "".join(event_parts) or _render_empty_state(
        "该 dossier 没有可渲染的事件。"
    )
    body_html = (
        f'<h1 id="{html.escape(title_anchor, quote=True)}">{html.escape(document.title)}</h1>'
        f'<section class="reader-topic-section reader-single-dossier" '
        f'id="{html.escape(section_anchor, quote=True)}">'
        "<h2>Research Dossier</h2>"
        f"{event_content}</section>"
    )
    return body_html, headings


def _render_toc(headings: list[ReaderHeading]) -> str:
    visible = [heading for heading in headings if heading.level in {2, 3}]
    if not visible:
        return '<p class="toc-empty">No section index.</p>'
    items = "".join(
        (
            f'<li class="toc-level-{heading.level}">'
            f'<a href="#{html.escape(heading.anchor, quote=True)}">'
            f"{html.escape(heading.title)}</a></li>"
        )
        for heading in visible
    )
    return f"<ol>{items}</ol>"


def render_research_reader_html(product_id: str, title: str, markdown: str) -> str:
    body_markdown, frontmatter = _extract_frontmatter(markdown)
    topic_document = (
        parse_topic_first_daily(body_markdown)
        if product_id in {"ai_daily_brief_obsidian_private", "single_event_research_dossier"}
        else None
    )
    if topic_document is not None and product_id == "single_event_research_dossier":
        body_html, headings = _render_single_event_dossier(topic_document)
    elif topic_document is not None:
        body_html, headings = _render_topic_first_daily(topic_document)
    else:
        body_html, headings = _render_markdown(body_markdown)
    toc_html = _render_toc(headings)
    metadata_html = _render_metadata(frontmatter)
    language = "zh-CN" if re.search(r"[\u3400-\u9fff]", body_markdown) else "en"
    safe_product = html.escape(product_id, quote=True)
    safe_title = html.escape(title)
    appearance_bootstrap = render_reader_appearance_bootstrap()
    appearance_css = render_reader_appearance_css()
    appearance_trigger = render_reader_appearance_trigger()
    appearance_panel = render_reader_appearance_panel()
    appearance_script = render_reader_appearance_script()
    mermaid_script = (
        """
  <script type="module">
    import("https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs")
      .then(({ default: mermaid }) => {
        mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: "neutral" });
        return mermaid.run({ nodes: document.querySelectorAll(".mermaid") });
      })
      .catch(() => document.documentElement.setAttribute("data-mermaid-status", "unavailable"));
  </script>"""
        if 'class="mermaid"' in body_html
        else ""
    )
    return f"""<!doctype html>
<html lang="{language}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="light dark">
  <link rel="icon" href="data:,">
  <title>{safe_title}</title>
{appearance_bootstrap}  
  <style>
    :root {{
      color-scheme: light dark;
      --page: #f3f5f3;
      --surface: #fcfdfc;
      --paper: #ffffff;
      --ink: #1b211f;
      --muted: #626c68;
      --line: #d8dedb;
      --line-strong: #aab4b0;
      --accent: #1768d2;
      --accent-soft: #e8f1fd;
      --signal: #b14f34;
      --research: #26745f;
      --status: #9a651d;
      --code: #202624;
      --code-ink: #eef4f1;
      --reader-font-body: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", sans-serif;
      --reader-font-ui: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", sans-serif;
      --reader-font-heading: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", sans-serif;
      --reader-column: 790px;
      --reader-font-size: 16px;
      --reader-line-height: 1.72;
      --reader-paragraph-space: 18px;
      --reader-section-space: 66px;
      --reader-heading-weight: 700;
      --reader-corner: 6px;
      --reader-rule-color: var(--ink);
      --reader-rule-width: 2px;
      --reader-title-size: 42px;
      --reader-section-title-size: 25px;
      --reader-event-title-size: 27px;
      --source-reading-bg: var(--paper);
      --source-reading-border: var(--line);
      --source-reading-radius: 6px;
      --source-reading-shadow: 0 12px 32px color-mix(in srgb, var(--ink) 7%, transparent);
      --source-reading-summary-padding: 18px 19px;
      --source-reading-content-padding: 4px 22px 26px 56px;
      --source-reading-marker-size: 24px;
      --source-reading-duration: 240ms;
      --source-reading-easing: cubic-bezier(0.2, 0.72, 0.2, 1);
    }}
    @media (prefers-color-scheme: dark) {{
      :root {{
        --page: #151716;
        --surface: #1d201e;
        --paper: #202321;
        --ink: #eef2f0;
        --muted: #aeb7b3;
        --line: #353c39;
        --line-strong: #65706c;
        --accent: #78aef8;
        --accent-soft: #1d3451;
        --signal: #e28f70;
        --research: #7ac5ad;
        --status: #ddb46c;
        --code: #111413;
        --code-ink: #edf3f0;
      }}
    }}
{appearance_css}
    * {{ box-sizing: border-box; }}
    html {{ scroll-behavior: smooth; }}
    body {{
      margin: 0;
      background: var(--page);
      color: var(--ink);
      font-family: var(--reader-font-ui);
      font-size: var(--reader-font-size);
      line-height: var(--reader-line-height);
      letter-spacing: 0;
    }}
    .reading-progress {{
      position: fixed;
      inset: 0 auto auto 0;
      z-index: 5;
      width: 0;
      height: 3px;
      background: var(--signal);
    }}
    .reader-bar {{
      min-height: 52px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 20px;
      padding: 0 28px;
      border-bottom: 1px solid var(--line);
      background: color-mix(in srgb, var(--surface) 94%, transparent);
    }}
    .reader-brand {{ font-weight: 700; }}
    .reader-product {{ color: var(--muted); font-size: 13px; }}
    .research-reader {{
      width: min(calc(var(--reader-column) + 286px), 100%);
      margin: 0 auto;
      display: grid;
      grid-template-columns: 230px minmax(0, var(--reader-column));
      justify-content: center;
      gap: 56px;
      padding: 42px 28px 96px;
    }}
    .reader-toc {{
      position: sticky;
      top: 28px;
      align-self: start;
      max-height: calc(100vh - 56px);
      overflow: auto;
      padding-right: 16px;
      border-right: 1px solid var(--line);
    }}
    .toc-label {{
      margin-bottom: 12px;
      color: var(--muted);
      font-size: 12px;
      font-weight: 700;
      text-transform: uppercase;
    }}
    .reader-toc ol {{ margin: 0; padding: 0; list-style: none; }}
    .reader-toc li {{ margin: 0; }}
    .reader-toc a {{
      display: block;
      padding: 6px 0;
      color: var(--muted);
      text-decoration: none;
      font-size: 13px;
      line-height: 1.35;
    }}
    .reader-toc .toc-level-3 a {{ padding-left: 14px; font-size: 12px; }}
    .reader-toc a:hover,
    .reader-toc a[aria-current="true"] {{ color: var(--accent); }}
    .toc-empty {{ color: var(--muted); font-size: 13px; }}
    .reader-content {{
      min-width: 0;
      overflow-wrap: anywhere;
    }}
    .reader-meta {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px 16px;
      margin: 0 0 22px;
      color: var(--muted);
      font-size: 13px;
    }}
    .reader-meta span + span::before {{ content: "·"; margin-right: 16px; color: var(--line); }}
    .reader-content > :first-child {{ margin-top: 0; }}
    .reader-content {{
      font-family: var(--reader-font-body);
    }}
    .reader-content h1,
    .reader-content h2,
    .reader-content h3,
    .reader-content h4 {{
      font-family: var(--reader-font-heading);
      font-weight: var(--reader-heading-weight);
    }}
    .reader-content h1 {{
      margin: 0 0 18px;
      max-width: 28ch;
      font-size: var(--reader-title-size);
      line-height: 1.14;
      letter-spacing: 0;
    }}
    .reader-content h2 {{
      margin: 58px 0 16px;
      padding-top: 18px;
      border-top: var(--reader-rule-width) solid var(--reader-rule-color);
      font-size: var(--reader-section-title-size);
      line-height: 1.25;
      letter-spacing: 0;
    }}
    .reader-content h3 {{ margin: 34px 0 10px; font-size: 19px; line-height: 1.35; }}
    .reader-content h4 {{ margin: 26px 0 8px; font-size: 16px; }}
    .reader-content p {{ margin: 0 0 var(--reader-paragraph-space); }}
    .reader-content a {{ color: var(--accent); text-underline-offset: 3px; }}
    .reader-content ul,
    .reader-content ol {{ margin: 0 0 22px; padding-left: 24px; }}
    .reader-content li {{ margin: 7px 0; }}
    .reader-content blockquote {{
      margin: 28px 0;
      padding: 4px 0 4px 20px;
      border-left: 4px solid var(--signal);
      color: var(--muted);
      font-size: 18px;
    }}
    .reader-content blockquote p {{ margin: 0; }}
    .reader-content code {{
      padding: 2px 5px;
      border: 1px solid var(--line);
      border-radius: 4px;
      background: var(--accent-soft);
      font: 0.88em/1.45 ui-monospace, SFMono-Regular, Menlo, monospace;
      overflow-wrap: anywhere;
      word-break: break-word;
    }}
    .reader-content pre {{
      margin: 24px 0;
      padding: 18px 20px;
      overflow: auto;
      border-radius: var(--reader-corner);
      background: var(--code);
      color: var(--code-ink);
      line-height: 1.55;
    }}
    .reader-content pre code {{
      padding: 0;
      border: 0;
      background: transparent;
      color: inherit;
      overflow-wrap: normal;
      word-break: normal;
    }}
    .table-wrap {{ margin: 24px 0; overflow-x: auto; border-top: 1px solid var(--line); }}
    table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
    th, td {{ padding: 11px 12px 11px 0; border-bottom: 1px solid var(--line); text-align: left; vertical-align: top; }}
    th {{ font-weight: 700; }}
    hr {{ margin: 48px 0; border: 0; border-top: 1px solid var(--line); }}
    img {{ max-width: 100%; height: auto; border-radius: 4px; }}
    .reader-intro {{
      max-width: 58ch;
      margin: 0 0 34px;
      color: var(--muted);
      font-size: 17px;
    }}
    .reader-flash {{
      margin: 32px 0 68px;
      padding: 18px 20px 16px;
      border: 1px solid color-mix(in srgb, var(--line-strong) 62%, transparent);
      border-radius: 6px;
      background: color-mix(in srgb, var(--paper) 78%, transparent);
      box-shadow: 0 10px 30px color-mix(in srgb, var(--ink) 7%, transparent);
      backdrop-filter: blur(12px);
      -webkit-backdrop-filter: blur(12px);
    }}
    .reader-flash h2 {{
      display: flex;
      align-items: center;
      gap: 9px;
      margin: 0 0 12px;
      padding: 0;
      border: 0;
      color: var(--muted);
      font-size: 12px;
      line-height: 1;
      text-transform: uppercase;
    }}
    .reader-flash h2 span {{ color: var(--accent); }}
    .reader-flash-content ul {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 0 24px;
      margin: 0;
      padding: 0;
      list-style: none;
    }}
    .reader-flash-content li {{
      margin: 0;
      padding: 9px 0;
      border-top: 1px solid color-mix(in srgb, var(--line) 75%, transparent);
      font-size: 13px;
      line-height: 1.5;
    }}
    .reader-topic-section {{
      margin-top: var(--reader-section-space);
      scroll-margin-top: 24px;
    }}
    .reader-topic-section > h2 {{
      margin: 0 0 15px;
      padding-top: 18px;
      border-top: var(--reader-rule-width) solid var(--reader-rule-color);
    }}
    .section-deck {{
      max-width: 64ch;
      margin: 0 0 34px;
      color: var(--muted);
      font-size: 15px;
    }}
    .reader-event {{
      padding: 38px 0 44px;
      border-top: 1px solid var(--line);
      scroll-margin-top: 24px;
    }}
    .reader-event:last-child {{ border-bottom: 1px solid var(--line); }}
    .event-header {{ margin-bottom: 14px; }}
    .event-context {{
      display: flex;
      align-items: center;
      gap: 12px;
      margin-bottom: 9px;
      color: var(--muted);
      font-size: 12px;
      line-height: 1.3;
    }}
    .event-number {{
      color: var(--accent);
      font-variant-numeric: tabular-nums;
      font-weight: 750;
    }}
    .event-category {{ font-weight: 650; }}
    .reader-event h3 {{
      margin: 0;
      max-width: 100%;
      font-size: var(--reader-event-title-size);
      line-height: 1.24;
    }}
    .event-source-title {{
      color: var(--accent);
      text-decoration-thickness: 1px;
      text-decoration-color: color-mix(in srgb, var(--accent) 38%, transparent);
      text-underline-offset: 5px;
    }}
    .event-source-title:hover {{
      text-decoration-color: currentColor;
    }}
    .event-source-missing {{ color: var(--ink); text-decoration: none; }}
    .event-lead,
    .event-commentary {{
      max-width: 66ch;
      margin: 0 0 24px;
      color: var(--ink);
      font-size: 17px;
      line-height: 1.72;
    }}
    .event-lead > :last-child,
    .event-commentary > :last-child,
    .event-facts > :last-child,
    .event-research-point > :last-child,
    .reader-status > :last-child {{ margin-bottom: 0; }}
    .event-block-label {{
      margin-bottom: 8px;
      color: var(--muted);
      font-size: 11px;
      font-weight: 750;
      text-transform: uppercase;
    }}
    .event-facts {{
      max-width: 70ch;
      margin: 24px 0;
      padding: 0;
    }}
    .event-research-point {{
      max-width: 68ch;
      margin: 25px 0;
      padding: 3px 0 3px 18px;
      border-left: 3px solid var(--research);
    }}
    .event-commentary {{
      margin: 0;
      padding: 4px 2px 18px 18px;
      border-left: 1px solid var(--line);
      color: var(--muted);
      font-size: 15px;
    }}
    .event-judgment-qa {{
      max-width: 70ch;
      margin: 28px 0 0;
      border-top: 1px solid var(--line);
      border-bottom: 1px solid var(--line);
    }}
    .event-judgment-qa > summary {{
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 16px;
      padding: 14px 2px;
      cursor: pointer;
      color: var(--ink);
      font-weight: 700;
      list-style-position: inside;
    }}
    .event-judgment-qa > summary small {{
      color: var(--muted);
      font-size: 12px;
      font-weight: 500;
    }}
    .event-judgment-qa[open] > summary {{ color: var(--accent); }}
    .event-commentary-turn {{ padding: 13px 0; }}
    .event-commentary-turn + .event-commentary-turn {{ border-top: 1px solid var(--line); }}
    .event-commentary-role {{
      margin-bottom: 6px;
      color: var(--accent);
      font-size: 11px;
      font-weight: 760;
    }}
    .event-commentary-question {{ color: var(--ink); }}
    .reader-status {{
      margin: 25px 0 30px;
      padding: 14px 16px;
      border-top: 1px solid color-mix(in srgb, var(--status) 46%, var(--line));
      border-bottom: 1px solid color-mix(in srgb, var(--status) 46%, var(--line));
      background: color-mix(in srgb, var(--status) 7%, transparent);
      color: var(--muted);
      font-size: 13px;
    }}
    .reader-status ul {{ margin-bottom: 0; }}
    .event-dossier {{ margin-top: 26px; }}
    .dossier-group {{
      border-top: 1px solid var(--line);
    }}
    .dossier-group:last-child {{ border-bottom: 1px solid var(--line); }}
    .dossier-group > summary {{
      padding: 13px 2px;
      cursor: pointer;
      color: var(--ink);
      font-size: 14px;
      font-weight: 680;
      line-height: 1.4;
    }}
    .dossier-group > summary::marker {{ color: var(--accent); }}
    .dossier-group[open] > summary {{ color: var(--accent); }}
    .dossier-content {{
      padding: 6px 4px 24px 19px;
      border-left: 1px solid var(--line);
    }}
    .event-source-embed {{
      margin: 0 0 26px;
      padding-bottom: 22px;
      border-bottom: 1px solid var(--line);
    }}
    .event-source-embed iframe {{
      display: block;
      width: 100%;
      max-width: 560px;
      min-height: 420px;
      margin: 0 auto;
      border: 0;
      border-radius: var(--reader-corner);
      background: var(--paper);
    }}
    .event-source-embed-fallback {{
      margin: 9px 0 0;
      font-size: 13px;
    }}
    .event-source-reading {{
      max-width: 72ch;
      margin: 34px 0 42px;
      overflow: clip;
      border: 1px solid var(--source-reading-border);
      border-radius: var(--source-reading-radius);
      background: var(--source-reading-bg);
      box-shadow: var(--source-reading-shadow);
      transition: border-color 180ms ease, background-color 180ms ease, box-shadow 180ms ease;
    }}
    html[data-reader-theme="apple"] .event-source-reading {{
      backdrop-filter: blur(22px) saturate(120%);
      -webkit-backdrop-filter: blur(22px) saturate(120%);
    }}
    html[data-reader-theme="deepmind"] .event-source-reading {{ border-left: 4px solid var(--accent); }}
    html[data-reader-theme="notion"] .event-source-reading {{
      overflow: visible;
      border-width: 1px 0;
      border-color: var(--line);
    }}
    html[data-reader-theme="openai"] .event-source-reading {{ border-width: 1px 0; }}
    .event-source-reading > summary {{
      position: relative;
      display: grid;
      grid-template-columns: var(--source-reading-marker-size) minmax(0, 1fr) auto;
      align-items: center;
      gap: 12px;
      min-height: 58px;
      padding: var(--source-reading-summary-padding);
      cursor: pointer;
      list-style: none;
      user-select: none;
    }}
    .event-source-reading > summary::-webkit-details-marker {{ display: none; }}
    .event-source-reading > summary::marker {{ content: ""; }}
    .event-source-reading > summary:hover {{
      background: color-mix(in srgb, var(--accent-soft) 58%, transparent);
    }}
    .source-reading-summary-copy {{ min-width: 0; }}
    .source-reading-summary-copy strong {{
      display: block;
      font-family: var(--reader-font-heading);
      font-size: 19px;
      font-weight: 650;
      line-height: 1.25;
    }}
    .source-reading-summary-copy small,
    .source-reading-state {{
      color: var(--muted);
      font-family: var(--reader-font-ui);
      font-size: 11px;
      line-height: 1.35;
    }}
    .source-reading-summary-copy small {{ display: block; margin-top: 4px; }}
    .source-reading-state {{ text-align: right; white-space: nowrap; }}
    .source-reading-indicator {{
      position: relative;
      width: var(--source-reading-marker-size);
      height: var(--source-reading-marker-size);
      border: 1px solid color-mix(in srgb, var(--accent) 55%, var(--line));
      border-radius: 50%;
      color: var(--accent);
      transition: transform var(--source-reading-duration) var(--source-reading-easing);
    }}
    .source-reading-indicator::before,
    .source-reading-indicator::after {{
      content: "";
      position: absolute;
      width: 10px;
      height: 1px;
      top: 50%;
      left: 50%;
      display: block;
      background: currentColor;
      transform: translate(-50%, -50%);
      transition: transform var(--source-reading-duration) var(--source-reading-easing), opacity var(--source-reading-duration) ease;
    }}
    .source-reading-indicator::after {{ transform: translate(-50%, -50%) rotate(90deg); }}
    .event-source-reading[open] .source-reading-indicator::after {{ opacity: 0; transform: translate(-50%, -50%); }}
    html[data-reader-theme="apple"] .source-reading-indicator {{ border: 0; border-radius: 0; }}
    html[data-reader-theme="apple"] .source-reading-indicator::before {{
      width: 8px;
      height: 8px;
      top: 7px;
      left: 6px;
      border-right: 1.8px solid currentColor;
      border-bottom: 1.8px solid currentColor;
      background: transparent;
      transform: rotate(-45deg);
    }}
    html[data-reader-theme="apple"] .source-reading-indicator::after {{ display: none; }}
    html[data-reader-theme="apple"] .event-source-reading[open] .source-reading-indicator::before {{
      transform: translate(1px, -2px) rotate(45deg);
    }}
    html[data-reader-theme="deepmind"] .source-reading-indicator {{ border: 0; border-radius: 0; }}
    html[data-reader-theme="deepmind"] .source-reading-indicator::before,
    html[data-reader-theme="deepmind"] .source-reading-indicator::after {{
      width: 3px;
      height: 14px;
      top: 5px;
      background: currentColor;
      transform: none;
    }}
    html[data-reader-theme="deepmind"] .source-reading-indicator::before {{ left: 7px; }}
    html[data-reader-theme="deepmind"] .source-reading-indicator::after {{ left: 14px; opacity: 0.42; }}
    html[data-reader-theme="deepmind"] .event-source-reading[open] .source-reading-indicator {{ transform: rotate(90deg); }}
    html[data-reader-theme="notion"] .source-reading-indicator {{ border: 0; border-radius: 0; }}
    html[data-reader-theme="notion"] .source-reading-indicator::before {{
      width: 0;
      height: 0;
      top: 5px;
      left: 5px;
      border-top: 5px solid transparent;
      border-bottom: 5px solid transparent;
      border-left: 7px solid currentColor;
      background: transparent;
      transform: none;
      transform-origin: 3px 5px;
    }}
    html[data-reader-theme="notion"] .source-reading-indicator::after {{ display: none; }}
    html[data-reader-theme="notion"] .event-source-reading[open] .source-reading-indicator::before {{ transform: rotate(90deg); }}
    html[data-reader-theme="openai"] .source-reading-indicator {{
      border-color: var(--ink);
      border-radius: 0;
      color: var(--ink);
    }}
    .event-source-reading-clip {{ overflow: hidden; }}
    .event-source-reading-content {{ padding: var(--source-reading-content-padding); }}
    .event-source-reading-content > :first-child {{ margin-top: 0; }}
    .event-source-reading-content > :last-child {{ margin-bottom: 0; }}
    .event-source-reading-content > p:first-child {{
      color: var(--muted);
      font-family: var(--reader-font-ui);
      font-size: 12px;
    }}
    .event-source-reading h5 {{
      margin: 30px 0 9px;
      color: var(--muted);
      font-size: 12px;
      font-weight: 720;
      line-height: 1.45;
    }}
    .event-source-reading h5 + p {{
      margin: 0 0 14px;
      color: var(--ink);
      font-family: var(--reader-serif);
      font-size: 18px;
      line-height: 1.72;
    }}
    .event-source-reading h6 {{
      margin: 16px 0 6px;
      color: var(--muted);
      font-size: 11px;
      font-weight: 720;
      line-height: 1.4;
    }}
    .event-source-reading blockquote {{
      margin: 0 0 14px;
      padding: 2px 0 2px 16px;
      border-left: 3px solid var(--accent);
      color: var(--ink);
      background: transparent;
    }}
    .event-source-reading blockquote > :last-child {{ margin-bottom: 0; }}
    .dossier-part + .dossier-part {{
      margin-top: 25px;
      padding-top: 22px;
      border-top: 1px solid color-mix(in srgb, var(--line) 72%, transparent);
    }}
    .dossier-part h4 {{
      margin: 0 0 8px;
      font-size: 14px;
      line-height: 1.4;
    }}
    .dossier-part > :last-child {{ margin-bottom: 0; }}
    .mermaid {{
      margin: 18px 0;
      padding: 16px;
      overflow-x: auto;
      border: 1px solid var(--line);
      background: color-mix(in srgb, var(--paper) 94%, var(--accent) 6%);
    }}
    .mermaid svg {{ display: block; width: 100%; max-width: 100%; height: auto; margin: 0 auto; }}
    .event-footer {{
      display: flex;
      justify-content: flex-end;
      margin-top: 16px;
    }}
    .event-source-action {{
      color: var(--accent);
      font-size: 13px;
      font-weight: 650;
      text-decoration: none;
    }}
    .reader-empty-state {{
      margin: 22px 0 34px;
      padding: 12px 16px;
      border-left: 3px solid var(--line-strong);
      border-radius: 0 4px 4px 0;
      background: color-mix(in srgb, var(--surface) 74%, transparent);
      color: var(--muted);
      font-size: 14px;
    }}
    .reader-empty-state p {{ margin: 0; }}
    .reader-empty-state[data-state="prototype-no-live-data"] {{
      border-left-color: var(--status);
    }}
    @media (max-width: 860px) {{
      .reader-bar {{ padding: 0 18px; }}
      .research-reader {{ display: block; padding: 28px 18px 72px; }}
      .reader-toc {{
        position: static;
        max-height: none;
        margin-bottom: 36px;
        padding: 0 0 22px;
        border-right: 0;
        border-bottom: 1px solid var(--line);
      }}
      .reader-toc ol {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0 16px; }}
      .reader-toc .toc-level-3 {{ display: none; }}
      .reader-content h1 {{ font-size: 34px; }}
      .reader-content h2 {{ margin-top: 44px; font-size: 22px; }}
      .reader-flash {{ margin: 26px 0 52px; padding: 16px; }}
      .reader-flash h2 {{ margin-top: 0; font-size: 12px; }}
      .reader-flash-content ul {{ grid-template-columns: 1fr; }}
      .reader-topic-section {{ margin-top: 52px; }}
      .reader-topic-section > h2 {{ margin-top: 0; }}
      .reader-event {{ padding: 30px 0 36px; }}
      .reader-event h3 {{ max-width: none; font-size: 23px; }}
      .event-source-reading > summary {{
        grid-template-columns: var(--source-reading-marker-size) minmax(0, 1fr);
      }}
      .source-reading-state {{ display: none; }}
      .event-source-reading-content {{ padding: 6px 18px 24px 18px; }}
      .event-footer {{ justify-content: flex-start; }}
      .dossier-content {{ padding-left: 14px; }}
    }}
    @media print {{
      .reading-progress, .reader-bar, .reader-toc, .reader-appearance-panel {{ display: none; }}
      body {{ background: white; color: black; }}
      .research-reader {{ display: block; width: auto; padding: 0; }}
      .reader-content {{ max-width: none; }}
      a {{ color: inherit; }}
      .reader-flash {{ box-shadow: none; backdrop-filter: none; }}
      .reader-topic-section, .reader-event {{ break-inside: auto; }}
      .dossier-group > summary {{ display: none; }}
      .dossier-group:not([open]) > .dossier-content {{ display: block !important; }}
      .event-source-reading {{ border: 1px solid #999; box-shadow: none; }}
      .event-source-reading > summary {{ display: none; }}
      .event-source-reading-clip {{ display: block !important; height: auto !important; opacity: 1 !important; }}
      .event-source-reading-content {{ padding: 16px 0 0; }}
      .reader-empty-state {{ background: transparent; }}
    }}
  </style>
</head>
<body>
  <div class="reading-progress" aria-hidden="true"></div>
  <header class="reader-bar">
    <div class="reader-brand">GetInformation</div>
    <div class="reader-actions">
      <div class="reader-product">{safe_title}</div>
      {appearance_trigger}
    </div>
  </header>
  {appearance_panel}
  <main class="research-reader" data-product="{safe_product}">
    <nav class="reader-toc" aria-label="On this page">
      <div class="toc-label">On this page</div>
      {toc_html}
    </nav>
    <article class="reader-content">{metadata_html}{body_html}</article>
  </main>
  <script>
{appearance_script}
    (() => {{
      const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
      for (const detail of document.querySelectorAll('.event-source-reading')) {{
        const summary = detail.querySelector(':scope > summary');
        const clip = detail.querySelector(':scope > .event-source-reading-clip');
        const stateLabel = detail.querySelector('[data-source-reading-state]');
        if (!summary || !clip) continue;
        const updateState = () => {{
          if (stateLabel) stateLabel.textContent = detail.open ? '已展开' : '已收起';
        }};
        detail.addEventListener('toggle', updateState);
        summary.addEventListener('click', async (event) => {{
          if (reducedMotion.matches || typeof clip.animate !== 'function') return;
          event.preventDefault();
          if (detail.dataset.animating === 'true') return;
          detail.dataset.animating = 'true';
          if (detail.open) {{
            const animation = clip.animate(
              [{{ height: `${{clip.scrollHeight}}px`, opacity: 1 }}, {{ height: '0px', opacity: 0 }}],
              {{ duration: 210, easing: 'cubic-bezier(0.4, 0, 0.2, 1)' }}
            );
            try {{ await animation.finished; }} catch (_error) {{}}
            detail.open = false;
          }} else {{
            detail.open = true;
            const animation = clip.animate(
              [{{ height: '0px', opacity: 0 }}, {{ height: `${{clip.scrollHeight}}px`, opacity: 1 }}],
              {{ duration: 240, easing: 'cubic-bezier(0.2, 0.72, 0.2, 1)' }}
            );
            try {{ await animation.finished; }} catch (_error) {{}}
          }}
          delete detail.dataset.animating;
          updateState();
        }});
        updateState();
      }}
      const progress = document.querySelector('.reading-progress');
      const links = [...document.querySelectorAll('.reader-toc a')];
      const targets = links.map((link) => document.getElementById(link.hash.slice(1))).filter(Boolean);
      const updateProgress = () => {{
        const available = document.documentElement.scrollHeight - window.innerHeight;
        const ratio = available > 0 ? window.scrollY / available : 0;
        progress.style.width = `${{Math.max(0, Math.min(1, ratio)) * 100}}%`;
      }};
      const observer = new IntersectionObserver((entries) => {{
        for (const entry of entries) {{
          if (!entry.isIntersecting) continue;
          for (const link of links) link.removeAttribute('aria-current');
          const active = links.find((link) => link.getAttribute('href') === `#${{entry.target.id}}`);
          if (active) active.setAttribute('aria-current', 'true');
        }}
      }}, {{ rootMargin: '-12% 0px -76% 0px' }});
      targets.forEach((target) => observer.observe(target));
      addEventListener('beforeprint', () => {{
        for (const detail of document.querySelectorAll('details:not([open])')) {{
          detail.setAttribute('data-reader-print-opened', 'true');
          detail.open = true;
        }}
      }});
      addEventListener('afterprint', () => {{
        for (const detail of document.querySelectorAll('details[data-reader-print-opened]')) {{
          detail.open = false;
          detail.removeAttribute('data-reader-print-opened');
        }}
      }});
      updateProgress();
      addEventListener('scroll', updateProgress, {{ passive: true }});
      addEventListener('resize', updateProgress);
    }})();
  </script>
{mermaid_script}
</body>
</html>
"""
