#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from getinfo.collectors.official_sources import collect_official_plan
from getinfo.ranking.candidate_queue import candidate_fingerprint, upsert_candidate
from getinfo.ranking.ranker import score_candidates
from getinfo.reporting.render import (
    AnalysisCard,
    DailyBriefV2,
    FinanceDashboard,
    FinanceSignal,
    MediaAssetRef,
    render_daily_brief_v2_html,
    render_daily_brief_v2_markdown,
)
from getinfo.runtime.context import RuntimeContext
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.storage.sync_registry import sync_people, sync_sources
from getinfo.utils import append_jsonl, load_data, utc_now, write_json


ROOT = Path(__file__).resolve().parents[1]

DEFAULT_SEED = ROOT / "artifacts/seeds/2026-06-01/deep-research-sim.json"
DEFAULT_OFFICIAL_PLAN = ROOT / "config/deep-research-official-plan.yaml"
DEFAULT_IMAGE = ROOT / "artifacts/reports/2026-05-23/summary-image.png"
FALLBACK_MEDIA = {
    "res_glasswing_update": ROOT
    / "artifacts/assets/2026-05-23/media-test/anthropic-com-research-glasswing-initial-update-e8c6983c21462273.jpg",
    "res_gemini_for_science": ROOT
    / "artifacts/assets/2026-05-23/media-test/deepmind-google-blog-co-scientist-a-multi-agent-ai-partner-to-accelerate-research-679177b3634d4e4f.webp",
    "ai_html_artifact_discourse": ROOT
    / "artifacts/assets/2026-05-23/media-test/x-trq212-2052809885763747935.png",
}

ORG_ENTITIES = {
    "org_openai": {"name": "OpenAI", "url": "https://openai.com/"},
    "org_anthropic": {"name": "Anthropic", "url": "https://www.anthropic.com/"},
    "org_google_deepmind": {"name": "Google DeepMind / Google AI", "url": "https://deepmind.google/"},
    "org_github": {"name": "GitHub", "url": "https://github.com/"},
    "org_cloudflare": {"name": "Cloudflare", "url": "https://cloudflare.com/"},
    "org_nvidia": {"name": "NVIDIA", "url": "https://nvidia.com/"},
}

TOPIC_ENTITIES = {
    "topic_ai_for_science": "AI for Science",
    "topic_research_workflow": "Research Workflow",
    "topic_formal_reasoning": "Formal Reasoning",
    "topic_agent_runtime": "Agent Runtime",
    "topic_safety_runtime": "Safety Runtime",
    "topic_human_loop_artifacts": "Human-in-the-loop Artifacts",
    "topic_hosted_execution": "Hosted Execution",
    "topic_developer_platforms": "Developer Platforms",
    "topic_ai_capital": "AI Capital",
    "topic_ai_infra": "AI Infrastructure",
    "topic_learning_path": "Learning Path",
    "topic_lab_survey": "Lab Survey",
}

TOPIC_RELATIONS = [
    ("topic_ai_capital", "topic_agent_runtime", "finances"),
    ("topic_ai_capital", "topic_ai_infra", "finances"),
    ("topic_ai_infra", "topic_hosted_execution", "enables"),
    ("topic_hosted_execution", "topic_agent_runtime", "implements"),
    ("topic_human_loop_artifacts", "topic_agent_runtime", "governs"),
    ("topic_research_workflow", "topic_ai_for_science", "organizes"),
    ("topic_formal_reasoning", "topic_ai_for_science", "strengthens"),
    ("topic_learning_path", "topic_ai_infra", "supports"),
    ("topic_lab_survey", "topic_learning_path", "supplies"),
]

TOPIC_SIGNAL_LINE = {
    "topic_agent_runtime": "长时运行 agent 正从本地助手转向可托管、可恢复、可远程操作的执行层",
    "topic_ai_for_science": "AI for Science 正从“会回答问题”转向“能提出可验证的研究产出”",
    "topic_ai_capital": "资本与基础设施正在决定哪些 frontier 路线能真正部署成长期系统",
    "topic_ai_infra": "推理、显存与部署链正在从背景约束前移成一线主题",
    "topic_human_loop_artifacts": "artifact 与交互界面正在把人重新放回 agent 工作流的监督环",
    "topic_hosted_execution": "hosted execution 正在把 agent 从工具变成持续在线的操作层",
    "topic_research_workflow": "研究工作流本身正在变成模型与人协作的新界面",
    "topic_developer_platforms": "开发平台正在把 model、tooling、policy 和 runtime 打成整栈",
}

TOPIC_WHY = {
    "topic_ai_for_science": "这说明 frontier labs 正在把 AI 从“回答问题”推进到“参与研究流程”。",
    "topic_research_workflow": "这让系统目标从新闻汇总转向问题驱动的研究组织与证据整合。",
    "topic_formal_reasoning": "这代表模型能力开始进入需要严密验证、可累积引用的知识生产环节。",
    "topic_agent_runtime": "这说明 agent 正在从 IDE 助手演化成可持续执行、可恢复、可治理的运行层。",
    "topic_safety_runtime": "这提示真正重要的不只是更强模型，而是更强系统如何被限制、观察和协同。",
    "topic_human_loop_artifacts": "这说明输出层不该只是文本，而应是能帮助人理解、选择和继续操作的 artifact。",
    "topic_hosted_execution": "这说明未来的智能系统会越来越依赖远端托管、策略控制和持久执行。",
    "topic_developer_platforms": "这意味着模型选择已经不够，整条开发与执行栈正在成为竞争点。",
    "topic_ai_capital": "这说明资本与组织能力正直接影响技术扩散与部署速度。",
    "topic_ai_infra": "这说明没有推理与部署基础设施，前面的智能层很难稳定落地。",
    "topic_learning_path": "这说明信息系统必须把高价值信号继续转成可执行的学习路径。",
    "topic_lab_survey": "这说明实验室、导师和机构网络应进入长期调查与跟踪层。",
}

