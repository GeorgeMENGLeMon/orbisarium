from __future__ import annotations

import html
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.intelligence.target_radar import build_target_radar_daily_snapshot
from getinfo.harness.adapters.cpa import CpaDriver
from getinfo.harness.adapters.deepseek import DeepSeekDriver
from getinfo.harness.adapters.siliconflow import SiliconFlowDriver
from getinfo.harness.capabilities import ModelRequest
from getinfo.harness.traces import ProviderHealthReceiptStore


_READY_PROVIDER_STATES = frozenset({"completed", "pass", "ready", "verified"})


def assess_target_radar_provider_status(
    *,
    probe: bool = False,
) -> dict[str, Any]:
    """Check research providers with a content-free structured probe when requested."""

    env = dict(os.environ)
    health_path = env.get("GETINFO_MODEL_HEALTH_FILE")
    health_store = ProviderHealthReceiptStore(health_path) if health_path else None
    drivers = {
        "cpa": CpaDriver(
            model=env.get("GETINFO_CPA_MODEL") or "gpt-5.6-sol",
            reasoning_tier="xhigh",
            reasoning_effort="xhigh",
            env=env,
            health_store=health_store,
        ),
        "deepseek": DeepSeekDriver(
            model=env.get("GETINFO_DEEPSEEK_MODEL")
            or env.get("DEEPSEEK_MODEL")
            or "deepseek-v4-pro",
            reasoning_tier="high",
            reasoning_effort="high",
            env=env,
            health_store=health_store,
        ),
        "siliconflow": SiliconFlowDriver(
            model=env.get("GETINFO_SILICONFLOW_MODEL")
            or env.get("SILICONFLOW_MODEL")
            or "deepseek-ai/DeepSeek-R1",
            reasoning_tier="high",
            env=env,
            health_store=health_store,
        ),
    }
    status: dict[str, Any] = {}
    schema = {
        "type": "object",
        "properties": {"status": {"const": "ok"}},
        "required": ["status"],
        "additionalProperties": False,
    }
    for provider_id, driver in drivers.items():
        health = driver.healthcheck()
        item: dict[str, Any] = {
            "status": health.status,
            "model": health.model,
            "checkedAt": health.checked_at,
            "reason": health.error_type or "",
            "probeExecuted": False,
        }
        if probe and health.status != "unavailable":
            response = driver.generate_json(
                ModelRequest(
                    request_id=f"target-radar-{provider_id}-readiness",
                    agent_id="target_radar_provider_probe",
                    prompt='Return exactly {"status":"ok"} as JSON. Do not use tools.',
                    output_schema=schema,
                    timeout_seconds=float(
                        env.get("GETINFO_TARGET_RADAR_PROVIDER_TIMEOUT", "45")
                    ),
                    no_content_log=True,
                    metadata={"content_scope": "no_private_content"},
                )
            )
            driver.record_health(response)
            item.update(
                {
                    "status": (
                        "verified"
                        if response.status == "completed"
                        and response.output == {"status": "ok"}
                        else "unavailable"
                    ),
                    "reason": response.error_type or "",
                    "probeExecuted": True,
                }
            )
        status[provider_id] = item
    status["privacy"] = {
        "privateEvidenceSentToDeepSeek": False,
        "probeContainsPrivateEvidence": False,
    }
    return status


def _provider_ready(provider: dict[str, Any]) -> bool:
    return str(provider.get("status") or "").strip().lower() in _READY_PROVIDER_STATES


