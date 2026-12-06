from __future__ import annotations

from getinfo.reporting.products import load_output_products, require_human_approval
from getinfo.reporting.render import (
    AnalysisCard,
    DailyBriefV2,
    FinanceDashboard,
    FinanceSignal,
    MediaAssetRef,
    ReportItem,
    render_daily_brief_v2_markdown,
    render_html,
    render_markdown,
    validate_daily_brief_v2,
)


def test_output_products_include_daily_learning_and_social_draft() -> None:
    products = load_output_products("config/output-products.yaml")

    assert "ai_daily_brief" in products
    assert "ai_daily_brief_obsidian_private" in products
    assert "research_brief" in products
    assert "ai_daily_brief_en" in products
    assert "learning_path" in products
    assert "social_daily_draft" in products
    assert products["ai_daily_brief"].default_formats == ("markdown", "html")
    assert products["ai_daily_brief_obsidian_private"].default_formats == ("markdown", "html")
    assert products["ai_daily_brief_en"].default_formats == ("markdown",)
    assert products["ai_daily_brief"].sections == (
        "summary_image",
        "executive_brief",
        "corporate_lab_strategy",
        "research_info",
        "ai_info",
        "personal_feed_signals",
        "finance_info",
        "learning_action_queue",
        "watchlist",
        "source_index",
        "feedback_actions",
    )
    assert not require_human_approval(products["ai_daily_brief"])
    assert require_human_approval(products["social_daily_draft"])


def test_render_markdown_and_html_keep_source_links() -> None:
    product = load_output_products("config/output-products.yaml")["learning_path"]
    items = [
        ReportItem(
            title="Agent workflow foundations",
            body="Start with contract-driven workflows before adding autonomous repair loops.",
            source_url="https://example.com/source",
            note="Use as week one reading.",
        )
    ]

    md = render_markdown(product, "Learning Path: Agents", items)
    html = render_html(product, "Learning Path: Agents", items)

    assert "https://example.com/source" in md
    assert "scripts/record_feedback.py" in md
    assert "Learning Path: Agents" in html
    assert "data-product=\"learning_path\"" in html
    assert "Feedback" in html


def _media(path: str, asset_type: str = "evidence_asset") -> MediaAssetRef:
    return MediaAssetRef(path=path, alt="sample image", asset_type=asset_type, caption="sample")


def _analysis_card(title: str, source_url: str, target_id: str) -> AnalysisCard:
    return AnalysisCard(
        title=title,
        media=_media(f"assets/{target_id}.jpg"),
        type="research",
        importance="Critical",
        confidence="High",
        source_url=source_url,
        summary="结构化摘要。",
        why_it_matters="说明为什么重要。",
        context="补充技术与研究背景。",
        what_to_track_next="后续跟踪作者、代码和复现。",
        target_id=target_id,
    )


def _finance_signal(title: str, source_url: str, target_id: str) -> FinanceSignal:
    return FinanceSignal(
        title=title,
        media=_media(f"assets/{target_id}.jpg"),
        market_move="半导体和 AI infrastructure 相关资产波动。",
        catalyst="市场重新定价算力需求。",
        analysis="采用 Seeking Alpha-like 分析风格，不只记录价格。",
        ai_relevance="与 GPU、云资本开支和 AI 风险偏好相关。",
        risk="估值和利率敏感度。",
        what_to_watch="跟踪 earnings、capex 和 guidance。",
        source_url=source_url,
        target_id=target_id,
    )