TOPIC_CONTEXT = {
    "topic_ai_for_science": "建议把它放回过去 1-5 个月的研究协作时间线上看，而不是只当作单条发布。",
    "topic_research_workflow": "它和 artifact、proof、literature synthesis、实验验证这些环节通常是联动出现的。",
    "topic_formal_reasoning": "这类信号需要和 benchmark、proof workflow、外部采纳情况一起看。",
    "topic_agent_runtime": "它通常会与权限、resume、remote use、session memory 和 hosted execution 一起演进。",
    "topic_safety_runtime": "它往往连接部署策略、风险边界、operator loop 与 tool gating。",
    "topic_human_loop_artifacts": "它通常和 HTML/可视化/可回灌交互界面一起出现，而不是独立成立。",
    "topic_hosted_execution": "这类更新通常反映平台对多租户治理、日志、API 和恢复机制的重视。",
    "topic_developer_platforms": "它通常要结合模型路由、策略控制、API、IDE 与浏览器工具一起看。",
    "topic_ai_capital": "这类信息更适合放在资本-平台-部署三位一体的结构里理解。",
    "topic_ai_infra": "它往往和硬件、推理成本、显存、带宽以及企业采购节奏相关。",
    "topic_learning_path": "它更适合作为后续 weekly learning path 的种子，而不只是当天阅读材料。",
    "topic_lab_survey": "它适合进一步扩展成机构、导师、项目和论文网络，而不是停在单条文章。",
}

TOPIC_NEXT = {
    "topic_ai_for_science": "继续补采相关论文、后续实验与外部研究者对其实际采用情况。",
    "topic_research_workflow": "继续跟踪同主题下的 artifact、code、proof、tooling 和 validation 线索。",
    "topic_formal_reasoning": "继续跟踪更正式的 benchmark、proof submission 与外部数学界反馈。",
    "topic_agent_runtime": "继续跟踪 resume、goal persistence、remote use、tool permissions 和 operator surfaces。",
    "topic_safety_runtime": "继续跟踪权限边界、managed execution、human review 与 failure handling 机制。",
    "topic_human_loop_artifacts": "继续跟踪可视化 artifact、HTML explainers、UI prototyping 与 copy-back workflow。",
    "topic_hosted_execution": "继续看 API、日志、政策、队列、工作流和多设备 handoff 的后续能力。",
    "topic_developer_platforms": "继续看 model routing、policy、usage metrics 与 tool hosting 的演进。",
    "topic_ai_capital": "继续看资金如何转化为部署、产品化、算力扩张和生态合作。",
    "topic_ai_infra": "继续跟踪推理框架、显卡/服务器布局与 infra software 栈的协同变化。",
    "topic_learning_path": "继续把它链接到课程、实验、源码与机构网络，避免只看消息不沉淀。",
    "topic_lab_survey": "继续把相关实验室、老师、论文和开放项目结构化进图谱。",
}


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def _artifact_id(kind: str, *parts: object) -> str:
    return f"{kind}_{_digest(*parts)}"


def _raw_event_id(item_id: str) -> str:
    return f"raw_{_digest(item_id)}"


def _normalized_event_id(item_id: str) -> str:
    return f"norm_{_digest(item_id)}"


def _now() -> str:
    return utc_now()


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _ensure_entity(
    conn: sqlite3.Connection,
    *,
    entity_id: str,
    entity_type: str,
    display_name: str,
    canonical_url: str | None,
    status: str = "probation",
    priority: str | None = None,
    trust_score: float | None = None,
    raw: dict[str, Any] | None = None,
) -> None:
    now = _now()
    conn.execute(
        """
        INSERT INTO entities
          (id, entity_type, display_name, canonical_url, status, priority, trust_score,
           raw_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          display_name=excluded.display_name,
          canonical_url=excluded.canonical_url,
          status=excluded.status,
          priority=excluded.priority,
          trust_score=excluded.trust_score,
          raw_json=excluded.raw_json,
          updated_at=excluded.updated_at
        """,
        (
            entity_id,
            entity_type,
            display_name,
            canonical_url,
            status,
            priority,
            trust_score,
            _json(raw or {"name": display_name}),
            now,
            now,
        ),
    )


def _ensure_edge(
    conn: sqlite3.Connection,
    *,
    from_entity_id: str,
    to_entity_id: str,
    edge_type: str,
    evidence_url: str | None = None,
    evidence_event_id: str | None = None,
    confidence: float = 0.85,
    raw: dict[str, Any] | None = None,
) -> str:
    edge_id = f"edge_{_digest(from_entity_id, to_entity_id, edge_type)}"
    now = _now()
    conn.execute(
        """
        INSERT INTO entity_edges
          (id, from_entity_id, to_entity_id, edge_type, confidence, evidence_url,
           evidence_event_id, raw_json, first_seen_at, last_seen_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(from_entity_id, to_entity_id, edge_type) DO UPDATE SET
          confidence=excluded.confidence,
          evidence_url=excluded.evidence_url,
          evidence_event_id=excluded.evidence_event_id,
          raw_json=excluded.raw_json,
          last_seen_at=excluded.last_seen_at
        """,
        (
            edge_id,
            from_entity_id,
            to_entity_id,
            edge_type,
            confidence,
            evidence_url,
            evidence_event_id,
            _json(raw or {"edge_type": edge_type}),
            now,
            now,
        ),
    )
    return edge_id


