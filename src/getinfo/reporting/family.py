from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from getinfo.reporting.products import OutputProduct, load_output_products
from getinfo.reporting.reader import render_research_reader_html
from getinfo.reporting.edition_selection import (
    DailyEditionManifest,
    EditionCandidate,
    daily_edition_content_id,
    daily_edition_manifest_payload,
    persist_daily_edition,
    select_daily_edition,
)
from getinfo.collectors.common import trim_text
from getinfo.intelligence.research_action_loop import research_action_context_for_topic
from getinfo.intelligence.signal_promotion import promote_analysis_ready_signals
from getinfo.runtime.env import provider_credential_readiness
from getinfo.utils import utc_now


DEFAULT_PRODUCT_IDS = (
    "ai_daily_brief_obsidian_private",
    "research_brief",
    "ai_daily_brief_en",
)


REPORT_GATE_VERSION = "report-promotion-gate-v1"
ANALYSIS_READY_SIGNAL_PROMOTION_VERSION = "analysis-ready-signal-promotion-v1"
NON_RENDER_BLOCKERS = {"expert_lens_depth_below_9_5"}
INTERNAL_QUESTION_PROMPT_PREFIXES = (
    "what happened",
    "which original-document chunks",
    "which people",
    "what background must be taught",
    "what mechanism, architecture",
    "what should be learned",
    "what future trigger",
)
INTERNAL_REPAIR_TASK_PHRASES = (
    "backfill this exact record",
    "before using topic-level synthesis",
    "record-specific source reread",
)
INTERNAL_TRACE_TEXT_MARKERS = (
    "provider:",
    "getinfo://",
    "deep research synthesis for",
    "finance/policy backfill seed",
    "use this seed as the original",
    "source: getinfo://",
    "source: https://finance.yahoo.com",
)
NON_READER_TEXT_MARKERS = (
    "source-document chunks available",
    "source document chunks available",
    "0 graph edges",
    "no direct market evidence yet",
    "market evidence is present",
    "no direct market catalyst in this fixture",
    "current artifact",
    "analysis-first artifact gate",
    "record-specific source reread",
    "webui/debug",
)


def _report_root(project_root: Path, *, report_root: Path | None = None) -> Path:
    if report_root is not None:
        return report_root.expanduser()
    configured = os.environ.get("GETINFO_REPORT_ROOT")
    if configured:
        return Path(configured).expanduser()
    home = os.environ.get("GETINFO_HOME")
    if home:
        return Path(home).expanduser() / "artifacts" / "reports"
    return project_root / "artifacts" / "reports"

TOPIC_LABELS = {
    "topic_agent_runtime": "Agent Runtime",
    "topic_ai_for_science": "AI for Science",
    "topic_formal_reasoning": "Formal Reasoning",
    "topic_research_workflow": "Research Workflow",
    "topic_human_loop_artifacts": "Human-in-the-loop Artifacts",
    "topic_safety_runtime": "Safety Runtime",
    "topic_hosted_execution": "Hosted Execution",
    "topic_developer_platforms": "Developer Platforms",
    "topic_ai_capital": "AI Capital",
    "topic_ai_infra": "AI Infrastructure",
    "topic_learning_path": "Learning Path",
    "topic_lab_survey": "Lab Survey",
    "topic_ai_research_methods": "AI Research Methods",
    "topic_personal_research_queue": "Personal Research Queue",
    "topic_people_labs": "People and Labs",
    "topic_policy_finance": "Policy and Finance",
    "topic_community_signals": "Community Signals",
}

TOPIC_CN = {
    "topic_agent_runtime": "Agent 执行层",
    "topic_ai_for_science": "AI for Science",
    "topic_formal_reasoning": "形式化推理",
    "topic_research_workflow": "研究工作流",
    "topic_human_loop_artifacts": "人类在环 artifact",
    "topic_safety_runtime": "安全与可解释 runtime",
    "topic_hosted_execution": "托管执行",
    "topic_developer_platforms": "开发平台",
    "topic_ai_capital": "AI 资本与融资",
    "topic_ai_infra": "AI 基础设施",
    "topic_learning_path": "学习路径",
    "topic_lab_survey": "实验室调查",
    "topic_ai_research_methods": "AI 研究方法",
    "topic_personal_research_queue": "个人研究队列",
    "topic_people_labs": "人物与实验室",
    "topic_policy_finance": "政策与金融",
    "topic_community_signals": "社区弱信号",
}

TOPIC_PROMPTS = {
    "topic_ai_for_science": "继续看它有没有转化成可验证实验、代码或后续论文。",
    "topic_agent_runtime": "继续看它是否带来更强的长时运行、恢复、权限或远程执行能力。",
    "topic_formal_reasoning": "继续看它是否引出新的 benchmark、proof workflow 或外部验证。",
    "topic_research_workflow": "继续看它是否沉淀成 artifact、数据集、教程或复现实践。",
    "topic_ai_capital": "继续跟踪资本是否进一步转化为产品化、算力扩张或生态合作。",
    "topic_ai_infra": "继续跟踪推理、部署、显存和 infra software 的后续变化。",
    "topic_developer_platforms": "继续跟踪 model routing、API、tool hosting 和 IDE/browser integration。",
    "topic_safety_runtime": "继续看它是否提供更可审计、更可解释、更可验证的模型行为证据。",
    "topic_ai_research_methods": "继续追论文方法、作者谱系、代码实现、benchmark 和可复现实验。",
    "topic_personal_research_queue": "继续把个人收藏转成学习路径、论文/项目候选和下一轮探索任务。",
    "topic_people_labs": "继续补人物主页、论文谱系、团队方向、职位/项目和公开动态。",
    "topic_policy_finance": "继续追踪政策、税法、利率、产业资本与 AI 供给链之间的因果链。",
    "topic_community_signals": "继续筛掉低噪声社区内容，只保留能引出论文、项目、人物或实验的线索。",
}

SECTION_ORDER = ("research", "platform", "infra_market", "personal")

TOPIC_RESEARCH_LENSES = {
    "topic_formal_reasoning": {
        "primer": (
            "这类信号不能只看“模型解出了一道题”。真正要拆的是：问题本身属于哪类数学对象，"
            "证明需要哪些定义、引理和构造；模型是靠训练中见过的模板、检索到的相似证明，还是靠 test-time "
            "search、self-verification、proof assistant feedback 和强化学习过的推理策略，把多个工具组合起来。"
            "你可以把它理解成一种“概率模型 + 长时搜索 + 可验证反馈”的混合过程：基础模型提供候选思路，"
            "推理时的多步采样和反思扩大搜索空间，验证器或人工检查再把错误路径剪掉。"
        ),
        "execution": (
            "我会把它拆成四步直接做：先把原问题翻译成正式定义和最小背景知识；再列出人类证明会用到的工具箱；"
            "然后用多模型生成 proof sketches，并要求每一步写出可验证的依赖；最后把 proof sketch 迁移到 Lean/Isabelle "
            "或至少迁移到逐步可审查的 lemma graph。这个流程同样可以迁移到算法题、优化问题、金融模型推导和 NP-hard "
            "问题的启发式搜索：不是要求模型一次给答案，而是让模型生成候选分解、自动找反例、重排路径、再由验证层筛掉幻觉。"
        ),
    },
    "topic_ai_for_science": {
        "primer": (
            "AI for Science 信号要重点看“可验证实验链”：模型是否只是给出想法，还是已经连接到仿真、实验、数据集、"
            "benchmark、代码或真实实验室验证。科研价值通常不在一句 headline，而在它能否缩短 hypothesis -> experiment -> "
            "measurement -> iteration 的循环。"
        ),
        "execution": (
            "我会先建立一张实验链表：问题、数据、模型、验证方法、失败模式、可复现实验、后续论文。然后把每个环节映射成你能学习和复现的任务："
            "读背景综述，复现 baseline，替换一个模型组件，记录指标变化，再扩展到新的数据或约束条件。"
        ),
    },
    "topic_research_workflow": {
        "primer": (
            "研究工作流类信号要看它是否改变了“读论文、复现实验、写代码、生成 artifact、审查结论”的循环。"
            "真正有价值的工具不是多一个摘要器，而是让证据、代码、图表、笔记和后续实验能连续流动。"
        ),
        "execution": (
            "我会把它落成一个可执行 workflow：抓取原文和代码，抽取贡献与依赖，生成最小复现实验，写入 Obsidian/Zotero 任务，"
            "再把未懂概念转成学习卡片，把可创新点转成 experiment backlog。"
        ),
    },
    "topic_agent_runtime": {
        "primer": (
            "Agent runtime 信号要看它是否提升了长任务的可靠性：上下文获取、权限边界、失败恢复、artifact 读写、浏览器/终端执行、"
            "审计轨迹和人类介入点。核心不是“AI 会写代码”，而是它能不能作为长期运行的 research/operator partner。"
        ),
        "execution": (
            "我会把它拆成 runtime 能力矩阵：输入上下文、工具权限、状态持久化、回滚与恢复、质量门、人工批准、报告输出。"
            "然后逐项映射到 GetInformation：哪些可直接变成 collector，哪些变成 analyst lane，哪些必须进 WebUI/dashboard。"
        ),
    },
    "topic_safety_runtime": {
        "primer": (
            "安全与可解释 runtime 类信号不能只看“模型是否给出 reasoning”。真正要拆的是：模型内部状态能否被观察，"
            "中间变量是否对人类有语义，算法轨迹是否可追踪，失败模式是否能被定位，以及这些可解释信号能否进入调试、审计和对齐流程。"
            "对于 diffusion / latent-space 模型，关键问题尤其是：更多计算发生在连续潜空间时，人类还能不能读懂它在做什么。"
        ),
        "execution": (
            "我会把它转成一个 interpretability 实验：先列出模型的可观察状态，再定义 variable transparency 和 algorithm transparency；"
            "然后找一组任务，比较 token-level 模型、latent/diffusion 模型和带 probe/decoder 的变体，记录哪些中间状态能被人类或线性 probe 解释。"
            "如果可解释性下降，就继续设计补救：中间状态解码器、trajectory summaries、外部 verifier 或可视化 dashboard。"
        ),
    },
    "topic_ai_capital": {
        "primer": (
            "金融信号要和技术主线相互解释：股价、利率、税法、资本开支、裁员、数据中心、GPU 供应、云平台合同，"
            "都可能改变 AI 研发速度和产业分布。AI 有时是表象或催化剂，底层约束可能是利率、会计处理、股东压力和现金流。"
        ),
        "execution": (
            "我会把金融事件拆成 catalyst chain：政策/税法/利率 -> 公司财报压力 -> headcount/capex 决策 -> 股价反馈 -> "
            "研发和算力投入变化。然后把它和 AI 技术路线连接起来，判断哪些技术机会来自真实生产力，哪些只是财务再定价。"
        ),
    },
    "topic_ai_infra": {
        "primer": (
            "AI infra 信号要看 bottleneck：GPU、内存、互联、推理成本、调度、编译器、模型压缩、服务可靠性。"
            "一个 infra 更新的价值取决于它是否降低了训练/推理/部署的边际成本。"
        ),
        "execution": (
            "我会把它转成可测指标：吞吐、延迟、显存、成本、稳定性、可移植性。接着找 benchmark 或 repo，复现一个最小 case，"
            "再判断它对你自己的模型编排、推理服务或研究实验有什么可迁移价值。"
        ),
    },
}


@dataclass(frozen=True)
class SignalRecord:
    normalized_event_id: str
    title: str
    summary: str
    source_url: str
    source_id: str
    source_name: str
    source_type: str
    source_platform: str
    score: float
    score_status: str
    fact_status: str
    published_at: str
    topics: tuple[str, ...]
    org_ids: tuple[str, ...]
    history: tuple[dict[str, Any], ...]
    branch: str
    privacy_level: str
    commentary_source: bool
    interactions: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class PublicationRecord:
    publication_id: str
    title: str
    summary: str
    canonical_url: str
    pdf_url: str
    published_at: str
    venue: str
    authors: tuple[str, ...]
    topics: tuple[str, ...]
    document_chunks: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class TopicTimelineRecord:
    topic_id: str
    topic_title: str
    event_date: str
    title: str
    source_url: str
    layer: str
    importance: float


@dataclass(frozen=True)
class FindingRecord:
    topic_id: str
    topic_title: str
    finding_type: str
    title: str
    body: str
    confidence: float


@dataclass(frozen=True)
class ForecastRecord:
    topic_id: str
    topic_title: str
    title: str
    forecast_text: str
    horizon: str
    confidence: float


@dataclass(frozen=True)
class AnalysisArtifact:
    topic_id: str
    topic_title: str
    status: str
    artifact: dict[str, Any]
    quality: dict[str, Any]
    source_event_ids: tuple[str, ...]


def _loads(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _is_internal_question_prompt(text: str) -> bool:
    lowered = text.strip().lower()
    return any(lowered.startswith(prefix) for prefix in INTERNAL_QUESTION_PROMPT_PREFIXES)


def _is_internal_repair_task_text(text: str) -> bool:
    lowered = text.strip().lower()
    return any(phrase in lowered for phrase in INTERNAL_REPAIR_TASK_PHRASES)


def _is_internal_trace_text(text: str) -> bool:
    lowered = re.sub(r"\s+", " ", str(text or "")).strip().lower()
    if not lowered:
        return False
    if lowered.startswith("# synthesis:") or lowered.startswith("synthesis:"):
        return True
    return any(marker in lowered for marker in INTERNAL_TRACE_TEXT_MARKERS)


def _is_non_reader_facing_text(text: str) -> bool:
    lowered = re.sub(r"\s+", " ", str(text or "")).strip().lower()
    if not lowered:
        return True
    return (
        _is_internal_question_prompt(lowered)
        or _is_internal_repair_task_text(lowered)
        or _is_internal_trace_text(lowered)
        or any(marker in lowered for marker in NON_READER_TEXT_MARKERS)
    )


def _reader_text(value: Any, *, fallback: str = "", min_len: int = 1) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) < min_len or _is_non_reader_facing_text(text):
        return fallback
    return text


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        pass
    for fmt in (
        "%a, %d %b %Y %H:%M:%S %z",
        "%a, %d %b %Y %H:%M:%S %Z",
        "%a %b %d %H:%M:%S %z %Y",
        "%Y-%m-%d",
    ):
        try:
            parsed = datetime.strptime(text, fmt)
            if parsed.tzinfo is None:
                return parsed.replace(tzinfo=UTC)
            return parsed.astimezone(UTC)
        except ValueError:
            continue
    return None


def _report_date(artifact_dir: Path) -> str:
    try:
        return artifact_dir.parent.name
    except Exception:
        return datetime.now(UTC).strftime("%Y-%m-%d")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "report"


def _artifact_id(run_id: str, product_id: str, suffix: str) -> str:
    raw = f"{run_id}:{product_id}:{suffix}".encode("utf-8")
    return f"artifact_{hashlib.sha256(raw).hexdigest()[:16]}"


def _report_output_id(run_id: str, product_id: str) -> str:
    raw = f"{run_id}:{product_id}".encode("utf-8")
    return f"report_{hashlib.sha256(raw).hexdigest()[:16]}"


def _topic_labels(topic_ids: tuple[str, ...], *, chinese: bool) -> str:
    lookup = TOPIC_CN if chinese else TOPIC_LABELS
    labels = [lookup.get(topic_id, topic_id.replace("topic_", "").replace("_", " ").title()) for topic_id in topic_ids]
    return " / ".join(dict.fromkeys(labels[:4])) or ("其他" if chinese else "Other")


def _event_route(record: SignalRecord) -> str:
    topics = set(record.topics)
    if record.privacy_level == "private_personalized" or record.source_platform == "zhihu":
        return "personal"
    primary_topic = _primary_topic(record)
    if primary_topic in {"topic_agent_runtime", "topic_developer_platforms"}:
        return "platform"
    if primary_topic in {"topic_ai_capital", "topic_ai_infra", "topic_policy_finance"}:
        return "infra_market"
    if record.source_type in {
        "market_data",
        "market_quote",
        "market_dashboard",
    } or record.source_platform in {
        "yahoo_finance",
        "finance",
    }:
        return "infra_market"
    if topics & {
        "topic_ai_for_science",
        "topic_formal_reasoning",
        "topic_research_workflow",
        "topic_safety_runtime",
        "topic_ai_research_methods",
        "topic_people_labs",
    }:
        return "research"
    if topics & {"topic_ai_capital", "topic_ai_infra", "topic_policy_finance"}:
        return "infra_market"
    if topics & {"topic_personal_research_queue"}:
        return "personal"
    return "platform"


def _is_raw_market_snapshot(record: SignalRecord) -> bool:
    return record.source_type in {
        "market_data",
        "market_quote",
        "market_dashboard",
    } or record.source_platform in {
        "yahoo_finance",
        "finance",
    }


def _market_snapshot_headline_ready(
    record: SignalRecord,
    analysis: AnalysisArtifact | None,
) -> bool:
    """Require a researched catalyst chain before market data becomes a headline."""

    if not _is_raw_market_snapshot(record):
        return True
    if analysis is None:
        return False
    insight = _record_insight_for(record, analysis.artifact)
    if not insight or _record_insight_generation_blockers(insight):
        return False
    finance = _finance_policy_links_for_record(record, insight, analysis)
    return _has_substantive_finance_policy_links(finance)


_HEADLINE_POOL_CANDIDATE_SCORE_FLOORS = {
    "blog_post": 52.0,
    "developer_platform": 50.0,
    "finance_policy": 52.0,
    "lab_news": 48.0,
    "official_blog": 48.0,
    "official_changelog": 50.0,
    "official_docs": 52.0,
    "paper_author_watch": 60.0,
    "paper_index": 60.0,
    "personal_blog": 52.0,
    "personal_homepage": 52.0,
    "publication_page": 50.0,
    "research_page": 50.0,
    "research_seminar": 48.0,
    "university_lab_news": 48.0,
}


def _score_is_headline_pool_eligible(
    *,
    source_type: str,
    source_platform: str,
    score_status: str,
    score: float,
    normalized: dict[str, Any],
) -> bool:
    """Build a source-aware editorial pool without weakening global ranking gates."""

    if source_type == "deep_research_agent" or source_platform == "getinformation":
        return False
    is_x = source_type in {"personal_x", "x_official"} or source_platform == "x"
    if is_x and bool(normalized.get("is_reply")):
        return False
    if score_status in {"accepted", "shortlisted"}:
        return True
    if score_status != "candidate":
        return False
    if is_x:
        return score >= 52.0
    floor = _HEADLINE_POOL_CANDIDATE_SCORE_FLOORS.get(source_type)
    return floor is not None and score >= floor


def _canonical_url_key(url: str) -> str:
    text = str(url or "").strip().lower()
    if not text:
        return ""
    text = re.sub(r"^https?://", "", text)
    text = re.sub(r"^www\.", "", text)
    text = re.sub(r"^mobile\.twitter\.com/", "twitter.com/", text)
    text = re.sub(r"^m\.youtube\.com/", "youtube.com/", text)
    text = text.split("#", 1)[0]
    x_status = re.search(
        r"^(?:x\.com|twitter\.com|fxtwitter\.com|vxtwitter\.com|fixupx\.com)/(?:[^/?]+/status|i/web/status)/(\d+)",
        text,
    )
    if x_status:
        return f"x.com/status/{x_status.group(1)}"
    youtu_be = re.match(r"^youtu\.be/([^/?]+)", text)
    if youtu_be:
        return f"youtube.com/watch?v={youtu_be.group(1)}"
    youtube_watch = re.match(r"^youtube\.com/watch\?(.+)$", text)
    if youtube_watch:
        params = dict(
            part.split("=", 1)
            for part in youtube_watch.group(1).split("&")
            if "=" in part and part.split("=", 1)[0] in {"v"}
        )
        if params.get("v"):
            return f"youtube.com/watch?v={params['v']}"
    openreview_forum = re.match(r"^openreview\.net/forum\?(.+)$", text)
    if openreview_forum:
        params = dict(
            part.split("=", 1)
            for part in openreview_forum.group(1).split("&")
            if "=" in part and part.split("=", 1)[0] in {"id"}
        )
        if params.get("id"):
            return f"openreview.net/forum?id={params['id']}"
    if "?" in text:
        base, query = text.split("?", 1)
        kept_params = [
            param
            for param in query.split("&")
            if param
            and not param.startswith(
                (
                    "utm_",
                    "fbclid=",
                    "gclid=",
                    "s=",
                    "ref=",
                    "ref_src=",
                    "source=",
                    "mc_cid=",
                    "mc_eid=",
                )
            )
        ]
        text = base + (("?" + "&".join(kept_params)) if kept_params else "")
    arxiv_pdf = re.match(r"^arxiv\.org/pdf/([^/?]+?)(?:\.pdf)?$", text)
    if arxiv_pdf:
        text = f"arxiv.org/abs/{arxiv_pdf.group(1)}"
    if "arxiv.org/abs/" in text:
        text = re.sub(r"v\d+$", "", text)
    return text.rstrip("/")


def _is_reader_facing_source_url(url: str) -> bool:
    normalized = str(url or "").strip().lower()
    return normalized.startswith("http://") or normalized.startswith("https://")


def _title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", str(title or "").lower()).strip()


def _record_dedupe_key(record: SignalRecord) -> str:
    url_key = _canonical_url_key(record.source_url)
    if url_key:
        return f"url:{url_key}"
    return f"title:{_title_key(record.title)}"


def _url_path_depth(url: str) -> int:
    text = str(url or "").strip()
    if not text:
        return 0
    text = re.sub(r"^https?://", "", text)
    text = text.split("#", 1)[0].split("?", 1)[0]
    parts = text.split("/", 1)
    if len(parts) == 1:
        return 0
    path = parts[1].strip("/")
    if not path:
        return 0
    return len([part for part in path.split("/") if part])


def _record_is_index_like(record: SignalRecord) -> bool:
    title_key = _title_key(record.title)
    generic_titles = {
        "news",
        "newsroom",
        "blog",
        "lil log",
        "lilianweng github",
        "v2ex",
        "linux",
        "lesswrong",
        "simon willison s weblog",
        "cloudflare developer docs",
        "events google cloud",
    }
    if title_key in generic_titles:
        return True
    if _url_path_depth(record.source_url) == 0 and len(title_key.split()) <= 5:
        return True
    return False


def _dedupe_records(records: list[SignalRecord], *, limit: int | None = None) -> list[SignalRecord]:
    deduped: list[SignalRecord] = []
    seen: set[str] = set()
    for record in sorted(records, key=lambda item: (-item.score, item.normalized_event_id)):
        key = _record_dedupe_key(record)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(record)
        if limit is not None and len(deduped) >= limit:
            break
    return deduped


def _select_daily_records(
    public_records: list[SignalRecord],
    private_records: list[SignalRecord],
    analysis_by_topic: dict[str, AnalysisArtifact],
    *,
    public_limit: int = 8,
    private_limit: int = 4,
) -> list[SignalRecord]:
    renderable_public = [
        record for record in _dedupe_records(public_records)
        if _analysis_for_record(record, analysis_by_topic) is not None
    ]
    selected: list[SignalRecord] = []
    seen_keys: set[str] = set()

    # Keep the first screen balanced: research first, but reserve room for infra/market
    # and platform signals when they are actually analysis-ready.
    route_targets = (("research", 4), ("infra_market", 2), ("platform", 2))
    for route, target in route_targets:
        for record in renderable_public:
            if _event_route(record) != route:
                continue
            key = _record_dedupe_key(record)
            if key in seen_keys:
                continue
            selected.append(record)
            seen_keys.add(key)
            if sum(1 for item in selected if _event_route(item) == route) >= target:
                break
    for record in renderable_public:
        key = _record_dedupe_key(record)
        if key in seen_keys:
            continue
        selected.append(record)
        seen_keys.add(key)
        if len([item for item in selected if _event_route(item) != "personal"]) >= public_limit:
            break

    private_selected = [
        record for record in _dedupe_records(private_records)
        if _analysis_for_record(record, analysis_by_topic) is not None
    ][:private_limit]
    for record in private_selected:
        key = _record_dedupe_key(record)
        if key in seen_keys:
            continue
        selected.append(record)
        seen_keys.add(key)
    return selected


def _record_evidence_ids(
    conn: sqlite3.Connection,
    record: SignalRecord,
    analysis: AnalysisArtifact | None,
) -> tuple[str, ...]:
    evidence_ids: list[str] = []
    if analysis is not None:
        for chunk in _record_matching_chunks(record, analysis):
            chunk_id = str(chunk.get("id") or chunk.get("chunk_id") or "").strip()
            if chunk_id:
                evidence_ids.append(chunk_id)
    rows = conn.execute(
        """
        SELECT dc.id
        FROM source_documents sd
        JOIN document_chunks dc ON dc.document_id = sd.id
        WHERE sd.normalized_event_id = ?
          AND dc.char_count >= 80
        ORDER BY dc.chunk_index ASC
        LIMIT 12
        """,
        (record.normalized_event_id,),
    ).fetchall()
    evidence_ids.extend(str(row[0]) for row in rows if str(row[0]))
    return tuple(dict.fromkeys(evidence_ids))


def _edition_freshness(
    record: SignalRecord,
    *,
    as_of: datetime | None = None,
) -> float:
    published_at = _parse_dt(record.published_at)
    if published_at is None:
        return 0.35
    effective_now = as_of or datetime.now(UTC)
    age_days = max(0.0, (effective_now - published_at).total_seconds() / 86400)
    return max(0.05, min(1.0, 1.0 - age_days / 30.0))


_REFERENCE_ONLY_SOURCE_TYPES = frozenset(
    {
        "deep_research_agent",
        "deep_research_synthesis",
        "developer_platform",
        "github_profile",
        "github_repo",
        "google_scholar",
        "jobs_page",
        "official_docs",
        "official_lab_profile",
        "paper_author_watch",
        "personal_homepage",
        "source_document",
    }
)
_UNDATED_REFERENCE_SOURCE_TYPES = _REFERENCE_ONLY_SOURCE_TYPES | {
    "paper_index",
    "research_page",
}


def _edition_fresh_for_headline(
    conn: sqlite3.Connection,
    record: SignalRecord,
    *,
    as_of: datetime | None = None,
    published_window_days: float = 45.0,
    undated_capture_window_days: float = 7.0,
) -> bool:
    """Keep historical evidence searchable without presenting it as today's news."""

    now = as_of or datetime.now(UTC)
    source_type = record.source_type.strip().lower()
    if source_type in _REFERENCE_ONLY_SOURCE_TYPES:
        return False
    published_at = _parse_dt(record.published_at)
    if published_at is not None:
        age_days = (now - published_at).total_seconds() / 86400
        return -2.0 <= age_days <= published_window_days

    # A fresh capture of a durable reference is not a fresh event. These records
    # remain available to retrieval, lineage, and dossiers until a dated release,
    # paper, post, discussion, or other concrete change points back to them.
    if source_type in _UNDATED_REFERENCE_SOURCE_TYPES:
        return False

    row = conn.execute(
        """
        SELECT re.fetched_at
        FROM normalized_events ne
        JOIN raw_events re ON re.id = ne.raw_event_id
        WHERE ne.id = ?
        LIMIT 1
        """,
        (record.normalized_event_id,),
    ).fetchone()
    fetched_at = _parse_dt(str(row[0] or "")) if row is not None else None
    if fetched_at is None:
        return False
    capture_age_days = (now - fetched_at).total_seconds() / 86400
    return -2.0 <= capture_age_days <= undated_capture_window_days


def _edition_candidate_for_record(
    conn: sqlite3.Connection,
    record: SignalRecord,
    analysis: AnalysisArtifact | None,
    *,
    as_of: datetime | None = None,
) -> EditionCandidate:
    evidence_ids = _record_evidence_ids(conn, record, analysis)
    normalized_score = max(0.0, min(1.0, record.score / 100.0))
    index_like = _record_is_index_like(record)
    return EditionCandidate(
        record_id=record.normalized_event_id,
        record_key=_record_dedupe_key(record),
        title=record.title,
        source_url=record.source_url,
        source_id=record.source_id,
        route=_event_route(record),
        topic_id=(
            analysis.topic_id
            if analysis is not None
            else (record.topics[0] if record.topics else "topic_unassigned")
        ),
        org_id=record.org_ids[0] if record.org_ids else "",
        published_at=record.published_at,
        fact_status=record.fact_status,
        privacy_scope=record.privacy_level,
        capture_success=bool(evidence_ids),
        content_complete=bool(evidence_ids),
        grounded=bool(evidence_ids),
        index_like=index_like,
        headline_eligible=bool(
            _is_reader_facing_source_url(record.source_url)
            and not index_like
            and _market_snapshot_headline_ready(record, analysis)
        ),
        fresh_for_headline=_edition_fresh_for_headline(conn, record, as_of=as_of),
        deep_analysis_ready=analysis is not None,
        renderable=analysis is not None,
        evidence_ids=evidence_ids,
        evidence_quality=min(1.0, 0.65 + 0.08 * len(evidence_ids)) if evidence_ids else 0.0,
        importance=normalized_score,
        novelty=0.8 if not record.history else 0.6,
        personal_fit=0.9 if record.privacy_level == "private_personalized" else 0.72,
        convergence=0.8 if len(record.org_ids) > 1 or len(record.history) > 1 else 0.6,
        actionability=0.82 if analysis is not None else 0.55,
        freshness=_edition_freshness(record, as_of=as_of),
    )


def _build_daily_edition(
    conn: sqlite3.Connection,
    records: list[SignalRecord],
    analysis_by_topic: dict[str, AnalysisArtifact],
    *,
    as_of: datetime | None = None,
    required_dossier_topic_ids: tuple[str, ...] | None = None,
) -> tuple[
    DailyEditionManifest,
    dict[str, EditionCandidate],
    list[SignalRecord],
    list[SignalRecord],
    list[SignalRecord],
]:
    record_by_id = {record.normalized_event_id: record for record in records}
    candidates = {
        record.normalized_event_id: _edition_candidate_for_record(
            conn,
            record,
            _analysis_for_record(record, analysis_by_topic),
            as_of=as_of,
        )
        for record in records
    }
    selection_kwargs: dict[str, Any] = {}
    if required_dossier_topic_ids is not None:
        selection_kwargs = {
            "headline_min": 20,
            "headline_max": 20,
            "dossier_min": 3,
            "dossier_max": 3,
            "required_dossier_topic_ids": required_dossier_topic_ids,
        }
    manifest = select_daily_edition(
        list(candidates.values()),
        **selection_kwargs,
    )
    headline_desk = [record_by_id[record_id] for record_id in manifest.headline_desk_ids]
    dossiers = [record_by_id[record_id] for record_id in manifest.dossier_ids]
    not_selected = [
        record_by_id[record_id]
        for record_id in (*manifest.archive_ids, *manifest.rejected_ids)
        if record_id in record_by_id
    ]
    return manifest, candidates, headline_desk, dossiers, not_selected


def _synced_dossier_topic_mapping(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    analysis_run_id: str | None,
) -> list[dict[str, str]]:
    if not analysis_run_id:
        return []
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT id, primary_topic_id
        FROM research_dossiers
        WHERE json_extract(raw_json, '$.source_analysis_run_id') = ?
          AND json_extract(raw_json, '$.sync_run_id') = ?
        ORDER BY created_at ASC, id ASC
        """,
        (analysis_run_id, run_id),
    ).fetchall()
    return [
        {
            "dossier_id": str(row["id"]),
            "topic_id": str(row["primary_topic_id"] or ""),
        }
        for row in rows
        if str(row["id"] or "").strip()
        and str(row["primary_topic_id"] or "").strip()
    ]


def _requires_synced_dossier_binding(
    conn: sqlite3.Connection,
    *,
    run_id: str,
) -> bool:
    row = conn.execute(
        "SELECT contract_id FROM runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    return bool(row and str(row[0]) == "production-daily-research")


def _english_block(record: SignalRecord, record_insight: dict[str, Any] | None = None) -> list[str]:
    topic_text = _topic_labels((_display_topic_for_record(record, record_insight),), chinese=False)
    source_label = record.source_name or record.source_id
    summary = _reader_text(record.summary, fallback="Original summary still needs body backfill.")
    source_line = (
        f"> **Source:** [{source_label}]({record.source_url})"
        if _is_reader_facing_source_url(record.source_url)
        else f"> **Source:** {source_label}"
    )
    lines = [
        "> [!info]- English snapshot",
        f"> **Original title:** {record.title}",
        f"> **Summary:** {summary}",
        source_line,
        f"> **Topics:** {topic_text}",
    ]
    if record.commentary_source:
        lines.append("> **Note:** X-only or commentary-style source; treat as commentary unless cross-validated.")
    if record.privacy_level == "private_personalized":
        lines.append("> **Privacy:** Private personalized source. Do not reuse publicly without separate verification.")
    return lines


def _primary_topic(record: SignalRecord) -> str:
    text = f"{record.title} {record.summary}".lower()
    if any(token in text for token in ("transparency", "interpretability", "misalignment", "misuse", "debugging", "safety")):
        return "topic_safety_runtime"
    if any(token in text for token in ("developer", "gemini", "antigravity", "cloud agent", "model routing", "production-ready application")):
        return "topic_agent_runtime"
    for topic_id in record.topics:
        if topic_id in TOPIC_RESEARCH_LENSES:
            return topic_id
    return record.topics[0] if record.topics else "topic_research_workflow"


def _display_topic_for_record(record: SignalRecord, insight: dict[str, Any] | None = None) -> str:
    if isinstance(insight, dict):
        profile = insight.get("domain_profile") if isinstance(insight.get("domain_profile"), dict) else {}
        domain = str(profile.get("domain") or "").lower()
        if any(token in domain for token in ("spatial", "robotics", "world model", "biomedical", "diffusion language", "recommendation", "deliberation")):
            return "topic_ai_for_science"
        if any(token in domain for token in ("defi", "financial risk")):
            return "topic_ai_capital"
        if "developer platform" in domain or "agent" in domain:
            return "topic_agent_runtime"
        if "finance" in domain or "capital" in domain:
            return "topic_ai_capital"
        if "infrastructure" in domain:
            return "topic_ai_infra"
        if "safety" in domain or "interpretability" in domain:
            return "topic_safety_runtime"
        if "formal" in domain or "proof" in domain:
            return "topic_formal_reasoning"
    return _primary_topic(record)


def _research_lens(record: SignalRecord, key: str) -> str:
    topic_id = _primary_topic(record)
    lens = TOPIC_RESEARCH_LENSES.get(topic_id) or TOPIC_RESEARCH_LENSES["topic_research_workflow"]
    return lens[key]


def _related_topic_sentence(record: SignalRecord) -> str:
    topic_text = _topic_labels(record.topics, chinese=True)
    if record.commentary_source:
        return f"这条材料当前属于评论层信号，最适合拿来发现人物、问题意识和社区反应；要成为事实判断，还需要官方来源、论文、代码或数据交叉验证。它连接到的主题是 {topic_text}。"
    if record.privacy_level == "private_personalized":
        return f"这条材料来自你的私有兴趣层，价值在于暴露你可能想学习或跟踪的问题；它不应直接进入公开结论，但可以驱动后续检索和 deep dive。它连接到的主题是 {topic_text}。"
    return f"这条材料可以作为公开证据进入研究链路；它连接到的主题是 {topic_text}，需要继续和论文、人物、项目、市场或社区采用证据交叉起来。"


def _direct_execution_steps(record: SignalRecord) -> list[str]:
    topic_id = _primary_topic(record)
    if topic_id == "topic_formal_reasoning":
        return [
            "把原始问题写成“定义、目标、已知工具、约束、待证命题”五栏，不先让模型直接给完整证明。",
            "让模型生成 5-10 条互相不同的 proof plan，每条都必须列出依赖的 theorem、lemma 或构造。",
            "对每条 proof plan 做反例搜索和局部验证；能形式化的部分迁移到 Lean/Isabelle，不能形式化的部分转成逐步人工审查清单。",
            "把成功路径抽成 prompt template：问题重述、工具箱枚举、lemma graph、反例检查、最终证明压缩。然后迁移到算法、优化、金融建模等相邻领域。",
        ]
    if topic_id == "topic_ai_capital":
        return [
            "建立 catalyst chain：政策/利率/税法/会计处理 -> 公司成本结构 -> 裁员或 capex -> 股价和估值 -> AI 研发投入。",
            "把每条金融判断拆成可验证指标：财报科目、headcount、capex、数据中心合同、GPU 订单、云收入、回购或股东信。",
            "把技术信号和市场信号分开打分，再寻找交叉点：哪些上涨来自真实 productivity，哪些来自成本削减和财务叙事。",
        ]
    if topic_id == "topic_agent_runtime":
        return [
            "把这个信号映射到 runtime 能力矩阵：上下文、工具、权限、状态、恢复、审计、人类批准、artifact 输出。",
            "为 GetInformation 找一个最小落点：是 collector、analysis lane、report renderer，还是 WebUI/dashboard 控制面。",
            "设计一个失败案例测试：断网、来源失效、登录过期、模型输出空洞、没有 source URL 时系统如何降级。",
        ]
    return [
        "先打开原文和关联论文/代码，抽取核心 claim、方法、实验、限制和可复现入口。",
        "补 30 天主线和 90 天背景：找首次出现、关键 follow-up、相关人物和实验室、X/社区讨论、代码采用痕迹。",
        "把未懂概念转成学习清单，把可复现部分转成实验清单，把可创新部分转成 research backlog。",
    ]


def _direct_execution_steps_for_domain(domain: str) -> list[str]:
    text = str(domain or "").lower()
    if any(token in text for token in ("spatial", "robotics", "world model")):
        return [
            "先把论文里的 scene representation 拆成几何、语义、实例身份、时间关联、遮挡恢复和 action relevance 六个变量。",
            "找一个最小动态场景数据切片，比较 bounding-box tracking、3D occupancy 和该方法在 temporal association / instance consistency 上的差异。",
            "把复现实验改成机器人可用问题：给定短视频或多帧传感输入，输出能否支持避障、追踪或规划的 4D world state。",
            "继续追作者组、代码、数据集、World Labs / spatial intelligence / robotics perception 方向的相邻论文，判断它是不是通向交互式世界模型的早期算子。",
        ]
    if "diffusion language" in text:
        return [
            "先复现一个极小文本生成任务，记录 autoregressive decoding 和 diffusion denoising 的 latency、quality、global consistency。",
            "做 ablation：denoising steps、masking/noise schedule、parallel refinement strategy、reranking/verifier 是否改变质量-成本边界。",
            "把它迁移到文档改写、代码编辑或 agent plan refinement，测试 whole-sequence editing 是否比 token-by-token 更适合全局修订。",
        ]
    if "biomedical" in text:
        return [
            "建立一个小型 ontology mapping fixture：原始字段、标准 ontology term、人工 gold label、ambiguous case。",
            "比较普通 LLM extraction、ontology-constrained extraction、human-in-the-loop correction 的准确率、拒答质量和人工修正成本。",
            "把 uncertainty / attribution divergence 作为是否需要专家复核的触发器，而不是只输出一个看似确定的标准化结果。",
        ]
    if "recommendation" in text or "user-interest" in text or "personalized" in text:
        return [
            "把你的私有兴趣流切成 sessions、documents、feedback、topic memory 四层，先做只读离线 fixture。",
            "比较 raw history retrieval、summarized profile、tokenized interest context 对推荐/学习路径生成的影响。",
            "加入 privacy scope 和 freshness decay，测试哪些记忆可以进入长期 StudyOS，哪些只作为短期 private prior。",
        ]
    if "deliberation" in text or "multi-agent" in text:
        return [
            "构造同一批问题的三组实验：single strong model、independent sampling + vote、multi-agent debate。",
            "注入不同强度的 anchor，记录 debate 是否真的纠错，还是把早期错误传播成共识。",
            "把结果反向用于 GetInformation 的 expert lens debate：只有能产生新实验或纠错的 lens 才保留。",
        ]
    if "defi" in text or "financial risk" in text:
        return [
            "把链上/市场事件拆成 graph exposure、forecast signal、policy constraint、LLM interpretation 四层，不让 LLM 直接从弱证据给高风险建议。",
            "建立 false alarm / missed risk 评估集，先测试 structured evidence routing 是否降低误报。",
            "把同样结构迁移到 AI infra / equity / crypto watchlist：每条 market claim 必须有 catalyst、metric、verification trigger。",
        ]
    return []


def _implementation_steps_for_record(
    record: SignalRecord,
    record_insight: dict[str, Any],
    artifact: dict[str, Any],
) -> list[str]:
    insight_steps = record_insight.get("implementation_steps")
    if isinstance(insight_steps, list):
        steps = [str(step) for step in insight_steps if str(step)]
        if steps:
            return steps
    implementation_architecture = (
        record_insight.get("implementation_architecture")
        if isinstance(record_insight.get("implementation_architecture"), dict)
        else {}
    )
    build_path = implementation_architecture.get("build_path")
    if isinstance(build_path, list):
        steps = [str(step) for step in build_path if str(step)]
        if steps:
            return steps
    profile = record_insight.get("domain_profile") if isinstance(record_insight.get("domain_profile"), dict) else {}
    domain_steps = _direct_execution_steps_for_domain(str(profile.get("domain") or ""))
    if domain_steps:
        return domain_steps
    if record_insight:
        return _direct_execution_steps(record)
    artifact_topic_id = str(artifact.get("topic_id") or "")
    if artifact_topic_id and artifact_topic_id == _display_topic_for_record(record, record_insight):
        artifact_steps = [str(step) for step in artifact.get("implementation_steps", []) if str(step)]
        if artifact_steps:
            return artifact_steps
    return _direct_execution_steps(record)


def _english_direct_execution_steps(record: SignalRecord) -> list[str]:
    topic_id = _primary_topic(record)
    if topic_id == "topic_formal_reasoning":
        return [
            "Rewrite the problem into definitions, target claim, known tools, constraints, and subgoals before asking for a full proof.",
            "Generate multiple proof plans with explicit theorem, lemma, and construction dependencies.",
            "Search for counterexamples and verify local steps; move formalizable pieces into Lean/Isabelle or a human-auditable lemma graph.",
            "Extract a reusable prompt template: restatement, toolbox enumeration, lemma graph, counterexample checks, and final proof compression.",
        ]
    if topic_id == "topic_ai_capital":
        return [
            "Build a catalyst chain from rates, tax/accounting treatment, company cost structure, layoffs or capex, valuation, and AI R&D spend.",
            "Convert each market claim into verifiable metrics: financial-statement lines, headcount, capex, datacenter contracts, GPU orders, cloud revenue, buybacks, or shareholder letters.",
            "Score technical signals and market signals separately, then look for the overlap between real productivity and financial repricing narratives.",
        ]
    if topic_id == "topic_agent_runtime":
        return [
            "Map the signal into a runtime capability matrix: context, tools, permissions, state, recovery, audit, human approval, and artifact output.",
            "Choose the smallest GetInformation integration point: collector, analysis lane, report renderer, or WebUI/dashboard control surface.",
            "Design one failure-case test: network loss, source breakage, expired login, empty model output, or missing source URL.",
        ]
    return [
        "Open the original source plus related papers or code, then extract the central claim, method, experiment, limitation, and reproduction entry point.",
        "Backfill the 30-day main line and 90-day context: first appearance, follow-ups, people/labs, community discussion, and code adoption traces.",
        "Turn unknown concepts into learning tasks, reproducible pieces into experiments, and innovation candidates into the research backlog.",
    ]


def _english_direct_execution_steps_for_domain(domain: str) -> list[str]:
    text = str(domain or "").lower()
    if any(token in text for token in ("spatial", "robotics", "world model")):
        return [
            "Decompose the scene representation into geometry, semantics, instance identity, temporal association, occlusion recovery, and action relevance.",
            "Build a tiny dynamic-scene slice and compare bounding-box tracking, 3D occupancy, and the proposed method on temporal association and instance consistency.",
            "Turn the reproduction into a robotics question: can short video or sensor input produce a 4D world state useful for avoidance, tracking, or planning?",
            "Trace adjacent work in spatial intelligence, World Labs-style world models, and robotics perception to see whether this is an early operator for interactive world models.",
        ]
    if "diffusion language" in text:
        return [
            "Reproduce a tiny text-generation task and compare autoregressive decoding with diffusion denoising on latency, quality, and global consistency.",
            "Ablate denoising steps, noise schedule, parallel refinement strategy, and verifier/reranker effects on the quality-cost frontier.",
            "Transfer it to document rewriting, code editing, or agent-plan refinement to test whether whole-sequence editing helps global revision.",
        ]
    if "biomedical" in text:
        return [
            "Create a small ontology-mapping fixture with raw fields, ontology terms, gold labels, and ambiguous cases.",
            "Compare plain LLM extraction, ontology-constrained extraction, and human correction on accuracy, abstention quality, and correction cost.",
            "Use uncertainty or attribution divergence as the trigger for expert review instead of emitting a single overconfident normalized answer.",
        ]
    if "recommendation" in text or "user-interest" in text or "personalized" in text:
        return [
            "Split the private interest stream into sessions, documents, feedback, and topic memory, then start with an offline read-only fixture.",
            "Compare raw-history retrieval, summarized profiles, and tokenized interest context for recommendation or learning-path generation.",
            "Add privacy scope and freshness decay so only stable interests enter long-term StudyOS memory.",
        ]
    if "deliberation" in text or "multi-agent" in text:
        return [
            "Run three controls on the same question set: one strong model, independent sampling plus voting, and multi-agent debate.",
            "Inject anchors of different strengths and measure whether debate corrects errors or propagates early mistakes.",
            "Feed the result back into GetInformation expert-lens debate: keep only lenses that add experiments, corrections, or new hypotheses.",
        ]
    if "defi" in text or "financial risk" in text:
        return [
            "Separate on-chain or market events into graph exposure, forecast signal, policy constraint, and LLM interpretation layers.",
            "Build a false-alarm and missed-risk evaluation slice, then test whether structured evidence routing reduces false alerts.",
            "Transfer the same structure to AI infra, equities, and crypto watchlists: every market claim needs a catalyst, metric, and verification trigger.",
        ]
    return []


def _english_implementation_steps_for_record(
    record: SignalRecord,
    record_insight: dict[str, Any],
    artifact: dict[str, Any],
) -> list[str]:
    steps = _implementation_steps_for_record(record, record_insight, artifact)
    joined = "\n".join(steps)
    if re.search(r"[\u4e00-\u9fff]", joined):
        profile = record_insight.get("domain_profile") if isinstance(record_insight.get("domain_profile"), dict) else {}
        domain_steps = _english_direct_execution_steps_for_domain(str(profile.get("domain") or ""))
        if domain_steps:
            return domain_steps
        return _english_direct_execution_steps(record)
    return steps


def _analysis_source_links(record: SignalRecord, analysis: AnalysisArtifact) -> list[str]:
    links = []
    seen: set[str] = set()
    if _is_reader_facing_source_url(record.source_url):
        seen.add(record.source_url)
        links.append(f"[{record.title}]({record.source_url})")
    insight = _record_insight_for(record, analysis.artifact)
    reading = (
        insight.get("source_document_reading")
        if isinstance(insight.get("source_document_reading"), dict)
        else _record_specific_source_reading(record, analysis)
    )
    reading_links: list[dict[str, Any]] = []
    if isinstance(reading.get("primary_sources"), list):
        reading_links.extend(item for item in reading["primary_sources"] if isinstance(item, dict))
    if isinstance(reading.get("evidence_excerpts"), list):
        reading_links.extend(item for item in reading["evidence_excerpts"] if isinstance(item, dict))
    for link in reading_links:
        url = str(link.get("source_url") or "")
        if not _is_reader_facing_source_url(url) or url in seen:
            continue
        seen.add(url)
        title = str(link.get("title") or url)
        links.append(f"[{title}]({url})")
    if links:
        return links
    for link in analysis.artifact.get("source_links", []):
        if not isinstance(link, dict):
            continue
        url = str(link.get("url") or "")
        if not _is_reader_facing_source_url(url) or url in seen:
            continue
        seen.add(url)
        title = str(link.get("title") or link.get("source_name") or url)
        links.append(f"[{title}]({url})")
    return links


def _meaningful_finance_summary(finance: dict[str, Any]) -> str:
    summary = _reader_text(finance.get("summary"))
    if summary.lower() in {
        "no direct market evidence yet.",
        "no direct market evidence yet",
        "market evidence is present.",
        "market evidence is present",
        "no direct market catalyst in this fixture.",
        "no direct market catalyst in this fixture",
    }:
        return ""
    return summary


def _finance_relevant_domain(domain: str) -> bool:
    normalized = domain.lower()
    return any(
        token in normalized
        for token in (
            "finance",
            "financial",
            "market",
            "capital",
            "infrastructure",
            "semiconductor",
            "capex",
            "risk",
        )
    )


def _finance_policy_links_for_record(
    record: SignalRecord,
    insight: dict[str, Any],
    analysis: AnalysisArtifact,
) -> dict[str, Any]:
    record_finance = insight.get("finance_policy_links") if isinstance(insight, dict) else None
    if isinstance(record_finance, dict):
        return record_finance
    artifact_finance = analysis.artifact.get("finance_policy_links")
    if isinstance(artifact_finance, dict):
        return artifact_finance
    return {}


def _has_substantive_finance_policy_links(finance: dict[str, Any]) -> bool:
    if not isinstance(finance, dict):
        return False
    catalyst_chain = [
        item
        for item in finance.get("catalyst_chain", [])
        if isinstance(item, dict)
        and _has_substantive_text(item.get("question") or item.get("step"), min_len=24)
    ]
    verification_tasks = [
        str(item)
        for item in finance.get("verification_tasks", [])
        if _has_substantive_text(item, min_len=32)
    ]
    market_snapshots = [
        item
        for item in finance.get("market_snapshots", [])
        if isinstance(item, dict) and str(item.get("title") or item.get("symbol") or "").strip()
    ]
    policy_terms = [str(item) for item in finance.get("policy_terms", []) if str(item).strip()]
    analysis_path = [str(item) for item in finance.get("analysis_path", []) if _has_substantive_text(item, min_len=24)]
    risks = [str(item) for item in finance.get("risks", []) if _has_substantive_text(item, min_len=24)]
    evidence_buckets = _finance_evidence_buckets(finance)
    has_material_context = bool(
        analysis_path
        or risks
        or _meaningful_finance_summary(finance)
        or len(evidence_buckets - {"market_snapshot"}) >= 1
    )
    has_cross_domain_chain = len(evidence_buckets) >= 2 and bool(evidence_buckets - {"market_snapshot"})
    return bool(catalyst_chain and verification_tasks and market_snapshots and policy_terms and has_material_context and has_cross_domain_chain)


def _finance_evidence_buckets(finance: dict[str, Any]) -> set[str]:
    if not isinstance(finance, dict):
        return set()
    buckets: set[str] = set()
    if any(
        isinstance(item, dict) and str(item.get("title") or item.get("symbol") or "").strip()
        for item in finance.get("market_snapshots", [])
    ):
        buckets.add("market_snapshot")
    text_parts: list[str] = []
    for key in ("summary",):
        value = finance.get(key)
        if isinstance(value, str):
            text_parts.append(value)
    for key in ("policy_terms", "analysis_path", "risks", "verification_tasks"):
        for value in finance.get(key, []) or []:
            if isinstance(value, str):
                text_parts.append(value)
    for item in finance.get("catalyst_chain", []) or []:
        if isinstance(item, dict):
            text_parts.extend(str(item.get(key) or "") for key in ("step", "question", "evidence_status"))
    for item in finance.get("market_snapshots", []) or []:
        if isinstance(item, dict):
            text_parts.extend(str(item.get(key) or "") for key in ("title", "symbol", "ai_infra_role", "source_url"))
    text = " ".join(text_parts).lower()
    if re.search(r"\b(earnings?|guidance|revenue|margin|headcount|layoffs?|shareholder|buybacks?|filings?|investor relations|ir)\b", text):
        buckets.add("company_fundamentals")
    if re.search(r"\b(capex|gpu|asic|datacent(er|re)|data cent(er|re)|cloud|hyperscaler|supply[- ]?chain|orders?|power|networking|ai infra)\b", text):
        buckets.add("ai_infra_supply_chain")
    if re.search(r"\b(rates?|liquidity|dollar|tax|accounting|section 174|fed|inflation|policy|regulat(ion|ory)|macro)\b", text):
        buckets.add("macro_policy")
    return buckets


FINANCE_CATALYST_QUESTIONS_EN = {
    "macro_policy": "Have rates, dollar liquidity, tax rules, or accounting treatment changed tech companies' capital costs and income-statement pressure?",
    "company_cost_structure": "Is that pressure flowing into headcount, R&D capitalization, margins, buybacks, guidance, or shareholder letters?",
    "ai_capex_supply_chain": "Are companies still expanding GPU/ASIC capacity, datacenters, power, networking, cloud contracts, and model training/inference capex?",
    "market_repricing": "Are equities, semiconductor indices, hyperscalers, crypto, or rates markets repricing in the same direction?",
    "research_constraint": "How could capital and supply-chain conditions constrain or catalyze model scale, inference cost, open-source ecosystems, agent products, and research opportunities?",
}


def _english_finance_summary(finance: dict[str, Any]) -> str:
    snapshots = [
        item for item in finance.get("market_snapshots", []) if isinstance(item, dict) and str(item.get("title") or item.get("symbol") or "")
    ]
    if snapshots:
        strongest = []
        for item in snapshots[:5]:
            title = str(item.get("title") or item.get("symbol") or "market asset")
            change = item.get("change_percent")
            if isinstance(change, (int, float)):
                strongest.append(f"{title} ({change:+.2f}%)")
            else:
                strongest.append(title)
        return (
            f"This topic captured {len(snapshots)} AI-linked market snapshots. Strongest moves: {', '.join(strongest)}. "
            "Treat them as discovery signals for capital and compute supply-chain pressure, then verify causality through capex, cloud contracts, GPU supply, rates, tax/accounting rules, and earnings evidence."
        )
    summary = _meaningful_finance_summary(finance)
    if summary and not re.search(r"[\u4e00-\u9fff]", summary):
        return summary
    return (
        "Analyze this as an AI-infrastructure catalyst chain: price move, earnings/capex, supply chain, rates, policy, tax/accounting, labor pressure, and valuation pressure."
    )


def _people_graph_text(people: dict[str, Any], *, english: bool = False) -> str:
    examples = [str(item) for item in people.get("edge_examples", []) if str(item)]
    summary = _reader_text(people.get("summary"))
    if examples:
        if english:
            return f"{summary} Candidate graph edges: " + "; ".join(examples[:4])
        return f"{summary}\n\n候选关系边：\n" + "\n".join(f"- {item}" for item in examples[:4])
    if summary:
        return summary
    if english:
        return "No reliable people/lab relationship has been promoted yet; next pass should read authors, labs, papers, organizations, projects, and source channels before making graph claims."
    return "目前还没有足够可靠的人物/实验室关系可写成正文判断；下一轮先补作者、机构、论文、项目和 source channel，再进入人物图谱合并。"


def _is_dashboard_finding(finding: FindingRecord) -> bool:
    body = str(finding.body or "").strip().lower()
    title = str(finding.title or "").strip().lower()
    return (
        body.startswith("evidence balance:")
        or title.endswith("evidence balance")
        or ("fact items" in body and "commentary items" in body and "private-personalized" in body)
        or ("evidence items" in body and "timeline points" in body and "top evidence:" in body)
    )


def _is_template_forecast(title: str, forecast_text: str) -> bool:
    combined = f"{title} {forecast_text}".lower()
    return (
        "may be forming a durable research direction" in combined
        or "watch whether new papers, code, benchmarks, or lab updates support or falsify this hypothesis" in combined
        or "confirmation chain" in combined
        or "moves from isolated signals into a confirmed" in combined
        or "hidden mechanism hypothesis" in combined
        or "minimal reproduction or adjacent-domain probe reveals a repeatable mechanism" in combined
    )


def _record_people_graph_text(record: SignalRecord, record_insight: dict[str, Any], people: dict[str, Any]) -> str:
    record_people = record_insight.get("people_graph_notes")
    if isinstance(record_people, dict):
        return _people_graph_text(record_people, english=False)
    if not record_insight:
        return _people_graph_text(people, english=False)
    title = record.title or "这条记录"
    return (
        f"围绕 `{title}` 的人物关系还需要补证据：优先查作者、实验室、项目页、论文作者、GitHub maintainer、"
        "研究员博客/X 讨论者；没有这些证据前，不把相邻主题的人物关系写成本条结论。"
    )


def _reader_quality_watchpoints(blockers: list[str]) -> list[str]:
    watchpoints: list[str] = []
    for blocker in blockers:
        lowered = blocker.lower()
        if "expert_lens_depth" in lowered:
            message = "专家视角的证据与差异化尚未达到正式发布门槛，当前综合结论仍按待验证推断处理。"
        elif lowered.startswith("quantitative-efficacy") or "no measured result" in lowered:
            message = "尚无本轮实测结果；来源中的数字不能代替本系统自己的实验测量。"
        elif lowered.startswith("external-result-url") or "external result url" in lowered:
            message = "尚无本轮实验结果链接或可核查运行产物。"
        elif lowered.startswith("generalization") or "generalization claim" in lowered:
            message = "尚未完成跨设置复现、消融或泛化验证。"
        elif lowered.startswith("completeness") or "post-experiment" in lowered:
            message = "研究行动与实验结果尚未完成闭环，因此当前结论不能升格为已验证发现。"
        else:
            message = "仍有内部质量门未通过；完整诊断保留在运行 trace，本页只呈现对阅读有用的待验证状态。"
        if message not in watchpoints:
            watchpoints.append(message)
    return watchpoints


def _reader_baseline_text(value: Any) -> str:
    baseline = _reader_text(value)
    lowered = baseline.lower()
    if (
        "reproduce the simplest baseline or control condition mentioned by the paper" in lowered
        or "not identified in the attached chunks" in lowered
    ):
        return (
            "尚未从当前原文片段识别出明确 baseline；先补读论文的 Experimental Setup、Baselines 和 Ablation，"
            "在证据补齐前不编造对照组。"
        )
    return baseline


def _record_matching_chunks(record: SignalRecord, analysis: AnalysisArtifact) -> list[dict[str, Any]]:
    artifact = analysis.artifact
    source_context = artifact.get("source_document_context") if isinstance(artifact.get("source_document_context"), dict) else {}
    chunks = source_context.get("chunks") if isinstance(source_context.get("chunks"), list) else []
    record_url = _canonical_url_key(record.source_url)
    record_title = _title_key(record.title)
    title_text = str(record.title or "").strip()
    matched: list[dict[str, Any]] = []
    for chunk in chunks:
        if not isinstance(chunk, dict):
            continue
        quality = chunk.get("content_quality") if isinstance(chunk.get("content_quality"), dict) else {}
        if str(quality.get("status") or "") == "low_information":
            continue
        excerpt = re.sub(r"\s+", " ", str(chunk.get("excerpt") or "")).strip()
        denoised_excerpt = re.sub(r"https?://\S+", " ", excerpt, flags=re.I)
        denoised_excerpt = re.sub(r"^#+\s*", " ", denoised_excerpt)
        if title_text:
            denoised_excerpt = re.sub(re.escape(title_text), " ", denoised_excerpt, flags=re.I)
        denoised_excerpt = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff]+", " ", denoised_excerpt).strip()
        if len(denoised_excerpt) < 40 or _title_key(excerpt) == record_title:
            continue
        chunk_url = _canonical_url_key(str(chunk.get("source_url") or ""))
        chunk_title = _title_key(str(chunk.get("title") or ""))
        if record_url and chunk_url and record_url == chunk_url:
            matched.append(chunk)
        elif record_title and chunk_title and record_title == chunk_title:
            matched.append(chunk)
    return matched


def _paper_lineage_chunks_for_record(
    record: SignalRecord,
    analysis: AnalysisArtifact,
    record_insight: dict[str, Any],
) -> list[dict[str, Any]]:
    record_lineage = (
        record_insight.get("paper_lineage")
        if isinstance(record_insight.get("paper_lineage"), dict)
        else {}
    )
    artifact_lineage = (
        analysis.artifact.get("paper_lineage")
        if isinstance(analysis.artifact.get("paper_lineage"), dict)
        else {}
    )
    lineage = record_lineage or artifact_lineage
    chunks = [
        item
        for item in lineage.get("source_document_chunks", [])
        if isinstance(item, dict) and str(item.get("excerpt") or "")
    ]
    if not chunks or record_lineage:
        return chunks

    source_event_ids = tuple(dict.fromkeys(str(item) for item in analysis.source_event_ids if str(item)))
    if source_event_ids == (record.normalized_event_id,):
        return chunks

    record_url = _canonical_url_key(record.source_url)
    record_title = _title_key(record.title)
    matched: list[dict[str, Any]] = []
    for chunk in chunks:
        bound_ids: set[str] = set()
        for key in ("normalized_event_id", "source_event_id", "record_id"):
            value = str(chunk.get(key) or "")
            if value:
                bound_ids.add(value)
        for key in ("normalized_event_ids", "source_event_ids", "evidence_ids", "record_ids"):
            values = chunk.get(key)
            if isinstance(values, list):
                bound_ids.update(str(value) for value in values if str(value))

        chunk_url = _canonical_url_key(str(chunk.get("source_url") or ""))
        chunk_title = _title_key(str(chunk.get("title") or ""))
        if record.normalized_event_id in bound_ids:
            matched.append(chunk)
        elif record_url and chunk_url and record_url == chunk_url:
            matched.append(chunk)
        elif record_title and chunk_title and record_title == chunk_title:
            matched.append(chunk)
    return matched


def _record_candidate_source_chunks(record: SignalRecord, analysis: AnalysisArtifact) -> list[dict[str, Any]]:
    artifact = analysis.artifact
    source_context = artifact.get("source_document_context") if isinstance(artifact.get("source_document_context"), dict) else {}
    chunks = source_context.get("chunks") if isinstance(source_context.get("chunks"), list) else []
    record_url = _canonical_url_key(record.source_url)
    record_title = _title_key(record.title)
    candidates: list[dict[str, Any]] = []
    for chunk in chunks:
        if not isinstance(chunk, dict):
            continue
        chunk_url = _canonical_url_key(str(chunk.get("source_url") or ""))
        chunk_title = _title_key(str(chunk.get("title") or ""))
        if record_url and chunk_url and record_url == chunk_url:
            candidates.append(chunk)
        elif record_title and chunk_title and record_title == chunk_title:
            candidates.append(chunk)
    return candidates


def _record_has_only_low_information_or_title_chunks(record: SignalRecord, analysis: AnalysisArtifact) -> bool:
    candidates = _record_candidate_source_chunks(record, analysis)
    return bool(candidates) and not _record_matching_chunks(record, analysis)


def _record_has_matching_source_chunk(record: SignalRecord, analysis: AnalysisArtifact) -> bool:
    return bool(_record_matching_chunks(record, analysis))


def _record_insight_generation_blockers(insight: dict[str, Any]) -> list[str]:
    blockers: list[str] = []
    generation = insight.get("_generation") if isinstance(insight.get("_generation"), dict) else {}
    generation_source = str(generation.get("source") or "")
    generation_status = str(generation.get("status") or "")
    if generation_source in {"deterministic_record_insight_fallback", "synthetic_renderer_fallback"}:
        blockers.append(f"record_insight_{generation_source}")
    if generation_status in {"candidate_only", "needs_repair", "blocked"}:
        blockers.append(f"record_insight_generation_{generation_status}")
    ai = insight.get("_ai") if isinstance(insight.get("_ai"), dict) else {}
    ai_status = str(ai.get("status") or "")
    if ai_status in {"skipped", "skipped_missing_credentials", "fallback"}:
        blockers.append(f"record_insight_ai_{ai_status}")
    quality = insight.get("_quality") if isinstance(insight.get("_quality"), dict) else {}
    quality_status = str(quality.get("status") or "")
    semantic_status = str(quality.get("semantic_status") or "")
    if quality_status and quality_status != "pass":
        blockers.append(f"record_insight_quality_{quality_status}")
    if semantic_status and semantic_status not in {"pass", "pass_after_dispatch"}:
        blockers.append(f"record_insight_semantic_{semantic_status}")
    return sorted(set(blockers))


def _record_reading_matches_record(record: SignalRecord, reading: dict[str, Any], analysis: AnalysisArtifact) -> bool:
    if _record_matching_chunks(record, analysis):
        return True
    record_url = _canonical_url_key(record.source_url)
    record_title = _title_key(record.title)
    candidates: list[dict[str, Any]] = []
    for key in ("primary_sources", "evidence_excerpts"):
        value = reading.get(key)
        if isinstance(value, list):
            candidates.extend(item for item in value if isinstance(item, dict))
    for item in candidates:
        item_url = _canonical_url_key(str(item.get("source_url") or item.get("url") or ""))
        item_title = _title_key(str(item.get("title") or ""))
        if record_url and item_url and record_url == item_url:
            return True
        if record_title and item_title and record_title == item_title:
            return True
    return False


def _record_has_gap_map(insight: dict[str, Any]) -> bool:
    novelty = insight.get("novelty_gap_map") if isinstance(insight.get("novelty_gap_map"), dict) else {}
    for key in ("gaps", "ignored_variables", "unresolved_questions"):
        value = novelty.get(key)
        if isinstance(value, list) and any(_has_substantive_text(_reader_text(item), min_len=24) for item in value):
            return True
    return False


def _record_has_method_transfer(insight: dict[str, Any]) -> bool:
    transfers = insight.get("method_transfer_candidates")
    if not isinstance(transfers, list):
        return False
    for item in transfers:
        if not isinstance(item, dict):
            continue
        target = _reader_text(item.get("target_domain") or item.get("target") or item.get("pattern"))
        how = _reader_text(item.get("how_to_try") or item.get("experiment") or item.get("validation") or item.get("first_metric"))
        if _has_substantive_text(target, min_len=8) and _has_substantive_text(how, min_len=32):
            return True
    return False


def _record_has_next_exploration(insight: dict[str, Any]) -> bool:
    tasks = insight.get("next_exploration_tasks")
    if not isinstance(tasks, list):
        return False
    for item in tasks:
        if not isinstance(item, dict):
            continue
        query = _reader_text(item.get("query") or item.get("task") or item.get("title"))
        rationale = _reader_text(item.get("rationale") or item.get("why") or item.get("success_criteria"))
        if _has_substantive_text(query, min_len=16) and _has_substantive_text(rationale, min_len=24):
            return True
    return False


def _record_has_personal_or_build_path(insight: dict[str, Any]) -> bool:
    personal = insight.get("personal_research_fit") if isinstance(insight.get("personal_research_fit"), dict) else {}
    if _has_substantive_text(_reader_text(personal.get("why_it_matters_for_user")), min_len=48):
        return True
    study_path = personal.get("study_path")
    if isinstance(study_path, list) and any(_has_substantive_text(_reader_text(item), min_len=16) for item in study_path):
        return True
    implementation = (
        insight.get("implementation_architecture")
        if isinstance(insight.get("implementation_architecture"), dict)
        else {}
    )
    build_path = implementation.get("build_path")
    if isinstance(build_path, list) and any(_has_substantive_text(_reader_text(item), min_len=24) for item in build_path):
        return True
    tasks = insight.get("next_build_tasks")
    if isinstance(tasks, list):
        for item in tasks:
            if isinstance(item, dict) and _has_substantive_text(_reader_text(item.get("title") or item.get("query")), min_len=20):
                return True
    return False


def _record_has_substantive_insight(record: SignalRecord, analysis: AnalysisArtifact) -> bool:
    insight = _record_insight_for(record, analysis.artifact)
    if not insight:
        return False
    if _record_insight_generation_blockers(insight):
        return False
    reading = insight.get("source_document_reading") if isinstance(insight.get("source_document_reading"), dict) else {}
    key_claims = [_reader_text(item) for item in reading.get("key_claims", []) if _reader_text(item)]
    digest = _reader_text(reading.get("content_digest"))
    has_matching_chunks = int(reading.get("chunk_count") or 0) > 0 and _record_has_matching_source_chunk(record, analysis)
    has_reading = bool(
        has_matching_chunks
        and (key_claims or digest)
    )
    reframe = insight.get("research_problem_reframe") if isinstance(insight.get("research_problem_reframe"), dict) else {}
    has_reframe = _has_substantive_text(_reader_text(reframe.get("research_question")), min_len=40)
    has_mechanism = _has_substantive_text(_reader_text(insight.get("mechanism_explanation")), min_len=80)
    hypotheses = insight.get("invention_hypotheses")
    has_hypothesis = isinstance(hypotheses, list) and any(
        isinstance(item, dict) and (_reader_text(item.get("title")) or _reader_text(item.get("claim")))
        for item in hypotheses
    )
    experiments = insight.get("experiment_blueprints")
    has_experiment = isinstance(experiments, list) and any(
        isinstance(item, dict)
        and _reader_text(item.get("title"))
        and _reader_text(item.get("evaluation_metric") or item.get("metric"))
        and _reader_text(item.get("minimal_experiment") or item.get("code_plan") or item.get("implementation_path"))
        for item in experiments
    )
    return (
        has_reading
        and has_mechanism
        and has_reframe
        and _record_has_gap_map(insight)
        and _record_has_method_transfer(insight)
        and has_hypothesis
        and has_experiment
        and _record_has_personal_or_build_path(insight)
        and _record_has_next_exploration(insight)
        and (
            _event_route(record) != "infra_market"
            or _has_substantive_finance_policy_links(_finance_policy_links_for_record(record, insight, analysis))
        )
    )


def _record_insight_gaps(record: SignalRecord, analysis: AnalysisArtifact | None) -> list[str]:
    if analysis is None:
        return ["no_analysis_artifact"]
    insight = _record_insight_for(record, analysis.artifact)
    if not insight:
        return ["missing_record_specific_analysis"]
    gaps: list[str] = []
    gaps.extend(_record_insight_generation_blockers(insight))
    if _event_route(record) == "infra_market":
        finance = _finance_policy_links_for_record(record, insight, analysis)
        if not _has_substantive_finance_policy_links(finance):
            gaps.append("missing_record_finance_catalyst_chain")
    reading = insight.get("source_document_reading") if isinstance(insight.get("source_document_reading"), dict) else {}
    if int(reading.get("chunk_count") or 0) <= 0 or not _record_has_matching_source_chunk(record, analysis):
        gaps.append("missing_record_source_chunk_reading")
    key_claims = [_reader_text(item) for item in reading.get("key_claims", []) if _reader_text(item)]
    if not key_claims and not _reader_text(reading.get("content_digest")):
        gaps.append("missing_record_key_claims")
    if not _has_substantive_text(_reader_text(insight.get("mechanism_explanation")), min_len=80):
        gaps.append("missing_record_mechanism")
    reframe = insight.get("research_problem_reframe") if isinstance(insight.get("research_problem_reframe"), dict) else {}
    if not _has_substantive_text(_reader_text(reframe.get("research_question")), min_len=40):
        gaps.append("missing_record_research_question")
    if not _record_has_gap_map(insight):
        gaps.append("missing_record_gap_map")
    if not _record_has_method_transfer(insight):
        gaps.append("missing_record_method_transfer")
    hypotheses = insight.get("invention_hypotheses")
    if not (
        isinstance(hypotheses, list)
        and any(isinstance(item, dict) and (_reader_text(item.get("title")) or _reader_text(item.get("claim"))) for item in hypotheses)
    ):
        gaps.append("missing_record_invention_hypothesis")
    experiments = insight.get("experiment_blueprints")
    if not (
        isinstance(experiments, list)
        and any(
            isinstance(item, dict)
            and _reader_text(item.get("title"))
            and _reader_text(item.get("evaluation_metric") or item.get("metric"))
            and _reader_text(item.get("minimal_experiment") or item.get("code_plan") or item.get("implementation_path"))
            for item in experiments
        )
    ):
        gaps.append("missing_record_experiment_blueprint")
    if not _record_has_personal_or_build_path(insight):
        gaps.append("missing_record_personal_or_build_path")
    if not _record_has_next_exploration(insight):
        gaps.append("missing_record_next_exploration_task")
    return gaps


def _legacy_artifact_drifted_for_record(record: SignalRecord, analysis: AnalysisArtifact) -> bool:
    artifact = analysis.artifact
    record_topic = _display_topic_for_record(record)
    artifact_text = " ".join(
        str(part or "")
        for part in (
            artifact.get("topic_id"),
            artifact.get("mechanism_explanation"),
            (artifact.get("research_problem_reframe") or {}).get("research_question")
            if isinstance(artifact.get("research_problem_reframe"), dict)
            else "",
            json.dumps(artifact.get("invention_hypotheses") or [], ensure_ascii=False),
            json.dumps(artifact.get("experiment_blueprints") or [], ensure_ascii=False),
        )
    ).lower()
    formal_tokens = (
        "proof-search",
        "proof search",
        "proof plan",
        "proof-plan",
        "theorem",
        "lemma",
        "proof assistant",
        "verified proof",
        "formal-reasoning",
        "formal reasoning",
    )
    if record_topic in {"topic_agent_runtime", "topic_developer_platforms"} and any(token in artifact_text for token in formal_tokens):
        return True
    if record_topic in {"topic_ai_capital", "topic_ai_infra"} and any(token in artifact_text for token in formal_tokens):
        return True
    return False


def _effective_record_insight(
    record: SignalRecord,
    analysis: AnalysisArtifact | None,
) -> dict[str, Any]:
    if analysis is None:
        return {}
    explicit = _record_insight_for(record, analysis.artifact)
    if explicit:
        return explicit
    if "record_insights" in analysis.artifact:
        return {}
    return _synthetic_record_insight(record, analysis)


def _synthetic_record_insight(record: SignalRecord, analysis: AnalysisArtifact) -> dict[str, Any]:
    topic_id = _primary_topic(record)
    reading = _record_specific_source_reading(record, analysis)
    if not reading.get("key_claims") and record.summary:
        reading = {
            "key_claims": [record.summary],
            "evidence_excerpts": [],
            "content_digest": record.summary,
        }
    if topic_id == "topic_agent_runtime":
        domain = "developer platform and agent runtime"
        question = "Can this developer/runtime update turn model capability into reliable build, deployment, and evaluation loops?"
        experiment_title = "Developer-agent workflow routing smoke test"
        metric = "task completion rate, latency/cost, artifact quality, recovery success, and human correction cost"
        prereqs = ["agent harness", "model routing", "developer workflow evals", "artifact inspection"]
        transfers = ["personal research OS", "coding agents", "workflow automation", "AI developer platforms"]
    elif topic_id == "topic_ai_capital":
        domain = "AI finance and infrastructure"
        question = "Does this market move reveal a durable AI infrastructure constraint or only a short-term repricing?"
        experiment_title = "AI-infra catalyst chain check"
        metric = "cross-source catalyst confirmation and subsequent capex/order signal"
        prereqs = ["earnings call reading", "capex cycle", "semiconductor supply chain", "rates and valuation"]
        transfers = ["AI infrastructure investing", "capex forecasting", "supply-chain monitoring"]
    elif topic_id == "topic_safety_runtime":
        domain = "safety and interpretability runtime"
        question = "Can this work expose intermediate states well enough for debugging, auditing, and alignment?"
        experiment_title = "Runtime observability smoke test"
        metric = "state interpretability, trajectory faithfulness, debugging success, failure localization"
        prereqs = ["model interpretability", "debugging traces", "safety evaluation"]
        transfers = ["model debugging", "alignment evaluations", "agent trace auditing"]
    elif topic_id == "topic_formal_reasoning":
        domain = "formal reasoning"
        question = "Can this work turn learned reasoning patterns into verifiable steps for unseen problems?"
        experiment_title = "Reasoning verification smoke test"
        metric = "verified steps, counterexample rate, reuse quality"
        prereqs = ["formal problem definition", "verification", "self-checking"]
        transfers = ["optimization", "code generation", "algorithm design"]
    else:
        domain = "record-grounded research program"
        question = "What concrete research question, metric, dataset slice, and follow-up evidence can be built from this exact source record?"
        experiment_title = "Record-grounded evidence-to-experiment smoke test"
        metric = "topic mismatch rate, evidence coverage, experiment specificity"
        prereqs = ["source reading", "paper background", "evaluation criteria"]
        transfers = ["research notebooks", "StudyOS notes", "experiment backlog"]
    return {
        "_generation": {
            "source": "synthetic_renderer_fallback",
            "status": "candidate_only",
            "reason": "Renderer synthesized this shape from topic artifact; it is not record-local analysis.",
        },
        "domain_profile": {
            "domain": domain,
            "learning_prerequisites": prereqs,
        },
        "source_document_reading": reading,
        "mechanism_explanation": _research_lens(record, "primer"),
        "research_problem_reframe": {
            "research_question": question,
            "why_this_is_research": "It can be evaluated through a record-specific experiment instead of being accepted as a headline.",
        },
        "novelty_gap_map": {
            "gaps": [
                "This record needs a minimal reproducible task rather than topic-level narrative synthesis.",
                "The surrounding 30/90-day lineage and author/lab evidence still need backfill.",
            ]
        },
        "method_transfer_candidates": [
            {
                "target_domain": target,
                "how_to_try": "Convert the record into a smallest runnable workflow, metric, or evidence-checking task.",
            }
            for target in transfers[:3]
        ],
        "invention_hypotheses": [
            {
                "title": f"{TOPIC_CN.get(topic_id, topic_id)}: record-grounded analysis reduces topic drift",
                "claim": "A card that rereads its own source chunks will produce fewer mismatched mechanisms than a topic-only artifact.",
            },
            {
                "title": f"{TOPIC_CN.get(topic_id, topic_id)}: the useful signal is the experiment it enables",
                "claim": "The record becomes valuable when it can be converted into a testable workflow, metric, or build task.",
            },
        ],
        "experiment_blueprints": [
            {
                "tier": "smoke_test",
                "title": experiment_title,
                "dataset": "record-specific source chunks plus one comparable baseline record",
                "minimal_experiment": "Build the smallest task that tests the record's central claim against a baseline.",
                "evaluation_metric": metric,
                "falsification_criteria": "The record-specific mechanism does not improve over the baseline or cannot be reproduced from source evidence.",
            }
        ],
        "next_exploration_tasks": [
            {
                "task_type": "record_specific_deepening",
                "query": f"{record.title} authors related papers code implementation benchmark commentary",
                "rationale": "Backfill this exact record before promoting broader conclusions.",
                "status": "candidate",
            }
        ],
    }


def _record_background(record: SignalRecord, source_reading: dict[str, Any]) -> str:
    claims = [_reader_text(item) for item in source_reading.get("key_claims", []) if _reader_text(item)]
    text = " ".join([record.title, record.summary, " ".join(claims[:4])]).lower()
    if any(token in text for token in ("gemini", "antigravity", "developer", "production-ready", "cloud agent")):
        if claims:
            return (
                "这条更新的实质不是单个模型 release，而是把模型速度、API/IDE 工具、云端执行和应用交付串成 "
                "prompt-to-production 的 developer loop。原文里最关键的信号是："
                + "；".join(claims[:3])
            )
        return "这条更新应作为 developer platform / agent runtime 信号阅读：它试图把模型能力变成可交付、可恢复、可评估的开发工作流。"
    if any(token in text for token in ("copilot cloud agent", "model it uses", "cost-efficient")):
        return (
            "这条更新的核心是 cloud coding agent 的 model routing：同一个云端 agent 任务可以按复杂度选择更快/更便宜或更强的模型。"
            "它真正影响的是任务分派、成本控制、失败恢复和长任务可审计性。"
        )
    if claims:
        return "这条记录最值得读的内容是：" + "；".join(claims[:3])
    return _reader_text(record.summary) or "这条记录已经进入原文证据链，但仍需要更多原文片段来形成完整背景。"


def _reader_brief_for(record_insight: dict[str, Any]) -> dict[str, Any]:
    brief = record_insight.get("reader_brief") if isinstance(record_insight, dict) else {}
    return brief if isinstance(brief, dict) else {}


def _reader_brief_text(record_insight: dict[str, Any], key: str) -> str:
    return _reader_text(_reader_brief_for(record_insight).get(key))


def _reader_brief_list(record_insight: dict[str, Any], key: str, *, limit: int = 4) -> list[str]:
    value = _reader_brief_for(record_insight).get(key)
    if not isinstance(value, list):
        return []
    items: list[str] = []
    for item in value:
        text = _reader_text(item)
        if text:
            items.append(text)
        if len(items) >= limit:
            break
    return items


def _safe_markdown_target(value: Any, *, allow_relative: bool = False) -> str:
    target = str(value or "").strip()
    if re.match(r"^https?://", target, re.IGNORECASE):
        return target
    if allow_relative and target and not re.match(r"^[a-z][a-z0-9+.-]*:", target, re.IGNORECASE):
        return target
    return ""


def _markdown_link(label: Any, target: Any, *, allow_relative: bool = False) -> str:
    clean_label = _reader_text(label, fallback="source").replace("[", "\\[").replace("]", "\\]")
    clean_target = _safe_markdown_target(target, allow_relative=allow_relative)
    return f"[{clean_label}]({clean_target})" if clean_target else clean_label


def _evidence_id_suffix(item: dict[str, Any]) -> str:
    evidence_ids = [str(value).strip() for value in item.get("evidence_ids") or [] if str(value).strip()]
    return f"（证据：{', '.join(f'`{value}`' for value in evidence_ids[:4])}）" if evidence_ids else ""


def _record_source_evidence_lines(record_insight: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    provenance = record_insight.get("source_provenance")
    if isinstance(provenance, dict) and provenance:
        publisher = _markdown_link(provenance.get("publisher"), provenance.get("primary_source_url"))
        if publisher:
            lines.append(f"- **发布方**：{publisher}")
        organization = _reader_text(provenance.get("issuing_organization"))
        if organization and organization != _reader_text(provenance.get("publisher")):
            lines.append(f"- **发布机构 / Lab**：{organization}")
        artifact_type = _reader_text(provenance.get("artifact_type"))
        if artifact_type:
            lines.append(f"- **材料类型**：`{artifact_type}`")
        published_at = _reader_text(provenance.get("published_at"))
        if published_at:
            lines.append(f"- **发布日期**：{published_at}")
        title = _reader_text(provenance.get("title"))
        source_url = _safe_markdown_target(provenance.get("primary_source_url"))
        if title:
            lines.append(f"- **正式标题**：{_markdown_link(title, source_url)}")
        source_status = _reader_text(provenance.get("source_status"))
        if source_status:
            lines.append(f"- **来源状态**：`{source_status}` {_evidence_id_suffix(provenance)}".rstrip())

    quotes = record_insight.get("evidence_quotes")
    valid_quotes = [item for item in quotes or [] if isinstance(item, dict) and _reader_text(item.get("quote"))]
    if valid_quotes:
        lines.extend(["", "##### 可核查原文引文", ""])
        for quote in valid_quotes[:3]:
            quote_text = _reader_text(quote.get("quote")).replace("\n", " ")
            lines.append(f"> “{quote_text}”")
            supports = _reader_text(quote.get("supports"))
            locator = _reader_text(quote.get("locator"), fallback="原文定位")
            source_url = _safe_markdown_target(quote.get("source_url"))
            attribution = _markdown_link(locator, source_url) if source_url else locator
            detail = f"支撑：{supports} · {attribution}" if supports else attribution
            suffix = _evidence_id_suffix(quote)
            lines.extend([">", f"> {detail}{(' ' + suffix) if suffix else ''}", ""])

    figures = record_insight.get("source_figures")
    figure_items = figures.get("items") if isinstance(figures, dict) and isinstance(figures.get("items"), list) else []
    valid_figures = [item for item in figure_items if isinstance(item, dict)]
    if valid_figures:
        lines.extend(["##### 原始数据图表", ""])
        for figure in valid_figures[:4]:
            title = _reader_text(figure.get("title"), fallback="Source figure")
            asset = _safe_markdown_target(figure.get("asset_url"), allow_relative=True)
            if asset:
                lines.append(f"![{title}]({asset})")
            caption = _reader_text(figure.get("caption"))
            source_url = _safe_markdown_target(figure.get("source_url"))
            source_link = _markdown_link("查看原始图表", source_url) if source_url else ""
            locator = _reader_text(figure.get("locator"))
            parts = [part for part in (caption, locator, source_link, _evidence_id_suffix(figure)) if part]
            if parts:
                lines.extend(["", f"*{' · '.join(parts)}*", ""])
    elif isinstance(figures, dict) and str(figures.get("status") or "") in {"not_available", "needs_capture"}:
        reason = _reader_text(figures.get("reason"))
        if reason:
            lines.extend(["", f"> 图表状态：{reason}", ""])
    return lines


def _record_provenance_fact_intro(record_insight: dict[str, Any]) -> str:
    provenance = record_insight.get("source_provenance")
    if not isinstance(provenance, dict):
        return ""
    publisher = _reader_text(provenance.get("publisher"))
    title = _reader_text(provenance.get("title"))
    published_at = _reader_text(provenance.get("published_at"))
    artifact_type = _reader_text(provenance.get("artifact_type"), fallback="材料")
    source_url = _safe_markdown_target(provenance.get("primary_source_url"))
    if not (publisher and title and published_at):
        return ""
    linked_title = _markdown_link(title, source_url)
    organization = _reader_text(provenance.get("issuing_organization"))
    issuer = publisher if not organization or organization == publisher else f"{publisher}（{organization}）"
    return f"{published_at}，{issuer} 发布了 `{artifact_type}` {linked_title}。"


def _record_people_lineage_lines(record_insight: dict[str, Any]) -> list[str]:
    lineage = record_insight.get("people_institution_lineage")
    if not isinstance(lineage, dict):
        return []
    entities = [item for item in lineage.get("entities") or [] if isinstance(item, dict)]
    relations = [item for item in lineage.get("relations") or [] if isinstance(item, dict)]
    unresolved = [_reader_text(item) for item in lineage.get("unresolved_relations") or [] if _reader_text(item)]
    if not (entities or relations or unresolved):
        return []

    lines: list[str] = []
    labels: dict[str, str] = {}
    for entity in entities:
        entity_id = str(entity.get("entity_id") or "").strip()
        name = _reader_text(entity.get("name"), fallback=entity_id or "未命名实体")
        labels[entity_id] = name
        linked_name = _markdown_link(name, entity.get("official_url"))
        entity_type = _reader_text(entity.get("entity_type"), fallback="entity")
        role = _reader_text(entity.get("role_in_event"))
        detail = f"`{entity_type}`" + (f"；{role}" if role else "")
        lines.append(f"- {linked_name}：{detail} {_evidence_id_suffix(entity)}".rstrip())
    if relations:
        lines.extend(["", "证据支持的关系："])
        for relation in relations:
            source_id = str(relation.get("source_entity") or "").strip()
            target_id = str(relation.get("target_entity") or "").strip()
            source = labels.get(source_id, source_id or "unknown")
            target = labels.get(target_id, target_id or "unknown")
            relation_type = _reader_text(relation.get("relation_type"), fallback="related_to")
            claim = _reader_text(relation.get("claim"))
            confidence = relation.get("confidence")
            confidence_text = f"；confidence={float(confidence):.2f}" if isinstance(confidence, (int, float)) else ""
            lines.append(
                f"- {source} → `{relation_type}` → {target}：{claim}{confidence_text} {_evidence_id_suffix(relation)}".rstrip()
            )
    if unresolved:
        lines.extend(["", "仍未证实的关系（不写成事实）："])
        lines.extend(f"- {item}" for item in unresolved[:6])
    return lines


def _record_field_map_lines(record_insight: dict[str, Any]) -> list[str]:
    field_map = record_insight.get("field_map")
    if not isinstance(field_map, dict):
        return []
    question = _reader_text(field_map.get("field_question"))
    nodes = [item for item in field_map.get("nodes") or [] if isinstance(item, dict)]
    edges = [item for item in field_map.get("edges") or [] if isinstance(item, dict)]
    frontier_gaps = [_reader_text(item) for item in field_map.get("frontier_gaps") or [] if _reader_text(item)]
    if not (question or nodes or edges or frontier_gaps):
        return []

    labels = {
        str(item.get("node_id") or "").strip(): _reader_text(item.get("label"), fallback=str(item.get("node_id") or ""))
        for item in nodes
    }
    lines: list[str] = []
    if question:
        lines.append(question)
    for node in nodes:
        node_id = str(node.get("node_id") or "").strip()
        label = labels.get(node_id, node_id)
        node_type = _reader_text(node.get("node_type"), fallback="node")
        lines.append(f"- {label}：`{node_type}` {_evidence_id_suffix(node)}".rstrip())
    if edges:
        lines.extend(["", "研究关系："])
        for edge in edges:
            source_id = str(edge.get("source") or "").strip()
            target_id = str(edge.get("target") or "").strip()
            source = labels.get(source_id, source_id or "unknown")
            target = labels.get(target_id, target_id or "unknown")
            relation = _reader_text(edge.get("relation"), fallback="related_to")
            lines.append(f"- {source} → `{relation}` → {target} {_evidence_id_suffix(edge)}".rstrip())
    if frontier_gaps:
        lines.extend(["", "Frontier gaps："])
        lines.extend(f"- {item}" for item in frontier_gaps[:6])
    return lines


def _record_dossier_evidence_lines(record_insight: dict[str, Any]) -> list[str]:
    """Render all v2 evidence layers for exports and alternative readers."""

    lines = _record_source_evidence_lines(record_insight)
    people = _record_people_lineage_lines(record_insight)
    field_map = _record_field_map_lines(record_insight)
    if people:
        lines.extend(["", "##### 人物、机构与论文关系", "", *people])
    if field_map:
        lines.extend(["", "##### 研究领域图谱", "", *field_map])
    return lines


def _is_english_structured_text(text: str) -> bool:
    clean = str(text or "").strip()
    if not clean:
        return False
    if _has_cjk(clean):
        return False
    alpha = sum(1 for char in clean if char.isalpha())
    ascii_alpha = sum(1 for char in clean if ("a" <= char.lower() <= "z"))
    return bool(alpha and ascii_alpha / max(alpha, 1) > 0.85)


def _technical_terms(text: str, *, limit: int = 5) -> list[str]:
    clean = str(text or "")
    candidates: list[str] = []
    lowered = clean.lower()
    phrase_candidates = (
        "conflicting obligations",
        "audit traces",
        "unsafe action boundary",
        "obligation handling",
        "policy conflict",
        "conflict resolution",
        "public benchmark",
        "compliant actions",
        "prohibited actions",
        "audit obligations",
        "false blocks",
        "missed violations",
        "audit completeness",
        "private-source export",
        "tool-use",
        "subject-action-resource",
        "runtime governance",
        "access control",
        "baseline",
        "ablation",
    )
    candidates.extend(phrase for phrase in phrase_candidates if phrase in lowered)
    candidates.extend(re.findall(r"\b[A-Z][A-Za-z0-9-]{2,}\b|\b[A-Z]{2,}\b|\b[a-z]+(?:-[a-z]+)+\b", clean))
    stop = {"The", "This", "That", "Can", "Does", "Most", "If", "How", "What", "Why"}
    terms: list[str] = []
    for item in candidates:
        if item in stop:
            continue
        if item.lower() in {"conflicting", "logs", "check", "write", "run", "define", "implement"}:
            continue
        if item.lower() in {"research", "paper", "system", "model", "runtime", "policy"}:
            continue
        if item not in terms:
            terms.append(item)
        if len(terms) >= limit:
            break
    return terms


def _zh_research_question_line(question: str, *, reader_opportunity: str = "") -> str:
    question = _reader_text(question)
    if reader_opportunity:
        return f"- 可转化的科研问题：{reader_opportunity}"
    if not question:
        return "- 可转化的科研问题：还需要把信号从事件描述改写成可证伪的研究问题。"
    if _is_english_structured_text(question):
        terms = "、".join(_technical_terms(question)) or "原文机制"
        return f"- 可转化的科研问题：围绕 `{terms}` 建立可证伪实验，验证它是否真的优于 baseline，而不是只停留在概念判断。"
    return f"- 可转化的科研问题：{question}"


def _zh_gap_line(gap: str) -> str:
    gap = _reader_text(gap)
    if not gap:
        return ""
    if _is_english_structured_text(gap):
        terms = "、".join(_technical_terms(gap, limit=8)) or "本条记录的真实复用质量、恢复质量和失败边界"
        return f"- gap：围绕 `{terms}` 补 baseline、负例、可复现实验和独立验证，确认它不是只在原文叙述里成立。"
    return f"- gap：{gap}"


def _zh_hypothesis_line(hypothesis: str) -> str:
    hypothesis = _reader_text(hypothesis)
    if not hypothesis:
        return ""
    if _is_english_structured_text(hypothesis):
        terms = "、".join(_technical_terms(hypothesis)) or hypothesis
        return f"- 可验证假设：用实验检验 `{terms}` 是否能带来可测改进，并记录失败样例。"
    return f"- 可验证假设：{hypothesis}"


def _zh_metric_line(metric: str) -> str:
    metric = _reader_text(metric)
    if not metric:
        return ""
    if _is_english_structured_text(metric):
        return f"  - 评估指标：围绕 `{metric}` 记录定量结果，并和 baseline / ablation 对照。"
    return f"  - 评估指标：{metric}"


def _zh_falsification_line(text: str) -> str:
    text = _reader_text(text)
    if not text:
        return ""
    if _is_english_structured_text(text):
        terms = "、".join(_technical_terms(text, limit=8)) or "机制版本"
        if terms.strip().lower() in {"baseline", "baseline、baseline"}:
            terms = "方法变体"
        return f"  - 证伪条件：如果 `{terms}` 不能比 baseline 更稳定，或引入不可接受的误拦截/漏检/不可解释失败，就不要升级为研究路线。"
    return f"  - 证伪条件：{text}"


def _zh_risk_line(text: str) -> str:
    text = _reader_text(text)
    if not text:
        return ""
    if _is_english_structured_text(text):
        lowered = text.lower()
        terms = "、".join(_technical_terms(text, limit=8)) or trim_text(text, 80)
        if "obligation" in lowered or "conflict" in lowered:
            return f"- 风险：`{terms}` 可能让 agent 卡在规则冲突或义务循环里，需要优先级和人工接管规则。"
        if "audit" in lowered or "log" in lowered:
            return f"- 风险：`{terms}` 可能只留下形式化日志，却没有捕捉真正的危险动作边界。"
        return f"- 风险：围绕 `{terms}` 补失败样例，确认它不是只在理想条件下成立。"
    return f"- {text}"


def _zh_action_line(text: str) -> str:
    text = _reader_text(text)
    if not text:
        return ""
    if _is_english_structured_text(text):
        terms = "、".join(_technical_terms(text, limit=8)) or trim_text(text, 90)
        lowered = text.lower()
        if any(token in lowered for token in ("define", "schema", "triples", "input", "output")):
            return f"- 先把 `{terms}` 写成明确的数据结构、输入/输出和失败样例。"
        if any(token in lowered for token in ("write", "implement", "build", "prototype")):
            return f"- 实现一个围绕 `{terms}` 的最小原型，并保留配置、日志和失败样例。"
        if any(token in lowered for token in ("run", "compare", "evaluate", "metric", "benchmark")):
            return f"- 运行 `{terms}` 的对照实验，比较 baseline、机制版本和 ablation 的指标。"
        return f"- 将 `{terms}` 落成一个可执行步骤，并记录证据、输出和失败条件。"
    return f"- {text}"


def _zh_brief_sentence(text: str, *, kind: str, record: SignalRecord) -> str:
    text = _reader_text(text)
    if not text or not _is_english_structured_text(text):
        return text
    terms = "、".join(_technical_terms(text, limit=8)) or _reader_text(record.title, fallback="本条记录")
    if kind == "core":
        return (
            f"这条记录的价值不在 headline 本身，而在于把 `{terms}` 转成一个可复现、可度量、可回收的研究对象。"
            "Research Brief 应从这里继续追问：它能否形成稳定方法、实验指标和可迁移工作流。"
        )
    if kind == "background":
        return (
            f"背景上，需要把 `{terms}` 放回原文、作者、相关论文、代码实现、独立讨论和失败案例里看；"
            "只有这样才能判断它是一次孤立更新，还是正在形成可持续研究路线。"
        )
    if kind == "mechanism":
        return (
            f"机制上，先把 `{terms}` 拆成证据捕获、baseline、指标、ablation、失败样例和复现入口；"
            "如果这些环节不能被独立检查，它就只能留在候选观察，而不能写成正式研究判断。"
        )
    return text


def _first_record_experiment(record_insight: dict[str, Any], artifact: dict[str, Any]) -> dict[str, Any]:
    source = (
        record_insight.get("experiment_blueprints")
        if isinstance(record_insight.get("experiment_blueprints"), list)
        else artifact.get("experiment_blueprints")
        if isinstance(artifact.get("experiment_blueprints"), list)
        else []
    )
    for item in source:
        if isinstance(item, dict) and str(item.get("title") or "").strip():
            return item
    return {}


def _record_hypothesis_titles(record_insight: dict[str, Any], artifact: dict[str, Any], *, limit: int = 3) -> list[str]:
    source = (
        record_insight.get("invention_hypotheses")
        if isinstance(record_insight.get("invention_hypotheses"), list)
        else artifact.get("invention_hypotheses")
        if isinstance(artifact.get("invention_hypotheses"), list)
        else []
    )
    titles: list[str] = []
    for item in source:
        title = ""
        if isinstance(item, dict):
            title = str(item.get("title") or item.get("claim") or "").strip()
        else:
            title = str(item or "").strip()
        if title:
            titles.append(title)
        if len(titles) >= limit:
            break
    return titles


def _record_gap_items(record_insight: dict[str, Any], artifact: dict[str, Any], *, limit: int = 3) -> list[str]:
    source = (
        record_insight.get("novelty_gap_map")
        if isinstance(record_insight.get("novelty_gap_map"), dict)
        else artifact.get("novelty_gap_map")
        if isinstance(artifact.get("novelty_gap_map"), dict)
        else {}
    )
    gaps: list[str] = []
    for key in ("gaps", "ignored_variables"):
        value = source.get(key)
        if not isinstance(value, list):
            continue
        for item in value:
            text = _reader_text(item)
            if text:
                gaps.append(text)
            if len(gaps) >= limit:
                return gaps
    return gaps


def _analysis_quality_score(analysis: AnalysisArtifact) -> float:
    try:
        return float(analysis.quality.get("weighted_score") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _analysis_chunk_count(analysis: AnalysisArtifact) -> int:
    context = analysis.artifact.get("source_document_context")
    if not isinstance(context, dict):
        context = analysis.artifact.get("source_document_reading") if isinstance(analysis.artifact.get("source_document_reading"), dict) else {}
    try:
        return int(context.get("chunk_count") or len(context.get("chunks") or []))
    except (TypeError, ValueError):
        return 0


def _topic_analysis_is_reader_ready(analysis: AnalysisArtifact) -> bool:
    if str(analysis.status).startswith("blocked"):
        return False
    if _analysis_chunk_count(analysis) <= 0:
        return False
    artifact = analysis.artifact
    return bool(
        artifact.get("research_problem_reframe")
        or artifact.get("invention_hypotheses")
        or artifact.get("experiment_blueprints")
        or artifact.get("method_transfer_candidates")
    )


def _reader_ready_topic_analyses(
    analysis_by_topic: dict[str, AnalysisArtifact],
    *,
    limit: int = 5,
) -> list[AnalysisArtifact]:
    candidates = [analysis for analysis in analysis_by_topic.values() if _topic_analysis_is_reader_ready(analysis)]
    return sorted(
        candidates,
        key=lambda item: (_analysis_quality_score(item), _analysis_chunk_count(item), item.topic_title),
        reverse=True,
    )[:limit]


def _topic_source_titles(analysis: AnalysisArtifact, *, limit: int = 4) -> list[str]:
    links = analysis.artifact.get("source_links")
    if not isinstance(links, list):
        return []
    titles: list[str] = []
    for item in links:
        if not isinstance(item, dict):
            continue
        if not _topic_link_is_relevant(analysis, item):
            continue
        title = _reader_text(item.get("title") or item.get("url"))
        url = _reader_text(item.get("url"))
        if _topic_link_is_noisy_index(title, url):
            continue
        if title and url:
            titles.append(f"[{title}]({url})")
        elif title:
            titles.append(title)
        if len(titles) >= limit:
            break
    return titles


def _topic_link_is_noisy_index(title: str, url: str) -> bool:
    text = f"{title} {url}".lower()
    return (
        "arxiv query:" in text
        or "export.arxiv.org/api/query" in text
        or title.lower().strip() in {"news", "blog", "newsroom"}
    )


def _topic_link_is_relevant(analysis: AnalysisArtifact, item: dict[str, Any]) -> bool:
    if analysis.topic_id not in {"topic_ai_capital", "topic_policy_finance"}:
        return True
    source_type = str(item.get("source_type") or "").lower()
    text = " ".join(str(item.get(key) or "") for key in ("title", "url", "source_name", "source_type"))
    return (
        source_type.startswith("market")
        or "finance.yahoo.com" in text.lower()
        or "funding" in text.lower()
        or _finance_topic_text_relevant(text)
    )


def _topic_chunk_is_relevant(analysis: AnalysisArtifact, chunk: dict[str, Any]) -> bool:
    if _topic_link_is_noisy_index(str(chunk.get("title") or ""), str(chunk.get("source_url") or "")):
        return False
    if analysis.topic_id not in {"topic_ai_capital", "topic_policy_finance"}:
        return True
    text = " ".join(str(chunk.get(key) or "") for key in ("title", "source_url", "excerpt"))
    return "finance.yahoo.com" in text.lower() or "funding" in text.lower() or _finance_topic_text_relevant(text)


def _topic_context_chunks(analysis: AnalysisArtifact, *, limit: int = 4) -> list[dict[str, Any]]:
    context = analysis.artifact.get("source_document_context")
    if not isinstance(context, dict):
        return []
    chunks = context.get("chunks")
    if not isinstance(chunks, list):
        return []
    selected: list[dict[str, Any]] = []
    for chunk in chunks:
        if not isinstance(chunk, dict) or not _topic_chunk_is_relevant(analysis, chunk):
            continue
        quality = chunk.get("content_quality")
        if isinstance(quality, dict):
            status = str(quality.get("status") or "").lower()
            score = quality.get("score")
            try:
                score_value = float(score)
            except (TypeError, ValueError):
                score_value = 1.0
            if status in {"low_information", "blocked", "failed"} or score_value < 0.35:
                continue
        excerpt = _reader_text(chunk.get("excerpt"), min_len=20)
        if not excerpt:
            continue
        selected.append(chunk)
        if len(selected) >= limit:
            break
    return selected


def _clean_topic_excerpt(chunk: dict[str, Any]) -> str:
    title = _reader_text(chunk.get("title"))
    excerpt = _reader_text(chunk.get("excerpt"), min_len=20)
    if not excerpt:
        return ""
    if title:
        excerpt = re.sub(rf"^#?\s*{re.escape(title)}\s*", "", excerpt).strip()
    excerpt = re.sub(r"^https?://\S+\s*", "", excerpt).strip()
    excerpt = re.sub(r"\bMarket time:\s*\d+\b", "", excerpt).strip()
    if "Symbol:" in excerpt and "Price:" in excerpt:
        symbol = re.search(r"\bSymbol:\s*([A-Z^.\-]+)", excerpt)
        price = re.search(r"\bPrice:\s*([0-9.,]+)\s*([A-Z]{3})?", excerpt)
        change = re.search(r"\bChange percent:\s*([-0-9.]+)", excerpt)
        parts: list[str] = []
        if symbol:
            parts.append(f"symbol {symbol.group(1)}")
        if price:
            currency = f" {price.group(2)}" if price.group(2) else ""
            parts.append(f"price {price.group(1)}{currency}")
        if change:
            try:
                parts.append(f"change {float(change.group(1)):+.2f}%")
            except ValueError:
                parts.append(f"change {change.group(1)}%")
        if parts:
            return f"{title} market snapshot: " + ", ".join(parts)
    excerpt = re.sub(r"\s+", " ", excerpt)
    return trim_text(excerpt, 220)


def _topic_mechanism_text(analysis: AnalysisArtifact) -> str:
    chunks = _topic_context_chunks(analysis, limit=3)
    if chunks:
        entries: list[str] = []
        for chunk in chunks:
            title = _reader_text(chunk.get("title"), fallback="材料")
            excerpt = _clean_topic_excerpt(chunk)
            if excerpt:
                entries.append(f"{title}：{excerpt}")
        if entries:
            if analysis.topic_id in {"topic_ai_capital", "topic_policy_finance"}:
                return "当前证据主要来自市场、融资或产业链材料；下一步要补公司披露、宏观变量和供需约束：" + "；".join(entries)
            return "当前已读到的核心材料包括：" + "；".join(entries)
    raw = _reader_text(analysis.artifact.get("mechanism_explanation"))
    if raw and not _is_generic_topic_fallback_text(raw):
        return raw
    return ""


def _topic_hypothesis_lines(analysis: AnalysisArtifact, *, limit: int = 3) -> list[str]:
    items = analysis.artifact.get("invention_hypotheses") or analysis.artifact.get("hypotheses")
    if not isinstance(items, list):
        return []
    lines: list[str] = []
    for item in items:
        if isinstance(item, dict):
            title = _reader_text(item.get("title") or item.get("claim"))
            observation = _reader_text(item.get("predicted_observation") or item.get("disconfirming_evidence"))
            if _is_generic_topic_fallback_text(f"{title} {observation}") and analysis.topic_id not in {"topic_agent_runtime", "topic_human_loop_artifacts", "topic_research_workflow"}:
                continue
            if title and observation:
                lines.append(f"- {title}：{observation}")
            elif title:
                line = _zh_hypothesis_line(title)
                if line:
                    lines.append(line)
        else:
            line = _zh_hypothesis_line(_reader_text(item))
            if _is_generic_topic_fallback_text(line) and analysis.topic_id not in {"topic_agent_runtime", "topic_human_loop_artifacts", "topic_research_workflow"}:
                continue
            if line:
                lines.append(line)
        if len(lines) >= limit:
            break
    return lines


def _topic_experiment_lines(analysis: AnalysisArtifact, *, limit: int = 2) -> list[str]:
    items = analysis.artifact.get("experiment_blueprints")
    if not isinstance(items, list):
        return []
    lines: list[str] = []
    count = 0
    for item in items:
        if not isinstance(item, dict):
            continue
        combined = " ".join(str(item.get(key) or "") for key in ("title", "dataset", "evaluation_metric", "metric", "minimal_experiment", "code_plan"))
        if _is_generic_topic_fallback_text(combined) and analysis.topic_id not in {"topic_agent_runtime", "topic_human_loop_artifacts", "topic_research_workflow"}:
            continue
        if analysis.topic_id in {"topic_ai_capital", "topic_policy_finance"} and not _finance_topic_text_relevant(combined):
            continue
        title = _topic_experiment_title(analysis, _reader_text(item.get("title"), fallback="未命名实验"))
        dataset = _topic_dataset_reader_text(analysis, _reader_text(item.get("dataset")))
        metric = _reader_text(item.get("evaluation_metric") or item.get("metric"))
        falsification = _reader_text(item.get("falsification_criteria") or item.get("falsification"))
        lines.append(f"- {title}")
        count += 1
        if dataset:
            lines.append(f"  - 数据 / 任务：{dataset}")
        metric_line = _zh_metric_line(metric)
        if metric_line:
            lines.append(metric_line)
        falsification_line = _zh_falsification_line(falsification)
        if falsification_line:
            lines.append(falsification_line)
        if count >= limit:
            break
    return lines


def _topic_experiment_title(analysis: AnalysisArtifact, title: str) -> str:
    topic = TOPIC_CN.get(analysis.topic_id, analysis.topic_title)
    lowered = str(title or "").lower()
    if lowered.startswith("1-day smoke test"):
        return f"1 天 smoke test：验证 `{topic}` 的最小 claim"
    if lowered.startswith("1-week reproduction"):
        return f"1 周复现与 ablation：确认 `{topic}` 的边界条件"
    if lowered.startswith("research extension"):
        return f"1-2 月研究扩展：把 `{topic}` 推到新任务或新 benchmark"
    return title


def _topic_dataset_reader_text(analysis: AnalysisArtifact, dataset: str) -> str:
    lowered = str(dataset or "").lower()
    if not dataset:
        return ""
    if "small reasoning/debugging task suite" in lowered:
        return "小型 reasoning/debugging 任务集，要求保留可检查的中间状态和失败样例。"
    if "small public fixture" in lowered:
        topic = TOPIC_CN.get(analysis.topic_id, analysis.topic_title)
        return f"`{topic}` 的小型公开 fixture：包含正例、反例、困难样例和可人工检查输出。"
    if _is_english_structured_text(dataset):
        terms = "、".join(_technical_terms(dataset, limit=6)) or dataset
        return f"围绕 `{terms}` 构造小型可复现实验集。"
    return dataset


def _finance_topic_text_relevant(text: str) -> bool:
    lowered = str(text or "").lower()
    return any(
        token in lowered
        for token in (
            "market",
            "finance",
            "equity",
            "stock",
            "price",
            "capex",
            "earnings",
            "guidance",
            "rates",
            "liquidity",
            "tax",
            "section 174",
            "supply",
            "gpu",
            "datacenter",
            "cloud",
            "valuation",
            "shareholder",
            "ai infra",
            "ai infrastructure",
            "crypto",
        )
    ) or any(token in str(text or "") for token in ("金融", "股价", "财报", "利率", "税法", "算力", "数据中心", "供应链", "资本开支"))


def _is_generic_topic_fallback_text(text: str) -> bool:
    lowered = str(text or "").lower()
    return any(
        marker in lowered
        for marker in (
            "one-off signal",
            "verifier quality may matter",
            "method transfer can reveal",
            "failure cases may be more valuable",
            "fixture suite of long-running agent tasks",
            "long-running, ai",
            "long-running ai",
            "artifact_centered_agent_loop",
            "concrete personal research loop",
            "small public fixture matching the original claim",
            "read the frontier signal",
            "translate the research workflow loop",
        )
    )


def _topic_reader_question(analysis: AnalysisArtifact, raw_question: str) -> str:
    topic_id = analysis.topic_id
    use_topic_default = (
        not raw_question
        or _is_generic_topic_fallback_text(raw_question)
        or (_is_english_structured_text(raw_question) and topic_id != "topic_agent_runtime")
    )
    if raw_question and not use_topic_default:
        return raw_question
    if topic_id in {"topic_ai_capital", "topic_policy_finance"}:
        return "这组 AI capital / market 信号是否真的由 AI capex、GPU supply、cloud demand、利率、估值压力或税法/会计规则驱动，而不是单日价格噪声？"
    if topic_id == "topic_ai_for_science":
        return "这些 AI for Science 信号是否把 hypothesis -> experiment -> measurement 的循环变短，并能在真实论文、数据或实验工作流中复现？"
    if topic_id in {"topic_ai_infra", "topic_hosted_execution"}:
        return "这些 infra / execution 信号是在缓解具体 bottleneck，还是只是平台叙事？需要用吞吐、延迟、成本、恢复率和失败样例来验证。"
    if topic_id in {"topic_ai_research_methods", "topic_formal_reasoning", "topic_safety_runtime"}:
        return "这些方法是否提出了可迁移的评价变量、可证伪机制或新 benchmark，而不只是换一种模型/任务表述？"
    if topic_id in {"topic_agent_runtime", "topic_human_loop_artifacts", "topic_research_workflow"}:
        return "agent workflow artifacts 能否成为长任务研究和工程工作的可复现层，并降低恢复成本、错误定位成本和人工修正成本？"
    return f"{TOPIC_CN.get(topic_id, analysis.topic_title)} 是否已经形成可验证机制、可迁移方法和可执行实验，而不只是一个信息聚类？"


def _topic_personal_fit(analysis: AnalysisArtifact, raw_text: str) -> str:
    if raw_text and not _is_generic_topic_fallback_text(raw_text):
        return raw_text
    topic_id = analysis.topic_id
    if topic_id in {"topic_ai_capital", "topic_policy_finance"}:
        return "把市场快照转成 catalyst-chain 表：价格、公司披露、AI capex、供应链、利率、税法/会计、股东压力分别建证据格，避免只看涨跌。"
    if topic_id == "topic_ai_for_science":
        return "把每个科学协作信号拆成可学习的论文背景、可复现实验和可迁移工作流，优先找能服务你科研训练的最小实验。"
    if topic_id in {"topic_ai_research_methods", "topic_formal_reasoning", "topic_safety_runtime"}:
        return "把方法信号转成一个小 benchmark：定义 baseline、ablation、失败样例和可复现指标，再决定是否沉淀为 StudyOS 研究项目。"
    if topic_id in {"topic_ai_infra", "topic_hosted_execution"}:
        return "把 infra/execution 信号拆成 bottleneck、系统约束、成本、延迟、吞吐和失败样例，再决定它能否转成模型编排、推理服务或自动化运行环境的可复现实验。"
    if topic_id in {"topic_agent_runtime", "topic_human_loop_artifacts", "topic_research_workflow"}:
        return "把 agent/workflow 信号转成一个可运行 loop：输入上下文、工具权限、状态持久化、失败恢复、质量门和报告输出逐项验证，而不是只停留在工具更新描述。"
    return raw_text


def _topic_digest_intro(analysis: AnalysisArtifact) -> str:
    topic_id = analysis.topic_id
    if topic_id in {"topic_ai_capital", "topic_policy_finance"}:
        return (
            "这组信号的价值不在单日涨跌，而在它可能揭示 AI 资本开支、算力供给、利率、税法/会计规则和公司财报压力之间的连锁反应。"
        )
    if topic_id == "topic_ai_for_science":
        return (
            "这组信号指向 AI 进入科学发现流程的具体环节：从提出假设，到设计实验、调用模型、获得测量结果，再进入下一轮验证。"
        )
    if topic_id in {"topic_ai_infra", "topic_hosted_execution"}:
        return (
            "这组信号要按工程约束来读：它是否真正降低训练、推理、部署或长任务执行的成本，而不是只增加一个平台叙事。"
        )
    if topic_id in {"topic_ai_research_methods", "topic_formal_reasoning", "topic_safety_runtime"}:
        return (
            "这组信号需要被转成可证伪的问题：它到底改变了评价变量、搜索过程、验证机制，还是只是换了任务表述。"
        )
    if topic_id in {"topic_agent_runtime", "topic_human_loop_artifacts", "topic_research_workflow"}:
        return (
            "这组信号围绕长任务 agent / research workflow 的可复现性展开，重点是上下文、工具、状态、恢复和人类审查如何构成一个闭环。"
        )
    return "这组信号已经形成一个值得继续追踪的研究簇，重点是从多个来源中抽出机制、假设、实验入口和下一轮探索任务。"


def _topic_transfer_lines(analysis: AnalysisArtifact, *, limit: int = 2) -> list[str]:
    items = analysis.artifact.get("method_transfer_candidates")
    if not isinstance(items, list):
        return []
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        method = _reader_text(item.get("method"), fallback="可迁移方法")
        target = _reader_text(item.get("target_domain"))
        how = _reader_text(item.get("how_to_try"))
        if _is_generic_topic_fallback_text(f"{method} {target} {how}") and analysis.topic_id not in {"topic_agent_runtime", "topic_human_loop_artifacts", "topic_research_workflow"}:
            continue
        if analysis.topic_id in {"topic_ai_capital", "topic_policy_finance"} and not _finance_topic_text_relevant(f"{method} {target} {how}"):
            continue
        line = f"- `{method}`"
        if target:
            line += f" -> {target}"
        if how:
            line += f"：{_topic_transfer_reader_text(analysis, method, target, how)}"
        lines.append(line)
        if len(lines) >= limit:
            break
    return lines


def _topic_transfer_reader_text(analysis: AnalysisArtifact, method: str, target: str, how: str) -> str:
    text = str(how or "").strip()
    lowered = text.lower()
    if "translate the safety and interpretability runtime loop" in lowered:
        return "把可解释 runtime 拆成可观察状态、trajectory faithfulness、失败定位和人工调试成功率，再迁移到模型调试或 alignment evaluation。"
    if "translate the research workflow loop" in lowered:
        topic = TOPIC_CN.get(analysis.topic_id, analysis.topic_title)
        return f"把 `{topic}` 拆成 evidence pack、baseline、verifier、失败样例和复现实验，而不是只写成阅读摘要。"
    if _is_english_structured_text(text):
        terms = "、".join(_technical_terms(text, limit=6)) or (target or method)
        return f"围绕 `{terms}` 设计一个最小迁移实验，先验证它是否比直接 baseline 更稳定。"
    return text


def _topic_next_task_lines(analysis: AnalysisArtifact, *, limit: int = 3) -> list[str]:
    items = analysis.artifact.get("next_build_tasks") or analysis.artifact.get("next_exploration_tasks")
    if not isinstance(items, list):
        return []
    lines: list[str] = []
    for item in items:
        if isinstance(item, dict):
            title = _reader_text(item.get("title") or item.get("query") or item.get("task"))
            task_type = _reader_text(item.get("task_type"))
            if analysis.topic_id in {"topic_ai_capital", "topic_policy_finance"} and not _finance_topic_text_relevant(f"{title} {task_type}"):
                continue
            if title and task_type:
                lines.append(f"- `{task_type}`：{_topic_task_reader_text(analysis, task_type, title)}")
            elif title:
                lines.append(f"- {title}")
        else:
            text = _reader_text(item)
            if text:
                lines.append(f"- {text}")
        if len(lines) >= limit:
            break
    return lines


RESEARCH_ACTION_LABELS = {
    "investigate_evidence": "补充证据",
    "trace_paper_lineage": "追踪论文谱系",
    "expand_people_graph": "扩展人物 / 实验室图谱",
    "transfer_method": "迁移方法",
    "build_prototype": "构建原型",
    "run_experiment": "运行实验",
    "build_learning_module": "构建学习模块",
    "monitor_forecast": "建立预测监控",
    "adopt_system_method": "吸收系统方法",
}


def _topic_research_action_lines(
    analysis: AnalysisArtifact,
    *,
    categories: tuple[str, ...],
    limit: int = 6,
    evidence_id: str = "",
) -> list[str]:
    actions = analysis.artifact.get("research_actions")
    if not isinstance(actions, dict):
        return []
    selected: list[dict[str, Any]] = []
    for category in categories:
        values = actions.get(category)
        if isinstance(values, list):
            selected.extend(item for item in values if isinstance(item, dict))
    lines: list[str] = []
    rendered_count = 0
    for item in selected:
        evidence_ids = {str(value) for value in item.get("evidence_ids", []) if str(value)}
        if evidence_id and evidence_ids and evidence_id not in evidence_ids:
            continue
        kind = str(item.get("action_kind") or "research_action")
        label = RESEARCH_ACTION_LABELS.get(kind, kind)
        objective = _reader_text(item.get("objective") or item.get("title"))
        summary = _reader_text(item.get("execution_summary"))
        status = str(item.get("status") or "")
        if not objective:
            continue
        line = f"- **{label}**：{objective}"
        if summary and summary != objective:
            line += f" 结果：{summary}"
        elif status:
            status_label = {
                "delegated": "已委派给受控执行链",
                "running": "执行中",
                "queued_next_cycle": "已排入下一周期",
                "resumed": "已恢复执行",
            }.get(status, status)
            line += f"（{status_label}）"
        lines.append(line)
        rendered_count += 1
        artifact_paths = [str(path) for path in item.get("artifact_paths", []) if str(path)]
        for artifact_path in artifact_paths[:2]:
            artifact_name = Path(artifact_path).name or "研究产物"
            lines.append(f"  - [{artifact_name}]({artifact_path})")
        if rendered_count >= limit:
            break
    return lines


def _topic_task_reader_text(analysis: AnalysisArtifact, task_type: str, title: str) -> str:
    topic = TOPIC_CN.get(analysis.topic_id, analysis.topic_title)
    normalized = str(task_type or "").strip().lower()
    if normalized == "build_fixture":
        return f"建立 `{topic}` 的小型 fixture/样例集：包含正例、反例、困难样例和可人工检查的期望输出。"
    if normalized == "implement_baseline":
        return f"实现 `{topic}` 的 baseline runner：先用最朴素方法跑通，再和 search / verifier / agent loop 变体对比。"
    if normalized == "run_ablation":
        return f"运行 `{topic}` 的 ablation：去掉 verifier、减少搜索预算、替换模型或移除关键上下文，观察指标是否塌陷。"
    if normalized in {"source_backfill", "backfill", "source_document_backfill"}:
        return f"为 `{topic}` 补官方原文、论文 PDF/HTML、代码、作者主页和独立评论，形成可复核 evidence pack。"
    return title


def _topic_research_digest_block(
    index: int,
    analysis: AnalysisArtifact,
    *,
    heading_level: int = 3,
) -> list[str]:
    artifact = analysis.artifact
    heading = "#" * max(3, min(5, heading_level))
    title = TOPIC_CN.get(analysis.topic_id, analysis.topic_title)
    reframe = artifact.get("research_problem_reframe") if isinstance(artifact.get("research_problem_reframe"), dict) else {}
    question = _topic_reader_question(analysis, _reader_text(reframe.get("research_question") or reframe.get("why_this_is_research")))
    mechanism = _topic_mechanism_text(analysis)
    personal_fit = artifact.get("personal_research_fit") if isinstance(artifact.get("personal_research_fit"), dict) else {}
    personal = _topic_personal_fit(
        analysis,
        _reader_text(personal_fit.get("why_it_matters_for_user") or personal_fit.get("project_seed")) if isinstance(personal_fit, dict) else "",
    )
    sources = _topic_source_titles(analysis)
    lines = [
        f"{heading} {index}. {title}",
        "",
        _topic_digest_intro(analysis),
        "",
    ]
    if sources:
        lines.append("证据入口：" + "；".join(sources))
        lines.append("")
    if question:
        lines.append(_zh_research_question_line(question))
    if mechanism:
        lines.append(f"- 机制 / 背景：{trim_text(mechanism, 360)}")
    if personal:
        lines.append(f"- 对我的研究价值：{trim_text(personal, 260)}")
    hypotheses = _topic_hypothesis_lines(analysis)
    if hypotheses:
        lines.extend(["", "#### 可验证假设", "", *hypotheses])
    transfers = _topic_transfer_lines(analysis)
    if transfers:
        lines.extend(["", "#### 方法迁移", "", *transfers])
    experiments = _topic_experiment_lines(analysis)
    if experiments:
        lines.extend(["", "#### 实验入口", "", *experiments])
    tasks = _topic_next_task_lines(analysis)
    if tasks:
        lines.extend(["", "#### 下一轮动作", "", *tasks])
    completed_actions = _topic_research_action_lines(
        analysis,
        categories=("completed_actions",),
    )
    if completed_actions:
        lines.extend(["", "#### 已完成的研究工作", "", *completed_actions])
    running_actions = _topic_research_action_lines(
        analysis,
        categories=("delegated_actions", "active_actions"),
    )
    if running_actions:
        lines.extend(["", "#### 正在推进的研究动作", "", *running_actions])
    blocked_actions = _topic_research_action_lines(
        analysis,
        categories=("blocked_actions",),
    )
    if blocked_actions:
        lines.extend(["", "#### 被质量门挡住的动作", "", *blocked_actions])
    lines.append("")
    return lines


def _research_brief_record_block(
    index: int,
    record: SignalRecord,
    analysis: AnalysisArtifact,
    record_insight: dict[str, Any],
    *,
    heading_level: int = 4,
) -> list[str]:
    artifact = analysis.artifact
    reading = (
        record_insight.get("source_document_reading")
        if isinstance(record_insight.get("source_document_reading"), dict)
        else _record_specific_source_reading(record, analysis)
    )
    profile = record_insight.get("domain_profile") if isinstance(record_insight.get("domain_profile"), dict) else {}
    reframe = (
        record_insight.get("research_problem_reframe")
        if isinstance(record_insight.get("research_problem_reframe"), dict)
        else artifact.get("research_problem_reframe")
        if isinstance(artifact.get("research_problem_reframe"), dict)
        else {}
    )
    question = _reader_text(reframe.get("research_question"))
    core = _zh_brief_sentence(
        _reader_brief_text(record_insight, "core_judgment") or _record_background(record, reading),
        kind="core",
        record=record,
    )
    background = _zh_brief_sentence(
        _reader_brief_text(record_insight, "event_background") or _record_context_background(record, reading, profile),
        kind="background",
        record=record,
    )
    mechanism = _zh_brief_sentence(
        _reader_brief_text(record_insight, "mechanism_walkthrough")
        or _reader_text(record_insight.get("mechanism_explanation"))
        or _mechanism_for_record(record, artifact),
        kind="mechanism",
        record=record,
    )
    opportunity = _reader_brief_text(record_insight, "research_opportunity")
    experiment_path = _reader_brief_text(record_insight, "experiment_path")
    personal_action_path = _reader_brief_text(record_insight, "personal_action_path")
    watchpoints = _reader_brief_list(record_insight, "uncertainty_watchpoints", limit=3)
    experiment = _first_record_experiment(record_insight, artifact)
    source_links = _analysis_source_links(record, analysis)
    heading = "#" * max(3, min(5, heading_level))
    lines = [
        f"{heading} {index}. {record.title}",
        "",
        core,
        "",
        f"- 主题：{_topic_labels((_display_topic_for_record(record, record_insight),), chinese=True)}",
    ]
    if background and background != core:
        lines.append(f"- 背景脉络：{background}")
    if mechanism:
        lines.append(f"- 机制拆解：{mechanism}")
    lines.append(_zh_research_question_line(question, reader_opportunity=opportunity))
    for gap in _record_gap_items(record_insight, artifact, limit=2):
        gap_line = _zh_gap_line(gap)
        if gap_line:
            lines.append(gap_line)
    for hypothesis in _record_hypothesis_titles(record_insight, artifact, limit=2):
        hypothesis_line = _zh_hypothesis_line(hypothesis)
        if hypothesis_line:
            lines.append(hypothesis_line)
    if experiment:
        title = _reader_text(experiment.get("title"))
        metric = _reader_text(experiment.get("evaluation_metric") or experiment.get("metric"))
        falsification = _reader_text(experiment.get("falsification_criteria") or experiment.get("falsification"))
        if title:
            if _is_english_structured_text(title):
                terms = "、".join(_technical_terms(title, limit=6)) or title
                lines.append(f"- 实验路径：先围绕 `{terms}` 做一个最小对照实验，确认它能产出可复现差异。")
            else:
                lines.append(f"- 实验路径：{title}")
        if experiment_path:
            lines.append(f"- 具体做法：{experiment_path}")
        metric_line = _zh_metric_line(metric)
        if metric_line:
            lines.append(metric_line)
        falsification_line = _zh_falsification_line(falsification)
        if falsification_line:
            lines.append(falsification_line)
    elif experiment_path:
        lines.append(f"- 实验路径：{experiment_path}")
    if personal_action_path:
        lines.append(f"- 对我的学习 / 项目：{personal_action_path}")
    for watchpoint in watchpoints:
        risk_line = _zh_risk_line(watchpoint)
        if risk_line:
            lines.append(risk_line)
    if source_links:
        lines.extend(["", *source_links[:3]])
    else:
        lines.append("")
        lines.append(f"[{record.source_name or record.source_id}]({record.source_url})" if record.source_url else f"{record.source_name or record.source_id}")
    lines.append("")
    return lines


def _record_context_background(
    record: SignalRecord,
    source_reading: dict[str, Any],
    domain_profile: dict[str, Any],
) -> str:
    domain = str(domain_profile.get("domain") or "").strip()
    question = _reader_text(domain_profile.get("research_question"))
    dataset = _reader_text(domain_profile.get("dataset"))
    metric = _reader_text(domain_profile.get("metric"))
    title_text = f"{record.title} {record.summary} {domain}".lower()
    if "developer" in domain.lower() or "agent runtime" in domain.lower() or "cloud agent" in title_text:
        return (
            "背景上，这类更新要放进 coding agent / developer platform 的竞争线里看：真正的问题不是“又发了一个功能”，"
            "而是它是否改变任务分派、模型路由、远程执行、状态保存、权限边界、失败恢复和成本结构。"
        )
    if _finance_relevant_domain(domain) or _event_route(record) == "infra_market":
        return (
            "背景上，这类信号要放进 AI infra 的资本链条里看：价格或单点新闻只有在连接到 capex、供给、订单、"
            "利率、税法、云合同、利润率和产业约束时，才会变成可研究的 catalyst。"
        )
    if "text-to-speech" in title_text or "speech" in domain.lower():
        return (
            "背景上，style-captioned TTS 已经把自然语言 prompt 变成语音风格控制界面，但 prompt 中哪些词真正控制音色、"
            "韵律和声学输出仍然不透明；这条记录的价值在于把“生成结果不好”改写成可定位、可编辑、可评估的 attribution 问题。"
        )
    if "mixture-of-experts" in domain.lower() or "moe" in title_text:
        return (
            "背景上，MoE 的风险不只在单个 expert 是否校准，而在 router 遇到 distribution shift 时会改变专家组合；"
            "因此整体不确定性可能来自 expert calibration、router confidence 和子群体误差集中三者的交互。"
        )
    if "biomedical" in domain.lower() or "ontology" in title_text:
        return (
            "背景上，生物医学数据复用的瓶颈常常不是缺少模型，而是 metadata 不完整、不符合标准、难以机器读取；"
            "ontology-constrained agent 的研究价值在于把 FAIR metadata 从人工整理变成可验证的抽取和纠错流程。"
        )
    if "recommendation" in domain.lower() or "user interest" in title_text:
        return (
            "背景上，生成式推荐的难点是如何把分散、长期、会变化的用户兴趣和 item 语义压缩进可更新的记忆表示；"
            "这条记录应连接到个人研究 taste model、私有 feed 排序和 StudyOS memory 的实现问题。"
        )
    if question:
        parts = [f"背景上，它已经可以被收束成一个研究问题：{question}"]
        if dataset:
            parts.append(f"最小证据面应落到 `{dataset}`。")
        if metric:
            parts.append(f"判断它是否有价值，需要看 `{metric}`，而不是只看标题热度。")
        return "".join(parts)
    digest = _reader_text(source_reading.get("content_digest")) or _reader_text(record.summary)
    if digest:
        return f"背景上，这条记录还需要从原文、作者、相关论文、代码和复现实验中补足上下文；当前可读摘要是：{trim_text(digest, 360)}"
    return "背景上，这条记录目前只有最小原文证据；下一轮需要补作者、论文谱系、代码入口、benchmark 和独立讨论。"


def _record_lab_strategy_text(record: SignalRecord, record_insight: dict[str, Any]) -> str:
    title_text = f"{record.title} {record.summary}".lower()
    source = record.source_name or record.source_id or "the source"
    if any(token in title_text for token in ("gemini", "antigravity", "google i/o", "google ai studio")):
        return (
            "这更像 Google developer platform 的路线信号：用高速模型做执行引擎，用 Antigravity / Gemini API / AI Studio "
            "承接工具和交付界面。研究上要观察的不是发布会本身，而是 Google 是否在把 agentic coding、应用生成、模型路由和云端执行合成一个稳定 runtime。"
        )
    if "copilot cloud agent" in title_text or "github" in source.lower():
        return (
            "这更像 GitHub / Microsoft 在 cloud agent 成本分层上的产品路线：把简单任务交给低成本模型，把复杂任务留给更强模型。"
            "后续可直接比较它和 Codex/Claude Code/OpenHands 一类 runtime 在工具权限、状态保存、回滚和审计上的差异。"
        )
    profile = record_insight.get("domain_profile") if isinstance(record_insight.get("domain_profile"), dict) else {}
    domain = str(profile.get("domain") or "record-grounded research program")
    return (
        f"把它先作为 `{domain}` 的 source strategy 信号：看发布者是否连续产出同类文档、代码、benchmark、招聘方向或研究员讨论，"
        "再判断它是一次性更新，还是稳定研究/产品路线的一部分。"
    )


def _record_paper_lineage_text(record: SignalRecord) -> str:
    title_text = f"{record.title} {record.summary} {record.source_url}".lower()
    if "arxiv.org" in title_text or "doi.org" in title_text:
        return (
            "这是一条可进入论文谱系的记录：应直接追前置工作、作者近期论文、引用/被引用、官方代码、benchmark 和复现讨论，"
            "并把每个 follow-up 连接回当前实验蓝图。"
        )
    if any(token in title_text for token in ("gemini", "antigravity", "developer", "copilot cloud agent", "github changelog")):
        return (
            "这不是论文谱系本身，而是 platform/runtime 证据。它应连接到技术文档、API changelog、示例 repo、开发者评测、"
            "以及 agent workflow / model routing / tool-use eval 的相关论文。"
        )
    return (
        "这条记录暂不直接构成论文谱系，但可以作为 topic timeline 的入口：把它连接到原始论文、技术报告、代码实现、作者说明和社区复现。"
    )


def _has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", str(text or "")))


def _english_record_reading(record: SignalRecord, source_reading: dict[str, Any]) -> str:
    claims = [str(item) for item in source_reading.get("key_claims", []) if str(item)]
    digest = str(source_reading.get("content_digest") or "").strip()
    if digest and not _has_cjk(digest):
        if claims:
            return trim_text(digest, 520) + " Key source claims: " + " ".join(trim_text(claim, 220) for claim in claims[:2])
        return trim_text(digest, 900)
    if claims:
        return "Key source claims: " + " ".join(trim_text(claim, 280) for claim in claims[:3])
    return record.summary or "Record-specific source evidence was captured, but the readable claim extraction needs another pass."


def _english_mechanism(record: SignalRecord, record_insight: dict[str, Any], artifact: dict[str, Any]) -> str:
    raw = str(record_insight.get("mechanism_explanation") or artifact.get("mechanism_explanation") or "").strip()
    if raw and not _has_cjk(raw):
        return raw
    topic_id = _display_topic_for_record(record, record_insight)
    if topic_id == "topic_agent_runtime":
        return (
            "Read this as an agent-runtime signal: the important mechanism is whether model capability becomes a reliable "
            "workflow with context capture, tool permissions, state, recovery, audit trails, and human approval points."
        )
    if topic_id == "topic_ai_capital":
        return (
            "Read this as a catalyst chain: market repricing only matters if it connects to capex, cloud contracts, GPU supply, "
            "rates, margins, and actual AI infrastructure demand."
        )
    if topic_id == "topic_safety_runtime":
        return (
            "Read this as a runtime observability problem: the question is whether intermediate states, traces, or probes help "
            "debug, audit, and align model behavior."
        )
    if topic_id == "topic_formal_reasoning":
        return (
            "Read this as a search-plus-verification problem: the useful mechanism is decomposition into checkable steps, "
            "counterexample search, and external verification."
        )
    return (
        "Read this as a research-workflow signal: the mechanism is whether the record can be converted into evidence, "
        "a testable question, and a reproducible experiment rather than remaining a headline."
    )


def _english_lab_strategy_text(record: SignalRecord, record_insight: dict[str, Any]) -> str:
    text = f"{record.title} {record.summary}".lower()
    source = (record.source_name or record.source_id or "").lower()
    if any(token in text for token in ("gemini", "antigravity", "google i/o", "google ai studio")):
        return (
            "Treat this as a Google developer-platform strategy signal: Gemini speed, Antigravity, Gemini API, and AI Studio "
            "are being positioned as a prompt-to-production runtime. Track whether Google turns this into a stable agentic "
            "coding and application-delivery stack."
        )
    if "copilot cloud agent" in text or "github" in source:
        return (
            "Treat this as a GitHub/Microsoft cloud-agent routing signal: simpler tasks move to cheaper/faster models while "
            "harder tasks stay on stronger models. Compare its state, rollback, audit, and permission model with Codex, "
            "Claude Code, and OpenHands-style runtimes."
        )
    profile = record_insight.get("domain_profile") if isinstance(record_insight.get("domain_profile"), dict) else {}
    domain = str(profile.get("domain") or "research workflow")
    return (
        f"Treat it as a {domain} source-strategy signal: check whether the publisher continues to produce related docs, "
        "code, benchmarks, hiring signals, or researcher commentary."
    )


def _english_paper_lineage_text(record: SignalRecord) -> str:
    text = f"{record.title} {record.summary} {record.source_url}".lower()
    if "arxiv.org" in text or "doi.org" in text:
        return (
            "This can enter the paper lineage directly: trace prior work, author-group continuity, citations, code, benchmarks, "
            "and follow-up reproductions."
        )
    if any(token in text for token in ("gemini", "antigravity", "developer", "copilot cloud agent", "github changelog")):
        return (
            "This is platform/runtime evidence rather than a paper lineage node. Connect it to technical docs, API changelogs, "
            "example repos, developer evaluations, and agent workflow / model-routing papers."
        )
    return (
        "This is not yet a direct paper-lineage node, but it can become a topic-timeline entry connected to papers, technical "
        "reports, implementation repos, author notes, and community reproductions."
    )


def _research_landing_text(record: SignalRecord, record_insight: dict[str, Any], implementation_steps: list[str]) -> str:
    profile = record_insight.get("domain_profile") if isinstance(record_insight.get("domain_profile"), dict) else {}
    domain = str(profile.get("domain") or "").strip()
    question = ""
    reframe = record_insight.get("research_problem_reframe") if isinstance(record_insight.get("research_problem_reframe"), dict) else {}
    if isinstance(reframe, dict):
        question = _reader_text(reframe.get("research_question"))
    if domain or question:
        return (
            f"这条记录的落点是 `{domain or _topic_labels((_display_topic_for_record(record, record_insight),), chinese=True)}`："
            + (f"先把问题收束为“{question}”，" if question else "")
            + "再用上面的最小实验和证伪条件决定它是否值得进入长期 research backlog。"
        )
    if implementation_steps:
        return "这条记录的落点不是继续摘要，而是执行上面的第一步实验/复现任务，并把结果写回 StudyOS 与 experiment backlog。"
    return _research_lens(record, "execution")


def _english_text_item(text: str) -> str:
    replacements = {
        "Agent 执行层": "Agent Runtime",
        "研究工作流": "Research Workflow",
        "形式化推理": "Formal Reasoning",
        "AI 基础设施": "AI Infrastructure",
        "AI 资本与融资": "AI Capital",
        "安全与可解释 runtime": "Safety Runtime",
    }
    result = str(text)
    for zh, en in replacements.items():
        result = result.replace(zh, en)
    return result


def _claim_sentences_from_excerpt(text: str, *, limit: int = 5) -> list[str]:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    clean = re.sub(r"^#+\s*", "", clean)
    pieces = re.split(r"(?<=[.!?。！？])\s+", clean)
    claims: list[str] = []
    for piece in pieces:
        candidate = piece.strip()
        if len(candidate) < 45:
            continue
        if candidate.startswith("http://") or candidate.startswith("https://"):
            continue
        claims.append(trim_text(candidate, 320))
        if len(claims) >= limit:
            break
    if not claims and clean:
        claims.append(trim_text(clean, 380))
    return claims


def _record_specific_source_reading(record: SignalRecord, analysis: AnalysisArtifact) -> dict[str, Any]:
    matched = _record_matching_chunks(record, analysis)
    key_claims: list[str] = []
    evidence_excerpts: list[dict[str, str]] = []
    for chunk in matched[:6]:
        excerpt = str(chunk.get("excerpt") or "")
        for claim in _claim_sentences_from_excerpt(excerpt, limit=3):
            if claim not in key_claims:
                key_claims.append(claim)
        evidence_excerpts.append(
            {
                "title": str(chunk.get("title") or record.title),
                "source_url": str(chunk.get("source_url") or record.source_url),
                "excerpt": trim_text(excerpt, 700),
            }
        )
    digest = ""
    if key_claims:
        digest = f"原文层读取到的主要内容来自 {record.title}：" + "；".join(key_claims[:4])
    return {
        "key_claims": key_claims[:8],
        "evidence_excerpts": evidence_excerpts[:4],
        "content_digest": trim_text(digest, 1600),
    }


def _analysis_covers_record(record: SignalRecord, analysis: AnalysisArtifact) -> bool:
    if not analysis.source_event_ids:
        return False
    if record.normalized_event_id in set(analysis.source_event_ids):
        return True
    if _record_insight_for(record, analysis.artifact):
        return True
    if _record_matching_chunks(record, analysis):
        return True
    record_url = _canonical_url_key(record.source_url)
    record_title = _title_key(record.title)
    for link in analysis.artifact.get("source_links", []):
        if not isinstance(link, dict):
            continue
        if record_url and _canonical_url_key(str(link.get("url") or "")) == record_url:
            return True
        if record_title and _title_key(str(link.get("title") or "")) == record_title:
            return True
    return False


def _has_substantive_text(value: Any, *, min_len: int = 80) -> bool:
    return isinstance(value, str) and len(value.strip()) >= min_len


def _analysis_has_content_depth(analysis: AnalysisArtifact) -> bool:
    artifact = analysis.artifact
    source_context = artifact.get("source_document_context") if isinstance(artifact.get("source_document_context"), dict) else {}
    has_chunks = int(source_context.get("chunk_count") or 0) > 0
    has_source_links = bool(artifact.get("source_links"))
    has_mechanism = _has_substantive_text(artifact.get("mechanism_explanation"), min_len=80)
    reframe = artifact.get("research_problem_reframe") if isinstance(artifact.get("research_problem_reframe"), dict) else {}
    has_reframe = _has_substantive_text(reframe.get("research_question"), min_len=40)
    hypotheses = artifact.get("invention_hypotheses")
    has_hypotheses = isinstance(hypotheses, list) and len([item for item in hypotheses if isinstance(item, dict) and item.get("title")]) >= 2
    experiments = artifact.get("experiment_blueprints")
    has_experiments = isinstance(experiments, list) and any(
        isinstance(item, dict) and item.get("title") and (item.get("evaluation_metric") or item.get("metric"))
        for item in experiments
    )
    return has_chunks and has_source_links and has_mechanism and has_reframe and has_hypotheses and has_experiments


def _text_items(value: Any, *, key: str | None = None, limit: int = 5) -> list[str]:
    if not isinstance(value, list):
        return []
    items: list[str] = []
    for item in value:
        if isinstance(item, dict) and key:
            text = _reader_text(item.get(key))
        elif isinstance(item, dict):
            text = "；".join(_reader_text(part) for part in item.values() if isinstance(part, str) and _reader_text(part))
        else:
            text = _reader_text(item)
        if text:
            items.append(text)
        if len(items) >= limit:
            break
    return items


FAILURE_MODE_LABELS = {
    "topic_contamination": "分析可能借用了相邻 topic 的问题设定，需要只用本条记录的原文证据复核。",
    "headline_without_measurement": "标题听起来重要，但如果没有 baseline、metric、ablation 和失败样例，就不能升级为研究路线。",
}


def _failure_mode_items(value: Any, *, limit: int = 5) -> list[str]:
    if not isinstance(value, list):
        return []
    items: list[str] = []
    for item in value:
        if isinstance(item, dict):
            mode = str(item.get("mode") or "").strip()
            description = str(item.get("description") or "").strip()
            text = FAILURE_MODE_LABELS.get(mode) or description or mode
        else:
            text = str(item or "").strip()
            text = FAILURE_MODE_LABELS.get(text, text)
        text = _reader_text(text)
        if text:
            items.append(text)
        if len(items) >= limit:
            break
    return items


def _exploration_task_line(task: dict[str, Any]) -> str:
    task_type = str(task.get("task_type") or "exploration")
    query = str(task.get("query") or "").strip()
    rationale = str(task.get("rationale") or "").strip()
    if task_type == "record_specific_deepening":
        readable_rationale = _reader_text(rationale)
        return (
            "围绕本条记录补证据：查官方原文、作者主页、论文谱系、代码实现、benchmark、负例和独立复现；"
            + (readable_rationale if readable_rationale else "确认后再进入长期主题分析。")
        )
    if task_type == "record_insight_repair" or _is_internal_repair_task_text(query) or _is_internal_repair_task_text(rationale):
        return "补充这条记录的官方文档、代码实现、benchmark、负面案例和独立复现证据。"
    if query and rationale:
        return f"{query}。{rationale}"
    return query or rationale


def _finance_research_landing_lines(
    record: SignalRecord,
    record_insight: dict[str, Any],
    artifact: dict[str, Any],
    finance: dict[str, Any],
) -> list[str]:
    def finance_relevant_text(text: str) -> bool:
        lowered = str(text or "").lower()
        return any(
            token in lowered
            for token in (
                "market",
                "finance",
                "equity",
                "stock",
                "price",
                "capex",
                "earnings",
                "guidance",
                "rates",
                "liquidity",
                "tax",
                "section 174",
                "supply",
                "gpu",
                "datacenter",
                "cloud",
                "valuation",
                "shareholder",
                "ai infra",
                "ai infrastructure",
                "crypto",
            )
        ) or any(token in str(text or "") for token in ("金融", "股价", "财报", "利率", "税法", "算力", "数据中心", "供应链", "资本开支"))

    reframe = (
        record_insight.get("research_problem_reframe")
        if isinstance(record_insight.get("research_problem_reframe"), dict)
        else artifact.get("research_problem_reframe")
        if isinstance(artifact.get("research_problem_reframe"), dict)
        else {}
    )
    default_question = "Can this AI-linked market move be decomposed into company fundamentals, macro/policy pressure, supply-chain evidence, and AI-demand catalysts?"
    question = _reader_text(reframe.get("research_question"))
    if not finance_relevant_text(question):
        question = default_question
    hypotheses = [
        item for item in _record_hypothesis_titles(record_insight, artifact, limit=3) if finance_relevant_text(item)
    ][:2]
    experiment = _first_record_experiment(record_insight, artifact)
    if experiment and not finance_relevant_text(" ".join(str(experiment.get(key) or "") for key in ("title", "minimal_experiment", "evaluation_metric", "metric", "dataset"))):
        experiment = {}
    evidence_buckets = _finance_evidence_buckets(finance)
    bucket_label = "、".join(
        {
            "market_snapshot": "价格快照",
            "company_fundamentals": "公司基本面",
            "ai_infra_supply_chain": "AI infra / 供应链",
            "macro_policy": "宏观 / 政策",
        }.get(bucket, bucket)
        for bucket in sorted(evidence_buckets)
    )
    method_transfer_source = (
        record_insight.get("method_transfer_candidates")
        if isinstance(record_insight.get("method_transfer_candidates"), list)
        else artifact.get("method_transfer_candidates")
        if isinstance(artifact.get("method_transfer_candidates"), list)
        else []
    )
    transfer_lines: list[str] = []
    for item in method_transfer_source:
        if not isinstance(item, dict):
            continue
        target = _reader_text(item.get("target_domain") or item.get("method") or item.get("source_domain"))
        how = _reader_text(item.get("how_to_try"))
        if (target or how) and finance_relevant_text(f"{target} {how}"):
            transfer_lines.append("：".join(part for part in (target, how) if part))
        if len(transfer_lines) >= 2:
            break
    personal = record_insight.get("personal_research_fit") if isinstance(record_insight.get("personal_research_fit"), dict) else {}
    personal_text = _reader_text(personal.get("why_it_matters_for_user"))
    if not finance_relevant_text(personal_text):
        personal_text = ""
    lines = ["", "#### 研究 / 实验落点", ""]
    lines.append(_zh_research_question_line(question))
    if hypotheses:
        for hypothesis in hypotheses:
            lines.append(_zh_hypothesis_line(hypothesis))
    else:
        lines.append("- 可验证假设：把单日价格快照升级为 catalyst-chain grid 后，AI infra 相关判断会比 price-only note 更稳定、更少误判。")
    if experiment:
        title = _reader_text(experiment.get("title"))
        metric = _reader_text(experiment.get("evaluation_metric") or experiment.get("metric"))
        minimal = _reader_text(experiment.get("minimal_experiment") or experiment.get("code_plan") or experiment.get("implementation_path"))
        falsification = _reader_text(experiment.get("falsification_criteria") or experiment.get("falsification"))
        if title:
            if _is_english_structured_text(title):
                terms = "、".join(_technical_terms(title, limit=6)) or title
                lines.append(f"- 实验路径：用 `{terms}` 建一个小型对照实验，把 price-only baseline 和 catalyst-chain 版本分开评估。")
            else:
                lines.append(f"- 实验路径：{title}")
        if minimal:
            lines.append(_zh_action_line(minimal))
        metric_line = _zh_metric_line(metric)
        if metric_line:
            lines.append(metric_line)
        falsification_line = _zh_falsification_line(falsification)
        if falsification_line:
            lines.append(falsification_line)
    else:
        lines.extend(
            [
                "- 实验路径：选 10 个 AI-linked equity / crypto / infra 事件，分别写 price-only note 和 catalyst-chain note。",
                "  - 评估指标：一周后解释稳定性、催化证据命中率、误把宏观重定价写成 AI 技术催化的比例。",
                "  - 证伪条件：如果 catalyst-chain note 不能比 price-only note 更稳定，或者需要的证据长期无法补齐，就不要把这条资产写成正式 Finance Intelligence。",
            ]
        )
    if bucket_label:
        lines.append(f"- 当前证据桶：{bucket_label}。缺失的桶要进入下一轮 backfill，而不是在正文里补想象。")
    if transfer_lines:
        for item in transfer_lines:
            lines.append(f"- 方法迁移：{item}")
    else:
        lines.append("- 方法迁移：把同一套 catalyst-chain grid 复用到 AMD、TSMC、ASML、云厂商、CoreWeave/Oracle、crypto AI infra 和利率敏感科技资产。")
    if personal_text:
        lines.append(f"- 对我的研究 / 投资观察：{personal_text}")
    else:
        lines.append("- 对我的研究 / 投资观察：用这类金融链条反向约束 AI research 叙事，判断哪些技术机会来自真实算力/资本约束，哪些只是市场叙事再定价。")
    return lines


def _zh_finance_catalyst_question(question: str) -> str:
    text = _reader_text(question)
    if not text or not _is_english_structured_text(text):
        return text
    lowered = text.lower()
    if any(token in lowered for token in ("rates", "liquidity", "valuation", "macro", "dollar")):
        return "宏观/估值压力是否比公司基本面更能解释这次波动：利率、美元流动性、估值倍数或风险偏好有没有同步变化？"
    if any(token in lowered for token in ("earnings", "guidance", "fundamentals", "company")):
        return "公司基本面是否支持这次波动：财报、guidance、AI capex、订单、供给链或管理层表述有没有同步证据？"
    if any(token in lowered for token in ("capex", "gpu", "supply", "cloud", "datacenter")):
        return "AI infra 供需是否真的变化：GPU/ASIC、数据中心、电力、云合同和 hyperscaler capex 有没有可验证证据？"
    if any(token in lowered for token in ("tax", "section 174", "accounting", "layoff", "shareholder")):
        return "政策/会计/股东压力是否在传导：Section 174、R&D 资本化、裁员、margin 或股东信是否改变公司行为？"
    return "把这条英文 catalyst 问题改写成可验证证据链：价格变化、公司基本面、宏观政策、AI infra 供需和后续触发条件分别是什么？"


def _zh_finance_verification_task(task: str) -> str:
    text = _reader_text(task)
    if not text or not _is_english_structured_text(text):
        return text
    lowered = text.lower()
    if any(token in lowered for token in ("investor relations", "earnings", "capex", "guidance", "order")):
        return "阅读公司 IR、最新 earnings call、capex/order/guidance 相关表述，确认价格变化是否有公司层面的证据。"
    if any(token in lowered for token in ("amd", "tsmc", "asml", "hyperscaler", "rates", "semiconductor")):
        return "把它和 AMD、TSMC、ASML、云厂商、半导体指数、利率和美元流动性做同日/同周对照。"
    if any(token in lowered for token in ("section 174", "tax", "layoff", "shareholder")):
        return "补 Section 174 / 税法会计处理、裁员、股东压力、margin 管理和财报科目的时间线。"
    return "把该验证任务改写为可执行检查：要查哪个官方/市场/政策来源、验证什么变量、什么结果会改变结论。"


def _finance_signal_block(index: int, record: SignalRecord, analysis: AnalysisArtifact) -> list[str]:
    artifact = analysis.artifact
    record_insight = _record_insight_for(record, artifact)
    source_reading = _record_specific_source_reading(record, analysis)
    context = artifact.get("research_context", {}) if isinstance(artifact.get("research_context"), dict) else {}
    finance = _finance_policy_links_for_record(record, record_insight, analysis)
    next_tasks = [
        item
        for item in artifact.get("next_exploration_tasks", [])
        if isinstance(item, dict) and str(item.get("query") or item.get("rationale") or "")
    ]
    source_links = [f"[{record.title}]({record.source_url})"] if _is_reader_facing_source_url(record.source_url) else []
    key_claims = [
        str(item)
        for item in source_reading.get("key_claims", [])
        if str(item) and not _is_internal_trace_text(str(item))
    ]
    excerpts = [
        item
        for item in source_reading.get("evidence_excerpts", [])
        if isinstance(item, dict)
        and str(item.get("excerpt") or "")
        and not _is_internal_trace_text(str(item.get("excerpt") or ""))
    ]
    analysis_path = [_reader_text(item) for item in finance.get("analysis_path", []) if _reader_text(item)]
    market_snapshots = [
        item for item in finance.get("market_snapshots", []) if isinstance(item, dict) and str(item.get("title") or item.get("symbol") or "")
    ]
    catalyst_chain = [
        item
        for item in finance.get("catalyst_chain", [])
        if isinstance(item, dict) and _reader_text(item.get("question") or item.get("step"))
    ]
    verification_tasks = [_reader_text(item) for item in finance.get("verification_tasks", []) if _reader_text(item)]
    finance_risks = [_reader_text(item) for item in finance.get("risks", []) if _reader_text(item)]
    policy_terms = [_reader_text(item) for item in finance.get("policy_terms", []) if _reader_text(item)]
    summary = _reader_text(record.summary) or _reader_text(context.get("summary"))
    finance_summary = (
        _meaningful_finance_summary(finance)
        or "这条市场信号说明资金侧可能已经出现变化；它是否代表 AI 产业或技术路线变化，要用财报、capex、云合同、GPU 供应、利率和政策证据做交叉验证。"
    )
    lines = [
        f"### {index}. {record.title}",
        "",
        summary or finance_summary,
        "",
        "#### 市场变动",
        "",
    ]
    if key_claims:
        for claim in key_claims[:4]:
            lines.append(f"- {claim}")
    else:
        lines.append(f"- {record.summary or '市场快照已捕获；下一步用更完整行情上下文验证催化因素。'}")
    if excerpts:
        lines.extend(["", "可核查片段："])
        for excerpt in excerpts[:2]:
            title = str(excerpt.get("title") or "market source")
            text = str(excerpt.get("excerpt") or "")
            lines.append(f"- {title}：{text}")
    if market_snapshots:
        record_key = _title_key(record.title)
        record_url_key = _canonical_url_key(record.source_url)

        def snapshot_matches(snapshot: dict[str, Any]) -> bool:
            title_key = _title_key(str(snapshot.get("title") or snapshot.get("symbol") or ""))
            url_key = _canonical_url_key(str(snapshot.get("source_url") or snapshot.get("url") or ""))
            symbol = _title_key(str(snapshot.get("symbol") or ""))
            return bool(
                (record_key and (record_key == title_key or record_key == symbol))
                or (record_url_key and url_key and record_url_key == url_key)
            )

        focus_snapshot = next((snapshot for snapshot in market_snapshots if snapshot_matches(snapshot)), None)

        def append_snapshot(snapshot: dict[str, Any]) -> None:
            title = str(snapshot.get("title") or snapshot.get("symbol") or "market asset")
            symbol = str(snapshot.get("symbol") or "").strip()
            change = snapshot.get("change_percent")
            role = str(snapshot.get("ai_infra_role") or "AI-linked market indicator")
            change_text = f"{change:+.2f}%" if isinstance(change, (int, float)) else "change unknown"
            symbol_text = f" `{symbol}`" if symbol else ""
            lines.append(f"- {title}{symbol_text}：{change_text}；AI/infra 角色：{role}")

        if index == 1:
            lines.extend(["", "本轮捕获到的 AI-linked market snapshots："])
            for snapshot in market_snapshots[:6]:
                append_snapshot(snapshot)
        else:
            if focus_snapshot:
                lines.extend(["", "本条资产定位："])
                append_snapshot(focus_snapshot)
            peers = [snapshot for snapshot in market_snapshots if not snapshot_matches(snapshot)]
            if peers:
                lines.extend(["", "同日参照信号："])
                for snapshot in peers[:2]:
                    append_snapshot(snapshot)
    lines.extend(["", "#### 可能的 catalyst chain", "", finance_summary, ""])
    if catalyst_chain:
        for step in catalyst_chain:
            question = _reader_text(step.get("question") or step.get("step"))
            if not question:
                continue
            status = str(step.get("evidence_status") or "unknown")
            lines.append(f"- `{status}` {_zh_finance_catalyst_question(question)}")
    elif analysis_path:
        for step in analysis_path:
            lines.append(f"- {step}")
    else:
        lines.extend(
            [
                "- 先确认这是单日价格波动、财报预期、订单/供应链变化，还是宏观流动性推动。",
                "- 再把它连接到 AI capex、数据中心、GPU/ASIC、云平台合同和企业盈利压力。",
                "- 最后检查是否有官方财报、管理层发言、监管/税法/利率变化或供应链证据支撑。",
            ]
        )
    lines.extend(["", "#### 和 AI / research 的关系", ""])
    lines.append(
        "这类金融信号的价值不在价格本身，而在它能否提前暴露 AI 研发和部署的约束：算力供给、推理成本、云平台资本开支、企业软件预算、以及市场是否继续愿意为 AI 基础设施扩张买单。"
    )
    lines.extend(["", "#### 风险与未验证点", ""])
    if policy_terms:
        lines.append(f"- 已检测到的政策/金融线索：{', '.join(policy_terms)}。")
    if finance_risks:
        for risk in finance_risks[:4]:
            lines.append(f"- {risk}")
    else:
        lines.extend(
            [
                "- 价格波动不能单独证明技术进展或产业需求，需要官方财报、订单、capex 或供应链交叉验证。",
                "- 单一数据源只能作为 market snapshot，不能写成因果结论。",
                "- 如果同一方向在股票、债券/利率、供应链和公司公告中同时出现，才值得升级为 finance deep dive。",
            ]
        )
    lines.extend(_finance_research_landing_lines(record, record_insight, artifact, finance))
    lines.extend(["", "#### 我会直接这样跟踪和分析", ""])
    lines.extend(
        [
            "- 建立 AI-linked tickers 的日变化表：NVDA、AMD、TSMC、ASML、MSFT、GOOGL、META、AMZN、ORCL、AVGO。",
            "- 对大幅波动条目补财报、新闻稿、earnings call、capex 指引和供应链报道。",
            "- 把股票变化和技术信号连接：新模型/推理成本下降/数据中心扩张/芯片供给/云合同。",
            "- 对不能解释的波动保持 Watchlist，不写成产业判断。",
        ]
    )
    lines.extend(["", "#### 下一轮探索任务", ""])
    if verification_tasks:
        for task in verification_tasks[:5]:
            lines.append(f"- {_zh_finance_verification_task(task)}")
    else:
        lines.extend(
            [
                "- 补该资产最近一周的公司公告、财报电话会、供应链报道和同业比较。",
                "- 查同一产业链资产是否同步变化：芯片设计、晶圆代工、设备、云厂商、数据中心 REIT/电力链。",
                "- 查宏观背景：利率、美元、风险偏好、科技股资金流和大型股东/分析师观点是否形成同向压力。",
                "- 若出现财报/capex/订单证据，再升级为 finance deep dive；否则只保留为 market snapshot。",
            ]
        )
    if source_links:
        lines.append("")
        for source in source_links:
            lines.append(source)
    lines.extend(["", *_english_block(record), ""])
    return lines


def _mechanism_for_record(record: SignalRecord, artifact: dict[str, Any]) -> str:
    raw = str(artifact.get("mechanism_explanation") or "").strip()
    looks_like_excerpt = (
        raw.startswith("原文层读取")
        or "Author:" in raw
        or "主要内容来自" in raw
        or raw.count("；") >= 3
    )
    if raw and not looks_like_excerpt:
        return raw

    primary_topic = _primary_topic(record)
    artifact_topic = str(artifact.get("topic_id") or "")
    topic_primer = _research_lens(record, "primer")
    if artifact_topic and artifact_topic != primary_topic and primary_topic == "topic_safety_runtime":
        return "\n\n".join(
            [
                topic_primer,
                (
                    "这条记录当前命中了旧的 topic artifact，因此不能继续沿用 formal reasoning 的研究问题。"
                    "正确的研究问题应是：latent/diffusion-style reasoning 模型在连续潜空间中完成更多计算时，"
                    "我们还能否观察、解释和调试它的中间状态？"
                ),
                (
                    "第一轮实验应比较三类可解释性：variable transparency（中间状态是否能被语义化）、"
                    "algorithm transparency（轨迹是否能还原成可理解步骤）、debug transparency（错误能否定位到状态或步骤）。"
                    "最小实验是取一组可控 reasoning/debugging tasks，记录 token 模型、latent/diffusion 模型和带 probe/decoder 变体的中间状态可读性。"
                ),
                (
                    "下一轮需要重跑 `topic_safety_runtime` 的深度分析，把这篇论文从 formal reasoning 污染中分离出来，"
                    "并补作者/实验室、相关 interpretability 论文、代码、probe 方法和安全评估指标。"
                ),
            ]
        )

    research_reframe = artifact.get("research_problem_reframe")
    paper_lineage = artifact.get("paper_lineage")
    reproduction = artifact.get("reproduction_plan")
    experiments = artifact.get("experiment_blueprints")
    parts = [topic_primer]
    research_question = _reader_text(research_reframe.get("research_question")) if isinstance(research_reframe, dict) else ""
    if research_question:
        parts.append(f"把这条信息转成研究问题，就是：{research_question}")
    lineage_summary = _reader_text(paper_lineage.get("lineage_summary")) if isinstance(paper_lineage, dict) else ""
    if lineage_summary:
        parts.append(f"论文谱系上，它需要这样读：{lineage_summary}")
    minimal_experiment = _reader_text(reproduction.get("minimal_experiment")) if isinstance(reproduction, dict) else ""
    if minimal_experiment:
        metric = _reader_text(reproduction.get("evaluation_metric"))
        parts.append(
            "第一步不是泛泛讨论，而是做最小实验："
            + minimal_experiment
            + (f"；评估指标是 {metric}。" if metric else "。")
        )
    if isinstance(experiments, list):
        titled = [item for item in experiments if isinstance(item, dict) and item.get("title")]
        if titled:
            parts.append(
                "可执行路线可以分三层推进："
                + "；".join(str(item.get("title")) for item in titled[:3])
                + "。"
            )
    return "\n\n".join(part for part in parts if part)


def _record_insight_for(record: SignalRecord, artifact: dict[str, Any]) -> dict[str, Any]:
    insights = artifact.get("record_insights")
    if not isinstance(insights, dict):
        return {}
    insight = insights.get(record.normalized_event_id)
    if isinstance(insight, dict):
        return insight
    record_url = _canonical_url_key(record.source_url)
    record_title = _title_key(record.title)
    for candidate in insights.values():
        if not isinstance(candidate, dict):
            continue
        candidate_url = _canonical_url_key(str(candidate.get("source_url") or ""))
        if record_url and candidate_url and record_url == candidate_url:
            return candidate
        candidate_title = _title_key(str(candidate.get("title") or ""))
        if record_title and candidate_title and record_title == candidate_title:
            return candidate
    return {}


def _headline_signal_block(index: int, record: SignalRecord) -> list[str]:
    published = record.published_at[:10] if record.published_at else "日期待补"
    summary = _reader_text(
        record.summary,
        fallback="原文已归档，但当前还没有足够稳定的正文摘要；本条只保留为可核查头条。",
    )
    boundary = (
        "这是一条评论层信号，只用于发现议题、人物和社区反应；不能单独升格为公开事实。"
        if record.commentary_source
        else "本条已具备原文证据，可进入今日头条；完整机制、谱系和实验仍需通过深研预算门。"
    )
    return [
        f"### {index}. {record.title}",
        "",
        f"[{record.title}]({record.source_url})",
        "",
        "#### 事件与背景",
        "",
        f"{published}，{record.source_name} 发布或更新了这条材料。{summary}",
        "",
        "#### 研究落点",
        "",
        boundary,
        "",
        "#### 验证状态与待补证据",
        "",
        "- 已保留原始来源和正文证据；尚未获得本期完整 deep-research dossier。",
        "- 后续若出现独立来源、论文/代码、关键人物回应或可执行实验，将重新评估深研优先级。",
        "",
        *_english_block(record),
        "",
    ]


def _source_interaction_lines(record: SignalRecord, *, limit: int = 5) -> list[str]:
    lines: list[str] = []
    ordered = sorted(
        (item for item in record.interactions if isinstance(item, dict)),
        key=lambda item: (
            -float(item.get("value_score") or 0.0),
            str(item.get("canonical_url") or ""),
        ),
    )
    for interaction in ordered[:limit]:
        canonical_url = str(interaction.get("canonical_url") or "").strip()
        author_url = str(interaction.get("author_url") or "").strip()
        handle = str(interaction.get("author_handle") or "").strip().lstrip("@")
        author_name = _reader_text(interaction.get("author_name"), fallback=f"@{handle}")
        text = _reader_text(interaction.get("text"))
        if not canonical_url or not handle or not text:
            continue
        author_label = f"{author_name} (@{handle})"
        author = f"[{author_label}]({author_url})" if author_url else author_label
        score = float(interaction.get("value_score") or 0.0)
        lines.extend(
            [
                f"- {author} · [查看回帖]({canonical_url}) · 价值分 `{score:.1f}`",
                f"  > {text}",
            ]
        )
    return lines


def _recent_signal_block(index: int, record: SignalRecord, analysis: AnalysisArtifact) -> list[str]:
    if _event_route(record) == "infra_market":
        return _finance_signal_block(index, record, analysis)
    artifact = analysis.artifact
    record_insight = _effective_record_insight(record, analysis)
    record_topic_matches_artifact = str(artifact.get("topic_id") or "") == _display_topic_for_record(record, record_insight)
    record_profile = (
        record_insight.get("domain_profile")
        if isinstance(record_insight.get("domain_profile"), dict)
        else {}
    )
    context = artifact.get("research_context", {}) if isinstance(artifact.get("research_context"), dict) else {}
    source_reading = (
        record_insight.get("source_document_reading")
        if isinstance(record_insight.get("source_document_reading"), dict)
        else _record_specific_source_reading(record, analysis)
    )
    people = artifact.get("people_graph_notes", {}) if isinstance(artifact.get("people_graph_notes"), dict) else {}
    record_people_text = _record_people_graph_text(record, record_insight, people)
    profile_domain = str(record_profile.get("domain") or "")
    record_finance = record_insight.get("finance_policy_links")
    if isinstance(record_finance, dict):
        finance = record_finance
    elif not record_insight or _event_route(record) == "infra_market" or _finance_relevant_domain(profile_domain):
        finance = artifact.get("finance_policy_links", {}) if isinstance(artifact.get("finance_policy_links"), dict) else {}
    else:
        finance = {}
    lab_strategy = artifact.get("lab_strategy", {}) if isinstance(artifact.get("lab_strategy"), dict) else {}
    record_paper_lineage = (
        record_insight.get("paper_lineage")
        if isinstance(record_insight.get("paper_lineage"), dict)
        else {}
    )
    paper_lineage = (
        record_paper_lineage
        or (artifact.get("paper_lineage", {}) if isinstance(artifact.get("paper_lineage"), dict) else {})
    )
    reproduction = (
        record_insight.get("reproduction_plan")
        if isinstance(record_insight.get("reproduction_plan"), dict)
        else artifact.get("reproduction_plan", {})
        if isinstance(artifact.get("reproduction_plan"), dict)
        else {}
    )
    research_reframe = (
        record_insight.get("research_problem_reframe")
        if isinstance(record_insight.get("research_problem_reframe"), dict)
        else artifact.get("research_problem_reframe", {})
        if isinstance(artifact.get("research_problem_reframe"), dict)
        else {}
    )
    novelty_gap = (
        record_insight.get("novelty_gap_map")
        if isinstance(record_insight.get("novelty_gap_map"), dict)
        else artifact.get("novelty_gap_map", {})
        if isinstance(artifact.get("novelty_gap_map"), dict)
        else {}
    )
    implementation_architecture = (
        record_insight.get("implementation_architecture")
        if isinstance(record_insight.get("implementation_architecture"), dict)
        else artifact.get("implementation_architecture", {})
        if record_topic_matches_artifact and isinstance(artifact.get("implementation_architecture"), dict)
        else {}
    )
    personal_fit = (
        record_insight.get("personal_research_fit")
        if isinstance(record_insight.get("personal_research_fit"), dict)
        else artifact.get("personal_research_fit", {})
        if record_topic_matches_artifact and isinstance(artifact.get("personal_research_fit"), dict)
        else {}
    )
    qa = artifact.get("qa_findings", {}) if isinstance(artifact.get("qa_findings"), dict) else {}
    expert_debate = artifact.get("expert_lens_debate", {}) if isinstance(artifact.get("expert_lens_debate"), dict) else {}
    latent_connections = _text_items(
        record_insight.get("latent_connections")
        if isinstance(record_insight.get("latent_connections"), list)
        else artifact.get("latent_connections")
        if record_topic_matches_artifact
        else [],
        key="connection",
    )
    hypotheses = _text_items(
        record_insight.get("hypotheses")
        if isinstance(record_insight.get("hypotheses"), list)
        else artifact.get("hypotheses")
        if record_topic_matches_artifact
        else [],
        key="title",
    )
    invention_hypotheses = _text_items(
        record_insight.get("invention_hypotheses")
        if isinstance(record_insight.get("invention_hypotheses"), list)
        else artifact.get("invention_hypotheses"),
        key="title",
        limit=5,
    )
    opportunities = _text_items(
        record_insight.get("opportunity_vectors")
        if isinstance(record_insight.get("opportunity_vectors"), list)
        else artifact.get("opportunity_vectors")
        if record_topic_matches_artifact
        else [],
        key="opportunity",
    )
    method_transfers = _text_items(
        record_insight.get("method_transfer_candidates")
        if isinstance(record_insight.get("method_transfer_candidates"), list)
        else artifact.get("method_transfer_candidates"),
        key="target_domain",
        limit=5,
    )
    experiment_source = (
        record_insight.get("experiment_blueprints")
        if isinstance(record_insight.get("experiment_blueprints"), list)
        else artifact.get("experiment_blueprints", [])
    )
    experiment_blueprints = [
        item
        for item in experiment_source
        if isinstance(item, dict) and str(item.get("title") or "")
    ]
    experiment_results = (
        artifact.get("experiment_results")
        if record_topic_matches_artifact and isinstance(artifact.get("experiment_results"), dict)
        else {}
    )
    measured_research_outcomes = [
        item
        for item in experiment_results.get("research_outcomes", [])
        if isinstance(item, dict)
    ]
    implementation_validations = [
        item
        for item in experiment_results.get("implementation_validations", [])
        if isinstance(item, dict)
    ]
    blueprint_validations = [
        item
        for item in experiment_results.get("blueprint_validations", [])
        if isinstance(item, dict)
    ]
    if record_insight and experiment_blueprints:
        first_blueprint = experiment_blueprints[0]
        artifact_reproduction = artifact.get("reproduction_plan") if isinstance(artifact.get("reproduction_plan"), dict) else {}
        reproduction = {
            "dataset": first_blueprint.get("dataset") or artifact_reproduction.get("dataset"),
            "baseline": first_blueprint.get("baseline") or artifact_reproduction.get("baseline"),
            "code_availability": first_blueprint.get("code_plan") or first_blueprint.get("implementation_path") or artifact_reproduction.get("code_availability"),
            "compute_estimate": first_blueprint.get("compute_estimate") or artifact_reproduction.get("compute_estimate"),
            "minimal_experiment": first_blueprint.get("minimal_experiment") or first_blueprint.get("title"),
            "evaluation_metric": first_blueprint.get("evaluation_metric") or first_blueprint.get("metric"),
            "blocked_reason": first_blueprint.get("blocked_reason") or artifact_reproduction.get("blocked_reason"),
        }
    failure_modes = _failure_mode_items(
        record_insight.get("failure_modes")
        if isinstance(record_insight.get("failure_modes"), list)
        else artifact.get("failure_modes"),
        limit=5,
    )
    debate_consensus = _text_items(expert_debate.get("consensus"), key="point", limit=4)
    debate_disagreement = _text_items(expert_debate.get("disagreement"), key="axis", limit=4)
    debate_blind_spots = _text_items(expert_debate.get("blind_spots"), key="risk", limit=4)
    debate_winners = [
        item
        for item in expert_debate.get("winning_lens_contributions", [])
        if isinstance(item, dict) and str(item.get("contribution") or item.get("lens") or "")
    ]
    debate_rejected = [
        item
        for item in expert_debate.get("rejected_lens_claims", [])
        if isinstance(item, dict) and str(item.get("claim") or item.get("reason") or "")
    ]
    debate_experiments = [
        item
        for item in expert_debate.get("combined_experiments", [])
        if isinstance(item, dict) and str(item.get("title") or "")
    ]
    next_build_source = (
        record_insight.get("next_build_tasks")
        if isinstance(record_insight.get("next_build_tasks"), list)
        else artifact.get("next_build_tasks", [])
        if record_topic_matches_artifact
        else []
    )
    next_build_tasks = [
        item
        for item in next_build_source
        if isinstance(item, dict) and str(item.get("title") or item.get("task_type") or "")
    ]
    next_task_source = (
        record_insight.get("next_exploration_tasks")
        if isinstance(record_insight.get("next_exploration_tasks"), list)
        else artifact.get("next_exploration_tasks", [])
    )
    next_tasks = [
        item
        for item in next_task_source
        if isinstance(item, dict) and str(item.get("query") or item.get("rationale") or "")
    ]
    source_links = _analysis_source_links(record, analysis)
    implementation_steps = _implementation_steps_for_record(record, record_insight, artifact)
    if isinstance(record_profile.get("learning_prerequisites"), list):
        learning_prerequisites = [
            _reader_text(item)
            for item in record_profile.get("learning_prerequisites", [])
            if _reader_text(item)
        ]
    else:
        learning_prerequisites = [
            _reader_text(item)
            for item in artifact.get("learning_prerequisites", [])
            if _reader_text(item)
        ]
    question_tree = [item for item in artifact.get("question_tree", []) if isinstance(item, dict)]
    open_questions = [
        _reader_text(item.get("question"))
        for item in question_tree
        if _reader_text(item.get("question"))
    ]
    core_judgment = _reader_brief_text(record_insight, "core_judgment") or _record_background(record, source_reading)
    event_background = _reader_brief_text(record_insight, "event_background") or _record_context_background(record, source_reading, record_profile)
    event_background = re.sub(r"^\s*(?:\*\*|__)?(?:事实|背景)(?:\*\*|__)?\s*[：:]\s*", "", event_background)
    mechanism = (
        _reader_brief_text(record_insight, "mechanism_walkthrough")
        or _reader_text(record_insight.get("mechanism_explanation"))
        or _mechanism_for_record(record, artifact)
    )
    research_opportunity = _reader_brief_text(record_insight, "research_opportunity")
    experiment_path = _reader_brief_text(record_insight, "experiment_path")
    personal_action_path = _reader_brief_text(record_insight, "personal_action_path")
    reader_watchpoints = _reader_brief_list(record_insight, "uncertainty_watchpoints", limit=5)
    lines = [
        f"### {index}. {record.title}",
        "",
        "#### 事件与背景",
        "",
        *([_record_provenance_fact_intro(record_insight), ""] if _record_provenance_fact_intro(record_insight) else []),
        event_background,
        "",
        "#### 原文内容读取",
        "",
    ]
    source_evidence_lines = _record_source_evidence_lines(record_insight)
    if source_evidence_lines:
        lines.extend([*source_evidence_lines, "", "##### 从全文提取的核心事实", ""])
    key_claims = [_reader_text(item) for item in source_reading.get("key_claims", []) if _reader_text(item)]
    excerpts: list[dict[str, Any]] = []
    seen_excerpts: set[tuple[str, str, str]] = set()
    for item in source_reading.get("evidence_excerpts", []):
        if not isinstance(item, dict) or not str(item.get("excerpt") or ""):
            continue
        key = (
            _title_key(str(item.get("title") or "")),
            _canonical_url_key(str(item.get("source_url") or "")),
            _title_key(str(item.get("excerpt") or "")),
        )
        if key in seen_excerpts:
            continue
        seen_excerpts.add(key)
        excerpts.append(item)
    if key_claims:
        for claim in key_claims[:5]:
            lines.append(f"- {claim}")
    elif _reader_text(context.get("summary")):
        lines.append(_reader_text(context.get("summary")))
    else:
        lines.append("当前还没有可读的原文 claim；需要补采原文正文、作者说明或论文摘要后再升格。")
    if excerpts:
        lines.extend(["", "可核查片段："])
        for excerpt in excerpts[:2]:
            title = _reader_text(excerpt.get("title"), fallback="source")
            text = _reader_text(excerpt.get("excerpt"))
            if not text:
                continue
            lines.append(f"- {title}：{text}")
    interaction_lines = _source_interaction_lines(record)
    if interaction_lines:
        lines.extend(["", "#### 有价值回帖", "", *interaction_lines])
    lines.extend([
        "",
        "#### 技术 / 论文 / 机制讲解",
        "",
        mechanism,
        "",
        "#### 学习前置知识",
        "",
    ])
    if learning_prerequisites:
        for item in learning_prerequisites:
            lines.append(f"- {item}")
    else:
        lines.append("- 先补原文、相关论文、关键概念、评价指标和可复现入口。")
    lines.extend(
        [
            "",
            "#### 人物、机构、论文、项目和市场联系",
            "",
        ]
    )
    record_lineage_lines = _record_people_lineage_lines(record_insight)
    if record_lineage_lines:
        lines.extend([*record_lineage_lines, ""])
    else:
        lines.extend([record_people_text, ""])
    finance_summary_for_record = _meaningful_finance_summary(finance)
    if _event_route(record) == "infra_market" or finance_summary_for_record:
        lines.extend(
            [
                finance_summary_for_record
                or "这条记录有 finance/infra 相关性：用利率、税法、capex、裁员、股价、云合同和 AI infra 投入构造 catalyst chain，而不是只看单日价格。",
                "",
            ]
        )
    lines.extend(["#### Lab strategy", ""])
    if record_insight:
        lines.append(_record_lab_strategy_text(record, record_insight))
    else:
        lines.append(
            _reader_text(
                lab_strategy.get("summary"),
                fallback="需要继续从实验室官网、论文、talk、招聘、GitHub、研究员动态中判断它是不是稳定研究路线。",
            )
        )
        evidence_priority = _text_items(lab_strategy.get("evidence_priority"), limit=4)
        if evidence_priority:
            lines.append("")
            for item in evidence_priority:
                lines.append(f"- {item}")
    lines.extend(["", "#### Paper lineage", ""])
    if record_insight:
        lines.append(
            (_reader_text(record_paper_lineage.get("lineage_summary")) if record_paper_lineage else "")
            or _record_paper_lineage_text(record)
        )
    else:
        lines.append(
            _reader_text(
                paper_lineage.get("lineage_summary"),
                fallback="需要继续追前置论文、方法继承、引用链、benchmark、follow-up paper 和代码实现。",
            )
        )
        for item in _text_items(paper_lineage.get("prior_work"), key="title", limit=3):
            lines.append(f"- prior / related：{item}")
        for item in _text_items(paper_lineage.get("follow_up_candidates"), key="title", limit=3):
            lines.append(f"- follow-up：{item}")
    lineage_chunks = _paper_lineage_chunks_for_record(record, analysis, record_insight)
    if lineage_chunks:
        lines.append("")
        lines.append("从论文全文 chunk 读到的可核查线索：")
        for item in lineage_chunks[:3]:
            excerpt = trim_text(_reader_text(item.get("excerpt")), 420)
            if not excerpt:
                continue
            source_url = str(item.get("source_url") or "")
            if source_url:
                lines.append(f"- {excerpt}（{source_url}）")
            else:
                lines.append(f"- {excerpt}")
    field_map_lines = _record_field_map_lines(record_insight)
    if field_map_lines:
        lines.extend(["", "#### 研究领域图谱", "", *field_map_lines])
    lines.extend(["", "#### Research invention mining", ""])
    research_question = _reader_text(research_reframe.get("research_question")) if isinstance(research_reframe, dict) else ""
    lines.append(_zh_research_question_line(research_question, reader_opportunity=research_opportunity))
    gaps = _text_items(novelty_gap.get("gaps"), limit=4)
    if gaps:
        seen_gap_lines: set[str] = set()
        for gap in gaps:
            line = _zh_gap_line(gap)
            if line and line not in seen_gap_lines:
                lines.append(line)
                seen_gap_lines.add(line)
    ignored = _text_items(novelty_gap.get("ignored_variables"), limit=4)
    if ignored:
        lines.append(f"- 被忽略变量：{'；'.join(ignored)}")
    if method_transfers:
        lines.append(f"- 可迁移方向：{'；'.join(method_transfers)}")
    if invention_hypotheses:
        for item in invention_hypotheses[:3]:
            line = _zh_hypothesis_line(item)
            if line:
                lines.append(line)
    else:
        lines.append("- 可验证假设：暂未形成足够具体的假设，降级为继续探索。")
    if debate_consensus or debate_disagreement or debate_experiments:
        lines.extend(["", "#### Cross-lens debate / 多研究视角", ""])
        if debate_consensus:
            lines.append("共识：")
            for item in debate_consensus:
                lines.append(f"- {item}")
        if debate_disagreement:
            lines.append("分歧：")
            for item in debate_disagreement:
                lines.append(f"- {item}")
        if debate_blind_spots:
            lines.append("盲点：")
            for item in debate_blind_spots:
                lines.append(f"- {item}")
        if debate_winners:
            lines.append("保留下来的 lens 贡献：")
            for item in debate_winners[:4]:
                lens = str(item.get("lens") or "research_lens")
                contribution = str(item.get("contribution") or "")
                lines.append(f"- `{lens}`：{contribution}")
        if debate_experiments:
            lines.append("组合实验：")
            for experiment in debate_experiments[:3]:
                title = str(experiment.get("title") or "combined experiment")
                metric = str(experiment.get("metric") or experiment.get("evaluation_metric") or "")
                falsification = str(experiment.get("falsification") or experiment.get("falsification_criteria") or "")
                lines.append(f"- {title}")
                if metric:
                    lines.append(_zh_metric_line(metric))
                if falsification:
                    lines.append(f"  - 证伪：{falsification}")
        if debate_rejected:
            lines.append("被拒绝或降权的 weak claims：")
            for item in debate_rejected[:4]:
                claim = str(item.get("claim") or "")
                reason = str(item.get("reason") or "")
                lines.append(f"- {claim}" + (f"：{reason}" if reason else ""))
    lines.extend(["", "#### Experiment blueprints", ""])
    if experiment_path:
        lines.append(experiment_path)
        lines.append("")
    if experiment_blueprints:
        for blueprint in experiment_blueprints[:3]:
            title = str(blueprint.get("title") or "experiment")
            tier = str(blueprint.get("tier") or "experiment")
            metric = str(blueprint.get("evaluation_metric") or "")
            falsify = str(blueprint.get("falsification_criteria") or "")
            lines.append(f"- `{tier}`：{title}")
            if metric:
                lines.append(_zh_metric_line(metric))
            if falsify:
                lines.append(_zh_falsification_line(falsify))
    else:
        lines.append("- 还没有可执行实验蓝图；不能写成“科研启发”，只能作为 Watchlist。")
    if measured_research_outcomes or implementation_validations or blueprint_validations:
        lines.extend(["", "#### 本轮已执行实验与测量结果", ""])
        for outcome in measured_research_outcomes[:4]:
            metric = outcome.get("metric") if isinstance(outcome.get("metric"), dict) else {}
            metric_name = str(metric.get("metric_name") or "declared_metric")
            baseline = metric.get("baseline_score")
            candidate = metric.get("candidate_score")
            delta = metric.get("delta")
            metric_parts = [f"指标 `{metric_name}`"]
            if baseline is not None:
                metric_parts.append(f"baseline={baseline}")
            if candidate is not None:
                metric_parts.append(f"candidate={candidate}")
            if delta is not None:
                metric_parts.append(f"delta={delta}")
            lines.append(
                f"- `research_outcome`：{_reader_text(outcome.get('title'), fallback='Measured research outcome')}；"
                + "，".join(metric_parts)
            )
            finding = _reader_text(outcome.get("finding"))
            if finding:
                lines.append(f"  - 结果解释：{finding}")
            if outcome.get("decision_type"):
                lines.append(f"  - 决策：`{outcome['decision_type']}`，仍需人工批准后才能推广。")
        for validation in implementation_validations[:3]:
            lines.append(
                f"- `implementation_validation`：{_reader_text(validation.get('title'), fallback='Implementation validation')}；"
                "只证明实现路径或测试 harness 可运行，不证明研究假设成立。"
            )
        for validation in blueprint_validations[:3]:
            lines.append(
                f"- `blueprint_validation`：{_reader_text(validation.get('title'), fallback='Blueprint validation')}；"
                "蓝图准备度验证，不是科研结果。"
            )
    build_path = [str(step) for step in implementation_architecture.get("build_path", []) if str(step)]
    if build_path:
        lines.extend(["", "#### Implementation architecture", ""])
        for step in build_path[:6]:
            line = _zh_action_line(step)
            if line:
                lines.append(line)
    if personal_fit.get("why_it_matters_for_user") and not personal_action_path:
        lines.extend(["", "#### Personal research fit", "", str(personal_fit["why_it_matters_for_user"])])
    if personal_action_path:
        lines.extend(["", "#### Personal action path", "", personal_action_path])
    if failure_modes:
        lines.extend(["", "#### Failure modes / falsification", ""])
        for item in failure_modes:
            line = _zh_risk_line(item)
            if line:
                lines.append(line)
    if next_build_tasks:
        lines.extend(["", "#### Next build tasks", ""])
        for task in next_build_tasks[:5]:
            title = _reader_text(task.get("title") or task.get("query") or task.get("task_type"))
            if title:
                lines.append(_zh_action_line(title))
    completed_research_actions = _topic_research_action_lines(
        analysis,
        categories=("completed_actions",),
        evidence_id=record.normalized_event_id,
        limit=4,
    )
    running_research_actions = _topic_research_action_lines(
        analysis,
        categories=("delegated_actions", "active_actions"),
        evidence_id=record.normalized_event_id,
        limit=4,
    )
    if completed_research_actions:
        lines.extend(["", "#### AI 已完成的研究工作", "", *completed_research_actions])
    if running_research_actions:
        lines.extend(["", "#### AI 正在继续推进", "", *running_research_actions])
    lines.extend(["", "#### Reproduction / experiment plan", ""])
    if not reproduction and experiment_blueprints:
        first = experiment_blueprints[0]
        reproduction = {
            "dataset": first.get("dataset"),
            "minimal_experiment": first.get("minimal_experiment") or first.get("title"),
            "evaluation_metric": first.get("evaluation_metric") or first.get("metric"),
            "compute_estimate": first.get("compute_estimate"),
        }
    reproduction_lines = [
        ("数据 / benchmark", reproduction.get("dataset")),
        ("baseline / 对照组", reproduction.get("baseline")),
        ("代码入口", reproduction.get("code_availability")),
        ("算力估计", reproduction.get("compute_estimate")),
        ("最小实验", reproduction.get("minimal_experiment")),
        ("评估指标", reproduction.get("evaluation_metric")),
    ]
    for label, value in reproduction_lines:
        clean_value = _reader_baseline_text(value) if label == "baseline / 对照组" else _reader_text(value)
        if clean_value:
            if label in {"代码入口", "最小实验"} and _is_english_structured_text(clean_value):
                rendered = _zh_action_line(clean_value)
                if rendered:
                    lines.append(f"- {label}：{rendered.removeprefix('- ').strip()}")
            elif label == "算力估计" and _is_english_structured_text(clean_value):
                lines.append("- 算力估计：先用本机级 smoke test 跑通 baseline；只有 baseline 稳定后，再考虑单 GPU 或更高成本实验。")
            else:
                lines.append(f"- {label}：{clean_value}")
    blocked_reason = _reader_text(reproduction.get("blocked_reason"))
    if blocked_reason:
        lines.append(f"- 暂时阻塞：{blocked_reason}")
    lines.extend(["", "#### 潜在联系与机会", ""])
    for item in latent_connections[:3]:
        lines.append(f"- 潜在联系：{item}")
    for item in hypotheses[:3]:
        lines.append(f"- 假设：{item}")
    for item in opportunities[:3]:
        lines.append(f"- 机会：{item}")
    if not (latent_connections or hypotheses or opportunities):
        lines.append("- 当前还没有足够证据形成隐藏关系或机会判断，需要下一轮探索补证据。")
    lines.extend(["", "#### 下一轮探索任务", ""])
    if next_tasks:
        for task in next_tasks[:5]:
            line = _exploration_task_line(task)
            if line:
                lines.append(f"- {line}")
    else:
        lines.append("- 继续补官方来源、论文谱系、实验室动态、代码实现和交叉验证证据。")
    lines.extend(
        [
            "",
            "#### 我会直接这样学习、复现、实验或拓展",
            "",
        ]
    )
    if implementation_steps:
        for step in implementation_steps:
            lines.append(f"- {step}")
    else:
        for step in _direct_execution_steps(record):
            lines.append(f"- {step}")
    lines.extend(
        [
            "",
            "#### 验证状态与待补证据",
            "",
        ]
    )
    blockers = []
    if isinstance(qa.get("blockers"), list):
        blockers = [str(blocker) for blocker in qa["blockers"] if str(blocker)]
    if blockers:
        for watchpoint in _reader_quality_watchpoints(blockers):
            lines.append(f"- {watchpoint}")
    else:
        verification_gaps: list[str] = []
        verification_gaps.extend(open_questions[:2])
        if reader_watchpoints:
            verification_gaps.extend(reader_watchpoints)
        if failure_modes:
            verification_gaps.append("需要用上面的 failure modes 逐项证伪，避免把可行性假设写成结论。")
        if next_tasks:
            verification_gaps.append("需要执行下一轮探索任务，补官方文档、代码实现、benchmark、负面结果或独立复现。")
        if not verification_gaps:
            verification_gaps.append("需要补独立来源、代码/数据入口、benchmark、负面案例和作者/机构后续证据。")
        for gap in verification_gaps[:4]:
            lines.append(f"- {gap}")
    lines.extend(
        [
            "",
            "#### 研究落点",
            "",
            _research_landing_text(record, record_insight, implementation_steps),
            "",
        ]
    )
    if core_judgment:
        research_answer_parts: list[str] = []
        if research_opportunity:
            research_answer_parts.append(research_opportunity)
        if research_question:
            research_answer_parts.append(f"可证伪研究问题：{research_question}")
        if experiment_path:
            research_answer_parts.append(f"最小验证路径：{experiment_path}")

        boundary_items = (
            _reader_quality_watchpoints(blockers)
            if blockers
            else [*reader_watchpoints, *failure_modes, *open_questions[:2]]
        )
        boundary_items = list(dict.fromkeys(item for item in boundary_items if item))
        if not boundary_items:
            boundary_items = [
                "当前证据仍不能证明总体效果、跨设置泛化或因果提升；需要独立来源、明确 baseline、可执行指标和负面结果。"
            ]

        lines.extend(
            [
                "#### 评论与判断",
                "",
                "##### 提问 1",
                "",
                "这条事件真正说明了什么？",
                "",
                "##### 研究回复 1",
                "",
                core_judgment,
                "",
            ]
        )
        if research_answer_parts:
            lines.extend(
                [
                    "##### 提问 2",
                    "",
                    "它为什么值得进入研究队列，而不只是作为一条新闻？",
                    "",
                    "##### 研究回复 2",
                    "",
                    *research_answer_parts,
                    "",
                ]
            )
        lines.extend(
            [
                "##### 提问 3",
                "",
                "哪些结论仍不能成立，下一步怎样证伪？",
                "",
                "##### 研究回复 3",
                "",
                *(f"- {item}" for item in boundary_items[:5]),
                "",
            ]
        )
    if source_links:
        for source in source_links:
            lines.append(source)
        lines.append("")
    lines.extend(["", *_english_block(record, record_insight), ""])
    return lines


def _watchlist_gap_labels(gaps: list[str]) -> list[str]:
    labels = {
        "no_analysis_artifact": "缺深度分析产物",
        "missing_record_specific_analysis": "缺本条信息的深挖分析",
        "missing_record_source_chunk_reading": "缺原文 chunk 读取",
        "missing_record_key_claims": "缺原文关键 claim",
        "missing_record_mechanism": "缺机制解释",
        "missing_record_research_question": "缺可证伪研究问题",
        "missing_record_gap_map": "缺 novelty / gap map",
        "missing_record_method_transfer": "缺方法迁移实验",
        "missing_record_invention_hypothesis": "缺可验证 invention hypothesis",
        "missing_record_experiment_blueprint": "缺可执行实验蓝图",
        "missing_record_personal_or_build_path": "缺个人研究/实现路径",
        "missing_record_next_exploration_task": "缺下一轮探索任务",
        "missing_record_finance_catalyst_chain": "缺金融/政策因果链",
    }
    readable = [labels.get(gap, gap) for gap in gaps]
    return readable[:5]


def _watchlist_block(
    records: list[SignalRecord],
    analysis_by_topic: dict[str, AnalysisArtifact] | None = None,
) -> list[str]:
    if not records:
        return []
    lines = [
        "- 以下信号已经进入候选或评分层，但还没有通过正式深挖；这里先作为“候选阅读队列”，不写成正式研究结论。",
    ]
    for record in records[:8]:
        source = (
            f" · [{record.source_name or record.source_id}]({record.source_url})"
            if _is_reader_facing_source_url(record.source_url)
            else ""
        )
        lines.append(f"- **{record.title}**{source}")
        summary = _reader_text(record.summary)
        if summary:
            lines.append(f"  - 内容：{summary}")
        analysis = _analysis_for_record(record, analysis_by_topic or {}) or _existing_analysis_for_record(record, analysis_by_topic or {})
        gaps = _record_insight_gaps(record, analysis)
        if gaps:
            lines.append(f"  - 暂未升格：{'；'.join(_watchlist_gap_labels(gaps))}")
        next_step = "先补原文片段、本条信息的机制、方法迁移实验和下一轮探索任务。"
        if "paper" in record.source_type.lower() or "arxiv" in record.source_platform.lower():
            next_step = "先补论文 abstract / 方法 / 代码 / benchmark / 作者谱系，再生成可执行复现实验。"
        elif _event_route(record) == "infra_market":
            next_step = "先补 catalyst chain：价格变动、capex、供给链、利率/政策、财报或公司披露。"
        lines.append(f"  - 下一步：{next_step}")
    return lines


def _render_obsidian_private_daily(date: str, records: list[SignalRecord]) -> str:
    return _render_obsidian_private_daily_deep(date, records, [], [], [], {}, [])


def _source_index(
    records: list[SignalRecord],
    extra_records: list[SignalRecord] | None = None,
    analysis_by_topic: dict[str, AnalysisArtifact] | None = None,
    extra_links: list[dict[str, str]] | None = None,
) -> list[str]:
    lines: list[str] = []
    seen: set[str] = set()
    analysis_by_topic = analysis_by_topic or {}

    def add_link(title: str, url: str) -> None:
        if not _is_reader_facing_source_url(url):
            return
        key = _canonical_url_key(url) or url
        if key in seen:
            return
        seen.add(key)
        lines.append(f"- [{title or url}]({url})")

    def add_record_sources(record: SignalRecord, *, include_artifact_links: bool) -> None:
        add_link(record.title, record.source_url)
        analysis = _analysis_for_record(record, analysis_by_topic) or _existing_analysis_for_record(record, analysis_by_topic)
        if analysis is None:
            return
        for source in _analysis_source_links(record, analysis):
            match = re.match(r"^\\[(?P<title>.*)\\]\\((?P<url>https?://[^)]+)\\)$", source)
            if match:
                add_link(match.group("title"), match.group("url"))
        if include_artifact_links:
            for link in analysis.artifact.get("source_links", []):
                if not isinstance(link, dict):
                    continue
                add_link(str(link.get("title") or link.get("source_name") or ""), str(link.get("url") or ""))
        for chunk in _record_matching_chunks(record, analysis)[:8]:
            add_link(str(chunk.get("title") or record.title), str(chunk.get("source_url") or ""))
        paper_lineage = analysis.artifact.get("paper_lineage")
        if isinstance(paper_lineage, dict):
            for chunk in paper_lineage.get("source_document_chunks", [])[:8]:
                if not isinstance(chunk, dict):
                    continue
                chunk_url = _canonical_url_key(str(chunk.get("source_url") or ""))
                record_url = _canonical_url_key(record.source_url)
                chunk_title = _title_key(str(chunk.get("title") or ""))
                record_title = _title_key(record.title)
                if (record_url and chunk_url == record_url) or (record_title and chunk_title == record_title):
                    add_link(str(chunk.get("title") or "Paper source chunk"), str(chunk.get("source_url") or ""))

    for record in records:
        add_record_sources(record, include_artifact_links=True)
    for record in extra_records or []:
        add_record_sources(record, include_artifact_links=False)
    for link in extra_links or []:
        add_link(str(link.get("title") or ""), str(link.get("url") or ""))
    return lines or ["- 当前报告没有可列出的 source URL。"]


def _render_obsidian_private_daily_deep(
    date: str,
    records: list[SignalRecord],
    timeline: list[TopicTimelineRecord],
    findings: list[FindingRecord],
    forecasts: list[ForecastRecord],
    analysis_by_topic: dict[str, AnalysisArtifact],
    gated_watchlist: list[SignalRecord],
    edition_manifest: DailyEditionManifest | None = None,
) -> str:
    grouped = {section: [] for section in SECTION_ORDER}
    for record in records:
        grouped[_event_route(record)].append(record)
    thesis = (
        "今天更值得看的不是单条 headline，而是新信号如何进入 papers、runtime、人物关系、私有兴趣先验和市场上下文组成的同一条情报链。"
    )
    top_signal_line = (
        "今日头条：见下方 `Recent Signals`；头条按证据、重要性、新颖性、个人匹配、交叉收敛、可行动性和新鲜度排序。"
        if records
        else (
            f"今日 Top signals：0 条通过正式深挖；{len(gated_watchlist)} 条进入候选阅读队列，"
            "需要补原文读取、本条信息的研究挖掘和可执行实验后再升格。"
        )
    )
    lines = [
        "---",
        "title: AI Daily Brief",
        f"date: {date}",
        "tags:",
        "  - intelligence/daily",
        "  - ai",
        "aliases:",
        "  - AI Daily Brief Private",
        "---",
        "",
        f"# AI Daily Brief — {date}",
        "",
        "## Flash Layer",
        "",
        f"- 一句话判断：{thesis}",
        f"- {top_signal_line}",
        "- 今日风险：X/论坛/私有来源只作为 commentary 或 private prior，不能直接当事实。",
        "- 今日建议：对反复出现且已形成 30-day timeline 的主题执行 deep dive。",
        f"- 已采信号数：{len(records)}",
        *(
            [
                f"- 编辑状态：`{edition_manifest.status}`",
                f"- 深研专题：{len(edition_manifest.dossier_ids)}",
                f"- 历史归档：{len(edition_manifest.archive_ids)}",
                f"- 证据不足或非具体事件：{len(edition_manifest.rejected_ids)}",
            ]
            if edition_manifest is not None
            else []
        ),
        f"- Research 信号：{len(grouped['research'])}",
        f"- 平台 / 执行层信号：{len(grouped['platform'])}",
        f"- Finance Info 信号：{len(grouped['infra_market'])}",
        f"- Personal Feed Signals：{len(grouped['personal'])}",
        "",
        "## Deep Intelligence Layer",
        "",
        "## Recent Signals",
        "",
    ]
    labels = {
        "research": "Research",
        "platform": "AI / Platform",
        "infra_market": "Finance Info",
        "personal": "Personal Feed Signals",
    }
    for section in SECTION_ORDER:
        if not grouped[section]:
            continue
        lines.extend([f"### {labels[section]}", ""])
        if section == "personal":
            lines.extend(
                [
                    "> [!warning] Private personalized layer",
                    "> 这些条目反映你的私有账号兴趣或收藏上下文，不应直接转作公开事实输出。",
                    "",
                ]
            )
        for index, record in enumerate(grouped[section], start=1):
            analysis = _analysis_for_record(record, analysis_by_topic)
            if (
                edition_manifest is not None
                and record.normalized_event_id not in set(edition_manifest.dossier_ids)
            ) or analysis is None:
                lines.extend(_headline_signal_block(index, record))
            else:
                lines.extend(_recent_signal_block(index, record, analysis))
    topic_digests = _reader_ready_topic_analyses(analysis_by_topic, limit=4)
    if topic_digests:
        lines.extend(["## Topic Research Digests", ""])
        for index, analysis in enumerate(topic_digests, start=1):
            lines.extend(_topic_research_digest_block(index, analysis, heading_level=3))
    lines.extend(["## Topic Timelines", ""])
    if timeline:
        by_topic: dict[str, list[TopicTimelineRecord]] = {}
        for point in timeline:
            by_topic.setdefault(point.topic_title, []).append(point)
        seen_timeline_events: set[tuple[str, str]] = set()
        for topic_title, points in list(by_topic.items())[:5]:
            topic_lines: list[str] = []
            for point in points[:6]:
                event_key = (
                    _canonical_url_key(point.source_url),
                    _title_key(point.title),
                )
                if event_key in seen_timeline_events:
                    continue
                seen_timeline_events.add(event_key)
                url_part = f" · [source]({point.source_url})" if point.source_url else ""
                topic_lines.append(f"- {point.event_date} · `{point.layer}` · {point.title}{url_part}")
            if topic_lines:
                lines.extend([f"### {topic_title}", "", *topic_lines, ""])
    else:
        lines.extend(["- 本次 run 尚未形成 topic timeline；需要先执行 `topic.assign_backfill`。", ""])
    lines.extend(["## Analysis Findings", ""])
    substantive_findings = [finding for finding in findings if not _is_dashboard_finding(finding)]
    if substantive_findings:
        for finding in substantive_findings[:8]:
            lines.extend(
                [
                    f"### {finding.title}",
                    "",
                    f"{finding.body}",
                    "",
                ]
            )
    else:
        lines.extend(["- 本次 run 尚未形成可进入正文的研究 finding；需要继续执行原文读取、本条信息深挖和可执行实验设计。", ""])
    lines.extend(["## Forecast / Watchlist", ""])
    if forecasts:
        for forecast in forecasts[:8]:
            lines.extend(
                [
                    f"### {forecast.title}",
                    "",
                    f"- 主题：{forecast.topic_title} · 时间窗：`{forecast.horizon}` · 置信度：`{forecast.confidence:.2f}`",
                    f"- 预测：{forecast.forecast_text}",
                    "",
                ]
            )
    else:
        lines.extend(["- 当前还没有 forecast item。", ""])
    if edition_manifest is not None:
        lines.extend(
            [
                "## Editorial Archive",
                "",
                f"- 今日可见头条：{len(edition_manifest.headline_desk_ids)}",
                f"- 其中完整深研专题：{len(edition_manifest.dossier_ids)}",
                f"- 有效但超出今日阅读预算：{len(edition_manifest.archive_ids)}",
                f"- 因证据、抓取或事件身份问题被拒绝：{len(edition_manifest.rejected_ids)}",
                "- 每条记录的角色和未入选原因已写入 `daily_editions / daily_edition_items`，不会因未上日报而丢失。",
                "",
            ]
        )
    lines.extend(
        [
            "## Watchlist",
            "",
            *_watchlist_block(gated_watchlist, analysis_by_topic),
            "- 继续补 papers 的长时回溯和 OpenAlex 结构化补全。",
            "- 继续补 X 的人物发现、quote/reply 关系和 Brave backfill。",
            "- 继续把 private feeds 只当 prior，不让它越界污染 public fact layer。",
            "",
            "## Feedback / Next Actions",
            "",
            "- 对高价值研究项执行 `make_deep_dive`。",
            "- 对反复出现的人物执行 `track_person`。",
            "- 对噪声来源执行 `too_noisy` 或 `ignore_source`。",
            "",
            "## Source Index",
            "",
            *_source_index(records, gated_watchlist, analysis_by_topic),
            "",
        ]
    )
    return "\n".join(lines).strip() + "\n"


def _render_english_daily(
    date: str,
    records: list[SignalRecord],
    analysis_by_topic: dict[str, AnalysisArtifact] | None = None,
) -> str:
    analysis_by_topic = analysis_by_topic or {}
    lines = [
        f"# AI Daily Brief — {date}",
        "",
        "This export mirrors only the analysis-ready daily signal set in plain English Markdown.",
        "",
        "## Executive Summary",
        "",
        f"- Total selected signals: {len(records)}",
        f"- Research-heavy items: {sum(1 for record in records if _event_route(record) == 'research')}",
        f"- Platform/runtime items: {sum(1 for record in records if _event_route(record) == 'platform')}",
        f"- Infra/market items: {sum(1 for record in records if _event_route(record) == 'infra_market')}",
        "",
        "## Signals",
        "",
    ]
    for index, record in enumerate(records, start=1):
        analysis = _analysis_for_record(record, analysis_by_topic)
        artifact = analysis.artifact if analysis else {}
        record_insight = _effective_record_insight(record, analysis)
        source_reading = (
            record_insight.get("source_document_reading")
            if isinstance(record_insight.get("source_document_reading"), dict)
            else _record_specific_source_reading(record, analysis)
            if analysis
            else {}
        )
        people = artifact.get("people_graph_notes", {}) if isinstance(artifact.get("people_graph_notes"), dict) else {}
        finance = artifact.get("finance_policy_links", {}) if isinstance(artifact.get("finance_policy_links"), dict) else {}
        reproduction = (
            record_insight.get("reproduction_plan")
            if isinstance(record_insight.get("reproduction_plan"), dict)
            else artifact.get("reproduction_plan", {})
            if isinstance(artifact.get("reproduction_plan"), dict)
            else {}
        )
        research_reframe = (
            record_insight.get("research_problem_reframe")
            if isinstance(record_insight.get("research_problem_reframe"), dict)
            else artifact.get("research_problem_reframe", {})
            if isinstance(artifact.get("research_problem_reframe"), dict)
            else {}
        )
        novelty_gap = (
            record_insight.get("novelty_gap_map")
            if isinstance(record_insight.get("novelty_gap_map"), dict)
            else artifact.get("novelty_gap_map", {})
            if isinstance(artifact.get("novelty_gap_map"), dict)
            else {}
        )
        personal_fit = artifact.get("personal_research_fit", {}) if isinstance(artifact.get("personal_research_fit"), dict) else {}
        expert_debate = artifact.get("expert_lens_debate", {}) if isinstance(artifact.get("expert_lens_debate"), dict) else {}
        implementation_steps = _english_implementation_steps_for_record(record, record_insight, artifact)
        invention_hypotheses = _text_items(
            record_insight.get("invention_hypotheses")
            if isinstance(record_insight.get("invention_hypotheses"), list)
            else artifact.get("invention_hypotheses"),
            key="title",
            limit=3,
        )
        experiment_source = (
            record_insight.get("experiment_blueprints")
            if isinstance(record_insight.get("experiment_blueprints"), list)
            else artifact.get("experiment_blueprints", [])
        )
        experiment_blueprints = [
            item
            for item in experiment_source
            if isinstance(item, dict) and str(item.get("title") or "")
        ]
        experiment_results = (
            artifact.get("experiment_results")
            if isinstance(artifact.get("experiment_results"), dict)
            else {}
        )
        measured_research_outcomes = [
            item
            for item in experiment_results.get("research_outcomes", [])
            if isinstance(item, dict)
        ]
        implementation_validations = [
            item
            for item in experiment_results.get("implementation_validations", [])
            if isinstance(item, dict)
        ]
        blueprint_validations = [
            item
            for item in experiment_results.get("blueprint_validations", [])
            if isinstance(item, dict)
        ]
        if record_insight and experiment_blueprints:
            first_blueprint = experiment_blueprints[0]
            artifact_reproduction = artifact.get("reproduction_plan") if isinstance(artifact.get("reproduction_plan"), dict) else {}
            reproduction = {
                "dataset": first_blueprint.get("dataset") or artifact_reproduction.get("dataset"),
                "baseline": first_blueprint.get("baseline") or artifact_reproduction.get("baseline"),
                "code_availability": first_blueprint.get("code_plan") or first_blueprint.get("implementation_path") or artifact_reproduction.get("code_availability"),
                "compute_estimate": first_blueprint.get("compute_estimate") or artifact_reproduction.get("compute_estimate"),
                "minimal_experiment": first_blueprint.get("minimal_experiment") or first_blueprint.get("title"),
                "evaluation_metric": first_blueprint.get("evaluation_metric") or first_blueprint.get("metric"),
            }
        debate_consensus = _text_items(expert_debate.get("consensus"), key="point", limit=3)
        debate_disagreement = _text_items(expert_debate.get("disagreement"), key="axis", limit=3)
        debate_experiments = [
            item
            for item in expert_debate.get("combined_experiments", [])
            if isinstance(item, dict) and str(item.get("title") or "")
        ]
        debate_rejected = [
            item
            for item in expert_debate.get("rejected_lens_claims", [])
            if isinstance(item, dict) and str(item.get("claim") or item.get("reason") or "")
        ]
        method_transfers = _text_items(
            record_insight.get("method_transfer_candidates")
            if isinstance(record_insight.get("method_transfer_candidates"), list)
            else artifact.get("method_transfer_candidates"),
            key="target_domain",
            limit=4,
        )
        next_tasks = [
            item
            for item in (
                record_insight.get("next_exploration_tasks")
                if isinstance(record_insight.get("next_exploration_tasks"), list)
                else artifact.get("next_exploration_tasks", [])
            )
            if isinstance(item, dict) and str(item.get("query") or item.get("rationale") or "")
        ]
        core_analysis = _english_record_reading(record, source_reading)
        mechanism = _english_mechanism(record, record_insight, artifact)
        lines.extend(
            [
                f"### {index}. {record.title}",
                "",
                f"- Source: [{record.source_name or record.source_id}]({record.source_url})" if record.source_url else f"- Source: {record.source_name or record.source_id}",
                f"- Primary topic: {_topic_labels((_display_topic_for_record(record, record_insight),), chinese=False)}",
                f"- Record-level source reading: {core_analysis}",
                f"- Mechanism: {mechanism}",
                f"- People/labs graph: {_people_graph_text(people, english=True)}",
                f"- Research problem: {research_reframe.get('research_question') or 'Needs research-problem reframing.'}",
            ]
        )
        if record_insight:
            lines.append(f"- Lab/source strategy: {_english_lab_strategy_text(record, record_insight)}")
            lines.append(f"- Paper lineage: {_english_paper_lineage_text(record)}")
        else:
            lines.append("- Lab/source strategy: Needs lab strategy expansion.")
            lines.append("- Paper lineage: Needs paper lineage expansion.")
        paper_lineage = artifact.get("paper_lineage") if isinstance(artifact.get("paper_lineage"), dict) else {}
        lineage_chunks = [
            item
            for item in paper_lineage.get("source_document_chunks", [])
            if isinstance(item, dict) and str(item.get("excerpt") or "")
        ]
        if lineage_chunks:
            seen_lineage_evidence: set[tuple[str, str]] = set()
            lines.append("- Paper full-text evidence:")
            for item in lineage_chunks[:3]:
                excerpt = _clean_topic_excerpt(item)
                source_url = str(item.get("source_url") or "")
                key = (_canonical_url_key(source_url), _title_key(excerpt))
                if not excerpt or key in seen_lineage_evidence:
                    continue
                seen_lineage_evidence.add(key)
                lines.append(f"  - {excerpt}" + (f" ({source_url})" if source_url else ""))
        if reproduction.get("minimal_experiment"):
            lines.append(f"- Reproduction plan: {reproduction['minimal_experiment']}")
        if reproduction.get("baseline"):
            lines.append(f"- Baseline/control: {reproduction['baseline']}")
        if reproduction.get("evaluation_metric"):
            lines.append(f"- Evaluation metric: {reproduction['evaluation_metric']}")
        gaps = _text_items(novelty_gap.get("gaps"), limit=3)
        if gaps:
            lines.append("- Novelty gaps:")
            for gap in gaps:
                lines.append(f"  - {_english_text_item(gap)}")
        if method_transfers:
            lines.append(f"- Method transfer targets: {', '.join(method_transfers)}")
        if invention_hypotheses:
            lines.append("- Invention hypotheses:")
            for item in invention_hypotheses:
                lines.append(f"  - {_english_text_item(item)}")
        if debate_consensus or debate_disagreement or debate_experiments:
            lines.append("- Cross-lens debate:")
            for item in debate_consensus:
                lines.append(f"  - Consensus: {item}")
            for item in debate_disagreement:
                lines.append(f"  - Disagreement: {item}")
            for experiment in debate_experiments[:3]:
                metric = experiment.get("metric") or experiment.get("evaluation_metric") or "TBD"
                lines.append(f"  - Combined experiment: {experiment.get('title')} (metric: {metric})")
            for item in debate_rejected[:3]:
                claim = str(item.get("claim") or "")
                reason = str(item.get("reason") or "")
                lines.append(f"  - Rejected weak claim: {claim}" + (f" ({reason})" if reason else ""))
        if experiment_blueprints:
            lines.append("- Experiment blueprints:")
            for blueprint in experiment_blueprints[:3]:
                lines.append(
                    f"  - {blueprint.get('tier', 'experiment')}: {blueprint.get('title')} "
                    f"(metric: {blueprint.get('evaluation_metric') or 'TBD'})"
                )
        if measured_research_outcomes or implementation_validations or blueprint_validations:
            lines.append("- Measured experiment results:")
            for outcome in measured_research_outcomes[:4]:
                metric = outcome.get("metric") if isinstance(outcome.get("metric"), dict) else {}
                metric_name = str(metric.get("metric_name") or "declared_metric")
                metric_parts = [f"metric={metric_name}"]
                for key in ("baseline_score", "candidate_score", "delta"):
                    if metric.get(key) is not None:
                        metric_parts.append(f"{key}={metric[key]}")
                lines.append(
                    f"  - research_outcome: {outcome.get('title') or 'Measured research outcome'} "
                    f"({'; '.join(metric_parts)})"
                )
                if outcome.get("finding"):
                    lines.append(f"    - Finding: {outcome['finding']}")
            for validation in implementation_validations[:3]:
                lines.append(
                    f"  - implementation_validation: {validation.get('title') or 'Implementation validation'}; "
                    "this validates the implementation path, not the research hypothesis."
                )
            for validation in blueprint_validations[:3]:
                lines.append(
                    f"  - blueprint_validation: {validation.get('title') or 'Blueprint validation'}; "
                    "Blueprint readiness validation, not a research outcome."
                )
        if personal_fit.get("why_it_matters_for_user"):
            lines.append(f"- Personal research fit: {personal_fit['why_it_matters_for_user']}")
        if _event_route(record) == "infra_market":
            snapshots = [
                item
                for item in finance.get("market_snapshots", [])
                if isinstance(item, dict) and str(item.get("title") or item.get("symbol") or "")
            ]
            lines.append(f"- Market/policy link: {_english_finance_summary(finance)}")
            if snapshots:
                lines.append("- AI-linked market snapshots:")
                for snapshot in snapshots[:4]:
                    title = str(snapshot.get("title") or snapshot.get("symbol") or "market asset")
                    symbol = str(snapshot.get("symbol") or "")
                    change = snapshot.get("change_percent")
                    role = str(snapshot.get("ai_infra_role") or "AI-linked indicator")
                    change_text = f"{change:+.2f}%" if isinstance(change, (int, float)) else "change unknown"
                    symbol_text = f" `{symbol}`" if symbol else ""
                    lines.append(f"  - {title}{symbol_text}: {change_text}; role: {role}")
            chain = [
                item
                for item in finance.get("catalyst_chain", [])
                if isinstance(item, dict) and str(item.get("question") or item.get("step") or "")
            ]
            if chain:
                lines.append("- Catalyst verification chain:")
                for step in chain[:5]:
                    step_id = str(step.get("step") or "")
                    question = FINANCE_CATALYST_QUESTIONS_EN.get(step_id) or str(step.get("question") or step_id)
                    lines.append(f"  - `{step.get('evidence_status') or 'unknown'}` {question}")
        else:
            finance_summary_for_record = _meaningful_finance_summary(finance)
            if finance_summary_for_record:
                lines.append(f"- Market/policy link: {_english_finance_summary(finance)}")
        if implementation_steps:
            lines.append("- Execution path:")
            for step in implementation_steps[:5]:
                lines.append(f"  - {step}")
        else:
            lines.append("- Execution path:")
            for step in _direct_execution_steps(record):
                lines.append(f"  - {step}")
        if next_tasks:
            lines.append("- Next exploration tasks:")
            for task in next_tasks[:4]:
                query = str(task.get("query") or "")
                rationale = str(task.get("rationale") or "")
                task_type = str(task.get("task_type") or "exploration")
                if task_type == "record_insight_repair" or _is_internal_repair_task_text(query) or _is_internal_repair_task_text(rationale):
                    lines.append("  - Add official documentation, code implementation, benchmarks, negative cases, and independent reproduction evidence for this record.")
                else:
                    lines.append(f"  - {query}" + (f" — {rationale}" if rationale else ""))
        if record.privacy_level == "private_personalized":
            lines.append("- Privacy note: private personalized source; do not republish without separate verification.")
        if record.commentary_source:
            lines.append("- Commentary note: X-only or social-style signal; treat as commentary unless cross-validated.")
        lines.append("")
    lines.extend(["## Source Index", "", *_source_index(records, analysis_by_topic=analysis_by_topic)])
    return "\n".join(lines).strip() + "\n"


def _paper_walkthrough_block(index: int, publication: PublicationRecord) -> list[str]:
    author_text = ", ".join(publication.authors[:5]) or "Unknown authors"
    topic_text = _topic_labels(publication.topics, chinese=True)
    link = publication.canonical_url or "#"
    pdf_line = f"[PDF]({publication.pdf_url})" if publication.pdf_url else ""
    summary = trim_text(publication.summary, 1400)
    abstract_claims = _claim_sentences_from_excerpt(publication.summary, limit=3)
    abstract_analysis = _paper_abstract_analysis(publication)
    chunk_analysis = _paper_chunk_analysis(publication)
    lines = [
        f"### {index}. [{publication.title}]({link})",
        "",
        " ".join(part for part in [f"[论文链接]({link})", pdf_line] if part),
        "",
        summary or "这篇目前只有题名和来源链接，暂时只能作为候选论文；需要补 abstract、PDF 或作者页面后再进入完整 deep dive。",
        "",
        "#### 当前已知内容",
        "",
        f"作者：{author_text}。主题归类：{topic_text}。",
        "",
    ]
    if abstract_claims:
        for claim in abstract_claims:
            lines.append(f"- {claim}")
    else:
        lines.append("- 当前缺少可抽取的 abstract claim；先补 PDF / abstract / 作者页。")
    lines.extend([
        "",
        "#### Abstract 里的具体研究问题",
        "",
        abstract_analysis["problem"],
        "",
        "#### 机制线索和实验对象",
        "",
    ])
    for item in abstract_analysis["mechanism_signals"]:
        lines.append(f"- {item}")
    lines.extend([
        "",
        "#### 可执行复现入口",
        "",
        f"- 最小实验：{abstract_analysis['minimal_experiment']}",
        f"- 评价指标：{abstract_analysis['metric']}",
        f"- 第一轮 ablation：{abstract_analysis['ablation']}",
        f"- 需要补的材料：{abstract_analysis['missing_materials']}",
        "",
    ])
    if chunk_analysis["has_fulltext_chunks"]:
        lines.extend([
            "#### 全文 chunk 读取",
            "",
            chunk_analysis["content_digest"],
            "",
            "可核查全文片段：",
        ])
        for excerpt in chunk_analysis["evidence_excerpts"][:3]:
            lines.append(f"- {excerpt}")
        lines.extend([
            "",
            "#### 从全文进入论文讲解",
            "",
            f"- 方法/机制：{chunk_analysis['method_reading']}",
            f"- 实验/评价：{chunk_analysis['experiment_reading']}",
            f"- 限制/风险：{chunk_analysis['limitation_reading']}",
            "",
            "#### chunk-grounded 复现实验",
            "",
            f"- {chunk_analysis['reproduction_step']}",
        ])
    lines.extend([
        "",
        "#### 当前证据边界",
        "",
        (
            "当前已经匹配到 source_documents/document_chunks，因此可以先做 chunk-grounded paper walkthrough；"
            "但仍需要继续补 citation graph、official repo、作者说明、复现讨论和完整 limitation。"
            if chunk_analysis["has_fulltext_chunks"]
            else "当前只拿到题名、摘要、作者和基础索引信息；还缺 PDF / HTML 原文、方法段、实验设置、代码和引用谱系。因此这里先写成阅读入口，不把它包装成完整论文讲解。"
        ),
        "",
        "#### 下一轮深挖要补齐",
        "",
        "- 读取或复核 PDF / HTML 原文，并按摘要、方法、实验、限制、引用拆成可检查的阅读片段。",
        "- 提取 method、system diagram、实验设置、dataset、baseline、metric、limitation 和作者声明。",
        "- 补 citation / related work / follow-up / code / benchmark / 复现评论。",
        "- 形成完整论文讲解、论文谱系、复现实验、gap map 和实验蓝图后，才进入正式 Research Brief 正文。",
        "",
        "#### 候选研究问题",
        "",
        f"- 把核心 claim 改写成 benchmark：{_paper_benchmark_question(publication)}",
        "- 查是否有 official repo、作者 GitHub、Papers with Code、OpenReview/论坛讨论和复现失败样例。",
        "- 把作者/实验室放进 90 天谱系，看是否有同方向论文、代码、talk、招聘或产品信号。",
        "",
        "#### 进入深挖队列的任务",
        "",
        f"- topic：`{TOPIC_CN.get(_publication_primary_topic(publication), _publication_primary_topic(publication))}`。",
        "- 任务链：补全文原文 -> 追论文谱系 -> 设计复现实验 -> 挖掘可研究的新问题。",
    ])
    return lines + [""]


def _is_publication_seed_text(text: str) -> bool:
    lowered = re.sub(r"\s+", " ", str(text or "")).strip().lower()
    if not lowered:
        return True
    return any(
        marker in lowered
        for marker in (
            "publication seed for full-text backfill",
            "use this seed to retrieve pdf/html full text",
            "paper_fulltext_backfill_seed",
            "full-text backfill seed",
        )
    )


def _publication_fulltext_chunks(publication: PublicationRecord) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    for chunk in publication.document_chunks:
        text = str(chunk.get("text") or "")
        if len(text.strip()) < 120:
            continue
        if _is_publication_seed_text(text) or _is_internal_trace_text(text):
            continue
        if _is_low_information_publication_chunk(text, title=str(chunk.get("title") or publication.title), url=str(chunk.get("source_url") or publication.canonical_url)):
            continue
        if not _has_publication_fulltext_structure(text):
            continue
        chunks.append(chunk)
    return chunks


def _has_publication_fulltext_structure(text: str) -> bool:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    lowered = clean.lower()
    if len(clean) >= 5000:
        return True
    section_patterns = (
        r"\babstract\b",
        r"\bintroduction\b",
        r"\bbackground\b",
        r"\brelated work\b",
        r"\bmethod(s)?\b",
        r"\bapproach\b",
        r"\barchitecture\b",
        r"\balgorithm\b",
        r"\bexperiment(s)?\b",
        r"\bevaluation\b",
        r"\bresults?\b",
        r"\bablation\b",
        r"\blimitation(s)?\b",
        r"\bdiscussion\b",
        r"\bconclusion\b",
        r"\breferences\b",
        r"摘要",
        r"引言",
        r"方法",
        r"实验",
        r"评估",
        r"结果",
        r"限制",
        r"结论",
        r"参考文献",
    )
    matched = {pattern for pattern in section_patterns if re.search(pattern, lowered)}
    if len(matched) >= 3 and any(re.search(pattern, lowered) for pattern in (r"\bmethod(s)?\b", r"\bexperiment(s)?\b", r"\bevaluation\b", r"\bresults?\b", r"\b算法\b", r"方法", r"实验", r"评估", r"结果")):
        return True
    return False


def _is_low_information_publication_chunk(text: str, *, title: str = "", url: str = "") -> bool:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    lowered = clean.lower()
    boilerplate_markers = (
        "readme",
        "getting started",
        "quickstart",
        "installation",
        "install",
        "usage",
        "license",
        "contributing",
        "table of contents",
        "homepage",
        "index page",
        "目录",
    )
    substantive_markers = (
        "abstract",
        "method",
        "approach",
        "architecture",
        "algorithm",
        "experiment",
        "evaluation",
        "benchmark",
        "dataset",
        "baseline",
        "metric",
        "ablation",
        "result",
        "limitation",
        "paper",
        "research",
        "model",
        "training",
        "inference",
        "agent",
        "policy",
        "proof",
        "hypothesis",
        "实验",
        "方法",
        "评估",
        "数据集",
        "基准",
        "论文",
        "模型",
        "机制",
    )
    if len(clean) < 120:
        return True
    if any(marker in lowered for marker in boilerplate_markers) and len([marker for marker in substantive_markers if marker in lowered]) < 2:
        return True
    return False


def _paper_chunk_analysis(publication: PublicationRecord) -> dict[str, Any]:
    chunks = _publication_fulltext_chunks(publication)
    if not chunks:
        return {
            "has_fulltext_chunks": False,
            "content_digest": "",
            "evidence_excerpts": [],
            "method_reading": "",
            "experiment_reading": "",
            "limitation_reading": "",
            "reproduction_step": "",
        }
    text = "\n\n".join(str(chunk.get("text") or "") for chunk in chunks[:4])
    claims = _claim_sentences_from_excerpt(text, limit=6)
    lower = text.lower()

    def sentence_with(tokens: tuple[str, ...], fallback: str) -> str:
        for sentence in _claim_sentences_from_excerpt(text, limit=16):
            lowered = sentence.lower()
            if any(token in lowered for token in tokens):
                return sentence
        return fallback

    def section_after(label: str) -> str:
        match = re.search(rf"\b{re.escape(label)}\.\s+(.+?)(?=\s+[A-Z][A-Za-z -]{{2,24}}\.\s+|$)", text, flags=re.S)
        if not match:
            return ""
        return trim_text(re.sub(r"\s+", " ", match.group(1)).strip(), 520)

    method = sentence_with(
        ("method", "propose", "framework", "pipeline", "architecture", "model", "policy", "algorithm"),
        "从全文 chunks 看，下一步应把 method section 拆成输入、核心机制、中间表示、输出和验证器。",
    )
    experiment = sentence_with(
        ("experiment", "evaluation", "dataset", "benchmark", "baseline", "metric", "result"),
        "从全文 chunks 看，下一步应定位实验表格、dataset、baseline 和 metric；当前 chunk 还没有足够完整的实验段。",
    )
    limitation = section_after("Limitation") or sentence_with(
        ("limitation", "fail", "risk", "future work", "cannot", "however"),
        "全文 chunks 尚未明确暴露 limitation；复现前要主动找失败样例、负结果和作者的 future work。",
    )
    topic = _publication_primary_topic(publication)
    if topic == "topic_agent_runtime":
        reproduction = (
            "把全文中的 runtime / governance / tool-use claim 编译成小型 agent 任务集：正常任务、违规工具调用、"
            "policy 冲突、审计缺失和恢复任务；比较无治理、静态 ACL、论文机制三种版本。"
        )
    elif topic == "topic_formal_reasoning":
        reproduction = (
            "把全文中的推理 claim 编译成 lemma/task graph，记录 direct baseline、search+verify、去掉 verifier 的 ablation，"
            "再用人工或 proof assistant 检查每一步。"
        )
    elif topic == "topic_ai_infra":
        reproduction = (
            "按全文中的 serving/training/evaluation 条件搭最小 benchmark，固定模型、数据和预算，测 latency、throughput、memory、cost 和失败样例。"
        )
    else:
        reproduction = (
            "从全文 chunks 中抽一个最小可测 claim，构造 input、baseline、method variant、metric 和 falsification case，先做 1-day smoke test。"
        )
    return {
        "has_fulltext_chunks": True,
        "content_digest": "全文层已经读取到这些核心片段：" + "；".join(claims[:3]),
        "evidence_excerpts": [trim_text(str(chunk.get("text") or ""), 420) for chunk in chunks[:3]],
        "method_reading": method,
        "experiment_reading": experiment,
        "limitation_reading": limitation,
        "reproduction_step": reproduction,
    }


def _publication_primary_topic(publication: PublicationRecord) -> str:
    if publication.topics:
        return publication.topics[0]
    text = f"{publication.title} {publication.summary}".lower()
    if any(token in text for token in ("agent", "tool", "workflow", "runtime")):
        return "topic_agent_runtime"
    if any(token in text for token in ("proof", "formal", "theorem", "logic", "reasoning")):
        return "topic_formal_reasoning"
    if any(token in text for token in ("science", "biology", "chemistry", "physics", "robot", "world model")):
        return "topic_ai_for_science"
    if any(token in text for token in ("gpu", "inference", "serving", "compiler", "latency")):
        return "topic_ai_infra"
    return "topic_ai_research_methods"


def _paper_problem_statement(publication: PublicationRecord) -> str:
    summary = str(publication.summary or "").strip()
    if not summary:
        return "当前题名已经提示了一个研究对象，但缺少 abstract；第一步要补 PDF/abstract 后再判断问题定义、方法和验证。"
    first_sentence = _claim_sentences_from_excerpt(summary, limit=1)
    if first_sentence:
        return (
            "从 abstract 看，它首先压缩的是这个问题："
            f"{first_sentence[0]} 读的时候不要只记结论，要把 problem setting、输入输出、约束和评价方式拆出来。"
        )
    return f"从 abstract 看，它要处理的是：{trim_text(summary, 420)}"


def _paper_abstract_analysis(publication: PublicationRecord) -> dict[str, Any]:
    text = re.sub(r"\s+", " ", str(publication.summary or "")).strip()
    lowered = f"{publication.title} {text}".lower()
    problem = _paper_problem_statement(publication)
    mechanism_signals: list[str] = []
    metric = "核心 claim 的任务成功率、baseline 差距、失败样例覆盖率和可复现性"
    minimal_experiment = _paper_first_experiment(publication)
    ablation = "去掉论文声称最关键的机制，比较 baseline / full method / ablated method 的差异。"
    missing_materials = "PDF/HTML 全文、method section、实验表格、代码、数据、baseline 和 limitation。"

    if any(token in lowered for token in ("deontic", "policy", "governance", "compliance", "privacy", "security")):
        problem = (
            "这篇论文的具体问题不是泛泛的 agent safety，而是：当 LLM agent 能调用工具、操作数据、安装软件、"
            "并跨组织和其他 agent 协作时，企业治理不能只靠登录权限；它需要 runtime 级别的允许、禁止、义务、审计和冲突处理机制。"
        )
        mechanism_signals.extend(
            [
                "研究对象：tool invocation、data manipulation、software installation、cross-agent / cross-organization coordination 这些高风险行为。",
                "机制线索：把 governance policy 放进 runtime，而不是只做静态 access control；要检查 permission、prohibition、obligation 和 audit trail 如何表达。",
                "失败模式：agent 合法登录但执行了越权工作流、跨组织泄漏数据、安装不合规软件，或多个 policy 冲突时无法解释裁决。",
            ]
        )
        metric = "违规动作拦截率、误拦截率、policy conflict resolution 正确率、审计日志完整性、人工修正成本"
        minimal_experiment = (
            "构造 10 个企业 agent 任务：正常工具调用、禁止工具调用、必须记录审计日志、跨组织协作和冲突 policy；"
            "比较无 policy runtime、静态 ACL、deontic runtime 三种方案。"
        )
        ablation = "去掉 obligation/audit 或 conflict-resolution 模块，测违规动作、漏审计和人工修正成本是否上升。"
        missing_materials = "policy language 示例、runtime architecture、违规/合规任务集、审计日志格式、冲突处理规则和代码。"
    elif any(token in lowered for token in ("diffusion language", "denoising", "autoregressive", "parallel refinement")):
        problem = (
            "这篇论文要解决的是 diffusion language models 是否真能成为 autoregressive generation 的替代范式："
            "它不是只问生成质量，而是比较 whole-sequence denoising、parallel refinement、推理成本、评测协议和数据集差异。"
        )
        mechanism_signals.extend(
            [
                "研究对象：next-token autoregressive decoding vs iterative denoising / parallel sequence refinement。",
                "机制线索：denoising steps、noise schedule、masking/refinement policy 和 reranking/verifier 可能共同决定质量和延迟。",
                "失败模式：评测协议不同导致看似改进；parallel refinement 降低延迟但牺牲局部一致性或长文 coherence。",
            ]
        )
        metric = "质量-延迟-成本 frontier、per-token/sequence consistency、吞吐、编辑稳定性和 benchmark 可比性"
        minimal_experiment = "在同一数据和同一 decoding budget 下比较 autoregressive baseline、diffusion LM、少步 denoising 和多步 denoising。"
        ablation = "固定模型规模与数据，分别改变 denoising steps、noise schedule、parallel refinement 和 reranker。"
        missing_materials = "模型配置、评测协议、数据集、推理预算、denoising schedule、代码和失败样例。"
    elif any(token in lowered for token in ("blind spot", "epistemic", "attribution divergence", "clinical tabular")):
        problem = (
            "这篇论文的核心问题是 LLM 在结构化临床表格任务中是否知道自己不知道什么；它用 cross-model attribution divergence "
            "比较 LLM 和 XGBoost 一类模型对特征的依赖差异，试图把 epistemic uncertainty 变成可测信号。"
        )
        mechanism_signals.extend(
            [
                "研究对象：verbalized confidence 是否可靠，以及 attribution divergence 是否能暴露模型盲点。",
                "机制线索：LLM 和传统模型在同一 tabular prediction task 上若依赖不同特征，可能提示分布外、错因或知识盲区。",
                "失败模式：attribution 方法本身不稳定，或 divergence 只反映模型类型差异而不是 epistemic uncertainty。",
            ]
        )
        metric = "blind-spot detection precision/recall、校准误差、attribution stability、临床错误类型覆盖"
        minimal_experiment = "用一个小型 tabular 数据集训练 XGBoost，再让 LLM 做同一预测，比较 confidence、feature attribution 和错误样例。"
        ablation = "替换 attribution 方法、打乱关键特征、改变 prompt confidence elicitation，检查 divergence 是否仍能预测错误。"
        missing_materials = "数据集、特征解释方法、LLM prompt、XGBoost baseline、错误标签和临床变量说明。"
    elif any(token in lowered for token in ("multi-agent", "deliberation", "anchor", "degroot", "friedkin")):
        problem = (
            "这篇论文不是只说 multi-agent debate 有用，而是把多 agent deliberation 建模为带隐藏 anchor 的意见动态："
            "agent 既受群体影响，也受内部初始信念牵引，所以 debate 可能纠错，也可能把早期偏差稳定成共识。"
        )
        mechanism_signals.extend(
            [
                "研究对象：多轮 exchange / revise answers 的 trajectory，而不是最终答案文本。",
                "机制线索：group pull、internal belief anchor、轮次、可见理由和投票/共识机制共同影响结果。",
                "失败模式：看似 debate 的收益其实来自多样采样或投票；强 anchor 会让错误在讨论中扩散。",
            ]
        )
        metric = "错误纠正率、anchor sensitivity、轮次边际收益、debate vs vote 差异、共识错误率"
        minimal_experiment = "同一问题集跑 single strong model、independent sampling+vote、multi-agent deliberation，并注入不同强度 anchor。"
        ablation = "去掉互相可见的理由、改变 anchor 强度、限制轮次，测 debate 是否仍优于 vote。"
        missing_materials = "问题集、agent prompt、轮次 transcript、anchor 注入方式、投票规则和错误分类。"
    elif any(token in lowered for token in ("defi", "risk", "supervision", "forecast", "graph time-series")):
        problem = (
            "这篇论文把 DeFi 风险监管拆成 forecast-grounded agentic supervision：重点不是让 LLM 直接判断高风险，"
            "而是先用结构化证据和图时间序列预测约束 agent，减少弱证据过度解读和高风险误报。"
        )
        mechanism_signals.extend(
            [
                "研究对象：链上信用风险、图暴露、forecast signal、监管决策和 LLM 解释层之间的路由。",
                "机制线索：先由 graph time-series / structured evidence 形成风险候选，再让 agent 解释和生成监管动作。",
                "失败模式：LLM 过读弱证据、false alarms 高、评估指标不符合监管者真正成本函数。",
            ]
        )
        metric = "false-alarm rate、missed-risk rate、forecast calibration、监管动作 precision、证据可追溯性"
        minimal_experiment = "用一个小型 DeFi 交易/借贷图，构造风险事件标签，比较 LLM-only、forecast-only、forecast-grounded agent。"
        ablation = "去掉 forecast grounding 或 structured evidence routing，测 false alarm 是否上升。"
        missing_materials = "链上数据、风险标签、图模型输出、监管动作定义、LLM 决策 trace 和评估成本函数。"
    else:
        extracted_terms = []
        for token in ("framework", "pipeline", "benchmark", "dataset", "evaluation", "agent", "tool", "model", "representation", "calibration"):
            if token in lowered:
                extracted_terms.append(token)
        if extracted_terms:
            mechanism_signals.append(f"abstract 明确出现的机制/对象词：{', '.join(extracted_terms[:6])}。")
        mechanism_signals.append("先把 abstract 中的 claim 拆成 input、method、output、metric、limitation 五格，避免只做标题级摘要。")

    if not mechanism_signals:
        mechanism_signals.append("当前 abstract 还不足以定位机制；先补全文 method / experiment section 后再写成完整论文讲解。")
    return {
        "problem": problem,
        "mechanism_signals": mechanism_signals[:5],
        "metric": metric,
        "minimal_experiment": minimal_experiment,
        "ablation": ablation,
        "missing_materials": missing_materials,
    }


def _paper_method_reading(publication: PublicationRecord) -> str:
    summary = str(publication.summary or "").lower()
    if any(token in summary for token in ("framework", "pipeline", "system", "architecture")):
        return "优先找 system diagram、模块边界和数据流：输入是什么，经过哪些中间表示，最后用什么 metric 验证。复现时先搭最小 pipeline，而不是直接追求完整性能。"
    if any(token in summary for token in ("benchmark", "dataset", "evaluation", "measure")):
        return "优先读 benchmark/evaluation 定义：样本如何构造、标签或评分如何产生、baseline 是谁、metric 是否能捕捉真实能力。复现时先复刻评价脚本。"
    if any(token in summary for token in ("agent", "tool", "planning", "reasoning")):
        return "优先画 agent trajectory：模型看到什么上下文，调用什么工具，状态怎么保存，失败怎么恢复，哪个环节提供验证反馈。"
    if any(token in summary for token in ("policy", "governance", "security", "privacy", "compliance")):
        return "优先拆治理机制：规则如何表达，runtime 如何执行，冲突如何处理，审计证据如何产生。实验要覆盖正常路径、违规路径和边界冲突。"
    return "优先从 abstract 抽出方法动词和验证对象：作者到底提出了模型、数据、理论、评价框架还是系统。随后找 method figure 和 experiment table，把它们转成最小可运行步骤。"


def _paper_benchmark_question(publication: PublicationRecord) -> str:
    topic = _publication_primary_topic(publication)
    if topic == "topic_formal_reasoning":
        return "模型/方法是否真的提高了可验证推理，而不只是写出更像证明的文本？"
    if topic == "topic_agent_runtime":
        return "它是否让 agent 在长任务里更可靠：恢复率、错误定位、工具调用成功率或人工修正成本是否改善？"
    if topic == "topic_ai_for_science":
        return "它是否缩短 hypothesis -> experiment -> measurement 的循环，并能在新数据或新约束下复现？"
    if topic == "topic_ai_infra":
        return "它是否降低推理/训练/部署的边际成本：延迟、吞吐、显存、稳定性或美元成本是否改善？"
    return "它是否提出了能跨数据、跨模型或跨任务复用的评价变量？"


def _paper_first_experiment(publication: PublicationRecord) -> str:
    topic = _publication_primary_topic(publication)
    if topic == "topic_formal_reasoning":
        return "选一个最小证明/推理样例，要求模型输出 lemma graph，并用人工或 proof assistant 检查每条边是否成立。"
    if topic == "topic_agent_runtime":
        return "选 3 个短 agent 任务，分别记录 prompt、工具调用、失败恢复和最终 artifact，比较有无该机制时的成功率。"
    if topic == "topic_ai_for_science":
        return "复刻 abstract 中最小的数据/仿真/评价链，只验证一个核心 claim，先不追求完整论文规模。"
    if topic == "topic_ai_infra":
        return "搭一个最小 serving/benchmark case，测 latency、throughput、memory 和 cost，并保留失败日志。"
    return "把 abstract 中最核心的一句话改写成输入、baseline、metric 三件事，先跑一个可审查的最小样例。"


def _zh_publication_problem(problem: str, publication: PublicationRecord) -> str:
    problem = _reader_text(problem)
    if not problem:
        return "当前 abstract 还不足以定位机制；先补全文、方法段、实验表格、代码和引用谱系。"
    if _is_english_structured_text(problem):
        terms = "、".join(_technical_terms(problem, limit=8)) or _reader_text(publication.title, fallback="这篇论文")
        return (
            f"从 abstract 看，它主要围绕 `{terms}` 提出问题；现在只能作为研究入口，"
            "还需要读 method、experiment、limitation 和相关代码后才能写成完整论文讲解。"
        )
    return problem


def _dedupe_publications(publications: list[PublicationRecord], *, limit: int = 10) -> list[PublicationRecord]:
    deduped: list[PublicationRecord] = []
    seen: set[str] = set()
    for publication in publications:
        key = _canonical_url_key(publication.canonical_url) or _title_key(publication.title)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(publication)
        if len(deduped) >= limit:
            break
    return deduped


def _candidate_publication_line(publication: PublicationRecord) -> str:
    link = f"[{publication.title}]({publication.canonical_url})" if publication.canonical_url else publication.title
    abstract_analysis = _paper_abstract_analysis(publication)
    problem = str(abstract_analysis.get("problem") or _paper_problem_statement(publication))
    problem = re.sub(r"^从 abstract 看，它首先压缩的是这个问题：", "", problem).strip()
    problem = trim_text(_zh_publication_problem(problem, publication), 260)
    topic = TOPIC_CN.get(_publication_primary_topic(publication), _publication_primary_topic(publication))
    return (
        f"- {link}：`{topic}`。{problem} "
        "下一步先补 PDF/HTML 全文、方法段、实验表格、代码和引用谱系；补齐前不写成长篇论文讲解。"
    )


def _publications_by_topic(publications: list[PublicationRecord]) -> dict[str, list[PublicationRecord]]:
    grouped: dict[str, list[PublicationRecord]] = {}
    for publication in _dedupe_publications(publications, limit=50):
        grouped.setdefault(_publication_primary_topic(publication), []).append(publication)
    return grouped


def _render_research_brief(
    date: str,
    research_records: list[SignalRecord],
    publications: list[PublicationRecord],
    analysis_by_topic: dict[str, AnalysisArtifact] | None = None,
    *,
    candidate_records: list[SignalRecord] | None = None,
    lookback_main_days: int = 30,
    lookback_deep_days: int = 90,
) -> str:
    analysis_by_topic = analysis_by_topic or {}
    candidate_records = candidate_records or []
    report_anchor = _parse_dt(date)
    now = (
        report_anchor + timedelta(days=1) - timedelta(microseconds=1)
        if report_anchor is not None and re.fullmatch(r"\d{4}-\d{2}-\d{2}", date)
        else report_anchor or datetime.now(UTC)
    )
    main_cutoff = now - timedelta(days=lookback_main_days)
    deep_cutoff = now - timedelta(days=lookback_deep_days)

    def in_window(record: SignalRecord, *, start: datetime) -> bool:
        stamp = _parse_dt(record.published_at)
        return stamp is None or stamp >= start

    recent = _dedupe_records([record for record in research_records if in_window(record, start=main_cutoff)], limit=8)
    deep = _dedupe_records([record for record in research_records if in_window(record, start=deep_cutoff)])
    recent_candidates = _dedupe_records(
        [record for record in candidate_records if in_window(record, start=main_cutoff)],
        limit=8,
    )
    theme_records: dict[str, list[SignalRecord]] = {}
    for record in deep:
        topic = _primary_topic(record)
        theme_records.setdefault(topic, []).append(record)
    publication_themes = _publications_by_topic(publications)
    theme_counts = {topic: len(records) for topic, records in theme_records.items()}
    for topic, items in publication_themes.items():
        theme_counts[topic] = theme_counts.get(topic, 0) + len(items)
    ranked_themes = sorted(theme_counts.items(), key=lambda item: item[1], reverse=True)

    lines = [
        "---",
        "title: Research Brief",
        f"date: {date}",
        "tags:",
        "  - intelligence/research",
        "  - ai",
        "---",
        "",
        f"# Research Brief — {date}",
        "",
        "## Research Thesis",
        "",
        "这份 brief 不把研究当作当天 headline，而是把最近 30 天的变化和最近 90 天的脉络串起来，优先观察 papers、研究工作流、关键人物与实验室网络如何共同移动。",
        "",
        "## Theme Clusters",
        "",
    ]
    for topic, count in ranked_themes[:6]:
        lines.append(f"- {TOPIC_CN.get(topic, topic)}：{count} 条相关信号")
    if not ranked_themes:
        lines.append("- 当前 run 中没有足够的 research theme clusters。")

    lines.extend(["", "## Theme Briefs", ""])
    rendered_themes = 0
    for topic, _count in ranked_themes[:4]:
        records_for_theme = theme_records.get(topic, [])
        publications_for_theme = publication_themes.get(topic, [])
        rendered_records: list[tuple[SignalRecord, AnalysisArtifact, dict[str, Any]]] = []
        for record in records_for_theme:
            analysis = _analysis_for_record(record, analysis_by_topic)
            if not analysis:
                continue
            rendered_records.append((record, analysis, _effective_record_insight(record, analysis)))
        if not rendered_records and not publications_for_theme:
            continue
        rendered_themes += 1
        lines.extend([f"### {TOPIC_CN.get(topic, topic)}", ""])
        record_titles = [record.title for record, _analysis, _insight in rendered_records[:4]]
        paper_titles = [publication.title for publication in publications_for_theme[:4]]
        titles = "；".join([*record_titles, *paper_titles][:5])
        if rendered_records:
            lines.append(f"这个 theme 已有本条信息级别的深挖分析支撑。当前最值得读的记录：{titles}。")
        else:
            lines.append(
                f"这个 theme 目前主要由论文流撑起，适合先做第一轮问题地图、方法比较和实验入口：{titles}。"
            )
        lines.append("")
        if rendered_records:
            lines.extend(["#### 重点研究记录", ""])
            for index, (record, analysis, insight) in enumerate(rendered_records[:2], start=1):
                lines.extend(_research_brief_record_block(index, record, analysis, insight, heading_level=5))
        if publications_for_theme:
            lines.extend(["#### 论文阅读入口", ""])
            for publication in publications_for_theme[:3]:
                source = f"[{publication.title}]({publication.canonical_url})" if publication.canonical_url else publication.title
                lines.append(f"- {source}：{_paper_benchmark_question(publication)}")
            lines.append("")
    if rendered_themes == 0:
        lines.extend(["- 没有主题通过 research artifact 深度门；本 brief 只能保留候选与修复任务。", ""])

    topic_digests = _reader_ready_topic_analyses(analysis_by_topic, limit=5)
    if topic_digests:
        lines.extend(["## Topic-Level Research Digests", ""])
        lines.append("下面这些主题已经形成可继续研究的证据簇，适合先看问题、机制、假设和实验入口，再决定哪些单条信息值得升级为完整深挖。")
        lines.append("")
        for index, analysis in enumerate(topic_digests, start=1):
            lines.extend(_topic_research_digest_block(index, analysis, heading_level=3))

    lines.extend(["## 30-day Key Developments", ""])
    recent_ready: list[tuple[SignalRecord, AnalysisArtifact, dict[str, Any]]] = []
    for record in recent:
        analysis = _analysis_for_record(record, analysis_by_topic)
        if analysis is None:
            continue
        recent_ready.append((record, analysis, _effective_record_insight(record, analysis)))
    if recent_ready:
        for index, (record, analysis, insight) in enumerate(recent_ready[:8], start=1):
            lines.extend(_research_brief_record_block(index, record, analysis, insight, heading_level=3))
    else:
        lines.extend(["- 最近 30 天没有通过本条信息深挖门的研究项；浅层条目只放入候选队列。", ""])
    if recent_candidates:
        lines.extend(["### 30-day Candidate Watchlist", ""])
        for record in recent_candidates[:6]:
            lines.append(
                f"- [{record.title}]({record.source_url})：缺本条信息原文读取、研究问题、假设或实验蓝图，暂不写成正式研究进展。"
                if record.source_url
                else f"- {record.title}：缺本条信息原文读取、研究问题、假设或实验蓝图，暂不写成正式研究进展。"
            )
        lines.append("")

    lines.extend(["## 90-day Lineage / History", ""])
    lineage_rows = 0
    for record in deep[:8]:
        if not record.history:
            continue
        lineage_rows += 1
        lines.extend([f"### {record.title}", ""])
        for history in record.history[:4]:
            lines.append(f"- {history.get('date') or 'unknown'} · [{history.get('title') or 'History point'}]({history.get('url') or record.source_url})")
        lines.append("")
    if lineage_rows == 0:
        lines.append("- 当前数据里还没有足够长的 lineage history；后续主要依赖持续回填与多次运行累积。")
        lines.append("")

    deduped_publications = _dedupe_publications(publications, limit=20)
    fulltext_publications = [publication for publication in deduped_publications if _publication_fulltext_chunks(publication)]
    candidate_publications = [publication for publication in deduped_publications if not _publication_fulltext_chunks(publication)]

    lines.extend(["## Key Papers", ""])
    if fulltext_publications:
        for index, publication in enumerate(fulltext_publications[:6], start=1):
            lines.extend(_paper_walkthrough_block(index, publication))
    elif publications:
        lines.append("- 当前没有通过全文 chunk 门的 Key Paper；下面只列候选论文队列，不把 abstract-only 条目写成完整论文讲解。")
    else:
        lines.append("- 当前 run 尚未沉淀出可列出的 paper 记录。")
    if candidate_publications:
        lines.extend(["", "## Candidate Paper Queue", ""])
        lines.append("- 这些论文只有摘要、索引或低信息片段，先作为研究入口；系统已生成 full-text / lineage backfill 任务。")
        for publication in candidate_publications[:10]:
            lines.append(_candidate_publication_line(publication))

    lines.extend(["", "## Key People / Graph Changes", ""])
    lines.extend(
        [
            f"- 通过深挖门的研究 signal 数：{len(research_records)}",
            f"- 候选但未深挖完成的研究 signal 数：{len(candidate_records)}",
            f"- 论文数：{len(publications)}",
            "- 后续重点应继续把作者映射成 canonical people，并把 coauthor / mention 关系转为稳定 graph memory。",
            "",
            "## Open Questions",
            "",
            "- 哪些研究主题已经开始形成稳定的 paper -> code -> adoption 链？",
            "- 哪些作者或实验室在最近 30-90 天里反复出现，值得升格到长期 track？",
            "- 哪些研究方向已经从 commentary 变成可验证、可复用的 execution workflow？",
            "",
            "## Deep-dive Candidates",
            "",
        ]
    )
    for topic, _count in ranked_themes[:4]:
        lines.append(f"- {TOPIC_CN.get(topic, topic)}：建议生成单独 deep dive，补实验室、作者、论文和代码 lineage。")
    if not ranked_themes:
        lines.append("- 先补 papers 和 graph 后再生成下一版 deep-dive candidate。")
    lines.append("")
    publication_links = [
        {"title": publication.title, "url": publication.canonical_url or publication.pdf_url}
        for publication in _dedupe_publications(publications, limit=20)
        if publication.canonical_url or publication.pdf_url
    ]
    lines.extend(
        [
            "## Source Index",
            "",
            *_source_index(
                research_records,
                candidate_records,
                analysis_by_topic=analysis_by_topic,
                extra_links=publication_links,
            ),
            "",
        ]
    )
    return "\n".join(lines).strip() + "\n"


def _render_html_wrapper(product_id: str, title: str, markdown: str) -> str:
    return render_research_reader_html(product_id, title, markdown)


def _register_products(conn: sqlite3.Connection, products: dict[str, OutputProduct]) -> None:
    now = utc_now()
    for product in products.values():
        conn.execute(
            """
            INSERT INTO content_products
              (id, name, product_type, audience, cadence, default_formats, publish_policy, status, raw_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              name=excluded.name,
              product_type=excluded.product_type,
              audience=excluded.audience,
              cadence=excluded.cadence,
              default_formats=excluded.default_formats,
              publish_policy=excluded.publish_policy,
              raw_json=excluded.raw_json,
              updated_at=excluded.updated_at
            """,
            (
                product.id,
                product.name,
                product.product_type,
                product.audience,
                product.cadence,
                json.dumps(list(product.default_formats), ensure_ascii=False),
                product.publish_policy,
                json.dumps(
                    {
                        "target_channels": list(product.target_channels),
                        "sections": list(product.sections),
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                now,
                now,
            ),
        )


def _load_source_interactions(
    conn: sqlite3.Connection,
    normalized_event_id: str,
    *,
    limit: int = 8,
) -> tuple[dict[str, Any], ...]:
    try:
        rows = conn.execute(
            """
            SELECT interaction_type, external_id, canonical_url, author_name,
                   author_handle, author_url, text, published_at, value_score
            FROM source_interactions
            WHERE parent_normalized_event_id = ?
              AND value_score >= 35
            ORDER BY value_score DESC, published_at DESC, external_id ASC
            LIMIT ?
            """,
            (normalized_event_id, limit),
        ).fetchall()
    except sqlite3.OperationalError:
        return ()
    return tuple(
        {
            "interaction_type": row["interaction_type"],
            "external_id": row["external_id"],
            "canonical_url": row["canonical_url"],
            "author_name": row["author_name"],
            "author_handle": row["author_handle"],
            "author_url": row["author_url"],
            "text": row["text"],
            "published_at": row["published_at"],
            "value_score": float(row["value_score"]),
        }
        for row in rows
    )


def _load_signal_records(conn: sqlite3.Connection, *, run_id: str) -> list[SignalRecord]:
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT
          ci.ref_id AS normalized_event_id,
          ss.final_score,
          ss.status AS score_status,
          se.branch,
          se.signal_json,
          ne.normalized_json,
          re.url AS source_url,
          re.source_id,
          s.name AS source_name,
          s.type AS source_type,
          s.platform AS source_platform,
          s.raw_json AS source_raw_json
        FROM signal_scores ss
        JOIN candidate_items ci ON ci.id = ss.candidate_id
        JOIN normalized_events ne ON ne.id = ci.ref_id
        JOIN raw_events re ON re.id = ne.raw_event_id
        JOIN sources s ON s.id = re.source_id
        LEFT JOIN signal_events se ON se.normalized_event_id = ne.id
        WHERE ss.run_id = ?
          AND ci.ref_type = 'normalized_event'
          AND ss.status IN ('accepted', 'shortlisted', 'candidate')
        ORDER BY ss.final_score DESC, ne.id ASC
        """,
        (run_id,),
    ).fetchall()
    records: list[SignalRecord] = []
    seen: set[str] = set()
    for row in rows:
        normalized = _loads(row["normalized_json"])
        if not _score_is_headline_pool_eligible(
            source_type=str(row["source_type"] or ""),
            source_platform=str(row["source_platform"] or ""),
            score_status=str(row["score_status"] or ""),
            score=float(row["final_score"] or 0),
            normalized=normalized,
        ):
            continue
        if row["normalized_event_id"] in seen:
            continue
        seen.add(row["normalized_event_id"])
        source_raw = _loads(row["source_raw_json"])
        signal_json = _loads(row["signal_json"])
        refined_topics = _refined_topics_for_event(
            conn,
            str(row["normalized_event_id"]),
            [str(topic) for topic in normalized.get("topic_ids", []) if str(topic)],
        )
        privacy_level = str(
            normalized.get("privacy_level")
            or source_raw.get("privacy", {}).get("visibility")
            or ("private_personalized" if row["source_platform"] == "zhihu" else "public")
        )
        records.append(
            SignalRecord(
                normalized_event_id=row["normalized_event_id"],
                title=str(normalized.get("title") or "Untitled signal"),
                summary=trim_text(str(normalized.get("summary") or normalized.get("content_excerpt") or ""), 520),
                source_url=str(row["source_url"] or ""),
                source_id=str(row["source_id"]),
                source_name=str(row["source_name"] or row["source_id"]),
                source_type=str(row["source_type"] or ""),
                source_platform=str(row["source_platform"] or ""),
                score=float(row["final_score"]),
                score_status=str(row["score_status"]),
                fact_status=str(signal_json.get("fact_status") or "candidate_signal"),
                published_at=str(normalized.get("published_at") or ""),
                topics=refined_topics,
                org_ids=tuple(str(org) for org in normalized.get("org_ids", []) if str(org)),
                history=tuple(history for history in normalized.get("history", []) if isinstance(history, dict)),
                branch=str(row["branch"] or "daily_brief"),
                privacy_level=privacy_level,
                commentary_source=bool(normalized.get("commentary_source") or signal_json.get("fact_status") == "commentary_source"),
                interactions=_load_source_interactions(conn, str(row["normalized_event_id"])),
            )
        )
    return records


def _load_promoted_signal_records(
    conn: sqlite3.Connection,
    *,
    limit: int = 30,
    analysis_run_id: str | None = None,
) -> list[SignalRecord]:
    conn.row_factory = sqlite3.Row
    analysis_filter = (
        " AND json_extract(se.signal_json, '$.analysis_run_id') = ?"
        if analysis_run_id
        else ""
    )
    params: list[Any] = [
        REPORT_GATE_VERSION,
        ANALYSIS_READY_SIGNAL_PROMOTION_VERSION,
    ]
    if analysis_run_id:
        params.append(analysis_run_id)
    params.append(max(limit * 20, 500))
    rows = conn.execute(
        f"""
        SELECT
          se.normalized_event_id,
          se.score AS final_score,
          se.branch,
          se.signal_json,
          ne.normalized_json,
          re.url AS source_url,
          re.source_id,
          s.name AS source_name,
          s.type AS source_type,
          s.platform AS source_platform,
          s.raw_json AS source_raw_json
        FROM signal_events se
        JOIN normalized_events ne ON ne.id = se.normalized_event_id
        JOIN raw_events re ON re.id = ne.raw_event_id
        JOIN sources s ON s.id = re.source_id
        WHERE json_extract(se.signal_json, '$.promoted_by') IN (?, ?)
          {analysis_filter}
        ORDER BY se.score DESC, se.normalized_event_id ASC
        LIMIT ?
        """,
        tuple(params),
    ).fetchall()
    records: list[SignalRecord] = []
    seen: set[str] = set()
    seen_record_keys: set[str] = set()
    for row in rows:
        event_id = str(row["normalized_event_id"])
        if event_id in seen:
            continue
        seen.add(event_id)
        normalized = _loads(row["normalized_json"])
        source_raw = _loads(row["source_raw_json"])
        signal_json = _loads(row["signal_json"])
        analysis_topic_id = str(signal_json.get("analysis_topic_id") or "")
        topics = _refined_topics_for_event(
            conn,
            event_id,
            [str(topic) for topic in normalized.get("topic_ids", []) if str(topic)],
            extra_topic=analysis_topic_id,
        )
        privacy_level = str(
            normalized.get("privacy_level")
            or source_raw.get("privacy", {}).get("visibility")
            or ("private_personalized" if row["source_platform"] == "zhihu" else "public")
        )
        record = SignalRecord(
            normalized_event_id=event_id,
            title=str(normalized.get("title") or signal_json.get("title") or "Untitled promoted signal"),
            summary=trim_text(str(normalized.get("summary") or normalized.get("content_excerpt") or ""), 520),
            source_url=str(row["source_url"] or signal_json.get("source_url") or ""),
            source_id=str(row["source_id"]),
            source_name=str(row["source_name"] or row["source_id"]),
            source_type=str(row["source_type"] or ""),
            source_platform=str(row["source_platform"] or ""),
            score=float(row["final_score"] or 0),
            score_status=str(signal_json.get("score_status") or "promoted"),
            fact_status=str(signal_json.get("fact_status") or "candidate_signal"),
            published_at=str(normalized.get("published_at") or ""),
            topics=topics,
            org_ids=tuple(str(org) for org in normalized.get("org_ids", []) if str(org)),
            history=tuple(history for history in normalized.get("history", []) if isinstance(history, dict)),
            branch=str(row["branch"] or "daily_brief"),
            privacy_level=privacy_level,
            commentary_source=bool(normalized.get("commentary_source") or signal_json.get("fact_status") == "commentary_source"),
            interactions=_load_source_interactions(conn, event_id),
        )
        record_key = _record_dedupe_key(record)
        if record_key in seen_record_keys:
            continue
        seen_record_keys.add(record_key)
        records.append(record)
        if len(records) >= limit:
            break
    return records


def _merge_signal_records(*groups: list[SignalRecord]) -> list[SignalRecord]:
    merged: list[SignalRecord] = []
    seen: set[str] = set()
    for group in groups:
        for record in group:
            if record.normalized_event_id in seen:
                continue
            seen.add(record.normalized_event_id)
            merged.append(record)
    return merged


def _load_private_records(conn: sqlite3.Connection, *, run_id: str) -> list[SignalRecord]:
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT
          ci.ref_id AS normalized_event_id,
          ss.final_score,
          ss.status AS score_status,
          ne.normalized_json,
          re.url AS source_url,
          re.source_id,
          s.name AS source_name,
          s.type AS source_type,
          s.platform AS source_platform,
          s.raw_json AS source_raw_json
        FROM signal_scores ss
        JOIN candidate_items ci ON ci.id = ss.candidate_id
        JOIN normalized_events ne ON ne.id = ci.ref_id
        JOIN raw_events re ON re.id = ne.raw_event_id
        JOIN sources s ON s.id = re.source_id
        WHERE ss.run_id = ?
          AND ci.ref_type = 'normalized_event'
          AND (s.platform = 'zhihu' OR s.type IN ('personal_collection', 'openapi_search', 'openapi_global_search', 'openapi_hot_list'))
        ORDER BY ss.final_score DESC, ne.id ASC
        """,
        (run_id,),
    ).fetchall()
    records: list[SignalRecord] = []
    seen: set[str] = set()
    for row in rows:
        if row["normalized_event_id"] in seen:
            continue
        seen.add(row["normalized_event_id"])
        normalized = _loads(row["normalized_json"])
        source_raw = _loads(row["source_raw_json"])
        refined_topics = _refined_topics_for_event(
            conn,
            str(row["normalized_event_id"]),
            [str(topic) for topic in normalized.get("topic_ids", []) if str(topic)],
        )
        records.append(
            SignalRecord(
                normalized_event_id=row["normalized_event_id"],
                title=str(normalized.get("title") or "Private signal"),
                summary=trim_text(str(normalized.get("summary") or normalized.get("content_excerpt") or ""), 520),
                source_url=str(row["source_url"] or ""),
                source_id=str(row["source_id"]),
                source_name=str(row["source_name"] or row["source_id"]),
                source_type=str(row["source_type"] or ""),
                source_platform=str(row["source_platform"] or ""),
                score=float(row["final_score"]),
                score_status=str(row["score_status"]),
                fact_status="private_personalized_signal",
                published_at=str(normalized.get("published_at") or ""),
                topics=refined_topics,
                org_ids=tuple(),
                history=tuple(),
                branch="private_personalized",
                privacy_level=str(normalized.get("privacy_level") or source_raw.get("privacy", {}).get("visibility") or "private_personalized"),
                commentary_source=False,
                interactions=_load_source_interactions(conn, str(row["normalized_event_id"])),
            )
        )
    return records


def _load_publications(conn: sqlite3.Connection) -> list[PublicationRecord]:
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, title, canonical_url, pdf_url, published_at, venue, raw_json FROM publications ORDER BY published_at DESC, id ASC"
    ).fetchall()
    publications: list[PublicationRecord] = []
    for row in rows:
        raw = _loads(row["raw_json"])
        publications.append(
            PublicationRecord(
                publication_id=str(row["id"]),
                title=str(row["title"]),
                summary=trim_text(str(raw.get("summary") or raw.get("abstract") or ""), 900),
                canonical_url=str(row["canonical_url"] or ""),
                pdf_url=str(row["pdf_url"] or raw.get("pdf_url") or ""),
                published_at=str(row["published_at"] or ""),
                venue=str(row["venue"] or ""),
                authors=tuple(str(author) for author in raw.get("authors", []) if str(author)),
                topics=tuple(str(topic) for topic in raw.get("topic_ids", []) if str(topic)),
                document_chunks=tuple(_publication_document_chunks(conn, row=row)),
            )
        )
    return publications


def _publication_document_chunks(conn: sqlite3.Connection, *, row: sqlite3.Row) -> list[dict[str, Any]]:
    title = str(row["title"] or "")
    canonical_url = str(row["canonical_url"] or "")
    raw = _loads(row["raw_json"])
    pdf_url = str(row["pdf_url"] or raw.get("pdf_url") or "")
    title_like = f"%{title[:120]}%" if title else "%"
    rows = conn.execute(
        """
        SELECT
          sd.id AS document_id,
          sd.title,
          sd.source_url,
          sd.extraction_method,
          dc.id AS chunk_id,
          dc.chunk_index,
          dc.text,
          dc.char_count
        FROM source_documents sd
        JOIN document_chunks dc ON dc.document_id = sd.id
        WHERE (sd.source_url = ? AND ? != '')
           OR (sd.source_url = ? AND ? != '')
           OR (LOWER(sd.title) LIKE LOWER(?) AND ? != '')
        ORDER BY
          CASE
            WHEN sd.source_url = ? THEN 0
            WHEN sd.source_url = ? THEN 1
            ELSE 2
          END,
          sd.id ASC,
          dc.chunk_index ASC
        LIMIT 16
        """,
        (canonical_url, canonical_url, pdf_url, pdf_url, title_like, title, canonical_url, pdf_url),
    ).fetchall()
    chunks: list[dict[str, Any]] = []
    for chunk_row in rows:
        text = str(chunk_row["text"] or "")
        if not text.strip():
            continue
        chunks.append(
            {
                "document_id": str(chunk_row["document_id"] or ""),
                "title": str(chunk_row["title"] or title),
                "source_url": str(chunk_row["source_url"] or canonical_url or pdf_url),
                "chunk_id": str(chunk_row["chunk_id"] or ""),
                "chunk_index": int(chunk_row["chunk_index"] or 0),
                "text": text,
                "char_count": int(chunk_row["char_count"] or len(text)),
                "extraction_method": str(chunk_row["extraction_method"] or ""),
            }
        )
    return chunks


def _load_topic_timeline(conn: sqlite3.Connection, *, limit: int = 40) -> list[TopicTimelineRecord]:
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT tt.topic_id, rt.title AS topic_title, tt.event_date, tt.title, tt.source_url,
               tt.layer, tt.importance
        FROM topic_timeline tt
        JOIN research_topics rt ON rt.id = tt.topic_id
        ORDER BY tt.importance DESC, tt.event_date DESC, tt.topic_id
        LIMIT ?
        """,
        (limit * 5,),
    ).fetchall()
    records: list[TopicTimelineRecord] = []
    seen: set[tuple[str, str, str, str]] = set()
    for row in rows:
        source_url = str(row["source_url"] or "")
        title = str(row["title"])
        key = (
            str(row["topic_id"]),
            str(row["event_date"]),
            _canonical_url_key(source_url),
            _title_key(title),
        )
        if key in seen:
            continue
        seen.add(key)
        records.append(
            TopicTimelineRecord(
                topic_id=str(row["topic_id"]),
                topic_title=str(row["topic_title"]),
                event_date=str(row["event_date"]),
                title=title,
                source_url=source_url,
                layer=str(row["layer"] or "fact"),
                importance=float(row["importance"] or 0),
            )
        )
        if len(records) >= limit:
            break
    return records


def _load_findings(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    limit: int = 16,
    analysis_run_id: str | None = None,
) -> list[FindingRecord]:
    conn.row_factory = sqlite3.Row
    analysis_filter = " AND af.analysis_run_id = ?" if analysis_run_id else ""
    params: list[Any] = [run_id]
    if analysis_run_id:
        params.append(analysis_run_id)
    params.append(limit)
    rows = conn.execute(
        f"""
        SELECT af.topic_id, rt.title AS topic_title, af.finding_type, af.title, af.body, af.confidence
        FROM analysis_findings af
        JOIN analysis_runs ar ON ar.id = af.analysis_run_id
        JOIN research_topics rt ON rt.id = af.topic_id
        WHERE ar.run_id = ?
          {analysis_filter}
        ORDER BY af.confidence DESC, af.created_at DESC
        LIMIT ?
        """,
        tuple(params),
    ).fetchall()
    return [
        FindingRecord(
            topic_id=str(row["topic_id"]),
            topic_title=str(row["topic_title"]),
            finding_type=str(row["finding_type"]),
            title=str(row["title"]),
            body=str(row["body"]),
            confidence=float(row["confidence"] or 0),
        )
        for row in rows
    ]


def _load_forecasts(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    limit: int = 12,
    analysis_run_id: str | None = None,
) -> list[ForecastRecord]:
    conn.row_factory = sqlite3.Row
    if analysis_run_id:
        scope_filter = "fi.analysis_run_id = ?"
        params: tuple[Any, ...] = (analysis_run_id, limit * 3)
    else:
        scope_filter = "ar.run_id = ? OR ar.run_id IS NULL"
        params = (run_id, limit * 3)
    rows = conn.execute(
        f"""
        SELECT fi.topic_id, rt.title AS topic_title, fi.title, fi.forecast_text, fi.horizon,
               fi.confidence
        FROM forecast_items fi
        LEFT JOIN analysis_runs ar ON ar.id = fi.analysis_run_id
        JOIN research_topics rt ON rt.id = fi.topic_id
        WHERE {scope_filter}
        ORDER BY fi.confidence DESC, fi.created_at DESC
        LIMIT ?
        """,
        params,
    ).fetchall()
    forecasts: list[ForecastRecord] = []
    seen: set[tuple[str, str, str]] = set()
    for row in rows:
        title = str(row["title"])
        forecast_text = str(row["forecast_text"])
        if _is_template_forecast(title, forecast_text):
            continue
        key = (str(row["topic_id"]), _title_key(title), _title_key(forecast_text))
        if key in seen:
            continue
        seen.add(key)
        forecasts.append(
            ForecastRecord(
                topic_id=str(row["topic_id"]),
                topic_title=str(row["topic_title"]),
                title=title,
                forecast_text=forecast_text,
                horizon=str(row["horizon"]),
                confidence=float(row["confidence"] or 0),
            )
        )
        if len(forecasts) >= limit:
            break
    return forecasts


def _load_analysis_artifacts(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    analysis_run_id: str | None = None,
) -> dict[str, AnalysisArtifact]:
    conn.row_factory = sqlite3.Row
    analysis_filter = "WHERE aa.analysis_run_id = ?" if analysis_run_id else ""
    params: tuple[str, ...] = (
        (analysis_run_id, run_id) if analysis_run_id else (run_id,)
    )
    rows = conn.execute(
        f"""
        SELECT aa.topic_id, rt.title AS topic_title, aa.status, aa.artifact_json,
               aa.quality_json, aa.source_event_ids_json
        FROM analysis_artifacts aa
        LEFT JOIN research_topics rt ON rt.id = aa.topic_id
        {analysis_filter}
        ORDER BY CASE WHEN aa.run_id = ? THEN 0 ELSE 1 END,
                 aa.updated_at DESC,
                 aa.topic_id
        """,
        params,
    ).fetchall()
    artifacts: dict[str, AnalysisArtifact] = {}
    for row in rows:
        try:
            source_ids_data = json.loads(row["source_event_ids_json"] or "[]")
        except json.JSONDecodeError:
            source_ids_data = []
        source_ids = tuple(str(item) for item in source_ids_data if str(item))
        artifact = _loads(row["artifact_json"])
        quality = _loads(row["quality_json"])
        topic_id = str(row["topic_id"])
        if topic_id in artifacts:
            continue
        action_context = research_action_context_for_topic(conn, topic_id=topic_id)
        if any(int(value or 0) for value in action_context["counts"].values()):
            artifact = {**artifact, "research_actions": action_context}
        artifacts[topic_id] = AnalysisArtifact(
            topic_id=topic_id,
            topic_title=str(row["topic_title"] or row["topic_id"]),
            status=str(row["status"] or quality.get("status") or "backlog"),
            artifact=artifact,
            quality=quality,
            source_event_ids=source_ids,
        )
    return artifacts


def _analysis_for_record(record: SignalRecord, analysis_by_topic: dict[str, AnalysisArtifact]) -> AnalysisArtifact | None:
    is_index_like = _record_is_index_like(record)
    for topic_id in record.topics:
        artifact = analysis_by_topic.get(topic_id)
        if not artifact or not _analysis_covers_record(record, artifact):
            continue
        if _record_has_substantive_insight(record, artifact):
            if is_index_like:
                explicit_insight = _record_insight_for(record, artifact.artifact)
                if (
                    not explicit_insight
                    or not _record_insight_has_trusted_live_generation(explicit_insight)
                    or _record_insight_generation_blockers(explicit_insight)
                ):
                    continue
            return artifact
        if is_index_like:
            continue
    return None


def _record_insight_has_trusted_live_generation(insight: dict[str, Any]) -> bool:
    generation = insight.get("_generation") if isinstance(insight.get("_generation"), dict) else {}
    return (
        str(generation.get("source") or "") == "live_ai_record_refinement"
        and str(generation.get("status") or "") == "pass"
    )


def _refined_topics_for_event(
    conn: sqlite3.Connection,
    normalized_event_id: str,
    fallback_topics: Iterable[str],
    *,
    extra_topic: str = "",
) -> tuple[str, ...]:
    rows = conn.execute(
        """
        SELECT topic_id
        FROM topic_evidence
        WHERE evidence_type = 'normalized_event'
          AND ref_id = ?
        ORDER BY strength DESC, topic_id ASC
        """,
        (normalized_event_id,),
    ).fetchall()
    topics = [str(row["topic_id"]) for row in rows if str(row["topic_id"])]
    if not topics:
        topics = [str(topic) for topic in fallback_topics if str(topic)]
    if extra_topic and extra_topic not in topics:
        topics.append(extra_topic)
    return tuple(dict.fromkeys(topics))


def _existing_analysis_for_record(record: SignalRecord, analysis_by_topic: dict[str, AnalysisArtifact]) -> AnalysisArtifact | None:
    for topic_id in record.topics:
        artifact = analysis_by_topic.get(topic_id)
        if artifact:
            return artifact
    return None


def _analysis_is_renderable(analysis: AnalysisArtifact) -> bool:
    blockers = set(str(item) for item in analysis.quality.get("blockers", []) if str(item))
    weighted = float(analysis.quality.get("weighted_score") or 0.0)
    has_documents = bool((analysis.artifact.get("source_document_context") or {}).get("chunk_count"))
    has_invention = bool(
        analysis.artifact.get("invention_hypotheses")
        or analysis.artifact.get("experiment_blueprints")
        or analysis.artifact.get("research_problem_reframe")
    )
    status_ok = analysis.status == "pass" or weighted >= 0.75
    return (
        status_ok
        and has_documents
        and has_invention
        and _analysis_has_content_depth(analysis)
        and blockers.issubset(NON_RENDER_BLOCKERS)
    )


def _analysis_needs_repair(analysis: AnalysisArtifact) -> bool:
    blockers = set(str(item) for item in analysis.quality.get("blockers", []) if str(item))
    return bool(blockers) or analysis.status != "pass"


def _write_artifact(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _output_file_receipt(
    path: Path,
    *,
    media_type: str,
    product_id: str,
    artifact_id: str | None = None,
) -> dict[str, Any]:
    content = path.read_bytes()
    receipt: dict[str, Any] = {
        "path": str(path),
        "media_type": media_type,
        "product_id": product_id,
        "size_bytes": len(content),
        "content_sha256": hashlib.sha256(content).hexdigest(),
    }
    if artifact_id:
        receipt["artifact_id"] = artifact_id
    return receipt


def _store_output(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    product: OutputProduct,
    report_dir: Path,
    file_name: str,
    markdown: str,
    html_text: str | None,
    normalized_event_ids: list[str],
) -> dict[str, Any]:
    created_at = utc_now()
    md_path = report_dir / file_name
    _write_artifact(md_path, markdown)
    md_artifact_id = _artifact_id(run_id, product.id, "markdown")
    md_receipt = _output_file_receipt(
        md_path,
        media_type="text/markdown",
        product_id=product.id,
        artifact_id=md_artifact_id,
    )
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type, size_bytes, created_at, raw_json)
        VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          uri=excluded.uri,
          content_sha256=excluded.content_sha256,
          media_type=excluded.media_type,
          size_bytes=excluded.size_bytes,
          created_at=excluded.created_at,
          raw_json=excluded.raw_json
        """,
        (
            md_artifact_id,
            run_id,
            "markdown_report",
            str(md_path),
            md_receipt["content_sha256"],
            "text/markdown",
            md_receipt["size_bytes"],
            created_at,
            json.dumps({"product_id": product.id, "path": str(md_path)}, ensure_ascii=False, sort_keys=True),
        ),
    )
    html_artifact_id = None
    output_files = [md_receipt]
    if html_text is not None:
        html_path = report_dir / file_name.replace(".md", ".html")
        _write_artifact(html_path, html_text)
        html_artifact_id = _artifact_id(run_id, product.id, "html")
        html_receipt = _output_file_receipt(
            html_path,
            media_type="text/html",
            product_id=product.id,
            artifact_id=html_artifact_id,
        )
        conn.execute(
            """
            INSERT INTO artifacts
              (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type, size_bytes, created_at, raw_json)
            VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              uri=excluded.uri,
              content_sha256=excluded.content_sha256,
              media_type=excluded.media_type,
              size_bytes=excluded.size_bytes,
              created_at=excluded.created_at,
              raw_json=excluded.raw_json
            """,
            (
                html_artifact_id,
                run_id,
                "html_report",
                str(html_path),
                html_receipt["content_sha256"],
                "text/html",
                html_receipt["size_bytes"],
                created_at,
                json.dumps({"product_id": product.id, "path": str(html_path)}, ensure_ascii=False, sort_keys=True),
            ),
        )
        output_files.append(html_receipt)
    report_output_id = _report_output_id(run_id, product.id)
    conn.execute(
        """
        INSERT INTO report_outputs
          (id, run_id, product_id, title, status, markdown_artifact_id, html_artifact_id,
           source_event_ids_json, target_channels_json, quality_report_id, created_at, updated_at, raw_json)
        VALUES (?, ?, ?, ?, 'rendered', ?, ?, ?, ?, NULL, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          title=excluded.title,
          status=excluded.status,
          markdown_artifact_id=excluded.markdown_artifact_id,
          html_artifact_id=excluded.html_artifact_id,
          source_event_ids_json=excluded.source_event_ids_json,
          target_channels_json=excluded.target_channels_json,
          updated_at=excluded.updated_at,
          raw_json=excluded.raw_json
        """,
        (
            report_output_id,
            run_id,
            product.id,
            product.name,
            md_artifact_id,
            html_artifact_id,
            json.dumps(normalized_event_ids, ensure_ascii=False),
            json.dumps(list(product.target_channels), ensure_ascii=False),
            created_at,
            created_at,
            json.dumps({"file_name": file_name, "product_type": product.product_type}, ensure_ascii=False, sort_keys=True),
        ),
    )
    return {
        "product_id": product.id,
        "markdown_path": str(md_path),
        "html_path": str(report_dir / file_name.replace(".md", ".html")) if html_text is not None else None,
        "report_output_id": report_output_id,
        "output_files": output_files,
    }


def _report_quality_id(run_id: str) -> str:
    return "quality_" + hashlib.sha256(f"{run_id}:report-promotion".encode("utf-8")).hexdigest()[:16]


def _repair_task_id(topic_id: str, task_type: str, query: str) -> str:
    return "explore_" + hashlib.sha256(f"{topic_id}:{task_type}:{query}".encode("utf-8")).hexdigest()[:16]


def _record_topic_id(record: SignalRecord) -> str:
    for topic_id in record.topics:
        if str(topic_id).strip():
            return str(topic_id)
    return "topic_research_workflow"


def _write_report_repair_task(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    topic_id: str,
    topic_title: str,
    reason: str,
    priority: str = "p1",
) -> str:
    query = f"{topic_title} expert lens corpus source chunks debate missing evidence"
    task_type = "expert_lens_depth_repair" if reason == "expert_lens_depth_below_9_5" else "report_quality_repair"
    task_id = _repair_task_id(topic_id, task_type, query)
    now = utc_now()
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
           query, rationale, task_json, created_at, updated_at)
        VALUES (?, ?, NULL, ?, 'queued', ?, 'public', ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
          status=CASE WHEN exploration_tasks.status IN ('completed', 'running') THEN exploration_tasks.status ELSE 'queued' END,
          priority=excluded.priority,
          rationale=excluded.rationale,
          task_json=excluded.task_json,
          updated_at=excluded.updated_at
        """,
        (
            task_id,
            topic_id,
            task_type,
            priority,
            query,
            f"Generated by {REPORT_GATE_VERSION}: {reason}. Use repo-local analysis/report/quality skills to repair depth before the next formal report.",
            json.dumps(
                {
                    "generated_by": REPORT_GATE_VERSION,
                    "origin_run_id": run_id,
                    "reason": reason,
                    "required_skills": [
                        "getinfo-analysis-first-writer",
                        "getinfo-quality-repair",
                        "getinfo-source-curator",
                    ],
                    "success_criteria": [
                        "retrieve source document chunks and expert corpus chunks",
                        "rerun expert-lens RAG/debate or explain why it is blocked",
                        "produce concrete invention hypotheses and experiment blueprints",
                    ],
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            now,
            now,
        ),
    )
    return task_id


def _gated_record_repair_shape(
    record: SignalRecord,
    analysis: AnalysisArtifact | None,
) -> tuple[str, str, str, str]:
    blockers = set(str(item) for item in (analysis.quality.get("blockers", []) if analysis else []) if str(item))
    if _record_is_index_like(record):
        task_type = "source_specific_article_discovery"
        reason = "index_or_homepage_signal"
        query = f"{record.source_name or record.title} latest specific article post paper release {record.source_url}".strip()
        rationale = "The signal points to a homepage or index page. The formal report needs a concrete article, paper, release, or event page with source chunks."
    elif analysis is None:
        task_type = "record_insight_repair"
        reason = "no_analysis_artifact"
        query = f"{record.title} record-specific source reread research question hypotheses experiment blueprint"
        rationale = (
            "The signal was gated out because no topic analysis artifact exists. Start with this exact record: "
            "retrieve matching source chunks, build record-local source reading, then let daily_heavy create the topic artifact."
        )
    elif "missing_source_document_chunks" in blockers or not (analysis.artifact.get("source_document_context") or {}).get("chunk_count"):
        task_type = "source_document_backfill"
        reason = "missing_source_document_chunks"
        query = f"{record.title} original source fulltext chunks {record.source_url}".strip()
        rationale = "The signal was gated out because the topic lacks original source document chunks for analysis-first grounding."
    elif {"missing_research_invention_hypotheses", "missing_experiment_blueprints"} & blockers:
        task_type = "research_invention_repair"
        reason = ",".join(sorted(blockers & {"missing_research_invention_hypotheses", "missing_experiment_blueprints"}))
        query = f"{record.title} research hypotheses experiment blueprints implementation path"
        rationale = "The signal has evidence but lacks research invention output strong enough for the formal deep-intelligence layer."
    elif analysis is not None and _analysis_is_renderable(analysis) and _record_insight_gaps(record, analysis):
        gaps = _record_insight_gaps(record, analysis)
        reason = ",".join(gaps)
        if "missing_record_finance_catalyst_chain" in gaps:
            task_type = "finance_policy_backfill"
            query = (
                f"{record.title} earnings capex guidance AI infrastructure supply chain rates tax accounting "
                f"Section 174 layoffs shareholder pressure cloud contracts {record.source_url}"
            ).strip()
            rationale = (
                "The market signal was gated out because it lacks a finance/policy catalyst chain. "
                "Backfill earnings/capex, supply-chain, rates/liquidity, tax/accounting, labor, shareholder, and AI-infra evidence before rendering it as formal Finance Info."
            )
        elif "missing_record_source_chunk_reading" in gaps and _record_has_only_low_information_or_title_chunks(record, analysis):
            task_type = "source_document_backfill"
            reason = "low_information_or_title_only_source_chunks"
            query = f"{record.title} original article body full text source chunks {record.source_url}".strip()
            rationale = (
                "The signal has matching chunks, but they are title-only, README-like, or otherwise too low-information "
                "to ground a formal research card. Fetch the actual article/paper/blog body before rerunning analysis."
            )
        else:
            task_type = "record_insight_repair"
            query = f"{record.title} record-specific source reread research question hypotheses experiment blueprint"
            rationale = "The topic artifact exists, but this exact signal lacks record-local source reading, research invention, and experiment design."
    else:
        task_type = "report_quality_repair"
        reason = "analysis_not_renderable"
        query = f"{record.title} report quality source evidence invention repair"
        rationale = "The signal was gated out because its topic analysis did not meet formal report rendering requirements."
    return task_type, reason, query, rationale


def _route_specific_repair_requirements(record: SignalRecord) -> dict[str, list[str]]:
    route = _event_route(record)
    if route == "platform":
        return {
            "required_evidence": [
                "official changelog/blog/API docs for this exact platform record",
                "model/runtime capability details such as context, tools, permissions, browser/IDE integration, or deployment path",
                "workflow evidence: task completion, recovery, artifact persistence, latency/cost, or developer evals",
                "implementation path for GetInformation or StudyOS integration",
            ],
            "success_criteria": [
                "record_insight explains the actual developer/runtime mechanism, not a generic AI research summary",
                "experiment_blueprints include a workflow benchmark with task, baseline, metric, and failure condition",
                "next_exploration_tasks name concrete docs, changelogs, repos, evals, or developer reports to fetch",
            ],
        }
    if route == "research":
        return {
            "required_evidence": [
                "original article/paper/blog/source chunks for this exact record",
                "related paper lineage, author/lab/project context, or code/reproduction entry point when applicable",
                "method, mechanism, benchmark, dataset, limitation, and failure-mode evidence",
                "learning prerequisites and personal research/build path",
            ],
            "success_criteria": [
                "record_insight teaches the actual source content before synthesis",
                "research_problem_reframe converts the source into a falsifiable research question",
                "experiment_blueprints include minimal experiment, dataset/input, metric, and falsification criteria",
                "method_transfer_candidates and invention_hypotheses are specific to this source record",
            ],
        }
    if route == "personal":
        return {
            "required_evidence": [
                "private source provenance and privacy scope",
                "original private/local chunks or capsule references",
                "public cross-validation tasks before any public-facing claim",
            ],
            "success_criteria": [
                "private evidence is marked private_prior or private_personalized",
                "public report routes exclude private-only original text",
                "next_exploration_tasks separate private follow-up from public verification",
            ],
        }
    return {"required_evidence": [], "success_criteria": []}


def _write_gated_record_repair_task(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    record: SignalRecord,
    analysis_by_topic: dict[str, AnalysisArtifact],
) -> str:
    topic_id = _record_topic_id(record)
    analysis = _existing_analysis_for_record(record, analysis_by_topic)
    task_type, reason, query, rationale = _gated_record_repair_shape(record, analysis)
    privacy_scope = str(record.privacy_level or "public")
    status = "candidate" if privacy_scope.startswith("private") else "queued"
    task_id = _repair_task_id(topic_id, task_type, query)
    now = utc_now()
    generator = "daily_heavy_record_insight" if task_type == "record_insight_repair" else REPORT_GATE_VERSION
    route_requirements = _route_specific_repair_requirements(record)
    provider_hints_by_task = {
        "source_specific_article_discovery": ["brave_web", "hn_algolia"],
        "source_document_backfill": ["brave_web", "hn_algolia"],
        "analysis_artifact_repair": ["brave_web", "arxiv_api", "openalex", "github_repos", "hn_algolia"],
        "research_invention_repair": ["arxiv_api", "openalex", "github_repos", "brave_web", "hn_algolia"],
        "record_insight_repair": ["arxiv_api", "openalex", "github_repos", "brave_web", "hn_algolia"],
        "finance_policy_backfill": ["brave_web", "market_data", "sec_filings", "company_ir", "macro_data"],
        "report_quality_repair": ["brave_web", "arxiv_api", "openalex", "github_repos", "hn_algolia"],
    }
    required_evidence_by_task = {
        "source_specific_article_discovery": ["specific article/release/paper URL", "source_documents", "document_chunks"],
        "source_document_backfill": ["source_documents", "document_chunks"],
        "analysis_artifact_repair": ["analysis_artifact", "source_documents", "document_chunks"],
        "research_invention_repair": ["research_problem_reframe", "invention_hypotheses", "experiment_blueprints"],
        "record_insight_repair": [
            "matching source chunks for source_record_id",
            "record-local source_document_reading",
            "record-local invention_hypotheses",
            "record-local experiment_blueprints",
        ],
        "finance_policy_backfill": [
            "price or market snapshot",
            "earnings/capex/guidance evidence",
            "supply-chain or AI infrastructure evidence",
            "rates/liquidity/tax/accounting context",
            "explicit catalyst_chain and verification_tasks",
        ],
        "report_quality_repair": ["analysis_artifact", "quality_json", "renderable deep card"],
    }
    payload = {
        "generated_by": generator,
        "origin_run_id": run_id,
        "origin_gate": REPORT_GATE_VERSION,
        "reason": reason,
        "event_route": _event_route(record),
        "display_topic": _display_topic_for_record(record),
        "provider_hints": provider_hints_by_task.get(task_type, ["brave_web", "hn_algolia"]),
        "required_evidence": list(
            dict.fromkeys(
                required_evidence_by_task.get(task_type, ["source evidence"])
                + route_requirements.get("required_evidence", [])
            )
        ),
        "output_routes": [
            "exploration.execute",
            "document_grounding.ensure",
            "topic.assign_backfill",
            "research_invention.mine",
            "daily_heavy.analyze",
            "report.generate",
        ],
        "source_record_id": record.normalized_event_id,
        "source_record_url": record.source_url,
        "source_record_title": record.title,
        "source_record": {
            "normalized_event_id": record.normalized_event_id,
            "title": record.title,
            "source_url": record.source_url,
            "source_id": record.source_id,
            "source_type": record.source_type,
            "source_platform": record.source_platform,
            "privacy_level": record.privacy_level,
            "commentary_source": record.commentary_source,
        },
        "analysis_state": {
            "analysis_artifact_id": None if analysis is None else f"{analysis.topic_id}:{analysis.status}",
            "status": None if analysis is None else analysis.status,
            "blockers": [] if analysis is None else analysis.quality.get("blockers", []),
            "weighted_score": None if analysis is None else analysis.quality.get("weighted_score"),
        },
        "success_criteria": [
            "retrieve or create source_documents and document_chunks when missing",
            "create record_insights for this normalized_event_id from matching source chunks",
            "rerun topic backfill, research invention, and daily heavy analysis",
            "produce a renderable analysis_artifact with source links and invention hypotheses",
        ]
        + route_requirements.get("success_criteria", [])
        + (
            [
                "populate finance_policy_links.catalyst_chain with market, company, macro/policy, and AI-infra steps",
                "populate finance_policy_links.verification_tasks with concrete follow-up checks",
                "do not promote market snapshots to formal Finance Info without independent catalyst evidence",
            ]
            if task_type == "finance_policy_backfill"
            else []
        ),
    }
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
           query, rationale, task_json, created_at, updated_at)
        VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
          status=CASE
            WHEN exploration_tasks.status IN ('completed', 'running') THEN exploration_tasks.status
            ELSE excluded.status
          END,
          priority=excluded.priority,
          privacy_scope=excluded.privacy_scope,
          rationale=excluded.rationale,
          task_json=excluded.task_json,
          updated_at=excluded.updated_at
        """,
        (
            task_id,
            topic_id,
            task_type,
            status,
            "p0" if record.score >= 85 else "p1",
            privacy_scope,
            trim_text(query, 600),
            trim_text(rationale, 1000),
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    return task_id


def _write_publication_fulltext_repair_task(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    publication: PublicationRecord,
) -> str:
    topic_id = _publication_primary_topic(publication)
    task_type = "paper_fulltext_backfill"
    query = " ".join(
        part
        for part in [
            publication.title,
            "paper fulltext PDF HTML method experiment dataset baseline metric code citations reproduction",
            publication.canonical_url,
            publication.pdf_url,
        ]
        if part
    ).strip()
    rationale = (
        "Research Brief listed this paper from metadata/abstract only. Fetch full text and build paper_walkthrough, "
        "paper_lineage, reproduction_plan, gap map, and experiment_blueprint before rendering it as formal research."
    )
    task_id = _repair_task_id(topic_id, task_type, query)
    now = utc_now()
    payload = {
        "generated_by": REPORT_GATE_VERSION,
        "origin_run_id": run_id,
        "origin_gate": REPORT_GATE_VERSION,
        "reason": "research_brief_publication_missing_fulltext_analysis",
        "provider_hints": ["arxiv_api", "openalex", "semantic_scholar", "github_repos", "brave_web"],
        "required_evidence": [
            "paper PDF or HTML full text",
            "document_chunks",
            "method and experiment sections",
            "citation or related-work context",
            "code or implementation evidence when available",
        ],
        "output_routes": [
            "exploration.execute",
            "document_grounding.ensure",
            "topic.assign_backfill",
            "research_expansion.mine",
            "research_invention.mine",
            "daily_heavy.analyze",
            "report.generate",
        ],
        "publication": {
            "publication_id": publication.publication_id,
            "title": publication.title,
            "canonical_url": publication.canonical_url,
            "pdf_url": publication.pdf_url,
            "published_at": publication.published_at,
            "venue": publication.venue,
            "authors": list(publication.authors),
            "topics": list(publication.topics),
        },
        "success_criteria": [
            "source_documents and document_chunks exist for the publication full text",
            "paper_walkthrough explains abstract, background, mechanism, method, experiments, and limitations",
            "paper_lineage includes prior work, follow-up candidates, authors/labs, and code/benchmark links",
            "reproduction_plan contains dataset, baseline, metric, minimal experiment, compute estimate, and falsification criteria",
            "research_invention output includes novelty gaps, method transfer, hypotheses, and experiment blueprints",
        ],
    }
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
           query, rationale, task_json, created_at, updated_at)
        VALUES (?, ?, NULL, ?, 'queued', 'p0', 'public', ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
          status=CASE
            WHEN exploration_tasks.status IN ('completed', 'running') THEN exploration_tasks.status
            ELSE 'queued'
          END,
          priority='p0',
          privacy_scope='public',
          rationale=excluded.rationale,
          task_json=excluded.task_json,
          updated_at=excluded.updated_at
        """,
        (
            task_id,
            topic_id,
            task_type,
            trim_text(query, 800),
            trim_text(rationale, 1000),
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    return task_id


def _write_publication_deepening_task(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    publication: PublicationRecord,
) -> str:
    topic_id = _publication_primary_topic(publication)
    task_type = "paper_lineage_backfill"
    query = " ".join(
        part
        for part in [
            publication.title,
            "citation graph prior work follow-up code benchmark reproduction dataset baseline implementation critique",
            publication.canonical_url,
            publication.pdf_url,
        ]
        if part
    ).strip()
    rationale = (
        "Research Brief already has source document chunks for this paper. Continue beyond full text: recover citation lineage, "
        "official/author code, benchmark context, reproduction attempts, limitations, and experiment blueprints."
    )
    task_id = _repair_task_id(topic_id, task_type, query)
    now = utc_now()
    chunk_refs = [
        {
            "document_id": str(chunk.get("document_id") or ""),
            "chunk_id": str(chunk.get("chunk_id") or ""),
            "source_url": str(chunk.get("source_url") or ""),
            "chunk_index": int(chunk.get("chunk_index") or 0),
        }
        for chunk in _publication_fulltext_chunks(publication)[:8]
    ]
    payload = {
        "generated_by": REPORT_GATE_VERSION,
        "origin_run_id": run_id,
        "origin_gate": REPORT_GATE_VERSION,
        "reason": "research_brief_publication_has_fulltext_needs_lineage_reproduction",
        "provider_hints": ["arxiv_api", "openalex", "github_repos", "brave_web"],
        "required_evidence": [
            "citation graph and prior work",
            "follow-up papers or related work",
            "official repository, author GitHub, or implementation evidence when available",
            "benchmark, dataset, baseline, metric, and reproduction discussion",
            "critique, limitation, or negative result evidence",
        ],
        "output_routes": [
            "exploration.execute",
            "topic.assign_backfill",
            "research_expansion.mine",
            "research_invention.mine",
            "daily_heavy.analyze",
            "report.generate",
        ],
        "publication": {
            "publication_id": publication.publication_id,
            "title": publication.title,
            "canonical_url": publication.canonical_url,
            "pdf_url": publication.pdf_url,
            "published_at": publication.published_at,
            "venue": publication.venue,
            "authors": list(publication.authors),
            "topics": list(publication.topics),
        },
        "source_document_chunks": chunk_refs,
        "success_criteria": [
            "paper_lineage includes prior work, follow-up candidates, author/lab links, and citation context",
            "code/reproduction evidence is searched and recorded, including absence when no implementation exists",
            "reproduction_plan contains dataset, baseline, metric, minimal experiment, compute estimate, and falsification criteria",
            "research_invention creates novelty gaps, method transfer, hypotheses, and experiment blueprints from the full-text evidence",
        ],
    }
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
           query, rationale, task_json, created_at, updated_at)
        VALUES (?, ?, NULL, ?, 'queued', 'p0', 'public', ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
          status=CASE
            WHEN exploration_tasks.status IN ('completed', 'running') THEN exploration_tasks.status
            ELSE 'queued'
          END,
          priority='p0',
          privacy_scope='public',
          rationale=excluded.rationale,
          task_json=excluded.task_json,
          updated_at=excluded.updated_at
        """,
        (
            task_id,
            topic_id,
            task_type,
            trim_text(query, 800),
            trim_text(rationale, 1000),
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    return task_id


def _write_report_quality_gate(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    daily_records: list[SignalRecord],
    analysis_by_topic: dict[str, AnalysisArtifact],
    gated_watchlist: list[SignalRecord],
    publications: list[PublicationRecord],
    outputs: list[dict[str, Any]],
    promoted_signal_event_ids: list[str],
    edition_manifest: DailyEditionManifest | None = None,
    pre_render_promotion: dict[str, Any] | None = None,
) -> dict[str, Any]:
    repair_task_ids: list[str] = []
    renderable_topics = [
        analysis for analysis in analysis_by_topic.values()
        if _analysis_is_renderable(analysis)
    ]
    repair_topics = [
        analysis for analysis in renderable_topics
        if _analysis_needs_repair(analysis)
    ]
    for analysis in repair_topics[:8]:
        blockers = [str(item) for item in analysis.quality.get("blockers", []) if str(item)] or ["analysis_status_not_pass"]
        for blocker in blockers[:2]:
            repair_task_ids.append(
                _write_report_repair_task(
                    conn,
                    run_id=run_id,
                    topic_id=analysis.topic_id,
                    topic_title=analysis.topic_title,
                    reason=blocker,
                )
            )
    gated_repair_task_ids: list[str] = []
    gated_repair_task_types: dict[str, int] = {}
    for record in gated_watchlist[:12]:
        task_id = _write_gated_record_repair_task(
            conn,
            run_id=run_id,
            record=record,
            analysis_by_topic=analysis_by_topic,
        )
        gated_repair_task_ids.append(task_id)
        repair_task_ids.append(task_id)
        task_row = conn.execute("SELECT task_type FROM exploration_tasks WHERE id = ?", (task_id,)).fetchone()
        if task_row:
            task_type = str(task_row["task_type"])
            gated_repair_task_types[task_type] = gated_repair_task_types.get(task_type, 0) + 1
    publication_repair_task_ids: list[str] = []
    publication_deepening_task_ids: list[str] = []
    for publication in _dedupe_publications(publications, limit=10):
        if _publication_fulltext_chunks(publication):
            task_id = _write_publication_deepening_task(
                conn,
                run_id=run_id,
                publication=publication,
            )
            publication_deepening_task_ids.append(task_id)
            repair_task_ids.append(task_id)
            gated_repair_task_types["paper_lineage_backfill"] = gated_repair_task_types.get("paper_lineage_backfill", 0) + 1
            continue
        task_id = _write_publication_fulltext_repair_task(
            conn,
            run_id=run_id,
            publication=publication,
        )
        publication_repair_task_ids.append(task_id)
        repair_task_ids.append(task_id)
        gated_repair_task_types["paper_fulltext_backfill"] = gated_repair_task_types.get("paper_fulltext_backfill", 0) + 1
    ai_credentials = provider_credential_readiness()
    repair_execution_plan = {
        "status": "repair_needed" if gated_repair_task_ids or repair_task_ids else "none",
        "taskTypeCounts": gated_repair_task_types,
        "recordInsightRepairCount": int(gated_repair_task_types.get("record_insight_repair", 0)),
        "paperFulltextBackfillCount": int(gated_repair_task_types.get("paper_fulltext_backfill", 0)),
        "paperLineageBackfillCount": int(gated_repair_task_types.get("paper_lineage_backfill", 0)),
        "nextContractSteps": [
            "exploration.schedule generated_by=daily_heavy_record_insight",
            "exploration.execute generated_by=daily_heavy_record_insight",
            "exploration.schedule generated_by=report-promotion-gate-v1",
            "exploration.execute generated_by=report-promotion-gate-v1",
            "document_grounding.ensure",
            "topic.assign_backfill",
            "research_invention.mine",
            "daily_heavy.analyze ai_mode=dynamic",
            "signal_promotion.promote_analysis_ready",
            "report.generate",
        ],
        "credentialReadiness": ai_credentials,
        "blockedHints": [
            hint
            for hint, ready in (
                ("CPA/OpenAI/Gemini key missing: live record insight refinement will stay candidate-only.", ai_credentials["cpa"] or ai_credentials["openai"] or ai_credentials["gemini"]),
                ("Brave key missing: web backfill will rely on arXiv/OpenAlex/GitHub/HN/public sources only.", ai_credentials["brave"]),
            )
            if not ready
        ],
    }
    required_skill_checkpoints = [
        {
            "skill": "getinfo-analysis-first-writer",
            "status": "pass" if renderable_topics else "fail",
            "evidence": "renderable analysis_artifacts",
        },
        {
            "skill": "getinfo-report-writer",
            "status": "pass" if daily_records and outputs else "fail",
            "evidence": "non-empty headline desk plus separately gated deep dossiers",
        },
        {
            "skill": "getinfo-quality-repair",
            "status": "pass" if repair_task_ids or not gated_watchlist else "warn",
            "evidence": "repair exploration tasks generated for shallow/gated outputs",
        },
        {
            "skill": "getinfo-run-triage",
            "status": "pass",
            "evidence": "quality report persisted for failed-run or shallow-run inspection",
        },
        {
            "skill": "getinfo-source-curator",
            "status": "pass",
            "evidence": "repair tasks preserve source/task provenance instead of silently dropping signals",
        },
        {
            "skill": "getinfo-people-graph-curator",
            "status": "pass",
            "evidence": "analysis artifacts remain topic/source/evidence linked for graph follow-up",
        },
    ]
    edition_ready = edition_manifest is None or edition_manifest.status == "ready"
    status = (
        "pass"
        if edition_ready and len(daily_records) >= 3 and outputs and renderable_topics
        else "repair_proposed"
    )
    payload = {
        "schemaVersion": 1,
        "gateVersion": REPORT_GATE_VERSION,
        "status": status,
        "runId": run_id,
        "summary": {
            "analysisReadySignalCount": len(daily_records),
            "renderableTopicCount": len(renderable_topics),
            "repairTopicCount": len(repair_topics),
            "gatedWatchlistCount": len(gated_watchlist),
            "outputCount": len(outputs),
            "repairTaskCount": len(set(repair_task_ids)),
            "gatedWatchlistRepairTaskCount": len(set(gated_repair_task_ids)),
            "paperFulltextBackfillTaskCount": len(set(publication_repair_task_ids)),
            "paperLineageBackfillTaskCount": len(set(publication_deepening_task_ids)),
            "promotedSignalEventCount": len(set(promoted_signal_event_ids)),
            "editionStatus": edition_manifest.status if edition_manifest is not None else None,
            "headlineDeskCount": (
                len(edition_manifest.headline_desk_ids) if edition_manifest is not None else len(daily_records)
            ),
            "deepDossierCount": (
                len(edition_manifest.dossier_ids) if edition_manifest is not None else len(daily_records)
            ),
            "archiveCount": len(edition_manifest.archive_ids) if edition_manifest is not None else 0,
            "rejectedCount": len(edition_manifest.rejected_ids) if edition_manifest is not None else 0,
        },
        "preRenderPromotion": {
            "status": (pre_render_promotion or {}).get("status"),
            "summary": (pre_render_promotion or {}).get("summary"),
        },
        "skillCheckpoints": required_skill_checkpoints,
        "repairTaskIds": sorted(set(repair_task_ids)),
        "repairExecutionPlan": repair_execution_plan,
        "nonRenderBlockersAllowed": sorted(NON_RENDER_BLOCKERS),
    }
    gate_path = artifact_dir / "report-promotion-gate.json"
    _write_artifact(gate_path, json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    quality_id = _report_quality_id(run_id)
    now = utc_now()
    conn.execute(
        """
        INSERT INTO quality_reports (id, run_id, status, report_json, created_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          status=excluded.status,
          report_json=excluded.report_json,
          created_at=excluded.created_at
        """,
        (quality_id, run_id, status, json.dumps(payload, ensure_ascii=False, sort_keys=True), now),
    )
    return payload


def _promote_analysis_ready_signal_events(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    records: list[SignalRecord],
    analysis_by_topic: dict[str, AnalysisArtifact],
) -> list[str]:
    promoted_ids: list[str] = []
    for record in records:
        analysis = _analysis_for_record(record, analysis_by_topic)
        if analysis is None:
            continue
        signal_id = "sig_report_" + hashlib.sha256(f"{run_id}:{record.normalized_event_id}".encode("utf-8")).hexdigest()[:16]
        payload = {
            "candidate_id": None,
            "promoted_by": REPORT_GATE_VERSION,
            "promotion_reason": "analysis_renderable",
            "analysis_topic_id": analysis.topic_id,
            "analysis_status": analysis.status,
            "analysis_quality": analysis.quality,
            "fact_status": record.fact_status,
            "source_url": record.source_url,
        }
        conn.execute(
            """
            INSERT INTO signal_events (id, normalized_event_id, branch, score, signal_json)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              branch=excluded.branch,
              score=excluded.score,
              signal_json=excluded.signal_json
            """,
            (
                signal_id,
                record.normalized_event_id,
                record.branch or "daily_brief",
                record.score,
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
            ),
        )
        promoted_ids.append(signal_id)
    return promoted_ids


def build_report_family(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    project_root: Path,
    products_path: Path,
    product_ids: tuple[str, ...] | None = DEFAULT_PRODUCT_IDS,
    report_root: Path | None = None,
    analysis_run_id: str | None = None,
    expected_dossier_ids: tuple[str, ...] | None = None,
    expected_dossier_topic_mapping: tuple[tuple[str, str], ...] | None = None,
) -> dict[str, Any]:
    products = load_output_products(products_path)
    _register_products(conn, products)
    date = _report_date(artifact_dir)
    report_dir = _report_root(project_root, report_root=report_root) / date
    selected_product_ids = product_ids or DEFAULT_PRODUCT_IDS
    pre_render_promotion = promote_analysis_ready_signals(
        conn,
        run_id=run_id,
        artifact_dir=artifact_dir,
        min_score=65.0,
        analysis_floor_score=45.0,
        min_analysis_score=0.75,
        limit=50,
        current_run_only=bool(analysis_run_id),
        analysis_run_id=analysis_run_id,
    )

    accepted_records = _merge_signal_records(
        _load_signal_records(conn, run_id=run_id),
        _load_promoted_signal_records(conn, analysis_run_id=analysis_run_id),
    )
    private_records = _dedupe_records(_load_private_records(conn, run_id=run_id))
    private_ids = {record.normalized_event_id for record in private_records}
    public_records = _dedupe_records([record for record in accepted_records if record.normalized_event_id not in private_ids])
    publications = _load_publications(conn)
    timeline = _load_topic_timeline(conn)
    findings = _load_findings(
        conn,
        run_id=run_id,
        analysis_run_id=analysis_run_id,
    )
    forecasts = _load_forecasts(
        conn,
        run_id=run_id,
        analysis_run_id=analysis_run_id,
    )
    analysis_by_topic = _load_analysis_artifacts(
        conn,
        run_id=run_id,
        analysis_run_id=analysis_run_id,
    )
    persisted_dossier_mapping = _synced_dossier_topic_mapping(
        conn,
        run_id=run_id,
        analysis_run_id=analysis_run_id,
    )
    binding_requested = (
        expected_dossier_ids is not None
        or expected_dossier_topic_mapping is not None
    )
    expected_mapping = [
        {"dossier_id": dossier_id, "topic_id": topic_id}
        for dossier_id, topic_id in (expected_dossier_topic_mapping or ())
    ]
    expected_ids = tuple(expected_dossier_ids or ())
    persisted_pairs = {
        (item["dossier_id"], item["topic_id"])
        for item in persisted_dossier_mapping
    }
    expected_pairs = {
        (item["dossier_id"], item["topic_id"])
        for item in expected_mapping
    }
    persisted_ids = tuple(item["dossier_id"] for item in persisted_dossier_mapping)
    dossier_receipt_binding_matches = (
        not binding_requested
        or (
            bool(expected_ids)
            and set(persisted_ids) == set(expected_ids)
            and len(persisted_ids) == len(expected_ids)
            and (
                not expected_mapping
                or (
                    persisted_pairs == expected_pairs
                    and len(persisted_pairs) == len(expected_mapping)
                )
            )
        )
    )
    if binding_requested and dossier_receipt_binding_matches:
        persisted_by_id = {
            item["dossier_id"]: item for item in persisted_dossier_mapping
        }
        synced_dossier_mapping = (
            expected_mapping
            if expected_mapping
            else [persisted_by_id[dossier_id] for dossier_id in expected_ids]
        )
    elif binding_requested:
        synced_dossier_mapping = []
    else:
        synced_dossier_mapping = persisted_dossier_mapping
    production_binding_required = binding_requested or _requires_synced_dossier_binding(
        conn,
        run_id=run_id,
    )
    if synced_dossier_mapping:
        required_dossier_topic_ids: tuple[str, ...] | None = tuple(
            item["topic_id"] for item in synced_dossier_mapping
        )
    elif production_binding_required:
        required_dossier_topic_ids = ()
    else:
        required_dossier_topic_ids = None
    candidate_daily_pool = _merge_signal_records(public_records, private_records)
    (
        edition_manifest,
        edition_candidates,
        daily_headline_records,
        daily_dossier_records,
        gated_watchlist,
    ) = _build_daily_edition(
        conn,
        candidate_daily_pool,
        analysis_by_topic,
        as_of=_parse_dt(date),
        required_dossier_topic_ids=required_dossier_topic_ids,
    )
    dossier_record_by_topic = dict(
        zip(
            edition_manifest.dossier_topic_ids,
            edition_manifest.dossier_ids,
            strict=True,
        )
    )
    resolved_dossier_mapping = [
        {
            **item,
            "headline_record_id": dossier_record_by_topic.get(item["topic_id"], ""),
        }
        for item in synced_dossier_mapping
    ]
    research_records = _dedupe_records([
        record
        for record in accepted_records
        if _event_route(record) == "research"
    ])
    analysis_ready_daily = daily_headline_records
    analysis_ready_research = [
        record for record in research_records if _analysis_for_record(record, analysis_by_topic) is not None
    ]
    candidate_research = [
        record for record in research_records if _analysis_for_record(record, analysis_by_topic) is None
    ]

    report_dir.mkdir(parents=True, exist_ok=True)
    edition_id = daily_edition_content_id(
        run_id=run_id,
        product_id="ai_daily_brief_obsidian_private",
        manifest=edition_manifest,
        dossier_topic_mapping=resolved_dossier_mapping,
    )
    edition_persistence = persist_daily_edition(
        conn,
        edition_id=edition_id,
        run_id=run_id,
        edition_date=date,
        product_id="ai_daily_brief_obsidian_private",
        manifest=edition_manifest,
        candidates=edition_candidates,
        created_at=utc_now(),
    )
    edition_payload = {
        "schemaVersion": 1,
        "editionId": edition_id,
        "runId": run_id,
        "editionDate": date,
        **daily_edition_manifest_payload(edition_manifest),
        "visible_headline_ids": list(edition_manifest.headline_desk_ids),
        "dossier_record_ids": list(edition_manifest.dossier_ids),
        "dossier_topic_mapping": resolved_dossier_mapping,
    }
    edition_manifest_path = report_dir / "daily-edition.manifest.json"
    _write_artifact(
        edition_manifest_path,
        json.dumps(edition_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    edition_manifest_receipt = _output_file_receipt(
        edition_manifest_path,
        media_type="application/json",
        product_id="daily_edition_manifest",
    )

    outputs: list[dict[str, Any]] = []
    for product_id in selected_product_ids:
        product = products[product_id]
        if product_id == "ai_daily_brief_obsidian_private":
            markdown = _render_obsidian_private_daily_deep(
                date,
                analysis_ready_daily,
                timeline,
                findings,
                forecasts,
                analysis_by_topic,
                gated_watchlist,
                edition_manifest,
            )
            html_text = _render_html_wrapper(product_id, product.name, markdown) if "html" in product.default_formats else None
            outputs.append(
                _store_output(
                    conn,
                    run_id=run_id,
                    product=product,
                    report_dir=report_dir,
                    file_name="ai-daily-brief.obsidian-private.zh.md",
                    markdown=markdown,
                    html_text=html_text,
                    normalized_event_ids=[record.normalized_event_id for record in analysis_ready_daily],
                )
            )
        elif product_id == "research_brief":
            markdown = _render_research_brief(
                date,
                analysis_ready_research,
                publications,
                analysis_by_topic,
                candidate_records=candidate_research,
            )
            html_text = _render_html_wrapper(product_id, product.name, markdown) if "html" in product.default_formats else None
            outputs.append(
                _store_output(
                    conn,
                    run_id=run_id,
                    product=product,
                    report_dir=report_dir,
                    file_name="research-brief.zh.md",
                    markdown=markdown,
                    html_text=html_text,
                    normalized_event_ids=[record.normalized_event_id for record in analysis_ready_research],
                )
            )
        elif product_id == "ai_daily_brief_en":
            markdown = _render_english_daily(date, analysis_ready_daily, analysis_by_topic)
            html_text = _render_html_wrapper(product_id, product.name, markdown) if "html" in product.default_formats else None
            outputs.append(
                _store_output(
                    conn,
                    run_id=run_id,
                    product=product,
                    report_dir=report_dir,
                    file_name="ai-daily-brief.en.md",
                    markdown=markdown,
                    html_text=html_text,
                    normalized_event_ids=[record.normalized_event_id for record in analysis_ready_daily],
                )
            )
    promoted_signal_event_ids = _promote_analysis_ready_signal_events(
        conn,
        run_id=run_id,
        records=analysis_ready_daily,
        analysis_by_topic=analysis_by_topic,
    )
    quality_gate = _write_report_quality_gate(
        conn,
        run_id=run_id,
        artifact_dir=artifact_dir,
        daily_records=analysis_ready_daily,
        analysis_by_topic=analysis_by_topic,
        gated_watchlist=gated_watchlist,
        publications=publications,
        outputs=outputs,
        promoted_signal_event_ids=promoted_signal_event_ids,
        edition_manifest=edition_manifest,
        pre_render_promotion=pre_render_promotion,
    )
    output_files = [edition_manifest_receipt]
    for output in outputs:
        output_files.extend(output.get("output_files") or [])
    result_dossier_ids = (
        [item["dossier_id"] for item in resolved_dossier_mapping]
        if resolved_dossier_mapping
        else list(edition_manifest.dossier_ids)
    )
    result_dossier_topic_ids = (
        [item["topic_id"] for item in resolved_dossier_mapping]
        if resolved_dossier_mapping
        else list(edition_manifest.dossier_topic_ids)
    )
    conn.commit()
    return {
        "status": str(quality_gate.get("status") or "unknown"),
        "product_ids": list(selected_product_ids),
        "analysis_run_id": analysis_run_id,
        "report_dir": str(report_dir),
        "headline_ids": list(edition_manifest.headline_desk_ids),
        "headline_count": len(edition_manifest.headline_desk_ids),
        "dossier_ids": result_dossier_ids,
        "dossier_count": len(result_dossier_ids),
        "dossier_record_ids": list(edition_manifest.dossier_ids),
        "dossier_topic_mapping": resolved_dossier_mapping,
        "dossier_receipt_binding": {
            "required": binding_requested,
            "status": "pass" if dossier_receipt_binding_matches else "mismatch",
            "expected_dossier_ids": list(expected_ids),
            "expected_dossier_topic_mapping": expected_mapping,
            "persisted_dossier_topic_mapping": persisted_dossier_mapping,
        },
        "distinct_dossier_topic_count": len(set(result_dossier_topic_ids)),
        "output_files": output_files,
        "output_file_count": len(output_files),
        "outputs": outputs,
        "quality_gate": quality_gate,
        "edition": {
            **edition_persistence,
            "status": edition_manifest.status,
            "coverage": edition_manifest.coverage,
            "headline_ids": list(edition_manifest.headline_desk_ids),
            "dossier_record_ids": list(edition_manifest.dossier_ids),
            "dossier_ids": result_dossier_ids,
            "dossier_topic_mapping": resolved_dossier_mapping,
            "manifest_path": str(edition_manifest_path),
            "manifest_receipt": edition_manifest_receipt,
        },
    }
