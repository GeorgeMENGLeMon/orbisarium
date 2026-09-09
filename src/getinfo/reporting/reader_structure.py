from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class ReaderSection:
    title: str
    markdown: str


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


@dataclass(frozen=True)
class TopicFirstDailyDocument:
    title: str
    flash_markdown: str
    events: tuple[ReaderEvent, ...]
    paper_radar_markdown: str
    research_programs_markdown: str
    talent_markdown: str
    opportunities_markdown: str
    watchlist_markdown: str
    source_index_markdown: str


_NUMBERED_EVENT = re.compile(r"^(?P<number>\d+)[.)]\s+(?P<title>.+?)\s*$")
_MARKDOWN_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)(?:\s+\"[^\"]*\")?\)")
_CALLOUT_START = re.compile(
    r"(?m)^>\s*\[!(?P<kind>[^\]]+)\][+-]?\s*(?P<title>.*?)\s*$"
)
_ATOMIC_SUBSECTION_TITLES = frozenset({"原文逐句精读", "原文精读"})


def _heading_pattern(level: int) -> re.Pattern[str]:
    marker = "#" * level
    return re.compile(rf"(?m)^{re.escape(marker)}[ \t]+(.+?)[ \t]*$")


def _split_at_heading_level(markdown: str, level: int) -> tuple[ReaderSection, ...]:
    matches = list(_heading_pattern(level).finditer(markdown))
    sections: list[ReaderSection] = []
    for index, match in enumerate(matches):
        body_start = match.end()
        if markdown[body_start : body_start + 1] == "\n":
            body_start += 1
        body_end = matches[index + 1].start() if index + 1 < len(matches) else len(markdown)
        sections.append(
            ReaderSection(
                title=match.group(1).strip(),
                markdown=markdown[body_start:body_end].strip(),
            )
        )
    return tuple(sections)


def _preamble_before_heading(markdown: str, level: int) -> str:
    match = _heading_pattern(level).search(markdown)
    return markdown[: match.start()].strip() if match else markdown.strip()


def _document_title(markdown: str) -> str:
    match = _heading_pattern(1).search(markdown)
    return match.group(1).strip() if match else "AI Daily Brief"


def _canonical_source_url(title: str, markdown: str) -> str | None:
    links = [(label.strip(), url.strip()) for label, url in _MARKDOWN_LINK.findall(markdown)]
    normalized_title = re.sub(r"\s+", " ", title).casefold()
    for label, url in reversed(links):
        if re.sub(r"\s+", " ", label).casefold() == normalized_title:
            return url
    return links[-1][1] if links else None


def _remove_standalone_source_link(markdown: str, title: str, source_url: str | None) -> str:
    if not source_url:
        return markdown.strip()
    escaped_title = re.escape(title)
    escaped_url = re.escape(source_url)
    pattern = re.compile(
        rf"(?m)^\[{escaped_title}\]\({escaped_url}(?:\s+\"[^\"]*\")?\)[ \t]*\n?"
    )
    return pattern.sub("", markdown).strip()


def _strip_quote_prefix(line: str) -> str:
    return re.sub(r"^> ?", "", line)


def _split_embedded_callouts(subsection: ReaderSubsection) -> tuple[ReaderSubsection, ...]:
    if subsection.title in _ATOMIC_SUBSECTION_TITLES:
        return (subsection,)
    matches = list(_CALLOUT_START.finditer(subsection.markdown))
    if not matches:
        return (subsection,)

    parts: list[ReaderSubsection] = []
    preamble = subsection.markdown[: matches[0].start()].strip()
    if preamble:
        parts.append(ReaderSubsection(title=subsection.title, markdown=preamble))
    for index, match in enumerate(matches):
        block_end = matches[index + 1].start() if index + 1 < len(matches) else len(subsection.markdown)
        block = subsection.markdown[match.end() : block_end].strip("\n")
        cleaned = "\n".join(_strip_quote_prefix(line) for line in block.splitlines()).strip()
        title = match.group("title").strip() or match.group("kind").strip().title()
        if cleaned:
            parts.append(ReaderSubsection(title=title, markdown=cleaned))
    return tuple(parts)


def _parse_event(section: ReaderSection, category: str) -> ReaderEvent | None:
    match = _NUMBERED_EVENT.match(section.title)
    if not match:
        return None
    title = match.group("title").strip()
    source_url = _canonical_source_url(title, section.markdown)
    cleaned = _remove_standalone_source_link(section.markdown, title, source_url)
    subsections = tuple(
        part
        for item in _split_at_heading_level(cleaned, 4)
        for part in _split_embedded_callouts(
            ReaderSubsection(title=item.title, markdown=item.markdown)
        )
    )
    return ReaderEvent(
        number=match.group("number"),
        title=title,
        category=category or "Signal",
        lead_markdown=_preamble_before_heading(cleaned, 4),
        source_url=source_url,
        subsections=subsections,
    )


def _parse_events(markdown: str) -> tuple[ReaderEvent, ...]:
    events: list[ReaderEvent] = []
    category = "Signal"
    for section in _split_at_heading_level(markdown, 3):
        event = _parse_event(section, category)
        if event is None:
            category = section.title
            continue
        events.append(event)
    return tuple(events)


def _section_map(markdown: str) -> dict[str, ReaderSection]:
    return {section.title: section for section in _split_at_heading_level(markdown, 2)}


def _join_named_sections(
    sections: dict[str, ReaderSection],
    names: tuple[str, ...],
) -> str:
    parts: list[str] = []
    for name in names:
        section = sections.get(name)
        if section is None or not section.markdown:
            continue
        parts.append(f"### {name}\n\n{section.markdown}")
    return "\n\n".join(parts).strip()


def parse_topic_first_daily(markdown: str) -> TopicFirstDailyDocument | None:
    """Map the established private-daily heading outline to a reader view model.

    The function is intentionally conservative. Unrelated reports continue through the
    generic Markdown reader instead of being reshaped by title heuristics.
    """

    normalized = markdown.replace("\r\n", "\n")
    sections = _section_map(normalized)
    flash = sections.get("Flash Layer")
    recent = sections.get("Recent Signals")
    if flash is None or recent is None:
        return None

    paper_radar = sections.get("Paper Radar")
    research_programs = sections.get("Topic Research Digests")
    talent = sections.get("Talent and Resource Allocation")
    opportunities = sections.get("Opportunities")
    source_index = sections.get("Source Index")

    return TopicFirstDailyDocument(
        title=_document_title(normalized),
        flash_markdown=flash.markdown,
        events=_parse_events(recent.markdown),
        paper_radar_markdown=paper_radar.markdown if paper_radar else "",
        research_programs_markdown=research_programs.markdown if research_programs else "",
        talent_markdown=talent.markdown if talent else "",
        opportunities_markdown=opportunities.markdown if opportunities else "",
        watchlist_markdown=_join_named_sections(
            sections,
            (
                "Topic Timelines",
                "Analysis Findings",
                "Forecast / Watchlist",
                "Watchlist",
                "Feedback / Next Actions",
            ),
        ),
        source_index_markdown=source_index.markdown if source_index else "",
    )