def _link_event_entity(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    entity_id: str,
    role: str,
    confidence: float = 0.95,
    evidence: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO event_entities (event_id, entity_id, role, confidence, evidence)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(event_id, entity_id, role) DO UPDATE SET
          confidence=excluded.confidence,
          evidence=excluded.evidence
        """,
        (event_id, entity_id, role, confidence, evidence),
    )


class _OgImageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.og_image: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "meta":
            return
        mapping = {key.lower(): (value or "") for key, value in attrs}
        if mapping.get("property") == "og:image" and mapping.get("content"):
            self.og_image = mapping["content"]


def _download_og_image(page_url: str, item_id: str, out_dir: Path) -> Path | None:
    try:
        req = Request(page_url, headers={"User-Agent": "Mozilla/5.0"})
        html = urlopen(req, timeout=20).read().decode("utf-8", "ignore")
        parser = _OgImageParser()
        parser.feed(html)
        if not parser.og_image:
            return None
        image_url = parser.og_image
        suffix = Path(urlparse(image_url).path).suffix or ".jpg"
        target = out_dir / f"{item_id}-og{suffix}"
        target.parent.mkdir(parents=True, exist_ok=True)
        req = Request(image_url, headers={"User-Agent": "Mozilla/5.0"})
        data = urlopen(req, timeout=20).read()
        target.write_bytes(data)
        return target
    except Exception:
        return None


def _prepare_media(item_id: str, source_url: str, asset_dir: Path) -> MediaAssetRef:
    return _prepare_media_with_existing(item_id, source_url, asset_dir)


def _prepare_media_with_existing(
    item_id: str,
    source_url: str,
    asset_dir: Path,
    *,
    preferred_path: str | None = None,
    caption: str | None = None,
) -> MediaAssetRef:
    if preferred_path:
        preferred = Path(preferred_path)
        if preferred.exists():
            return MediaAssetRef(
                path=str(preferred),
                alt=item_id,
                asset_type="evidence_asset",
                caption=caption or "Collected official evidence asset",
            )
    downloaded = _download_og_image(source_url, item_id, asset_dir)
    if downloaded:
        return MediaAssetRef(
            path=str(downloaded),
            alt=item_id,
            asset_type="evidence_asset",
            caption="Fetched from og:image",
        )
    fallback = FALLBACK_MEDIA.get(item_id)
    if fallback and fallback.exists():
        return MediaAssetRef(
            path=str(fallback),
            alt=item_id,
            asset_type="evidence_asset",
            caption="Fallback local evidence asset",
        )
    return MediaAssetRef(
        path=str(DEFAULT_IMAGE),
        alt=item_id,
        asset_type="generated_asset",
        caption="Generated summary fallback",
    )


def _priority_to_importance(priority: str) -> str:
    mapping = {"critical": "Critical", "high": "High", "medium": "Medium", "low": "Low"}
    return mapping.get(priority.lower(), "High")


def _topic_label(topic_id: str) -> str:
    return TOPIC_ENTITIES.get(topic_id, topic_id.replace("topic_", "").replace("_", " ").title())


def _org_label(org_id: str) -> str:
    return ORG_ENTITIES.get(org_id, {}).get("name", org_id.replace("org_", "").replace("_", " ").title())


def _trim_excerpt(text: str, limit: int = 220) -> str:
    compact = " ".join((text or "").split())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1].rstrip() + "…"


def _joined_topic_phrases(topic_ids: list[str], table: dict[str, str], *, fallback: str) -> str:
    values = [table[topic_id] for topic_id in topic_ids if topic_id in table]
    if not values:
        return fallback
    return "；".join(dict.fromkeys(values))


def _synthesized_title(record: dict[str, Any]) -> str:
    plan = record["plan"]
    title = record["title"].strip()
    if title.startswith(("http://", "https://")):
        title = title.rstrip("/").split("/")[-1].replace("-", " ").replace("_", " ").strip().title()
    org_name = _org_label(plan["org_ids"][0]) if plan.get("org_ids") else "Official Source"
    short_org = org_name.replace(" / Google AI", "")
    if title.lower().startswith(short_org.lower()):
        return title
    return f"{short_org}：{title}"


def _history_rows(record: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    if record.get("published_at"):
        rows.append(
            {
                "date": str(record["published_at"])[:10],
                "title": record["title"],
                "url": record["source_url"],
            }
        )
    for point in record.get("history", []):
        rows.append(
            {
                "date": str(point.get("published_at") or "unknown")[:10],
                "title": point.get("title") or point.get("url") or "History point",
                "url": point.get("url") or record["source_url"],
            }
        )
    unique: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        key = (row["title"], row["url"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique


def _analysis_item_from_collected(record: dict[str, Any]) -> dict[str, Any]:
    plan = record["plan"]
    topic_ids = list(plan.get("topic_ids", []))
    primary_topic = topic_ids[0] if topic_ids else "topic_research_workflow"
    summary = record.get("summary") or _trim_excerpt(record.get("excerpt", ""), 220)
    return {
        "id": plan["id"],
        "source_id": plan["source_id"],
        "title": _synthesized_title(record),
        "type": plan["card_type"],
        "importance": _priority_to_importance(plan.get("priority", "high")),
        "confidence": "High",
        "source_url": record["source_url"],
        "summary": summary,
        "why_it_matters": TOPIC_WHY.get(
            primary_topic,
            "这条更新值得保留，因为它帮助我们把单点发布放回更长的技术与组织时间线里。",
        ),
        "context": _joined_topic_phrases(
            topic_ids,
            TOPIC_CONTEXT,
            fallback="建议把它放回最近 1-5 个月的相关主题时间线，而不是只看当天发布本身。",
        ),
        "what_to_track_next": _joined_topic_phrases(
            topic_ids,
            TOPIC_NEXT,
            fallback="继续补采同主题的后续官方更新、代码、论文和外部采用情况。",
        ),
        "topic_ids": topic_ids,
        "org_ids": list(plan.get("org_ids", [])),
        "history": _history_rows(record),
        "commentary_source": bool(record.get("commentary_source", False)),
        "media_path": record.get("image_path"),
        "media_caption": "Official cover / preview asset" if record.get("image_path") else "",
    }


def _finance_item_from_collected(record: dict[str, Any]) -> dict[str, Any]:
    plan = record["plan"]
    topic_ids = list(plan.get("topic_ids", []))
    summary = record.get("summary") or _trim_excerpt(record.get("excerpt", ""), 220)
    primary_topic = topic_ids[0] if topic_ids else "topic_ai_capital"
    return {
        "id": plan["id"],
        "source_id": plan["source_id"],
        "title": _synthesized_title(record),
        "market_move": f"官方资本/基础设施信号：{summary}",
        "catalyst": record["title"],
        "analysis": TOPIC_CONTEXT.get(
            primary_topic,
            "这条信息更适合放在资本、部署与组织能力的结构里理解，而不是单看 headline。",
        ),
        "ai_relevance": TOPIC_WHY.get(
            primary_topic,
            "这条资本/基础设施更新会直接影响模型训练、部署能力和长期 execution stack 的稳定性。",
        ),
        "risk": "目前仍缺少价格、持仓与市场交易层交叉验证，因此这里只把它当作结构性资本/部署信号，而非完整市场判断。",
        "what_to_watch": _joined_topic_phrases(
            topic_ids,
            TOPIC_NEXT,
            fallback="继续跟踪后续资本配置、部署进展、企业合作与基础设施扩张信号。",
        ),
        "source_url": record["source_url"],
        "topic_ids": topic_ids,
        "org_ids": list(plan.get("org_ids", [])),
        "media_path": record.get("image_path"),
        "media_caption": "Official cover / preview asset" if record.get("image_path") else "",
    }


def _default_finance_dashboard() -> dict[str, str]:
    pending = "Pending live market collector — official-source mode currently emphasizes capital/infrastructure signals."
    return {
        "us_indices": pending,
        "china_hk": pending,
        "crypto": pending,
        "rates": pending,
        "fx": pending,
        "commodities": pending,
        "semiconductors": "Official infra signal mode: use NVIDIA / server / datacenter announcements until market collector is attached.",
        "ai_related_names": "OpenAI / Anthropic / Google / NVIDIA / GitHub / Cloudflare official capital and platform signals.",
    }


def _one_line_judgment_from_topics(topic_counter: Counter[str]) -> str:
    dominant = {topic for topic, _count in topic_counter.most_common(4)}
    if {"topic_agent_runtime", "topic_ai_for_science", "topic_ai_capital"} <= dominant:
        return (
            "到 2026 年 6 月 1 日这条时间线看，真正的主线已经不是“谁又发了一个模型”，"
            "而是 agent runtime、科研协作与资本/基础设施三条线开始互相咬合，逐步形成一个更完整的 AI 生产系统。"
        )
    if "topic_agent_runtime" in dominant:
        return "从官方源看，主线正在从单点模型更新转向可托管、可恢复、可治理的长期 agent execution stack。"
    if "topic_ai_for_science" in dominant:
        return "从官方源看，AI for Science 已经不只是概念展示，而是在逐步形成研究协作与验证流程。"
    return "从官方源看，这一天最重要的不是单条发布，而是多个主题正在沿同一条系统化演化路径彼此靠拢。"


def _learning_queue_from_topics(topic_counter: Counter[str]) -> list[str]:
    queue: list[str] = []
    for topic_id, _count in topic_counter.most_common(3):
        if topic_id == "topic_agent_runtime":
            queue.append("把 hosted execution / remote runtime / goal persistence 做成一条连续学习路径。")
        elif topic_id == "topic_ai_for_science":
            queue.append("整理 AI for Science 的研究工作流：文献、假设、证明、实验验证与 artifact 输出。")
        elif topic_id == "topic_ai_capital":
            queue.append("补资本、算力与部署之间的关系图，理解 frontier lab 为什么需要长期资金与基础设施。")
        elif topic_id == "topic_human_loop_artifacts":
            queue.append("继续沉淀 HTML / artifact / copy-back workflow，让报告和执行层真正闭环。")
        elif topic_id == "topic_developer_platforms":
            queue.append("追踪 model routing、policy、tool hosting 与 IDE/browser integration 的平台化趋势。")
    return queue or ["继续补采官方源之外的论文、代码、社区和人物图谱，避免只停在发布层。"]


def _watchlist_from_topics(topic_counter: Counter[str]) -> list[str]:
    watchlist = [
        "X / people graph 还没并进这次官方源主链，需要补人物引用、转发、reply 与实验室关系网。",
        "finance dashboard 还缺 live market collector，目前只有官方资本/基础设施信号。",
        "知乎 / 个人收藏 / 私有 feed 仍应作为 prior layer，而不是直接进入 fact layer。",
    ]
    if "topic_ai_for_science" in topic_counter:
        watchlist.append("继续补采近 1-5 个月 AI for Science 的论文、实验复现与外部采用信号。")
    if "topic_agent_runtime" in topic_counter:
        watchlist.append("继续补采 Codex / Claude / Copilot / Cloudflare 的 hosted agent 时间线，形成完整执行层比较。")
    return watchlist


def _seed_from_official_collection(collected: dict[str, Any]) -> dict[str, Any]:
    meta = collected.get("meta", {})
    items = collected.get("items", [])
    research_info: list[dict[str, Any]] = []
    ai_info: list[dict[str, Any]] = []
    finance_info: list[dict[str, Any]] = []
    topic_counter: Counter[str] = Counter()
    for record in items:
        plan = record["plan"]
        topic_counter.update(plan.get("topic_ids", []))
        if plan["section"] == "finance_info":
            finance_info.append(_finance_item_from_collected(record))
        else:
            card = _analysis_item_from_collected(record)
            if plan["section"] == "research_info":
                research_info.append(card)
            else:
                ai_info.append(card)
    top_signals = [
        TOPIC_SIGNAL_LINE[topic_id]
        for topic_id, _count in topic_counter.most_common(5)
        if topic_id in TOPIC_SIGNAL_LINE
    ]
    if len(top_signals) < 3:
        top_signals.extend(
            [
                "官方源显示 frontier labs 正在同时推进研究协作、执行层和资本/基础设施三条线。",
                "单条发布的意义要放回过去数月时间线与跨机构对照里理解。",
                "这套系统下一步需要把人物图谱、社区讨论和市场数据继续接进来。",
            ]
        )
    return {
        "date": meta.get("date", "2026-06-01"),
        "timezone": meta.get("timezone", "UTC"),
        "title": meta.get("title", "AI Deep Research Daily"),
        "one_line_judgment": _one_line_judgment_from_topics(topic_counter),
        "top_signals": top_signals[:5],
        "risk": "这版已经切到官方源 collector 主链，但仍缺少人物图谱、社区讨论与 live market cross-check，因此更适合看结构变化而不是断言全局共识。",
        "recommended_action": "继续把 X / people graph、论文/代码回溯和市场 collector 接上，让官方源判断得到更完整交叉验证。",
        "research_info": research_info,
        "ai_info": ai_info,
        "finance_info": finance_info,
        "personal_feed_signals": [],
        "finance_dashboard": _default_finance_dashboard(),
        "learning_queue": _learning_queue_from_topics(topic_counter),
        "watchlist": _watchlist_from_topics(topic_counter),
    }


def _load_seed_payload(seed_path: Path, artifact_dir: Path) -> tuple[dict[str, Any], str]:
    payload = load_data(seed_path)
    if "research_info" in payload:
        return payload, "manual_deep_research_simulation"
    if "items" in payload:
        collected = collect_official_plan(seed_path, artifact_root=artifact_dir / "official-collector")
        return _seed_from_official_collection(collected), "official_source_collectors"
    raise ValueError(f"Unsupported seed/plan format: {seed_path}")


def _ensure_source_health(conn: sqlite3.Connection, source_id: str, run_id: str) -> None:
    conn.execute(
        """
        INSERT INTO source_health (source_id, success_count, last_status, last_run_id, updated_at)
        VALUES (?, 1, 'pass', ?, ?)
        ON CONFLICT(source_id) DO UPDATE SET
          success_count=source_health.success_count + 1,
          last_status='pass',
          last_run_id=excluded.last_run_id,
          updated_at=excluded.updated_at
        """,
        (source_id, run_id, _now()),
    )


def _ensure_source_stub(conn: sqlite3.Connection, source_id: str, source_url: str) -> None:
    _ensure_source_stub_with_collector(conn, source_id, source_url)


def _ensure_source_stub_with_collector(
    conn: sqlite3.Connection,
    source_id: str,
    source_url: str,
    *,
    collector_name: str = "manual_simulation",
) -> None:
    row = conn.execute("SELECT 1 FROM sources WHERE id = ?", (source_id,)).fetchone()
    if row:
        return
    conn.execute(
        """
        INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
        VALUES (?, ?, 'manual_curated_source', 'web', 'probation', 2, NULL, 'manual_simulation', ?)
        """,
        (
            source_id,
            source_id,
            _json({"id": source_id, "url": source_url, "collector": collector_name}),
        ),
    )


def _insert_event(
    conn: sqlite3.Connection,
    *,
    source_id: str,
    item: dict[str, Any],
    section: str,
    report_date: str,
    collector_name: str = "manual_deep_research_simulation",
) -> str:
    raw_id = _raw_event_id(item["id"])
    norm_id = _normalized_event_id(item["id"])
    provenance = {
        "collector": collector_name,
        "section": section,
        "report_date": report_date,
        "source_url": item["source_url"],
    }
    raw_payload = {
        "id": item["id"],
        "title": item["title"],
        "summary": item.get("summary"),
        "source_url": item["source_url"],
        "history": item.get("history", []),
        "topic_ids": item.get("topic_ids", []),
        "org_ids": item.get("org_ids", []),
        "commentary_source": item.get("commentary_source", False),
    }
    conn.execute(
        """
        INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          source_id=excluded.source_id,
          url=excluded.url,
          title=excluded.title,
          fetched_at=excluded.fetched_at,
          provenance_json=excluded.provenance_json,
          raw_json=excluded.raw_json
        """,
        (
            raw_id,
            source_id,
            item["source_url"],
            item["title"],
            _now(),
            _json(provenance),
            _json(raw_payload),
        ),
    )
    topic_key = "|".join(sorted(item.get("topic_ids", []))) or item["title"]
    normalized = {
        "title": item["title"],
        "summary": item.get("summary"),
        "why_it_matters": item.get("why_it_matters"),
        "context": item.get("context"),
        "what_to_track_next": item.get("what_to_track_next"),
        "section": section,
        "date": report_date,
        "topic_ids": item.get("topic_ids", []),
        "org_ids": item.get("org_ids", []),
        "history": item.get("history", []),
        "commentary_source": item.get("commentary_source", False),
        "priority": "p0" if item.get("importance") in {"Critical", "High"} else "p1",
    }
    conn.execute(
        """
        INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          raw_event_id=excluded.raw_event_id,
          canonical_url=excluded.canonical_url,
          fingerprint=excluded.fingerprint,
          normalized_json=excluded.normalized_json
        """,
        (
            norm_id,
            raw_id,
            item["source_url"],
            _digest(section, report_date, topic_key),
            _json(normalized),
        ),
    )
    candidate_evidence = {
        "source_id": source_id,
        "url": item["source_url"],
        "title": item["title"],
        "normalized": normalized,
        "provenance": provenance,
    }
    upsert_candidate(
        conn,
        candidate_type="event",
        ref_type="normalized_event",
        ref_id=norm_id,
        fingerprint=candidate_fingerprint("event", item["source_url"], source_id, item["title"]),
        evidence=candidate_evidence,
        status="candidate",
        priority="p0" if item.get("importance") == "Critical" else "p1",
    )
    return norm_id


def _seed_entities_and_edges(conn: sqlite3.Connection, items: list[dict[str, Any]]) -> None:
    for entity_id, spec in ORG_ENTITIES.items():
        _ensure_entity(
            conn,
            entity_id=entity_id,
            entity_type="organization",
            display_name=spec["name"],
            canonical_url=spec["url"],
            status="probation",
            priority="p0",
            trust_score=9.0,
            raw=spec,
        )
    for entity_id, display_name in TOPIC_ENTITIES.items():
        _ensure_entity(
            conn,
            entity_id=entity_id,
            entity_type="topic",
            display_name=display_name,
            canonical_url=None,
            status="probation",
            priority="p1",
            trust_score=7.5,
            raw={"kind": "topic"},
        )
    for from_id, to_id, edge_type in TOPIC_RELATIONS:
        edge_id = _ensure_edge(
            conn,
            from_entity_id=from_id,
            to_entity_id=to_id,
            edge_type=edge_type,
            confidence=0.82,
            raw={"source": "manual_topology"},
        )
        upsert_candidate(
            conn,
            candidate_type="edge",
            ref_type="entity_edge",
            ref_id=edge_id,
            fingerprint=candidate_fingerprint("edge", from_id, to_id, edge_type),
            evidence={"from": from_id, "to": to_id, "edge_type": edge_type},
            status="candidate",
            priority="p1",
        )
    for item in items:
        event_id = _normalized_event_id(item["id"])
        for org_id in item.get("org_ids", []):
            _link_event_entity(conn, event_id=event_id, entity_id=org_id, role="organization")
            edge_id = _ensure_edge(
                conn,
                from_entity_id=org_id,
                to_entity_id=event_id,
                edge_type="published_or_signaled",
                evidence_url=item["source_url"],
                evidence_event_id=event_id,
                raw={"item_id": item["id"]},
            )
            upsert_candidate(
                conn,
                candidate_type="edge",
                ref_type="entity_edge",
                ref_id=edge_id,
                fingerprint=candidate_fingerprint("edge", org_id, event_id, "published_or_signaled"),
                evidence={"from": org_id, "to": event_id, "edge_type": "published_or_signaled"},
                status="candidate",
                priority="p1",
            )
        for topic_id in item.get("topic_ids", []):
            _link_event_entity(conn, event_id=event_id, entity_id=topic_id, role="topic")
            edge_id = _ensure_edge(
                conn,
                from_entity_id=topic_id,
                to_entity_id=event_id,
                edge_type="clustered_in",
                evidence_url=item["source_url"],
                evidence_event_id=event_id,
                raw={"item_id": item["id"]},
            )
            upsert_candidate(
                conn,
                candidate_type="edge",
                ref_type="entity_edge",
                ref_id=edge_id,
                fingerprint=candidate_fingerprint("edge", topic_id, event_id, "clustered_in"),
                evidence={"from": topic_id, "to": event_id, "edge_type": "clustered_in"},
                status="candidate",
                priority="p1",
            )


def _analysis_card(item: dict[str, Any], media: MediaAssetRef) -> AnalysisCard:
    return AnalysisCard(
        title=item["title"],
        media=media,
        type=item["type"],
        importance=item["importance"],
        confidence=item["confidence"],
        source_url=item["source_url"],
        summary=item["summary"],
        why_it_matters=item["why_it_matters"],
        context=item["context"],
        what_to_track_next=item["what_to_track_next"],
        target_id=item["id"],
        commentary_source=item.get("commentary_source", False),
        source_label="Source" if not item.get("commentary_source") else "Source / Commentary",
    )


def _finance_signal(item: dict[str, Any], media: MediaAssetRef) -> FinanceSignal:
    return FinanceSignal(
        title=item["title"],
        media=media,
        market_move=item["market_move"],
        catalyst=item["catalyst"],
        analysis=item["analysis"],
        ai_relevance=item["ai_relevance"],
        risk=item["risk"],
        what_to_watch=item["what_to_watch"],
        source_url=item["source_url"],
        target_id=item["id"],
    )


def _render_topic_notebook(seed: dict[str, Any], all_items: list[dict[str, Any]]) -> str:
    by_topic: dict[str, list[dict[str, Any]]] = {}
    for item in all_items:
        for topic_id in item.get("topic_ids", []):
            by_topic.setdefault(topic_id, []).append(item)
    lines = [
        f"# {seed['title']} — Topic Notebook",
        "",
        f"- Report Date: `{seed['date']}` ({seed.get('timezone', 'UTC')})",
        "- Mode: `manual_deep_research_simulation`",
        "",
        "## Thesis",
        "",
        seed["one_line_judgment"],
        "",
        "## Topic Network",
        "",
        "```mermaid",
        "graph LR",
    ]
    for topic_id, label in TOPIC_ENTITIES.items():
        lines.append(f'  {topic_id}["{label}"]')
    for org_id, spec in ORG_ENTITIES.items():
        lines.append(f'  {org_id}["{spec["name"]}"]')
    for from_id, to_id, edge_type in TOPIC_RELATIONS:
        lines.append(f'  {from_id} -->|"{edge_type}"| {to_id}')
    for item in all_items:
        node_id = item["id"].replace("-", "_")
        lines.append(f'  {node_id}["{item["title"]}"]')
        for topic_id in item.get("topic_ids", []):
            lines.append(f'  {topic_id} -->|"{item.get("type", "signal")}"| {node_id}')
        for org_id in item.get("org_ids", []):
            lines.append(f'  {org_id} -->|signal| {node_id}')
    lines.extend(["```", "", "## Topic Timelines", ""])
    for topic_id, topic_items in sorted(by_topic.items()):
        lines.append(f"### {TOPIC_ENTITIES.get(topic_id, topic_id)}")
        lines.append("")
        for item in topic_items:
            summary = item.get("summary") or item.get("analysis") or item.get("market_move", "")
            why = item.get("why_it_matters") or item.get("ai_relevance") or ""
            nxt = item.get("what_to_track_next") or item.get("what_to_watch") or ""
            lines.append(f"- **{item['title']}**")
            lines.append(f"  - Source: {item['source_url']}")
            lines.append(f"  - Summary: {summary}")
            for point in item.get("history", []):
                lines.append(f"  - History: `{point['date']}` · {point['title']} · {point['url']}")
            lines.append(f"  - Why it matters: {why}")
            lines.append(f"  - Next: {nxt}")
        lines.append("")
    lines.extend(
        [
            "## Cross-topic Synthesis",
            "",
            "1. `topic_agent_runtime` 不再局限于本地 coding assistant，而是在 OpenAI / Anthropic / GitHub / Cloudflare 四条线上演化成可托管执行层。",
            "2. `topic_ai_for_science` 和 `topic_research_workflow` 正在逼近一套真正可操作的研究协作界面：文献、假设、证明、验证与 artifact 输出相互连接。",
            "3. `topic_ai_capital` 与 `topic_ai_infra` 决定这套系统能否长期在线运行；没有资本、云和硬件层，前面的智能层就很难规模化。",
            "4. `topic_learning_path` 与 `topic_lab_survey` 不是附加项，而是个人 intelligence system 的长期记忆层与发展路线图。",
            "",
            "## Predictions (2-6 weeks)",
            "",
            "- Hosted agents 会继续补日志、权限边界、远程恢复与多设备 handoff。",
            "- Frontier labs 会继续把 AI for Science 从概念描述推进到更多可验证案例。",
            "- 开发平台会把 model routing、MCP/tooling、session memory 与 enterprise policy 进一步产品化。",
            "- 高价值个人学习路径会越来越需要自动与日报主题做双向链接，否则信息会读得很多但不沉淀。",
            "",
            "## Source Index",
            "",
        ]
    )
    seen: set[str] = set()
    for item in all_items:
        url = item["source_url"]
        if url in seen:
            continue
        seen.add(url)
        lines.append(f"- {url}")
    lines.append("")
    return "\n".join(lines)


def run_simulation(
    seed_path: Path,
    *,
    report_date: str | None = None,
    run_id: str | None = None,
    runtime_context: RuntimeContext | None = None,
) -> dict[str, Any]:
    bootstrap = load_data(seed_path)
    default_date = bootstrap.get("date") or bootstrap.get("meta", {}).get("date") or "2026-06-01"
    date = report_date or default_date
    rid = run_id or f"deep_research_sim_{date.replace('-', '')}_local"
    context = runtime_context or RuntimeContext.from_environment(ROOT)
    artifact_dir = context.artifact_root / date / rid
    report_dir = context.report_root / date
    asset_dir = context.artifact_root.parent / "assets" / date / "deep-research-sim"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    report_dir.mkdir(parents=True, exist_ok=True)
    asset_dir.mkdir(parents=True, exist_ok=True)
    seed, mode = _load_seed_payload(seed_path, artifact_dir)
    trace_path = artifact_dir / "trace.jsonl"
    append_jsonl(trace_path, {"event": "run.started", "run_id": rid, "date": date, "mode": mode, "at": _now()})

    capsule = artifact_dir / "run.sqlite"
    init_sqlite(capsule)
    conn = sqlite3.connect(capsule)
    conn.row_factory = sqlite3.Row
    try:
        sync_sources(conn, ROOT / "config/sources-registry.yaml")
        sync_people(conn, ROOT / "config/people-registry.yaml")
        conn.execute(
            """
            INSERT INTO runs (id, contract_id, status, started_at, artifact_dir)
            VALUES (?, ?, 'running', ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              contract_id=excluded.contract_id,
              status=excluded.status,
              started_at=excluded.started_at,
              artifact_dir=excluded.artifact_dir
            """,
            (rid, mode, _now(), str(artifact_dir)),
        )

        all_items = [
            *seed["research_info"],
            *seed["ai_info"],
            *seed["finance_info"],
            *seed.get("personal_feed_signals", []),
        ]
        for item in all_items:
            _ensure_source_stub_with_collector(
                conn,
                item["source_id"],
                item["source_url"],
                collector_name=mode,
            )
            _ensure_source_health(conn, item["source_id"], rid)

        append_jsonl(trace_path, {"event": "seed.loaded", "item_count": len(all_items), "mode": mode, "at": _now()})

        for item in [*seed["research_info"], *seed["ai_info"], *seed.get("personal_feed_signals", [])]:
            _insert_event(
                conn,
                source_id=item["source_id"],
                item=item,
                section="analysis_card",
                report_date=date,
                collector_name=mode,
            )
        for item in seed["finance_info"]:
            _insert_event(
                conn,
                source_id=item["source_id"],
                item={
                    **item,
                    "summary": item["analysis"],
                    "why_it_matters": item["ai_relevance"],
                    "context": item["catalyst"],
                    "what_to_track_next": item["what_to_watch"],
                    "importance": "High",
                    "confidence": "High",
                    "type": "finance_signal",
                },
                section="finance_signal",
                report_date=date,
                collector_name=mode,
            )

        _seed_entities_and_edges(conn, all_items)
        append_jsonl(trace_path, {"event": "events.seeded", "count": len(all_items), "at": _now()})

        score_result = score_candidates(conn, run_id=rid, limit=500)
        append_jsonl(trace_path, {"event": "ranking.completed", "result": score_result, "at": _now()})

        report = DailyBriefV2(
            title=seed["title"],
            date=date,
            summary_image=MediaAssetRef(
                path=str(DEFAULT_IMAGE),
                alt=f"summary-{date}",
                asset_type="generated_asset",
                caption="Existing chalkboard-style summary fallback",
            ),
            one_line_judgment=seed["one_line_judgment"],
            top_signals=tuple(seed["top_signals"]),
            risk=seed["risk"],
            recommended_action=seed["recommended_action"],
            research_info=tuple(
                _analysis_card(
                    item,
                    _prepare_media_with_existing(
                        item["id"],
                        item["source_url"],
                        asset_dir,
                        preferred_path=item.get("media_path"),
                        caption=item.get("media_caption"),
                    ),
                )
                for item in seed["research_info"]
            ),
            ai_info=tuple(
                _analysis_card(
                    item,
                    _prepare_media_with_existing(
                        item["id"],
                        item["source_url"],
                        asset_dir,
                        preferred_path=item.get("media_path"),
                        caption=item.get("media_caption"),
                    ),
                )
                for item in seed["ai_info"]
            ),
            personal_feed_signals=tuple(
                _analysis_card(
                    item,
                    _prepare_media_with_existing(
                        item["id"],
                        item["source_url"],
                        asset_dir,
                        preferred_path=item.get("media_path"),
                        caption=item.get("media_caption"),
                    ),
                )
                for item in seed.get("personal_feed_signals", [])
            ),
            finance_dashboard=FinanceDashboard(**seed["finance_dashboard"]),
            finance_info=tuple(
                _finance_signal(
                    item,
                    _prepare_media_with_existing(
                        item["id"],
                        item["source_url"],
                        asset_dir,
                        preferred_path=item.get("media_path"),
                        caption=item.get("media_caption"),
                    ),
                )
                for item in seed["finance_info"]
            ),
            learning_queue=tuple(seed["learning_queue"]),
            watchlist=tuple(seed["watchlist"]),
        )
        md = render_daily_brief_v2_markdown(report)
        html = render_daily_brief_v2_html(report)
        notebook = _render_topic_notebook(seed, all_items)

        md_path = report_dir / "ai-daily-brief.deep-research.zh.md"
        html_path = report_dir / "ai-daily-brief.deep-research.zh.html"
        notebook_path = report_dir / "deep-research-notebook.zh.md"
        seed_copy_path = artifact_dir / "seed.json"
        md_path.write_text(md, encoding="utf-8")
        html_path.write_text(html, encoding="utf-8")
        notebook_path.write_text(notebook, encoding="utf-8")
        seed_copy_path.write_text(json.dumps(seed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        md_artifact_id = _artifact_id("artifact", rid, "daily_md")
        html_artifact_id = _artifact_id("artifact", rid, "daily_html")
        note_artifact_id = _artifact_id("artifact", rid, "notebook_md")
        now = _now()
        for artifact_id, artifact_type, uri in [
            (md_artifact_id, "markdown_report", md_path),
            (html_artifact_id, "html_report", html_path),
            (note_artifact_id, "markdown_notebook", notebook_path),
        ]:
            conn.execute(
                """
                INSERT INTO artifacts
                  (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type, size_bytes, created_at, raw_json)
                VALUES (?, ?, NULL, ?, ?, NULL, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  run_id=excluded.run_id,
                  artifact_type=excluded.artifact_type,
                  uri=excluded.uri,
                  media_type=excluded.media_type,
                  size_bytes=excluded.size_bytes,
                  created_at=excluded.created_at,
                  raw_json=excluded.raw_json
                """,
                (
                    artifact_id,
                    rid,
                    artifact_type,
                    str(uri),
                    "text/html" if uri.suffix == ".html" else "text/markdown",
                    uri.stat().st_size,
                    now,
                    _json({"path": str(uri)}),
                ),
            )
        conn.execute(
            """
            INSERT INTO report_outputs
              (id, run_id, product_id, title, status, markdown_artifact_id, html_artifact_id,
               source_event_ids_json, target_channels_json, quality_report_id, created_at, updated_at, raw_json)
            VALUES (?, ?, 'ai_daily_brief', ?, 'rendered', ?, ?, ?, ?, NULL, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              run_id=excluded.run_id,
              title=excluded.title,
              status=excluded.status,
              markdown_artifact_id=excluded.markdown_artifact_id,
              html_artifact_id=excluded.html_artifact_id,
              source_event_ids_json=excluded.source_event_ids_json,
              target_channels_json=excluded.target_channels_json,
              created_at=excluded.created_at,
              updated_at=excluded.updated_at,
              raw_json=excluded.raw_json
            """,
            (
                _artifact_id("report", rid),
                rid,
                seed["title"],
                md_artifact_id,
                html_artifact_id,
                _json([_normalized_event_id(item["id"]) for item in all_items]),
                _json(["studyos_export", "webui"]),
                now,
                now,
                _json({"notebook_artifact_id": note_artifact_id, "seed": str(seed_path), "mode": mode}),
            ),
        )
        conn.execute(
            "UPDATE runs SET status = 'passed', finished_at = ? WHERE id = ?",
            (now, rid),
        )
        conn.commit()

        counts = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("raw_events", "normalized_events", "candidate_items", "signal_scores", "signal_events", "entity_edges")
        }
        summary = {
            "run_id": rid,
            "status": "passed",
            "date": date,
            "artifact_dir": str(artifact_dir),
            "report_markdown": str(md_path),
            "report_html": str(html_path),
            "notebook_markdown": str(notebook_path),
            "mode": mode,
            "counts": counts,
        }
        write_json(artifact_dir / "summary.json", summary)
        append_jsonl(trace_path, {"event": "run.finished", **summary, "at": _now()})
        return summary
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Simulate a deep-research intelligence daily run.")
    parser.add_argument("--seed", type=Path, default=DEFAULT_OFFICIAL_PLAN)
    parser.add_argument("--date", dest="report_date", default=None)
    parser.add_argument("--run-id", default=None)
    args = parser.parse_args()
    result = run_simulation(args.seed, report_date=args.report_date, run_id=args.run_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