def _provider_summary(provider_status: dict[str, Any]) -> tuple[str, str]:
    cpa = provider_status.get("cpa") if isinstance(provider_status.get("cpa"), dict) else {}
    deepseek = (
        provider_status.get("deepseek")
        if isinstance(provider_status.get("deepseek"), dict)
        else {}
    )
    siliconflow = (
        provider_status.get("siliconflow")
        if isinstance(provider_status.get("siliconflow"), dict)
        else {}
    )
    review = (
        provider_status.get("review")
        if isinstance(provider_status.get("review"), dict)
        else next(
            (item for item in (deepseek, siliconflow) if _provider_ready(item)),
            deepseek or siliconflow,
        )
    )
    review_provider = str(review.get("provider") or "external review")
    review_label = {
        "deepseek": "DeepSeek",
        "siliconflow": "SiliconFlow",
        "dynamic": "Independent review",
    }.get(review_provider, review_provider)
    if _provider_ready(cpa) and _provider_ready(review):
        return "complete", f"GPT-5.6 Sol synthesis and {review_label} public-evidence review completed."
    if _provider_ready(cpa) and not _provider_ready(review):
        return "degraded", "尚未配置可用的独立复核服务；主分析内容仍由 GPT-5.6 Sol 完成。"
    if not _provider_ready(cpa) and _provider_ready(review):
        return "degraded", "GPT-5.6 Sol 主分析服务当前不可用；仅保留独立复核结果。"
    return "degraded", "主分析与独立复核服务当前均不可用。"


