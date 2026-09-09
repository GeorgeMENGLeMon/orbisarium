from __future__ import annotations

import html
from dataclasses import dataclass
from pathlib import Path

from getinfo.reporting.products import OutputProduct


@dataclass(frozen=True)
class ReportItem:
    title: str
    body: str
    source_url: str
    note: str = ""
    target_type: str = "url"
    target_id: str = ""


@dataclass(frozen=True)
class MediaAssetRef:
    path: str
    alt: str
    asset_type: str
    caption: str = ""


@dataclass(frozen=True)
class AnalysisCard:
    title: str
    media: MediaAssetRef
    type: str
    importance: str
    confidence: str
    source_url: str
    summary: str
    why_it_matters: str
    context: str
    what_to_track_next: str
    target_id: str
    source_label: str = "Source"
    commentary_source: bool = False


@dataclass(frozen=True)
class FinanceSignal:
    title: str
    media: MediaAssetRef
    market_move: str
    catalyst: str
    analysis: str
    ai_relevance: str
    risk: str
    what_to_watch: str
    source_url: str
    target_id: str


@dataclass(frozen=True)
class FinanceDashboard:
    us_indices: str
    china_hk: str
    crypto: str
    rates: str
    fx: str
    commodities: str
    semiconductors: str
    ai_related_names: str


@dataclass(frozen=True)
class DailyBriefV2:
    title: str
    date: str
    summary_image: MediaAssetRef
    one_line_judgment: str
    top_signals: tuple[str, ...]
    risk: str
    recommended_action: str
    research_info: tuple[AnalysisCard, ...]
    ai_info: tuple[AnalysisCard, ...]
    finance_dashboard: FinanceDashboard
    finance_info: tuple[FinanceSignal, ...]
    learning_queue: tuple[str, ...]
    watchlist: tuple[str, ...]
    personal_feed_signals: tuple[AnalysisCard, ...] = ()


def feedback_command(item: ReportItem, feedback_type: str) -> str:
    target_id = item.target_id or item.source_url
    return (
        "PYTHONPATH=src python3 scripts/record_feedback.py "
        f"--target-type {item.target_type} "
        f"--target-id {target_id!r} "
        f"--feedback-type {feedback_type}"
    )


def feedback_command_for_target(target_type: str, target_id: str, feedback_type: str) -> str:
    return (
        "PYTHONPATH=src python3 scripts/record_feedback.py "
        f"--target-type {target_type} "
        f"--target-id {target_id!r} "
        f"--feedback-type {feedback_type}"
    )


def _render_media_markdown(media: MediaAssetRef) -> list[str]:
    return [
        f"![{media.alt}]({media.path})",
        "",
        f"Asset: `{media.asset_type}`" + (f" · {media.caption}" if media.caption else ""),
        "",
    ]


def _assert_media_asset_type(media: MediaAssetRef) -> None:
    allowed = {"evidence_asset", "enhanced_asset", "generated_asset"}
    if media.asset_type not in allowed:
        raise ValueError(f"Unsupported media asset type: {media.asset_type}")


def _render_actions(target_type: str, target_id: str) -> list[str]:
    return [
        "Actions:",
        f"- Read: `{feedback_command_for_target(target_type, target_id, 'useful')}`",
        f"- Track: `{feedback_command_for_target(target_type, target_id, 'track_topic')}`",
        f"- Deep Dive: `{feedback_command_for_target(target_type, target_id, 'make_deep_dive')}`",
        f"- Ignore: `{feedback_command_for_target(target_type, target_id, 'not_useful')}`",
        "",
    ]


def _render_analysis_card_markdown(index: int, card: AnalysisCard, target_type: str) -> list[str]:
    _assert_media_asset_type(card.media)
    lines = [f"### {index}. {card.title}", ""]
    lines.extend(_render_media_markdown(card.media))
    if card.commentary_source:
        lines.extend(["> Commentary source: X-only or social-source signal; not treated as primary fact.", ""])
    lines.extend(
        [
            f"- Type: {card.type}",
            f"- Importance: {card.importance}",
            f"- Confidence: {card.confidence}",
            f"- {card.source_label}: {card.source_url}",
            f"- Summary: {card.summary}",
            f"- Why it matters: {card.why_it_matters}",
            f"- Technical / Research Context: {card.context}",
            f"- What to track next: {card.what_to_track_next}",
            "",
        ]
    )
    lines.extend(_render_actions(target_type, card.target_id))
    return lines