def _daily_report() -> DailyBriefV2:
    return DailyBriefV2(
        title="AI Intelligence Daily — 2026-05-24",
        date="2026-05-24",
        summary_image=_media("summary-image.png", "generated_asset"),
        one_line_judgment="Agent workflow 正在成为研究、工具和市场共同主线。",
        top_signals=("formal reasoning", "AI for Science", "agent runtime"),
        risk="X graph 尚未补采，部分社交信号只作为 commentary。",
        recommended_action="优先建立 report model 和 media pipeline。",
        research_info=(
            _analysis_card(
                "OpenAI mathematical proofs",
                "https://openai.com/index/frontier-ai-discovers-new-mathematical-proofs/",
                "openai-math",
            ),
        ),
        ai_info=(
            _analysis_card("OPENAI", "https://openai.com/news/", "openai"),
            AnalysisCard(
                title="X / Other Research Teams",
                media=_media("assets/x-screenshot.png"),
                type="commentary",
                importance="Watch",
                confidence="Medium",
                source_url="https://x.com/trq212/status/2052809885763747935",
                summary="X 长文作为 commentary source。",
                why_it_matters="适合发现研究员观点。",
                context="不能作为事实主证据。",
                what_to_track_next="补采 quote/reply/repost graph。",
                target_id="x-html-article",
                commentary_source=True,
            ),
            _analysis_card("GitHub Projects", "https://github.com/example/project", "github-project"),
        ),
        personal_feed_signals=(
            AnalysisCard(
                title="Zhihu collection item: candidate learning signal",
                media=_media("assets/zhihu-collection.png"),
                type="personal_collection",
                importance="Needs judgment",
                confidence="Private interest signal",
                source_url="https://www.zhihu.com/collection/747285069",
                summary="来自个人知乎收藏夹，只表示用户兴趣，不作为公开事实来源。",
                why_it_matters="可用于学习路径和兴趣建模。",
                context="需要检查原文是否仍然有效、是否过时、是否只是随手收藏。",
                what_to_track_next="打开原始文章，判断作者、时间、可复用观点和相关人物。",
                target_id="zhihu-collection-747285069",
                source_label="Private Source",
                commentary_source=True,
            ),
        ),
        finance_dashboard=FinanceDashboard(
            us_indices="S&P 500 / Nasdaq / Dow",
            china_hk="Hang Seng / CSI 300",
            crypto="BTC / ETH",
            rates="US 10Y / Fed expectations",
            fx="DXY / USDJPY",
            commodities="Gold / Oil",
            semiconductors="SOX / NVDA / AMD / TSM",
            ai_related_names="MSFT / GOOGL / META / AMZN / ORCL / AVGO",
        ),
        finance_info=(
            _finance_signal("Semiconductor capex repricing", "https://example.com/finance/1", "fin-1"),
            _finance_signal("Cloud AI infrastructure", "https://example.com/finance/2", "fin-2"),
            _finance_signal("Rates and growth risk", "https://example.com/finance/3", "fin-3"),
        ),
        learning_queue=("formal reasoning", "AI for Science", "agent harness"),
        watchlist=("需要 X graph 补采", "需要官方来源确认", "需要后续市场验证"),
    )


def test_daily_brief_v2_markdown_contains_required_sections_and_assets() -> None:
    report = _daily_report()

    md = render_daily_brief_v2_markdown(report)

    for section in [
        "## Executive Brief",
        "## Research Info",
        "## AI Info",
        "## Personal Feed Signals",
        "## Finance Info",
        "### Market Dashboard",
        "## Learning / Action Queue",
        "## Watchlist",
        "## Source Index",
        "## Feedback Actions",
    ]:
        assert section in md

    assert "Asset: `generated_asset`" in md
    assert "Asset: `evidence_asset`" in md
    assert "Commentary source" in md
    assert "Private personalized source" in md
    assert "- AI relevance:" in md
    assert "https://openai.com/news/" in md
    assert "https://example.com/finance/3" in md
    assert "scripts/record_feedback.py" in md


def test_daily_brief_v2_validates_media_paths_when_requested(tmp_path) -> None:
    report = _daily_report()
    for path in {
            report.summary_image.path,
            *(card.media.path for card in report.research_info),
            *(card.media.path for card in report.ai_info),
            *(card.media.path for card in report.personal_feed_signals),
            *(signal.media.path for signal in report.finance_info),
        }:
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"image")

    patched = DailyBriefV2(
        **{
            **report.__dict__,
            "summary_image": MediaAssetRef(
                str(tmp_path / report.summary_image.path),
                report.summary_image.alt,
                report.summary_image.asset_type,
                report.summary_image.caption,
            ),
            "research_info": tuple(
                AnalysisCard(
                    **{
                        **card.__dict__,
                        "media": MediaAssetRef(
                            str(tmp_path / card.media.path),
                            card.media.alt,
                            card.media.asset_type,
                            card.media.caption,
                        ),
                    }
                )
                for card in report.research_info
            ),
            "ai_info": tuple(
                AnalysisCard(
                    **{
                        **card.__dict__,
                        "media": MediaAssetRef(
                            str(tmp_path / card.media.path),
                            card.media.alt,
                            card.media.asset_type,
                            card.media.caption,
                        ),
                    }
                )
                for card in report.ai_info
            ),
            "personal_feed_signals": tuple(
                AnalysisCard(
                    **{
                        **card.__dict__,
                        "media": MediaAssetRef(
                            str(tmp_path / card.media.path),
                            card.media.alt,
                            card.media.asset_type,
                            card.media.caption,
                        ),
                    }
                )
                for card in report.personal_feed_signals
            ),
            "finance_info": tuple(
                FinanceSignal(
                    **{
                        **signal.__dict__,
                        "media": MediaAssetRef(
                            str(tmp_path / signal.media.path),
                            signal.media.alt,
                            signal.media.asset_type,
                            signal.media.caption,
                        ),
                    }
                )
                for signal in report.finance_info
            ),
        }
    )

    validate_daily_brief_v2(patched, require_media_paths=True)