def _analysis_maps(
    analysis: dict[str, Any] | None,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    payload = analysis or {}
    primary = payload.get("primary") if isinstance(payload.get("primary"), dict) else {}
    review = payload.get("review") if isinstance(payload.get("review"), dict) else {}
    primary_items = primary.get("items") if isinstance(primary.get("items"), list) else []
    review_items = review.get("itemReviews") if isinstance(review.get("itemReviews"), list) else []
    return (
        {
            str(item.get("eventId")): item
            for item in primary_items
            if isinstance(item, dict) and item.get("eventId")
        },
        {
            str(item.get("eventId")): item
            for item in review_items
            if isinstance(item, dict) and item.get("eventId")
        },
    )


def _markdown(
    snapshot: dict[str, Any],
    analysis_status: str,
    analysis_note: str,
    analysis: dict[str, Any] | None,
) -> str:
    primary_by_event, review_by_event = _analysis_maps(analysis)
    lines = [
        f"# Target Radar Daily - {snapshot['date']}",
        "",
        f"- Timezone: `{snapshot['timezone']}`",
        f"- Targets: `{snapshot['targetCount']}`",
        f"- Published today: `{snapshot['todayPublishedActivityCount']}`",
        f"- Recent carryover candidates: `{snapshot['recentCarryoverActivityCount']}`",
        f"- Undated source observations excluded from brief: `{snapshot['sourceObservationCount']}`",
        f"- Qualified dated signals: `{snapshot['qualifiedActivityCount']}`",
        f"- Selected: `{snapshot['selectedActivityCount']}`",
        f"- Retained outside brief: `{snapshot['retainedOutsideBriefCount']}`",
        f"- Analysis status: `{analysis_status}` - {analysis_note}",
        "",
    ]
    if snapshot["status"] != "pass":
        lines.extend(
            [
                "> 本次抓取中带可靠发布日期的高价值动态不足 15 条。系统没有用官网首页或无日期缓存填充日报。",
                "",
            ]
        )
    for index, item in enumerate(snapshot["selectedActivity"], start=1):
        timestamp_label = "发布时间" if item["timestampBasis"] == "published_at" else "抓取时间"
        timestamp = item["publishedAt"] or item["observedAt"]
        recency_label = "今日发布" if item.get("recencyClass") == "today" else "近期补充"
        lines.extend(
            [
                f"## {index}. [{item['targetName']}]({item['targetUrl']}) - {item['title']}",
                "",
                f"- 范围: `{recency_label}`",
                f"- {timestamp_label}: `{timestamp}`",
                f"- 归属: `{item['scope']}` / `{item['role']}` / `{item['targetBucket']}`",
                f"- [打开原始来源]({item['url']})",
                "",
            ]
        )
        if item.get("personalizedFollowingSeed"):
            lines[-1:-1] = ["- 个性化来源: `你的公开 Following`"]
        insight = primary_by_event.get(str(item["id"]), {})
        if insight:
            translated_fact = str(insight.get("factSummaryZh") or "").strip()
            translated_significance = str(insight.get("significanceZh") or "").strip()
            evidence_boundary = str(insight.get("evidenceBoundary") or "").strip()
            translated_boundary = str(insight.get("evidenceBoundaryZh") or "").strip()
            lines.extend(
                [
                    f"**事实整合：** {insight.get('factSummary') or ''}",
                    "",
                    f"**为什么重要：** {insight.get('significance') or ''}",
                    "",
                ]
            )
            if evidence_boundary:
                lines.extend(
                    [
                        f"**证据边界：** {evidence_boundary}",
                        "",
                    ]
                )
            if translated_fact and translated_significance:
                lines.extend(
                    [
                        f"**中文译读：** {translated_fact}",
                        "",
                        f"**中文判断：** {translated_significance}",
                        "",
                    ]
                )
                if translated_boundary:
                    lines.extend(
                        [
                            f"**中文证据边界：** {translated_boundary}",
                            "",
                        ]
                    )
        review = review_by_event.get(str(item["id"]), {})
        if review and str(review.get("status") or "") not in {"", "supported"}:
            lines.extend(
                [
                    f"**独立复核：** `{review.get('status')}` {review.get('notes') or ''}",
                    "",
                ]
            )
    return "\n".join(lines).rstrip() + "\n"


def _html(
    snapshot: dict[str, Any],
    analysis_status: str,
    analysis_note: str,
    analysis: dict[str, Any] | None,
) -> str:
    primary_by_event, review_by_event = _analysis_maps(analysis)
    cards = []
    for index, item in enumerate(snapshot["selectedActivity"], start=1):
        timestamp_label = "发布时间" if item["timestampBasis"] == "published_at" else "抓取时间"
        timestamp = item["publishedAt"] or item["observedAt"]
        recency_label = "今日发布" if item.get("recencyClass") == "today" else "近期补充"
        insight = primary_by_event.get(str(item["id"]), {})
        review = review_by_event.get(str(item["id"]), {})
        personalized_copy = (
            '<span class="personalized">你的公开 Following</span>'
            if item.get("personalizedFollowingSeed")
            else ""
        )
        analysis_copy = ""
        if insight:
            source_fact = str(insight.get("factSummary") or "")
            source_significance = str(insight.get("significance") or "")
            translated_fact = str(insight.get("factSummaryZh") or "").strip()
            translated_significance = str(insight.get("significanceZh") or "").strip()
            evidence_boundary = str(insight.get("evidenceBoundary") or "").strip()
            translated_boundary = str(insight.get("evidenceBoundaryZh") or "").strip()
            translation_available = bool(translated_fact and translated_significance)
            toggle_state = (
                'data-translation-state="source" aria-label="显示中文术语保留版" '
                'title="显示中文术语保留版"'
                if translation_available
                else 'disabled data-translation-state="source" aria-label="中文译文不可用" '
                'title="中文译文不可用"'
            )
            translation_toggle = (
                '<button class="translation-toggle" type="button" aria-pressed="false" '
                f'{toggle_state}>'
                '<span class="translation-toggle-label">EN</span>'
                '<span class="translation-toggle-label">中</span>'
                '</button>'
            )
            translated_copy = ""
            source_boundary = (
                '<details class="evidence-boundary"><summary>Evidence boundary</summary>'
                f'<p>{html.escape(evidence_boundary)}</p></details>'
                if evidence_boundary
                else ""
            )
            if translation_available:
                bilingual_boundary = (
                    '<details class="evidence-boundary"><summary>证据边界</summary>'
                    f'<p>{html.escape(translated_boundary)}</p></details>'
                    if translated_boundary
                    else ""
                )
                translated_copy = (
                    '<div class="analysis-language" data-language="bilingual" hidden>'
                    f'<p><b>事实整合</b>{html.escape(translated_fact)}</p>'
                    f'<p><b>为什么重要</b>{html.escape(translated_significance)}</p>'
                    f'{bilingual_boundary}'
                    '</div>'
                )
            analysis_copy = "".join(
                [
                    '<div class="analysis-copy">',
                    translation_toggle,
                    '<div class="analysis-language" data-language="source">',
                    f'<p><b>事实整合</b>{html.escape(source_fact)}</p>',
                    f'<p><b>为什么重要</b>{html.escape(source_significance)}</p>',
                    source_boundary,
                    '</div>',
                    translated_copy,
                    '</div>',
                ]
            )
        review_copy = ""
        if review and str(review.get("status") or "") not in {"", "supported"}:
            review_copy = (
                '<p class="review-note"><b>独立复核</b>'
                f'{html.escape(str(review.get("status") or ""))}: '
                f'{html.escape(str(review.get("notes") or ""))}</p>'
            )
        cards.append(
            "".join(
                [
                    '<article class="signal">',
                    f'<div class="signal-index">{index:02d}</div>',
                    '<div class="signal-body">',
                    f'<a class="target" href="{html.escape(item["targetUrl"], quote=True)}">{html.escape(item["targetName"])}</a>',
                    f'<h2>{html.escape(item["title"])}</h2>',
                    '<div class="meta">',
                    f'<span class="recency {html.escape(str(item.get("recencyClass") or "recent"))}">{recency_label}</span>',
                    f'<span>{html.escape(timestamp_label)} {html.escape(timestamp)}</span>',
                    f'<span>{html.escape(item["targetBucket"])}</span>',
                    f'<span>{html.escape(item["scope"])}</span>',
                    personalized_copy,
                    '</div>',
                    analysis_copy,
                    review_copy,
                    f'<a class="source" href="{html.escape(item["url"], quote=True)}" target="_blank" rel="noreferrer">原始来源 ↗</a>',
                    '</div></article>',
                ]
            )
        )
    insufficient = ""
    if snapshot["status"] != "pass":
        insufficient = (
            '<p class="warning">本次抓取中带可靠发布日期的高价值动态不足 15 条。'
            '系统没有用官网首页或无日期缓存填充日报。</p>'
        )
    primary_payload = (
        analysis.get("primary")
        if isinstance(analysis, dict) and isinstance(analysis.get("primary"), dict)
        else {}
    )
    primary_ai = (
        primary_payload.get("_ai")
        if isinstance(primary_payload.get("_ai"), dict)
        else {}
    )
    primary_completed = str(primary_ai.get("status") or "") == "pass"
    if analysis_status == "complete":
        analysis_label = "分析完整"
    elif primary_completed:
        analysis_label = "主分析完成 · 独立复核待补"
    else:
        analysis_label = "分析降级"
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <link rel="icon" href="data:,">
  <title>Target Radar Daily - {html.escape(snapshot['date'])}</title>
  <style>
    :root {{ color-scheme: light; --ink:#171918; --muted:#626966; --line:#d8dcda; --accent:#0866d9; --paper:#f7f8f6; --control-track:#e7ebe8; --control-track-hover:#dde4e0; --control-thumb:#fff; }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; background:var(--paper); color:var(--ink); font-family:Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; letter-spacing:0; }}
    header {{ border-bottom:1px solid var(--line); padding:22px clamp(20px,5vw,72px); display:flex; justify-content:space-between; gap:24px; align-items:end; }}
    header strong {{ font-size:20px; }}
    header span {{ color:var(--muted); font-size:13px; }}
    main {{ width:min(980px,calc(100% - 40px)); margin:44px auto 80px; }}
    h1 {{ font-family:Georgia,"Times New Roman",serif; font-size:clamp(38px,6vw,72px); font-weight:500; line-height:1.02; margin:0 0 26px; overflow-wrap:anywhere; }}
    .summary {{ display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); border-block:1px solid var(--line); margin-bottom:26px; }}
    .metric {{ padding:16px 14px; border-right:1px solid var(--line); }}
    .metric:last-child {{ border-right:0; }}
    .metric b {{ display:block; font-size:26px; }}
    .metric span {{ color:var(--muted); font-size:12px; }}
    .analysis,.warning {{ padding:13px 16px; border-left:3px solid {'#16833b' if analysis_status == 'complete' else '#c67b00'}; background:#fff; color:var(--muted); }}
    .analysis b {{ color:var(--ink); margin-right:8px; }}
    .warning {{ border-left-color:#b42318; color:#7a271a; }}
    .signals {{ margin-top:34px; }}
    .signal {{ display:grid; grid-template-columns:56px minmax(0,1fr); gap:14px; border-top:1px solid var(--line); padding:26px 0; }}
    .signal-body {{ min-width:0; }}
    .signal-index {{ color:var(--accent); font:600 13px/1.4 ui-monospace,SFMono-Regular,monospace; }}
    .target {{ color:var(--accent); font-weight:650; text-decoration:none; }}
    h2 {{ font-family:Georgia,"Times New Roman",serif; font-size:clamp(22px,3vw,34px); font-weight:500; line-height:1.25; margin:7px 0 14px; overflow-wrap:anywhere; }}
    .meta {{ display:flex; flex-wrap:wrap; gap:7px 16px; color:var(--muted); font-size:12px; }}
    .recency {{ color:var(--ink); font-weight:650; }}
    .recency.today {{ color:#16833b; }}
    .personalized {{ color:#0c5f91; background:#eaf5fb; border:1px solid #bdddeb; border-radius:3px; padding:1px 6px; }}
    .analysis-copy {{ position:relative; margin-top:16px; padding:0 72px 0 14px; border-left:2px solid var(--line); }}
    .analysis-copy p {{ margin:8px 0; line-height:1.65; }}
    .analysis-copy b,.review-note b {{ display:block; color:var(--muted); font-size:11px; text-transform:uppercase; margin-bottom:3px; }}
    .evidence-boundary {{ margin:10px 0 0; color:var(--muted); font-size:12px; }}
    .evidence-boundary summary {{ width:max-content; max-width:100%; cursor:pointer; color:var(--muted); text-underline-offset:3px; }}
    .evidence-boundary p {{ margin:7px 0 0; line-height:1.55; }}
    .analysis-language[hidden] {{ display:none; }}
    .translation-toggle {{ position:absolute; top:0; right:0; width:58px; height:28px; display:grid; grid-template-columns:repeat(2,1fr); align-items:center; isolation:isolate; padding:2px; border:0; border-radius:6px; background:var(--control-track); color:var(--muted); font:650 10px/1 Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; cursor:pointer; transition:background-color 160ms ease,color 160ms ease; }}
    .translation-toggle::after {{ content:""; position:absolute; top:7px; bottom:7px; left:50%; width:1px; background:var(--line); z-index:0; }}
    .translation-toggle::before {{ content:""; position:absolute; top:2px; left:2px; width:27px; height:24px; border-radius:4px; background:var(--control-thumb); box-shadow:0 1px 2px rgba(23,25,24,.12); z-index:1; transform:translateX(0); transition:transform 160ms ease,background-color 160ms ease; }}
    .translation-toggle-label {{ position:relative; z-index:2; transition:color 160ms ease; }}
    .translation-toggle[aria-pressed="false"] .translation-toggle-label:first-child {{ color:var(--ink); }}
    .translation-toggle[aria-pressed="true"]::before {{ transform:translateX(27px); background:var(--accent); }}
    .translation-toggle[aria-pressed="true"] .translation-toggle-label:last-child {{ color:#fff; }}
    .translation-toggle:not(:disabled):hover {{ background:var(--control-track-hover); }}
    .translation-toggle:disabled {{ cursor:not-allowed; opacity:.52; }}
    .translation-toggle:focus-visible {{ outline:2px solid var(--accent); outline-offset:2px; }}
    .review-note {{ color:#7a271a; }}
    .source {{ display:inline-block; margin-top:16px; color:var(--ink); text-underline-offset:4px; overflow-wrap:anywhere; }}
    @media (max-width:640px) {{ header {{ align-items:start; flex-direction:column; }} main {{ width:min(100% - 28px,980px); margin-top:28px; }} .summary {{ grid-template-columns:repeat(2,1fr); }} .metric:nth-child(2) {{ border-right:0; }} .metric:nth-child(-n+2) {{ border-bottom:1px solid var(--line); }} .signal {{ grid-template-columns:38px minmax(0,1fr); }} .analysis-copy {{ padding:36px 0 0 14px; }} }}
    @media (prefers-reduced-motion:reduce) {{ .translation-toggle,.translation-toggle::before,.translation-toggle-label {{ transition:none; }} }}
  </style>
</head>
<body>
  <header><strong>GetInformation / Target Radar</strong><span>{html.escape(snapshot['date'])} · Asia/Shanghai</span></header>
  <main>
    <h1>今日与近期人物 / Lab 动态</h1>
    <section class="summary" aria-label="今日概览">
      <div class="metric"><b>{snapshot['todayPublishedActivityCount']}</b><span>今日发布</span></div>
      <div class="metric"><b>{snapshot['recentCarryoverActivityCount']}</b><span>近期候选</span></div>
      <div class="metric"><b>{snapshot['selectedActivityCount']}</b><span>日报精选</span></div>
      <div class="metric"><b>{snapshot['retainedOutsideBriefCount']}</b><span>留在档案</span></div>
    </section>
    <p class="analysis"><b>{analysis_label}</b>{html.escape(analysis_note)}</p>
    {insufficient}
    <section class="signals">{''.join(cards)}</section>
  </main>
  <script>
    document.addEventListener("click", (event) => {{
      const button = event.target.closest(".translation-toggle");
      if (!button || button.disabled) return;
      const block = button.closest(".analysis-copy");
      const source = block.querySelector('[data-language="source"]');
      const bilingual = block.querySelector('[data-language="bilingual"]');
      const showBilingual = button.getAttribute("aria-pressed") !== "true";
      source.hidden = showBilingual;
      bilingual.hidden = !showBilingual;
      button.setAttribute("aria-pressed", String(showBilingual));
      button.dataset.translationState = showBilingual ? "bilingual" : "source";
      button.setAttribute("aria-label", showBilingual ? "显示英文原文" : "显示中文术语保留版");
      button.setAttribute("title", showBilingual ? "显示英文原文" : "显示中文术语保留版");
    }});
  </script>
</body>
</html>
"""


def build_target_radar_daily_report(
    connection: sqlite3.Connection,
    *,
    artifact_dir: str | Path,
    now: str | None = None,
    provider_status: dict[str, Any] | None = None,
    analysis: dict[str, Any] | None = None,
    selection_limit: int = 20,
    selection_minimum: int = 15,
) -> dict[str, Any]:
    output_dir = Path(artifact_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    snapshot = build_target_radar_daily_snapshot(
        connection,
        now=now,
        selection_limit=selection_limit,
        selection_minimum=selection_minimum,
    )
    analysis_providers = (
        analysis.get("providerStatus")
        if isinstance(analysis, dict) and isinstance(analysis.get("providerStatus"), dict)
        else None
    )
    providers = provider_status or analysis_providers or {
        "cpa": {"status": "unavailable", "reason": "not_probed"},
        "deepseek": {"status": "unavailable", "reason": "not_probed"},
        "siliconflow": {"status": "unavailable", "reason": "not_probed"},
    }
    analysis_status, analysis_note = _provider_summary(providers)
    if isinstance(analysis, dict) and analysis.get("analysisStatus"):
        analysis_status = str(analysis["analysisStatus"])
        primary = analysis.get("primary") if isinstance(analysis.get("primary"), dict) else {}
        primary_ai = primary.get("_ai") if isinstance(primary.get("_ai"), dict) else {}
        review = analysis.get("review") if isinstance(analysis.get("review"), dict) else {}
        review_ai = review.get("_ai") if isinstance(review.get("_ai"), dict) else {}
        if (
            str(primary_ai.get("status") or "") == "pass"
            and str(review_ai.get("status") or "") != "pass"
        ):
            analysis_note = "尚未配置可用的独立复核服务；主分析内容仍由 GPT-5.6 Sol 完成。"
    payload = {
        **snapshot,
        "analysisStatus": analysis_status,
        "analysisNote": analysis_note,
        "providerStatus": providers,
        "privateEvidenceSentToDeepSeek": False,
        "analysis": analysis or {},
    }
    json_path = output_dir / "target-radar-daily.json"
    markdown_path = output_dir / "target-radar-daily.md"
    html_path = output_dir / "target-radar-daily.html"
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    markdown_path.write_text(
        _markdown(snapshot, analysis_status, analysis_note, analysis),
        encoding="utf-8",
    )
    html_path.write_text(
        _html(snapshot, analysis_status, analysis_note, analysis),
        encoding="utf-8",
    )
    return {
        **payload,
        "jsonPath": str(json_path),
        "markdownPath": str(markdown_path),
        "htmlPath": str(html_path),
    }
