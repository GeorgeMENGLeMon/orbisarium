from __future__ import annotations

import re
from typing import Any

from getinfo.reporting.source_reading import (
    render_source_reading_markdown,
    validate_source_reading,
)


_REQUIRED_DOSSIER_FIELDS = (
    "source_provenance",
    "facts_and_background_markdown",
    "evidence_quotes",
    "source_figures",
    "mechanism_walkthrough_markdown",
    "learning_path_markdown",
    "people_institution_lineage",
    "people_institution_lineage_markdown",
    "field_map",
    "field_map_mermaid",
    "research_weaknesses_markdown",
    "research_invention_markdown",
    "experiment_blueprint_markdown",
    "implementation_path_markdown",
    "validation_status_markdown",
    "source_index_markdown",
    "commentary_and_judgment_markdown",
)


def validate_dossier_artifact(dossier: dict[str, Any]) -> list[str]:
    gaps: list[str] = []
    if dossier.get("record_insight_contract_version") != 2:
        gaps.append("invalid_record_insight_contract_version")
    for field in _REQUIRED_DOSSIER_FIELDS:
        if dossier.get(field) in (None, "", [], {}):
            gaps.append(f"missing_field:{field}")

    provenance = dossier.get("source_provenance")
    canonical = provenance.get("canonical_artifact") if isinstance(provenance, dict) else None
    if not isinstance(canonical, dict):
        gaps.append("source_provenance:missing_canonical_artifact")
    else:
        for field in (
            "canonical_title",
            "artifact_type",
            "publisher",
            "publication_date",
            "primary_url",
            "evidence_ids",
        ):
            if canonical.get(field) in (None, "", [], {}):
                gaps.append(f"source_provenance:missing_{field}")

    gaps.extend(validate_source_reading(dossier))

    figures = dossier.get("source_figures")
    for index, figure in enumerate(figures if isinstance(figures, list) else []):
        if not isinstance(figure, dict):
            gaps.append(f"source_figures[{index}]:invalid_item")
            continue
        for field in ("asset_path", "source_url", "locator", "evidence_id"):
            if not str(figure.get(field) or "").strip():
                gaps.append(f"source_figures[{index}]:missing_{field}")

    lineage = dossier.get("people_institution_lineage")
    relations = lineage.get("relations") if isinstance(lineage, dict) else []
    for index, relation in enumerate(relations if isinstance(relations, list) else []):
        if isinstance(relation, dict) and not relation.get("evidence_ids"):
            gaps.append(f"people_institution_lineage.relations[{index}]:missing_evidence_ids")

    field_map = dossier.get("field_map")
    field_relations = field_map.get("relations") if isinstance(field_map, dict) else []
    for index, relation in enumerate(field_relations if isinstance(field_relations, list) else []):
        if isinstance(relation, dict) and not relation.get("evidence_ids"):
            gaps.append(f"field_map.relations[{index}]:missing_evidence_ids")
    return sorted(set(gaps))