def _render_finance_signal_markdown(index: int, signal: FinanceSignal) -> list[str]:
    _assert_media_asset_type(signal.media)
    lines = [f"### {index}. {signal.title}", ""]
    lines.extend(_render_media_markdown(signal.media))
    lines.extend(
        [
            f"- Market move: {signal.market_move}",
            f"- Catalyst: {signal.catalyst}",
            f"- Analysis: {signal.analysis}",
            f"- AI relevance: {signal.ai_relevance}",
            f"- Risk: {signal.risk}",
            f"- What to watch: {signal.what_to_watch}",
            f"- Source: {signal.source_url}",
            "",
        ]
    )
    lines.extend(_render_actions("finance_signal", signal.target_id))
    return lines


def _source_urls(report: DailyBriefV2) -> list[str]:
    urls: list[str] = []
    for card in (*report.research_info, *report.ai_info, *report.personal_feed_signals):
        urls.append(card.source_url)
    for signal in report.finance_info:
        urls.append(signal.source_url)
    return list(dict.fromkeys(urls))


def validate_daily_brief_v2(report: DailyBriefV2, *, require_media_paths: bool = False) -> None:
    if len(report.top_signals) < 3:
        raise ValueError("Daily brief v2 requires at least 3 top signals.")
    if len(report.finance_info) < 3:
        raise ValueError("Finance Info requires at least 3 analysis signals.")
    for media in [report.summary_image]:
        _assert_media_asset_type(media)
    for card in (*report.research_info, *report.ai_info, *report.personal_feed_signals):
        _assert_media_asset_type(card.media)
        if not card.source_url.startswith(("http://", "https://")):
            raise ValueError(f"Missing source URL for card: {card.title}")
    for signal in report.finance_info:
        _assert_media_asset_type(signal.media)
        if not signal.source_url.startswith(("http://", "https://")):
            raise ValueError(f"Missing source URL for finance signal: {signal.title}")
    if require_media_paths:
        for media in [
            report.summary_image,
            *(card.media for card in report.research_info),
            *(card.media for card in report.ai_info),
            *(card.media for card in report.personal_feed_signals),
            *(signal.media for signal in report.finance_info),
        ]:
            if not Path(media.path).exists():
                raise ValueError(f"Missing media path: {media.path}")


def render_daily_brief_v2_markdown(report: DailyBriefV2) -> str:
    validate_daily_brief_v2(report)
    lines: list[str] = [f"# {report.title}", ""]
    lines.extend(_render_media_markdown(report.summary_image))
    lines.extend(
        [
            "## Executive Brief",
            "",
            f"- 今日一句话判断: {report.one_line_judgment}",
            "- 今日 Top 3-5 Signals:",
        ]
    )
    lines.extend(f"  - {signal}" for signal in report.top_signals)
    lines.extend(
        [
            f"- 今日风险 / 不确定性: {report.risk}",
            f"- 今日建议行动: {report.recommended_action}",
            "",
            "## Research Info",
            "",
        ]
    )
    for index, card in enumerate(report.research_info, start=1):
        lines.extend(_render_analysis_card_markdown(index, card, "research_item"))

    lines.extend(["## AI Info", ""])
    for index, card in enumerate(report.ai_info, start=1):
        lines.extend(_render_analysis_card_markdown(index, card, "ai_item"))

    if report.personal_feed_signals:
        lines.extend(
            [
                "## Personal Feed Signals",
                "",
                "> Private personalized source: these items reflect your account-level interests and must not be used in public drafts without separate source verification.",
                "",
            ]
        )
        for index, card in enumerate(report.personal_feed_signals, start=1):
            lines.extend(_render_analysis_card_markdown(index, card, "personal_feed_item"))

    dashboard = report.finance_dashboard
    lines.extend(
        [
            "## Finance Info",
            "",
            "### Market Dashboard",
            "",
            f"- US indices: {dashboard.us_indices}",
            f"- China / HK: {dashboard.china_hk}",
            f"- Crypto: {dashboard.crypto}",
            f"- Rates: {dashboard.rates}",
            f"- FX: {dashboard.fx}",
            f"- Commodities: {dashboard.commodities}",
            f"- Semiconductors: {dashboard.semiconductors}",
            f"- AI-related names: {dashboard.ai_related_names}",
            "",
        ]
    )
    for index, signal in enumerate(report.finance_info, start=1):
        lines.extend(_render_finance_signal_markdown(index, signal))

    lines.extend(["## Learning / Action Queue", ""])
    lines.extend(f"- {item}" for item in report.learning_queue)
    lines.extend(["", "## Watchlist", ""])
    lines.extend(f"- {item}" for item in report.watchlist)
    lines.extend(["", "## Source Index", ""])
    lines.extend(f"- {url}" for url in _source_urls(report))
    lines.extend(
        [
            "",
            "## Feedback Actions",
            "",
            "- useful",
            "- not_useful",
            "- track_person",
            "- track_topic",
            "- make_learning_path",
            "- make_deep_dive",
            "- ignore_source",
            "",
        ]
    )
    return "\n".join(lines).strip() + "\n"