def _prepare_long_markdown(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    lines = text.splitlines()
    first_content = next((index for index, line in enumerate(lines) if line.strip()), None)
    if first_content is not None and re.match(r"^#\s+", lines[first_content]):
        lines.pop(first_content)

    prepared: list[str] = []
    for line in lines:
        match = re.match(r"^(#{1,6})\s+(.+)$", line)
        if not match:
            prepared.append(line)
            continue
        level = len(match.group(1))
        new_level = min(6, max(5, level + 3))
        prepared.append(f"{'#' * new_level} {match.group(2).strip()}")
    return "\n".join(prepared).strip()


def _canonical_artifact(dossier: dict[str, Any]) -> dict[str, Any]:
    provenance = dossier.get("source_provenance")
    canonical = provenance.get("canonical_artifact") if isinstance(provenance, dict) else None
    return canonical if isinstance(canonical, dict) else {}


def _source_evidence_markdown(dossier: dict[str, Any]) -> str:
    canonical = _canonical_artifact(dossier)
    lines = [
        f"- **发布方**：[{canonical.get('publisher', '未核验')}]({canonical.get('primary_url', '')})",
        f"- **发布日期**：{canonical.get('publication_date', '未核验')}",
        f"- **材料类型**：`{canonical.get('artifact_type', '未核验')}`",
        f"- **正式标题**：[{canonical.get('canonical_title', '原始来源')}]({canonical.get('primary_url', '')})",
    ]
    organization = str(canonical.get("issuing_organization") or "").strip()
    if organization and organization != str(canonical.get("publisher") or "").strip():
        lines.insert(1, f"- **发布机构 / Lab**：{organization}")

    figures = dossier.get("source_figures")
    if isinstance(figures, list) and figures:
        lines.extend(["##### 原始数据图表", ""])
        for figure in figures:
            if not isinstance(figure, dict):
                continue
            title = str(figure.get("title_zh") or figure.get("title") or "原始图表").strip()
            asset = str(figure.get("asset_path") or "").strip()
            source_url = str(figure.get("source_url") or "").strip()
            locator = str(figure.get("locator") or "").strip()
            boundary = str(figure.get("evidential_boundary") or "").strip()
            lines.extend(
                [
                    f"![{title}]({asset})",
                    "",
                    f"*{boundary} · {locator} · [查看原始图表]({source_url})*",
                    "",
                ]
            )
    return "\n".join(lines).strip()


def _source_close_reading_markdown(dossier: dict[str, Any]) -> str:
    return render_source_reading_markdown(dossier)


def _first_prose_paragraph(markdown: str) -> str:
    clean = _prepare_long_markdown(markdown)
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", clean) if part.strip()]
    return next((part for part in paragraphs if not part.startswith(("#", "-", "|", "```"))), "")


def _reader_mermaid(dossier: dict[str, Any]) -> str:
    mermaid = str(dossier.get("field_map_mermaid") or "").strip()
    field_map = dossier.get("field_map")
    relations = field_map.get("relations") if isinstance(field_map, dict) else []
    if not isinstance(relations, list):
        relations = []
    evidence_ids = {
        str(evidence_id).strip()
        for relation in relations
        if isinstance(relation, dict)
        for evidence_id in relation.get("evidence_ids", [])
        if str(evidence_id).strip()
    }
    for evidence_id in sorted(evidence_ids, key=len, reverse=True):
        mermaid = re.sub(
            rf"(?<![A-Za-z0-9_]){re.escape(evidence_id)}(?![A-Za-z0-9_])",
            "",
            mermaid,
        )
    mermaid = re.sub(r"\s*\+\s*(?=\|)", "", mermaid)
    mermaid = re.sub(r"\|\s+", "|", mermaid)
    mermaid = re.sub(r"\s+\|", "|", mermaid)
    return mermaid


def _link_source_index_urls(markdown: Any) -> str:
    prepared = _prepare_long_markdown(markdown)
    return re.sub(
        r"(?<!\()https?://[^\s)>\]，。；;]+",
        lambda match: f"[打开原始来源 ↗]({match.group(0)})",
        prepared,
    )


def _source_index_entries(dossier: dict[str, Any]) -> dict[str, tuple[str, str]]:
    entries: dict[str, tuple[str, str]] = {}
    for line in str(dossier.get("source_index_markdown") or "").splitlines():
        match = re.match(r"\s*-\s+`\[([^\]]+)\]`\s*(.*)$", line)
        if match is None:
            continue
        evidence_id, description = match.groups()
        url_match = re.search(r"https?://[^\s，。；;]+", description)
        url = url_match.group(0).rstrip(".)") if url_match else ""
        label = description[: url_match.start()] if url_match else description
        label = label.strip().rstrip("：:").strip() or "原始来源"
        entries[evidence_id.strip()] = (label, url)
    return entries


def _link_evidence_references(markdown: Any, dossier: dict[str, Any]) -> str:
    prepared = _prepare_long_markdown(markdown)
    entries = _source_index_entries(dossier)

    def replace(match: re.Match[str]) -> str:
        evidence_ids = [part.strip() for part in match.group(1).split(";")]
        if not evidence_ids or any(not part for part in evidence_ids):
            return match.group(0)
        references: list[str] = []
        for evidence_id in evidence_ids:
            label, url = entries.get(evidence_id, ("证据记录见 Source Index", ""))
            reference = f"[{label}]({url})" if url else label
            if reference not in references:
                references.append(reference)
        return "（" + "；".join(references) + "）"

    return re.sub(
        r"\[([A-Za-z0-9_]+(?:\s*;\s*[A-Za-z0-9_]+)*)\]",
        replace,
        prepared,
    )


def render_dossier_event_markdown(
    *,
    title: str,
    event_number: int,
    dossier: dict[str, Any],
) -> str:
    gaps = validate_dossier_artifact(dossier)
    if gaps:
        raise ValueError("invalid dossier artifact: " + ", ".join(gaps))

    sections = [
        ("事件与背景", _link_evidence_references(dossier["facts_and_background_markdown"], dossier)),
        ("原文逐句精读", _source_close_reading_markdown(dossier)),
        ("来源附件", _source_evidence_markdown(dossier)),
        ("技术 / 论文 / 机制讲解", _link_evidence_references(dossier["mechanism_walkthrough_markdown"], dossier)),
        ("学习前置知识", _link_evidence_references(dossier["learning_path_markdown"], dossier)),
        ("人物、机构、论文、项目和市场联系", _link_evidence_references(dossier["people_institution_lineage_markdown"], dossier)),
        (
            "研究领域图谱",
            "```mermaid\n"
            + _reader_mermaid(dossier)
            + "\n```\n\n*图谱证据保留在本节正文与 Source Index；图内只显示可读的概念和关系。*",
        ),
        ("研究弱点与证据缺口", _link_evidence_references(dossier["research_weaknesses_markdown"], dossier)),
        ("Research invention mining", _link_evidence_references(dossier["research_invention_markdown"], dossier)),
        ("Experiment blueprints", _link_evidence_references(dossier["experiment_blueprint_markdown"], dossier)),
        ("Implementation architecture", _link_evidence_references(dossier["implementation_path_markdown"], dossier)),
        ("Source Index", _link_source_index_urls(dossier["source_index_markdown"])),
        ("研究落点", _first_prose_paragraph(str(dossier["research_invention_markdown"]))),
        ("证据强度与结论边界", _link_evidence_references(dossier["validation_status_markdown"], dossier)),
        ("评论与判断", _link_evidence_references(dossier["commentary_and_judgment_markdown"], dossier)),
    ]
    lines = [f"### {event_number}. {title}", ""]
    for section_title, section_markdown in sections:
        if not section_markdown:
            continue
        lines.extend([f"#### {section_title}", "", section_markdown, ""])
    canonical = _canonical_artifact(dossier)
    primary_url = str(canonical.get("primary_url") or "").strip()
    lines.append(f"[{title}]({primary_url})")
    return "\n".join(lines).strip() + "\n"


def replace_numbered_event(source: str, *, event_number: int, replacement: str) -> str:
    heading = re.compile(rf"(?m)^###\s+{event_number}[.)]\s+.+?\s*$\n?")
    match = heading.search(source)
    if match is None:
        raise ValueError(f"numbered event {event_number} not found")
    next_heading = re.compile(r"(?m)^#{2,3}\s+.+?\s*$").search(source, match.end())
    end = next_heading.start() if next_heading else len(source)
    prefix = source[: match.start()].rstrip()
    suffix = source[end:].lstrip()
    return f"{prefix}\n\n{replacement.strip()}\n\n{suffix}".rstrip() + "\n"