def render_daily_brief_v2_html(report: DailyBriefV2) -> str:
    md = render_daily_brief_v2_markdown(report)
    escaped = html.escape(md)
    return (
        "<!doctype html>\n"
        "<html lang=\"zh-CN\">\n"
        f"<head><meta charset=\"utf-8\"><title>{html.escape(report.title)}</title></head>\n"
        "<body>\n"
        "<main data-product=\"ai_daily_brief\" data-layout=\"formal_v2\">\n"
        f"<pre>{escaped}</pre>\n"
        "</main>\n"
        "</body>\n"
        "</html>\n"
    )


def render_markdown(product: OutputProduct, title: str, items: list[ReportItem]) -> str:
    lines = [f"# {title}", "", f"> Product: `{product.id}` · Audience: `{product.audience}`", ""]
    if product.publish_policy != "private_auto":
        lines.extend([f"> Publish policy: `{product.publish_policy}`", ""])
    for index, item in enumerate(items, start=1):
        lines.extend(
            [
                f"## {index}. {item.title}",
                "",
                item.body.strip(),
                "",
                f"Source: {item.source_url}",
                "",
            ]
        )
        if item.note:
            lines.extend([f"Note: {item.note}", ""])
        lines.extend(
            [
                "Feedback:",
                f"- Useful: `{feedback_command(item, 'useful')}`",
                f"- Too noisy: `{feedback_command(item, 'too_noisy')}`",
                f"- Make learning path: `{feedback_command(item, 'make_learning_path')}`",
                "",
            ]
        )
    return "\n".join(lines).strip() + "\n"


def render_html(product: OutputProduct, title: str, items: list[ReportItem]) -> str:
    body_parts = [
        "<!doctype html>",
        "<html lang=\"zh-CN\">",
        "<head><meta charset=\"utf-8\"><title>{}</title></head>".format(html.escape(title)),
        "<body>",
        f"<main data-product=\"{html.escape(product.id)}\">",
        f"<h1>{html.escape(title)}</h1>",
        f"<p><strong>Audience:</strong> {html.escape(product.audience)}</p>",
    ]
    if product.publish_policy != "private_auto":
        body_parts.append(
            f"<p><strong>Publish policy:</strong> {html.escape(product.publish_policy)}</p>"
        )
    for index, item in enumerate(items, start=1):
        body_parts.extend(
            [
                "<article>",
                f"<h2>{index}. {html.escape(item.title)}</h2>",
                f"<p>{html.escape(item.body)}</p>",
                f"<p>Source: <a href=\"{html.escape(item.source_url)}\">{html.escape(item.source_url)}</a></p>",
            ]
        )
        if item.note:
            body_parts.append(f"<p><em>{html.escape(item.note)}</em></p>")
        body_parts.extend(
            [
                "<details><summary>Feedback</summary>",
                "<ul>",
                f"<li><code>{html.escape(feedback_command(item, 'useful'))}</code></li>",
                f"<li><code>{html.escape(feedback_command(item, 'too_noisy'))}</code></li>",
                f"<li><code>{html.escape(feedback_command(item, 'make_learning_path'))}</code></li>",
                "</ul>",
                "</details>",
            ]
        )
        body_parts.append("</article>")
    body_parts.extend(["</main>", "</body>", "</html>"])
    return "\n".join(body_parts) + "\n"
