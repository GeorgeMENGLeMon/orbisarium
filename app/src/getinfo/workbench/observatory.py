"""Observatory + Living Library domain models, deterministic loaders, and offline drafting.

Grounded exclusively in the repository's sanitized Observatory handoff package
(`app/docs/research/observatory/`) and curated Source Atlas (`app/docs/research/source-atlas/`).
Zero network access, zero API keys, and zero silent writes.

Four core engineering invariants enforced here:
1. Homonym disambiguation: distinct identities sharing a name (e.g. Shunyu Yao ->
   `person_shunyu_yao_alfred` vs `person_shunyu_yao`) remain strictly separated with
   independent channels, publications, and dated/sourced affiliations.
2. Explainable research relationships: `thematic_contrast`, `talk_host`,
   `homonym_distinction`, `source_lineage`, and `official_source` explicitly carry
   `relationType`, `epistemic` (`supported` vs `inference`), `sourceUrl`, `checkedOn`,
   and human-readable boundary notes. Co-occurrence or seminar hosting is never promoted
   into co-authorship or collaboration.
3. Three-axis channel status separation: every channel tracks `sourceRole`,
   `captureStatus` (`unverified` | `rss_verified` | `rate_limited` | `manual_only`),
   and `verificationStatus` (`verified_identity` | `unverified` | `snapshot_only`)
   separately—never collapsed into a single green check.
4. Event-deduplicated Issue Briefs: `eventDate`, `publishedDate`, and `verifiedDate`
   are tracked separately; claims carry `vendor_claim` / `independent_user` /
   `prior_counterexample` / `unverified` tags; unexecuted experiments remain
   explicitly `not_executed`.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Literal
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from getinfo.sources.identity import canonicalize_url

APP_ROOT = Path(__file__).resolve().parents[3]
SOURCE_ATLAS_DIR = APP_ROOT / "docs/research/source-atlas"
OBSERVATORY_DIR = APP_ROOT / "docs/research/observatory"
PUBLIC_SNAPSHOT_PATH = OBSERVATORY_DIR / "local-public-snapshot.json"
ISSUE_01_PATH = OBSERVATORY_DIR / "issue-01-2026-11-23.md"

CaptureStatus = Literal["unverified", "rss_verified", "rate_limited", "manual_only"]
VerificationStatus = Literal["verified_identity", "unverified", "snapshot_only"]
RelationType = Literal[
    "thematic_contrast",
    "talk_host",
    "official_source",
    "homonym_distinction",
    "source_lineage",
    "co_author",
]
RelationEpistemic = Literal["supported", "inference"]
ClaimEvidenceTag = Literal[
    "vendor_claim",
    "independent_user",
    "prior_counterexample",
    "unverified",
]

SOURCE_ROLE_LABELS: dict[str, str] = {
    "homepage_identity": "个人主页 / 身份页",
    "personal_blog": "个人博客",
    "institution_author_page": "机构作者页",
    "official_blog": "官方研究博客",
    "atom_feed": "Atom 订阅源",
    "rss_feed": "RSS 订阅源",
    "seminar_directory": "学术讲座目录",
    "content_extractor": "正文与元数据提取器",
    "academic_index": "学术索引 (Scholar / OpenReview)",
    "code_repository": "开源代码仓库",
    "social_primary": "社交动态主入口",
    "social_inactive_original": "历史社交账号（停发实质原创）",
    "publisher_journal": "学术出版社 / 期刊",
    "newsletter": "专家技术通讯",
    "course_archive": "历史课程 / 讲座资料",
    "documentation": "官方文档 / 模型卡",
    "mailing_list": "邮件列表",
    "other": "公开链接",
}

CAPTURE_STATUS_LABELS: dict[CaptureStatus, str] = {
    "unverified": "抓取未验证",
    "rss_verified": "RSS/Atom 已测通",
    "rate_limited": "限流 / 拒绝抓取",
    "manual_only": "仅人工核阅",
}

VERIFICATION_STATUS_LABELS: dict[VerificationStatus, str] = {
    "verified_identity": "身份已核对",
    "unverified": "身份未核验",
    "snapshot_only": "仅历史截面",
}

# Known domain aliases for deterministic URL deduplication (e.g., Gabriel Wu old GitHub Pages Atom)
CHANNEL_DOMAIN_ALIASES: dict[str, str] = {
    "gabrieldwu.github.io": "gabrieldwu.com",
}


def normalize_channel_entry_url(
    url: str,
    *,
    domain_aliases: dict[str, str] | None = None,
) -> str:
    """Normalize a channel or feed entry URL, collapsing double slashes and applying known domain aliases."""
    aliases = {**CHANNEL_DOMAIN_ALIASES, **(domain_aliases or {})}
    raw = str(url).strip()
    parts = urlsplit(raw)
    scheme = (parts.scheme or "https").lower()
    host = (parts.hostname or "").lower()
    if host in aliases:
        host = aliases[host]
    port = f":{parts.port}" if parts.port and parts.port not in (80, 443) else ""
    collapsed_path = re.sub(r"/{2,}", "/", parts.path or "/")
    if collapsed_path != "/" and collapsed_path.endswith("/"):
        collapsed_path = collapsed_path.rstrip("/")
    rebuilt = urlunsplit((scheme, f"{host}{port}", collapsed_path, parts.query, ""))
    return canonicalize_url(rebuilt)


def infer_channel_axes(
    kind: str,
    url: str,
    *,
    verified_identity: bool = False,
    rss_verified: bool = False,
    checked_on: str | None = None,
) -> dict[str, Any]:
    """Infer honest default three-axis status metadata for a channel without inflating captureability."""
    lower = url.casefold()
    host = (urlsplit(url).hostname or "").casefold()
    verification: VerificationStatus = "verified_identity" if verified_identity else "unverified"
    capture: CaptureStatus = "unverified"
    role = "other"
    note: str | None = None

    if kind == "scholar" or "scholar.google.com" in host:
        role = "academic_index"
        capture = "rate_limited"
        note = "Google Scholar 自动抓取易触发 429/反爬限流；禁止自动填入推测引用数。"
    elif "openreview.net" in host:
        role = "academic_index"
        capture = "manual_only"
        note = "OpenReview 页面访问可能触发浏览器验证，宜人工核阅。"
    elif kind == "rss" or lower.endswith((".xml", ".rss", "/feed", "/feed/")):
        role = "atom_feed" if "atom" in lower or "feed.xml" in lower else "rss_feed"
        capture = "rss_verified" if rss_verified else "unverified"
        if capture == "unverified":
            note = "候选订阅源，尚未通过持续采集与去重验证。"
    elif kind == "x" or host in {"x.com", "twitter.com"}:
        role = "social_primary"
        capture = "manual_only"
        note = "社交平台需人工核验并回跳一手论文/官网，禁止作为唯一事实来源。"
    elif host in {"threads.net", "www.threads.net", "linkedin.com", "www.linkedin.com", "facebook.com", "www.facebook.com"}:
        role = "social_primary"
        capture = "manual_only"
    elif kind == "github" or "github.com" in host:
        role = "code_repository"
        capture = "unverified"
    elif kind == "blog":
        role = "personal_blog"
        capture = "unverified"
    elif kind == "website":
        role = "homepage_identity"
        capture = "unverified"

    return {
        "sourceRole": role,
        "sourceRoleLabel": SOURCE_ROLE_LABELS.get(role, role),
        "captureStatus": capture,
        "verificationStatus": verification,
        "checkedOn": checked_on,
        "note": note,
        "dedupCanonicalUrl": normalize_channel_entry_url(url),
    }


def load_public_snapshot(snapshot_path: Path | None = None) -> dict[str, Any]:
    """Load the sanitized public metadata snapshot (140 entities, 70 sources, 123 public items)."""
    path = snapshot_path or PUBLIC_SNAPSHOT_PATH
    if not path.is_file():
        return {
            "schemaVersion": "orbisarium-public-snapshot.v1",
            "counts": {},
            "entities": [],
            "sources": [],
            "eventEntities": [],
            "publicItems": [],
            "overlayFollowedProfiles": [],
        }
    return json.loads(path.read_text(encoding="utf-8"))


def _ch(
    cid: str,
    kind: Literal["website", "blog", "x", "scholar", "github", "rss", "other"],
    url: str,
    *,
    source_role: str,
    capture_status: CaptureStatus,
    verification_status: VerificationStatus,
    checked_on: str,
    evidence_url: str | None = None,
    note: str | None = None,
    dedup_canonical_domain: str | None = None,
) -> dict[str, Any]:
    aliases = {urlsplit(url).hostname.lower(): dedup_canonical_domain} if (dedup_canonical_domain and urlsplit(url).hostname) else None
    entry: dict[str, Any] = {
        "id": cid,
        "kind": kind,
        "url": url,
        "evidenceUrl": evidence_url if evidence_url is not None else url,
        "sourceRole": source_role,
        "sourceRoleLabel": SOURCE_ROLE_LABELS.get(source_role, source_role),
        "captureStatus": capture_status,
        "verificationStatus": verification_status,
        "checkedOn": checked_on,
        "note": note,
        "dedupCanonicalUrl": normalize_channel_entry_url(url, domain_aliases=aliases),
    }
    if dedup_canonical_domain:
        entry["dedupCanonicalDomain"] = dedup_canonical_domain
    return entry


def _step(
    step_id: str,
    order: int,
    title: str,
    url: str | None,
    why: str,
    *,
    scope_note: str | None = None,
) -> dict[str, Any]:
    return {
        "id": step_id,
        "order": order,
        "title": title,
        "url": url,
        "why": why,
        "scopeNote": scope_note,
        "completed": False,
    }


def _curated_dossiers() -> dict[str, dict[str, Any]]:
    """Structured Living Library Dossiers mapped faithfully from the 11 source-atlas/*.md notes."""
    return {
        "atlas_person_song_han": {
            "profileId": "atlas_person_song_han",
            "name": "Song Han (韩松)",
            "kind": "person",
            "aliases": ["Song Han", "韩松", "MIT Han Lab"],
            "noteFile": "song-han.md",
            "noteItemId": "atlas-note-song-han",
            "checkedOn": "2026-08-04",
            "status": "deep_reviewed",
            "autoCapture": "unverified",
            "why": "高效 AI 计算代表研究者：从模型压缩与硬件协同设计走向大模型量化、流式推理与实时生成系统。",
            "topics": ["efficient AI", "quantization", "streaming inference", "TinyML", "hardware-algorithm co-design"],
            "scholarId": "E0iCaa4AAAAJ",
            "identityBoundary": "公开资料同时列出 MIT EECS 终身副教授（MIT Han Lab 负责人）与 NVIDIA Research Director（Efficient AI / Singapore Lab）。保留并列身份，不据页面推断是否离职或休假于 MIT。",
            "disambiguation": None,
            "distinguishedFrom": [],
            "affiliations": [
                {
                    "institution": "MIT EECS / MIT Han Lab",
                    "role": "Tenured Associate Professor & Lab Lead",
                    "status": "parallel_unconfirmed",
                    "sourceUrl": "https://hanlab.mit.edu/songhan",
                    "asOfDate": "2026-08-04",
                    "checkedOn": "2026-08-04",
                    "note": "与 NVIDIA 身份并列保留，不做未核实的离职/休假推断。",
                },
                {
                    "institution": "NVIDIA Research",
                    "role": "Research Director (Efficient AI & Co-lead Singapore Lab)",
                    "status": "parallel_unconfirmed",
                    "sourceUrl": "https://research.nvidia.com/person/song-han",
                    "asOfDate": "2026-08-04",
                    "checkedOn": "2026-08-04",
                    "note": "官方人物页显示并列职务。",
                },
                {
                    "institution": "Stanford University",
                    "role": "PhD (Advisor: Bill Dally)",
                    "status": "historical",
                    "sourceUrl": "https://hanlab.mit.edu/songhan",
                    "asOfDate": None,
                    "checkedOn": "2026-08-04",
                    "note": "历史教育背景。",
                },
            ],
            "citationSnapshot": {
                "capturedOn": "2026-08-04",
                "sourceUrl": "https://scholar.google.com/citations?user=E0iCaa4AAAAJ",
                "status": "snapshot_only",
                "note": "引用数为 2026-08-04 页面历史截面，不是永久或实时数字；更新时须保存新抓取日期。",
                "entries": [
                    {"title": "Deep Compression", "citations": 14446, "note": "奠定剪枝、量化与压缩路线"},
                    {"title": "SqueezeNet", "citations": 12821, "note": "从模型架构层面追求小型化"},
                    {"title": "Learning both Weights and Connections", "citations": 10967, "note": "早期神经网络剪枝代表作"},
                    {"title": "Deep Leakage from Gradients", "citations": 4463, "note": "高影响力合作论文，属隐私安全分支而非 Han Lab 核心主线"},
                ],
            },
            "researchThreads": [
                {
                    "period": "2015–2016",
                    "title": "压缩模型并让硬件利用稀疏性",
                    "summary": "Deep Compression 组合剪枝、量化与 Huffman 编码；EIE 将稀疏模型落实到专用推理硬件，确立算法—硬件协同设计范式。",
                    "links": [
                        {"label": "Deep Compression", "url": "https://hanlab.mit.edu/projects/deep-compression"},
                        {"label": "EIE", "url": "https://hanlab.mit.edu/projects/eie"},
                    ],
                },
                {
                    "period": "2018–2021",
                    "title": "自动部署与 TinyML",
                    "summary": "Once-for-All 训练超网按设备快速选子网；MCUNet 联合设计 NAS 与微控制器推理引擎。",
                    "links": [
                        {"label": "Once-for-All", "url": "https://hanlab.mit.edu/projects/ofa"},
                        {"label": "MCUNet", "url": "https://hanlab.mit.edu/projects/mcunet"},
                    ],
                },
                {
                    "period": "2023–2025",
                    "title": "大模型推理量化与流式生成",
                    "summary": "SmoothQuant 缓解激活异常点实现 W8A8；AWQ 保护关键权重获 MLSys 2024 Best Paper；StreamingLLM 用 attention sink 支持持续流式推理。",
                    "links": [
                        {"label": "SmoothQuant", "url": "https://hanlab.mit.edu/projects/smoothquant"},
                        {"label": "AWQ", "url": "https://hanlab.mit.edu/projects/awq"},
                        {"label": "StreamingLLM", "url": "https://hanlab.mit.edu/projects/streamingllm"},
                    ],
                },
                {
                    "period": "2025–2026",
                    "title": "高效生成、长上下文与实时智能体",
                    "summary": "SVDQuant、HART 推进扩散与高分辨率生成；VLASH、StreamingVLM、LongLive、Fast-dLLM、SANA-Video 指向实时生成式 AI、VLA 与世界模型系统协同设计。",
                    "links": [
                        {"label": "SVDQuant", "url": "https://hanlab.mit.edu/projects/svdquant"},
                        {"label": "HART", "url": "https://hanlab.mit.edu/projects/hart"},
                        {"label": "Publications", "url": "https://hanlab.mit.edu/publications"},
                    ],
                },
            ],
            "readingOrder": [
                _step("song_1", 1, "Deep Compression & EIE", "https://hanlab.mit.edu/projects/deep-compression", "建立算法与硬件协同设计的起点直觉。"),
                _step("song_2", 2, "SmoothQuant", "https://hanlab.mit.edu/projects/smoothquant", "理解 LLM 激活值异常点如何阻碍 W8A8 量化。"),
                _step("song_3", 3, "AWQ (MLSys 2024 Best Paper)", "https://hanlab.mit.edu/projects/awq", "理解基于激活信息保护少量关键权重的量化方法。"),
                _step("song_4", 4, "StreamingLLM", "https://hanlab.mit.edu/projects/streamingllm", "理解 attention sink 如何支撑无限长度流式推理。"),
                _step("song_5", 5, "SVDQuant / HART & 2026 Publications", "https://hanlab.mit.edu/publications", "追踪扩散/视频模型与实时 VLA 推理系统最新边界。"),
            ],
            "openQuestions": [
                "从“压缩已有模型”转向“架构+训练+推理联合设计实时 VLA/世界模型”是否会形成统一开源推理栈？",
                "MIT Han Lab 与 NVIDIA Efficient AI 团队的产出边界与开源节奏如何演化？",
            ],
            "watchSignals": [
                "MIT Han Lab Publications 页新发布的 VLA / StreamingVLM / SANA-Video 技术报告与代码",
                "AWQ / SVDQuant 等量化方法在真实消费级硬件上的端到端延迟与精度退化复核",
            ],
            "channels": [
                _ch("obs_song_han_lab", "website", "https://hanlab.mit.edu/songhan", source_role="homepage_identity", capture_status="unverified", verification_status="verified_identity", checked_on="2026-08-04"),
                _ch("obs_song_han_pubs", "blog", "https://hanlab.mit.edu/publications", source_role="institution_author_page", capture_status="unverified", verification_status="verified_identity", checked_on="2026-08-04"),
                _ch("obs_song_han_nvidia", "website", "https://research.nvidia.com/person/song-han", source_role="institution_author_page", capture_status="unverified", verification_status="verified_identity", checked_on="2026-08-04"),
                _ch("obs_song_han_scholar", "scholar", "https://scholar.google.com/citations?user=E0iCaa4AAAAJ", source_role="academic_index", capture_status="rate_limited", verification_status="snapshot_only", checked_on="2026-08-04", note="保留 2026-08-04 手工截面，禁止自动拉取或当成实时数字。"),
                _ch("obs_song_han_github", "github", "https://github.com/mit-han-lab", source_role="code_repository", capture_status="unverified", verification_status="verified_identity", checked_on="2026-08-04"),
            ],
        },
        "person_yang_gao": {
            "profileId": "person_yang_gao",
            "name": "Yang Gao (高阳)",
            "kind": "person",
            "aliases": ["Yang Gao", "高阳", "VAR Lab"],
            "noteFile": "yang-gao.md",
            "noteItemId": "atlas-note-yang-gao",
            "checkedOn": "2026-08-17",
            "status": "deep_reviewed",
            "autoCapture": "unverified",
            "why": "清华大学交叉信息研究院（IIIS）VAR Lab 负责人：从视觉表示、潜在动力学走向二维动作轨迹、三维点流与通用具身策略。",
            "topics": ["embodied AI", "robot learning", "visual representation", "VLA", "sample-efficient RL"],
            "scholarId": "bo0P2qYAAAAJ",
            "identityBoundary": "已确认为清华大学交叉信息研究院（IIIS）助理教授高阳（非其他同名学者），本科清华计算机系、博士 UC Berkeley（导师 Trevor Darrell）。Google Scholar 身份已确认但自动读取被拒，不填入失真的实时引用数。",
            "disambiguation": "清华大学交叉信息研究院 VAR Lab 负责人，注意与其它同名学者区分。",
            "distinguishedFrom": [],
            "affiliations": [
                {
                    "institution": "Tsinghua University IIIS (VAR Lab)",
                    "role": "Assistant Professor & Vision and Robotics Lab Lead",
                    "status": "current_reported",
                    "sourceUrl": "https://iiis.tsinghua.edu.cn/en/People/Faculty/GaoYang.htm",
                    "asOfDate": "2026-08-17",
                    "checkedOn": "2026-08-17",
                    "note": "清华官方教师页与个人主页交叉确认。",
                },
                {
                    "institution": "UC Berkeley",
                    "role": "PhD (Advisor: Trevor Darrell)",
                    "status": "historical",
                    "sourceUrl": "https://yang-gao.weebly.com/",
                    "asOfDate": None,
                    "checkedOn": "2026-08-17",
                    "note": "历史教育背景。",
                },
            ],
            "citationSnapshot": None,
            "researchThreads": [
                {
                    "period": "核心演进",
                    "title": "视觉特征 → 潜在世界模型 → 二维动作轨迹 → 三维动作流 → 通用具身策略",
                    "summary": "将高维视觉经验压缩为与动作直接相关的紧凑表示，降低智能体在真实世界学习技能的样本成本。",
                    "links": [
                        {"label": "Compact Bilinear Pooling", "url": "https://arxiv.org/abs/1511.06062"},
                        {"label": "EfficientZero", "url": "https://arxiv.org/abs/2111.00210"},
                        {"label": "ATM", "url": "https://arxiv.org/abs/2401.00025"},
                        {"label": "General Flow", "url": "https://arxiv.org/abs/2401.11439"},
                    ],
                },
                {
                    "period": "2025–2026",
                    "title": "向通用具身智能系统集中",
                    "summary": "聚焦 VLA 自适应推理、人类视频/VR/遥操作数据规模化、灵巧操作与触觉力反馈、人形全身控制及闭环机器人学习。",
                    "links": [{"label": "完整论文目录", "url": "https://yang-gao.weebly.com/publications.html"}],
                },
            ],
            "readingOrder": [
                _step("ygao_1", 1, "Compact Bilinear Pooling (2015)", "https://arxiv.org/abs/1511.06062", "理解早期视觉特征二阶紧凑表示背景。"),
                _step("ygao_2", 2, "EfficientZero (2021)", "https://arxiv.org/abs/2111.00210", "理解样本效率、潜在动力学与模型化规划思想。"),
                _step("ygao_3", 3, "Any-point Trajectory Modeling (ATM, 2024)", "https://arxiv.org/abs/2401.00025", "理解如何把人类视频预测成二维点轨迹动作监督。"),
                _step("ygao_4", 4, "General Flow (2024)", "https://arxiv.org/abs/2401.11439", "理解从二维轨迹到语言条件三维物体点流闭环控制的升级。"),
                _step("ygao_5", 5, "Data Scaling Laws in Imitation Learning / OneTwoVLA", "https://yang-gao.weebly.com/publications.html", "理解实验室当前的规模化规律与 VLA 方向。"),
            ],
            "openQuestions": [
                "ATM、General Flow、CoPa、触觉与人形项目究竟会汇合成统一数据与策略平台，还是保持多个学生主导的独立系统？（“统一平台”目前仅为推断，证据不充分。）",
                "在相同数据预算与机器人条件下，显式轨迹/三维流与 LeCun 路线潜在动力学各自保留了哪些行动信息？",
            ],
            "watchSignals": [
                "是否出现跨多种机器人共享的 VLA backbone",
                "ATM / General Flow / CoPa / 触觉 / 人形项目是否共享训练基础设施",
                "触觉与力反馈是否并入通用策略而非停留在专门任务",
                "新论文是否系统解决闭环错误恢复",
                "不同数据来源之间是否出现明确的 scaling law",
            ],
            "channels": [
                _ch("obs_ygao_tsinghua", "website", "https://iiis.tsinghua.edu.cn/en/People/Faculty/GaoYang.htm", source_role="institution_author_page", capture_status="unverified", verification_status="verified_identity", checked_on="2026-08-17"),
                _ch("obs_ygao_home", "website", "https://yang-gao.weebly.com/", source_role="homepage_identity", capture_status="unverified", verification_status="verified_identity", checked_on="2026-08-17"),
                _ch("obs_ygao_pubs", "blog", "https://yang-gao.weebly.com/publications.html", source_role="personal_blog", capture_status="unverified", verification_status="verified_identity", checked_on="2026-08-17"),
                _ch("obs_ygao_varlab", "website", "https://iiis.tsinghua.edu.cn/kxyj/ktzjs/sjyjqrsys_VAR_.htm", source_role="institution_author_page", capture_status="unverified", verification_status="verified_identity", checked_on="2026-08-17"),
                _ch("obs_ygao_scholar", "scholar", "https://scholar.google.com/citations?user=bo0P2qYAAAAJ&hl=en", source_role="academic_index", capture_status="rate_limited", verification_status="verified_identity", checked_on="2026-08-17", note="身份已确认，但自动读取被 Scholar 拒绝，未填可能失真的实时引用数。"),
            ],
        },
        "person_yann_lecun": {
            "profileId": "person_yann_lecun",
            "name": "Yann LeCun",
            "kind": "person",
            "aliases": ["Yann LeCun", "AMI Labs", "JEPA"],
            "noteFile": "yann-lecun.md",
            "noteItemId": "atlas-note-yann-lecun",
            "checkedOn": "2026-11-02",
            "status": "deep_reviewed",
            "autoCapture": "unverified",
            "why": "深度学习与卷积网络奠基者、2018 图灵奖得主；长期主线是世界模型、能量模型与 JEPA 预测表示用于行动规划。",
            "topics": ["world models", "JEPA", "energy-based models", "self-supervised learning", "planning"],
            "scholarId": "WLN3QrAAAAAJ",
            "identityBoundary": "主页（最近更新 2026-10-25）列出 AMI Labs 执行主席与 NYU Jacob T. Schwartz Professor。旧 Meta/FAIR 头衔保留时间背景。主页明确自 2024 年 12 月起不再在 X 发布实质原创内容，动态需并列追踪 Threads / LinkedIn / Facebook。",
            "disambiguation": None,
            "distinguishedFrom": [],
            "affiliations": [
                {
                    "institution": "AMI Labs",
                    "role": "Executive Chairman",
                    "status": "current_reported",
                    "sourceUrl": "http://yann.lecun.com/",
                    "asOfDate": "2026-10-25",
                    "checkedOn": "2026-11-02",
                    "note": "个人主页 2026-10-25 更新；机构官网目标不等于已验证技术交付。",
                },
                {
                    "institution": "New York University (CILVR)",
                    "role": "Jacob T. Schwartz Professor",
                    "status": "current_reported",
                    "sourceUrl": "http://yann.lecun.com/",
                    "asOfDate": "2026-10-25",
                    "checkedOn": "2026-11-02",
                },
                {
                    "institution": "Meta / FAIR",
                    "role": "Historical Chief AI Scientist / FAIR Founder",
                    "status": "historical",
                    "sourceUrl": "https://sigai.acm.org/main/2019/04/01/472/",
                    "asOfDate": "2019-04-01",
                    "checkedOn": "2026-11-02",
                    "note": "保留历史背景；共同署名论文不自动证明当前雇佣关系。",
                },
            ],
            "citationSnapshot": None,
            "researchThreads": [
                {
                    "period": "1998–2006",
                    "title": "卷积网络与能量模型基础",
                    "summary": "1998 文档识别论文确立端到端表示学习，2006 能量学习教程将推断形式化为兼容性函数优化。",
                    "links": [{"label": "经典论文目录（至 2014）", "url": "http://yann.lecun.com/exdb/publis/index.html"}],
                },
                {
                    "period": "2022–2026",
                    "title": "JEPA 世界模型与动作条件规划",
                    "summary": "从 2022 路线提案到 I-JEPA、V-JEPA 2 / 2-AC、LeJEPA（SIGReg 防坍塌）、LeWorldModel 与 VL-JEPA，核心检查防表示坍塌与长时域行动规划有效性。",
                    "links": [
                        {"label": "I-JEPA", "url": "https://arxiv.org/abs/2301.08243"},
                        {"label": "V-JEPA 2", "url": "https://arxiv.org/abs/2506.09985"},
                        {"label": "LeJEPA", "url": "https://arxiv.org/abs/2511.08544"},
                        {"label": "LeWorldModel", "url": "https://arxiv.org/html/2603.19312v3"},
                    ],
                },
            ],
            "readingOrder": [
                _step("lecun_1", 1, "A Path Towards Autonomous Machine Intelligence (2022)", "https://openreview.net/forum?id=BZ5a1r-kVsf", "先画出观察、表示、预测、目标、动作的整体路线框图。", scope_note="立场路线提案，非实证基准。"),
                _step("lecun_2", 2, "I-JEPA (2023) + NYU-DLSP21 能量模型课", "https://arxiv.org/abs/2301.08243", "弄清上下文预测表示与遮挡策略，补齐能量模型基础。", scope_note="I-JEPA 本身不是带动作的机器人控制器。"),
                _step("lecun_3", 3, "V-JEPA 2 & V-JEPA 2-AC (2025)", "https://arxiv.org/abs/2506.09985", "区分无动作视频预训练与带动作条件的后训练规划衔接。"),
                _step("lecun_4", 4, "LeJEPA (2025) & LeWorldModel (2026)", "https://arxiv.org/html/2603.19312v3", "理解 SIGReg 防表示坍塌及作者指出的短规划时域、离线数据覆盖局限。"),
                _step("lecun_5", 5, "V-JEPA 2.1 (2026) / VL-JEPA (2025–2026)", "https://arxiv.org/abs/2603.14482", "按兴趣深入细粒度时空表示或按需文本解码。"),
            ],
            "openQuestions": [
                "AMI Labs 后续是否发布可明确归属的论文、模型或数据？",
                "预测表示能否支持更长时域闭环规划与轻微场景变化下的失败恢复？",
            ],
            "watchSignals": [
                "AMI Labs 可归属的技术论文/开源发布（不把所有 JEPA 论文自动归给 AMI）",
                "LeWorldModel 长时域控制与跨环境迁移的独立复现结果",
            ],
            "channels": [
                _ch("obs_lecun_home", "website", "http://yann.lecun.com/", source_role="homepage_identity", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-02", note="主页更新于 2026-10-25，各段落年代不同。"),
                _ch("obs_lecun_x", "x", "https://x.com/ylecun", source_role="social_inactive_original", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-02", note="主页明确自 2024-12 起不再在 X 撰写实质性原创内容，仅转发/评论；只追 X 会漏动态。"),
                _ch("obs_lecun_threads", "other", "https://www.threads.net/@yannlecun", source_role="social_primary", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-02", note="2024-12 后与 LinkedIn/Facebook 并列的主要动态发现入口。"),
                _ch("obs_lecun_linkedin", "other", "https://www.linkedin.com/in/yann-lecun/", source_role="social_primary", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_lecun_facebook", "other", "https://www.facebook.com/yann.lecun", source_role="social_primary", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_lecun_scholar", "scholar", "https://scholar.google.com/citations?hl=en&user=WLN3QrAAAAAJ", source_role="academic_index", capture_status="rate_limited", verification_status="verified_identity", checked_on="2026-11-02", note="仅作论文发现入口，未采集实时引用数。"),
                _ch("obs_lecun_openreview", "other", "https://openreview.net/profile?id=~Yann_LeCun1", source_role="academic_index", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_lecun_ami", "website", "https://amilabs.xyz/", source_role="official_blog", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_lecun_vjepa2", "github", "https://github.com/facebookresearch/vjepa2", source_role="code_repository", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_lecun_lejepa", "github", "https://github.com/galilai-group/lejepa", source_role="code_repository", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_lecun_lewm", "github", "https://github.com/lucas-maes/le-wm", source_role="code_repository", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_lecun_course", "other", "https://atcold.github.io/NYU-DLSP21/", source_role="course_archive", capture_status="manual_only", verification_status="snapshot_only", checked_on="2026-11-02", note="2021 年历史教学档案。"),
            ],
        },
        "person_gabriel_wu": {
            "profileId": "person_gabriel_wu",
            "name": "Gabriel Wu",
            "kind": "person",
            "aliases": ["Gabriel Wu", "The Excluded Riddle", "GabrielDWu"],
            "noteFile": "gabriel-wu.md",
            "noteItemId": "atlas-note-gabriel-wu",
            "checkedOn": "2026-11-02",
            "status": "deep_reviewed",
            "autoCapture": "unverified",
            "why": "低频深读的数学与 AI alignment 研究者：聚焦罕见输出概率估计、演绎投影估计（DPE）与诚实性监控（Confessions）。",
            "topics": ["AI alignment", "rare event estimation", "deduction-projection", "monitoring", "theoretical CS"],
            "scholarId": None,
            "identityBoundary": "About 页自述在 OpenAI 从事 AI alignment，此前负责 Harvard AI Safety Student Team，2025 哈佛本科论文导师为 Sitan Chen。这里的 ARC 指 Alignment Research Center（非 ARC Prize / ARC-AGI）；Gabriel Wu 与同文作者 Wilson Wu 非同一人。",
            "disambiguation": "注意区分 Alignment Research Center (ARC) 与 ARC Prize/ARC-AGI，以及与 Wilson Wu 区分。",
            "distinguishedFrom": [],
            "affiliations": [
                {
                    "institution": "OpenAI (AI Alignment)",
                    "role": "Researcher (self-reported on About)",
                    "status": "current_reported",
                    "sourceUrl": "https://gabrieldwu.com/about/",
                    "asOfDate": "2026-11-02",
                    "checkedOn": "2026-11-02",
                    "note": "2026-01-12 OpenAI Confessions 文章署名交叉印证。",
                },
                {
                    "institution": "Alignment Research Center (ARC)",
                    "role": "Collaborator / Author Page",
                    "status": "parallel_unconfirmed",
                    "sourceUrl": "https://www.alignment.org/author/gabriel/",
                    "asOfDate": "2026-05-15",
                    "checkedOn": "2026-11-02",
                    "note": "机构作者页用于发现博客未显示的 2026 更新，不等于当前雇佣名册。",
                },
                {
                    "institution": "Harvard University",
                    "role": "A.B. CS & Math '25 (Thesis Advisor: Sitan Chen)",
                    "status": "historical",
                    "sourceUrl": "https://gabrieldwu.com/assets/thesis.pdf",
                    "asOfDate": "2025",
                    "checkedOn": "2026-11-02",
                },
            ],
            "citationSnapshot": None,
            "researchThreads": [
                {
                    "period": "计算接口与理论边界",
                    "title": "自回归接口限制、罕见错误概率与演绎投影估计",
                    "summary": "从受限自回归前缀接口出发，推进到重要性采样估计罕见输出概率（ICLR 2025），再到 DPE 与随机乘积机械估计，并延伸至 Confessions 回顾性诚实监控。",
                    "links": [
                        {"label": "Theoretical Limitations", "url": "https://gabrieldwu.com/limitations-autoregressive"},
                        {"label": "Rare Outputs (ICLR 2025)", "url": "https://arxiv.org/abs/2410.13211"},
                        {"label": "Confessions (2026)", "url": "https://alignment.openai.com/confessions/"},
                        {"label": "ARC 2026 Update", "url": "https://www.alignment.org/blog/mechanistic-estimation-for-expectations-of-random-products/"},
                    ],
                }
            ],
            "readingOrder": [
                _step("gwu_1", 1, "Bacteria Growth and Random Walks", "https://gabrieldwu.com/bacteria-random-walk", "体验通过换一种数学表示简化随机游走停止时间矩计算的风格。"),
                _step("gwu_2", 2, "Theoretical Limitations of Autoregressive Models", "https://gabrieldwu.com/limitations-autoregressive", "练习识别受限接口假设及隐藏工作 token / 随机种子等绕开方式。", scope_note="不能直接推广为所有带推理/工具 LLM 的能力上限。"),
                _step("gwu_3", 3, "Estimating the Probabilities of Rare Outputs (ICLR 2025)", "https://arxiv.org/abs/2410.13211", "区分“未采样到错误”与“错误概率很低”，比较重要性采样与激活外推。", scope_note="实验范围为小模型与明确输入分布。"),
                _step("gwu_4", 4, "Why We Are Excited About Confessions (2026-01)", "https://alignment.openai.com/confessions/", "理解单独奖励诚实报告的回顾性监控机制及漏报边界。", scope_note="不等同于对普通模型说一句“请反思”。"),
                _step("gwu_5", 5, "Deduction-Projection Estimators 论文 & 2026 ARC 更新", "https://gabrieldwu.com/assets/thesis.pdf", "深读沿计算图交替演绎与投影简化的近似误差分析。"),
            ],
            "openQuestions": [
                "模型自报（Confessions）与外部独立证据出现分歧时，漏报率在复杂长程任务中如何演化？",
                "罕见事件估计与演绎投影在输入分布偏移或更大模型上是否会失准？",
            ],
            "watchSignals": [
                "ARC 作者页与 OpenAI Alignment 博客的新署名研究（个人博客可能滞后数月）",
                "DPE 理论从随机乘积向训练后真实网络扩展的实证误差报告",
            ],
            "channels": [
                _ch("obs_gwu_blog", "blog", "https://gabrieldwu.com/", source_role="personal_blog", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-02", note="低频博客（最新文章 2025-10-13），须与机构页并列观察。"),
                _ch("obs_gwu_research", "website", "https://gabrieldwu.com/research/", source_role="homepage_identity", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-02", note="论文索引更新可能不进入博客 Atom feed。"),
                _ch("obs_gwu_arc", "blog", "https://www.alignment.org/author/gabriel/", source_role="institution_author_page", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-02", note="可捕捉个人博客未显示的 2026 年 ARC 更新；非雇佣名册。"),
                _ch("obs_gwu_openai", "blog", "https://alignment.openai.com/confessions/", source_role="official_blog", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-02", note="2026-01-12 署名文章，非完整作者 feed。"),
                _ch("obs_gwu_atom", "rss", "https://gabrieldwu.github.io//feed.xml", source_role="atom_feed", capture_status="rss_verified", verification_status="verified_identity", checked_on="2026-11-02", dedup_canonical_domain="gabrieldwu.com", note="单次 XML 解析成功（10 条）；旧域名含双斜杠需与 gabrieldwu.com 去重；feed.updated(2026-01-28) 非最新文章发布日(2025-10-13)。"),
                _ch("obs_gwu_github", "github", "https://github.com/GabrielDWu", source_role="code_repository", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_gwu_rare_code", "github", "https://github.com/alignment-research-center/low-probability-estimation", source_role="code_repository", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_gwu_mail", "other", "https://gabrieldwu.com/mailing-list/", source_role="mailing_list", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-02", note="未提交邮箱或加入订阅。"),
            ],
        },
        "person_shunyu_yao_alfred": {
            "profileId": "person_shunyu_yao_alfred",
            "name": "Shunyu Yao (姚顺宇 / alfredyao)",
            "kind": "person",
            "aliases": ["Shunyu Yao", "姚顺宇", "alfredyao", "Alfred Yao"],
            "noteFile": "shunyu-yao-alfred.md",
            "noteItemId": "atlas-note-shunyu-yao-alfred",
            "checkedOn": "2026-11-02",
            "status": "deep_reviewed",
            "autoCapture": "unverified",
            "why": "理论物理转工业大规模强化学习：清华物理本科、斯坦福物理博士，Google DeepMind Senior Staff Research Scientist。",
            "topics": ["non-Hermitian physics", "quantum chaos", "large-scale RL", "AI systems"],
            "scholarId": "i4kyLbwAAAAJ",
            "identityBoundary": "Google Scholar ID i4kyLbwAAAAJ 由个人 CV 直接印证，清华物理系报道确认中文名姚顺宇（注意该报道前一位人物为罗迪，QuanTA/L²M 归属罗迪而非姚顺宇）。与研究 ReAct/ToT 的姚顺雨 (ysymyth) 为不同人物。",
            "disambiguation": "姚顺宇 (alfredyao) · 物理与大规模 RL（Scholar i4kyLbwAAAAJ），严禁与姚顺雨 (ysymyth) 合并或串论文。",
            "distinguishedFrom": [
                {
                    "profileId": "person_shunyu_yao",
                    "name": "Shunyu Yao (姚顺雨 / ysymyth)",
                    "reason": "同名不同人：alfredyao 为清华物理/斯坦福物理博士、DeepMind 大规模 RL；ysymyth 为语言智能体 ReAct/SWE-agent/CL-bench 研究者。",
                }
            ],
            "affiliations": [
                {
                    "institution": "Google DeepMind",
                    "role": "Senior Staff Research Scientist (大规模强化学习)",
                    "status": "current_reported",
                    "sourceUrl": "https://alfredyao.github.io/",
                    "asOfDate": "2025-10-06",
                    "checkedOn": "2026-11-02",
                    "note": "2025-10-06 自述确认 2025 年 9 月加入；较早 CV 仍标注 expected，采用较新自述。",
                },
                {
                    "institution": "Anthropic",
                    "role": "Researcher (2024)",
                    "status": "historical",
                    "sourceUrl": "https://alfredyao.github.io/posts/2025-10-06.html",
                    "asOfDate": "2024",
                    "checkedOn": "2026-11-02",
                    "note": "历史经历，不据此推断未公开 Claude/Gemini 算法。",
                },
                {
                    "institution": "Stanford University / Tsinghua Physics",
                    "role": "PhD Theoretical & Mathematical Physics / B.S. Physics",
                    "status": "historical",
                    "sourceUrl": "https://alfredyao.github.io/Shunyu_Yao_CV.pdf",
                    "asOfDate": None,
                    "checkedOn": "2026-11-02",
                    "note": "导师 Douglas Stanford、Stephen Shenker；中文名经清华物理系报道核对。",
                },
            ],
            "citationSnapshot": None,
            "researchThreads": [
                {
                    "period": "物理 → 实验方法 → AI",
                    "title": "非厄米拓扑、量子混沌到工业大规模 RL",
                    "summary": "从边界条件颠覆传统体边对应的非厄米趋肤效应、SYK 量子混沌 scramblon 涨落，到 Physics3D 与工业大规模 RL 系统实验方法。",
                    "links": [
                        {"label": "转型自述 (2025-10-06)", "url": "https://alfredyao.github.io/posts/2025-10-06.html"},
                        {"label": "Edge states (2018)", "url": "https://arxiv.org/abs/1803.01876"},
                        {"label": "Physics3D (2024)", "url": "https://arxiv.org/abs/2406.04338"},
                    ],
                }
            ],
            "readingOrder": [
                _step("alfred_1", 1, "从物理转向 AI 的自述 (2025-10-06)", "https://alfredyao.github.io/posts/2025-10-06.html", "偏 AI 读者首选：看作者如何思考系统实验、经验规律与反馈速度。", scope_note="属作者观点，不能推断未公开模型算法。"),
                _step("alfred_2", 2, "Physics3D (2024)", "https://arxiv.org/abs/2406.04338", "利用视频扩散先验学习 3D 物体材料物理属性的合作研究。"),
                _step("alfred_3", 3, "Edge states and topological invariants of non-Hermitian systems (2018)", "https://arxiv.org/abs/1803.01876", "与 Zhong Wang 合作，非厄米趋肤效应与非 Bloch 体边对应代表作。"),
                _step("alfred_4", 4, "Notes on solvable models of many-body quantum chaos (2024)", "https://arxiv.org/abs/2408.11123", "单作者笔记，用对称性将量子动力学映射到经典随机过程。"),
                _step("alfred_5", 5, "Scramblon loops (2023/2024)", "https://arxiv.org/abs/2311.12121", "与 Douglas Stanford、Shreya Vardhan 合作，检验领先阶近似失效边界。"),
            ],
            "openQuestions": [
                "后续是否发布明确署名的工业大规模 RL 系统实验或方法论公开材料？",
            ],
            "watchSignals": [
                "alfredyao.github.io 新文章与明确署名的 AI 技术报告（不能凭历史物理引用量判断当前 AI 方向）",
            ],
            "channels": [
                _ch("obs_alfred_home", "website", "https://alfredyao.github.io/", source_role="homepage_identity", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_alfred_cv", "other", "https://alfredyao.github.io/Shunyu_Yao_CV.pdf", source_role="homepage_identity", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-02", note="直接绑定 Scholar ID i4kyLbwAAAAJ；DeepMind 任职栏为较早 expected 状态。"),
                _ch("obs_alfred_post", "blog", "https://alfredyao.github.io/posts/2025-10-06.html", source_role="personal_blog", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_alfred_scholar", "scholar", "https://scholar.google.com/citations?user=i4kyLbwAAAAJ", source_role="academic_index", capture_status="rate_limited", verification_status="verified_identity", checked_on="2026-11-02", note="2026-11-02 返回 HTTP 429，故未记录实时引用数或 h-index。"),
                _ch("obs_alfred_tsinghua", "other", "https://www.phys.tsinghua.edu.cn/info/1289/6816.htm", source_role="institution_author_page", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-02", note="仅核对中文名姚顺宇；该页前一位人物为罗迪，QuanTA/L²M 不可归到姚顺宇。"),
            ],
        },
        "person_shunyu_yao": {
            "profileId": "person_shunyu_yao",
            "name": "Shunyu Yao (姚顺雨 / ysymyth)",
            "kind": "person",
            "aliases": ["Shunyu Yao", "姚顺雨", "ysymyth"],
            "noteFile": "shunyu-yao-ysymyth.md",
            "noteItemId": "atlas-note-shunyu-yao-ysymyth",
            "checkedOn": "2026-11-02",
            "status": "deep_reviewed",
            "autoCapture": "unverified",
            "why": "语言智能体、工具接口与真实任务评估主线代表（ReAct / ToT / CoALA / SWE-agent / τ-bench / CL-bench），与 Orbisarium 研究工作台高度相关。",
            "topics": ["language agents", "tool interfaces", "evaluation", "in-context learning", "agent harness"],
            "scholarId": None,
            "identityBoundary": "腾讯 2026-06-05 官方文章称其为 Tencent Chief Scientist for AI；个人主页页脚停留于 2025-02 仍写 OpenAI（保留为历史材料，不覆盖较新机构来源）。与物理转 AI 的姚顺宇 (alfredyao) 严格分卡。",
            "disambiguation": "姚顺雨 (ysymyth) · 语言智能体与评估（ReAct / SWE-agent / τ-bench / CL-bench），严禁与姚顺宇 (alfredyao) 合并或串论文。",
            "distinguishedFrom": [
                {
                    "profileId": "person_shunyu_yao_alfred",
                    "name": "Shunyu Yao (姚顺宇 / alfredyao)",
                    "reason": "同名不同人：ysymyth 主攻语言智能体与评估；alfredyao 主攻非厄米物理、量子混沌与 DeepMind 大规模 RL。",
                }
            ],
            "affiliations": [
                {
                    "institution": "Tencent",
                    "role": "Chief Scientist for AI",
                    "status": "current_reported",
                    "sourceUrl": "https://www.tencent.com/en-us/articles/2202350.html",
                    "asOfDate": "2026-06-05",
                    "checkedOn": "2026-11-02",
                    "note": "腾讯 2026-06-05 官方文章确认，新于个人主页 2025-02 截屏。",
                },
                {
                    "institution": "OpenAI (CUA / Deep Research 等项目)",
                    "role": "Historical Researcher (homepage last updated 2025-02)",
                    "status": "historical",
                    "sourceUrl": "https://ysymyth.github.io/",
                    "asOfDate": "2025-02",
                    "checkedOn": "2026-11-02",
                    "note": "主页信息存在时间滞后，保留为历史经历。",
                },
            ],
            "citationSnapshot": None,
            "researchThreads": [
                {
                    "period": "2022–2024",
                    "title": "从推理行动闭环到工具接口与状态核验",
                    "summary": "WebShop → ReAct → Tree of Thoughts → CoALA → SWE-bench/SWE-agent → τ-bench，把衡量标准从“回答听起来合理”推向“环境数据库最终状态正确且重复可靠”。",
                    "links": [
                        {"label": "ReAct", "url": "https://arxiv.org/abs/2210.03629"},
                        {"label": "Tree of Thoughts", "url": "https://arxiv.org/abs/2305.10601"},
                        {"label": "SWE-agent", "url": "https://arxiv.org/abs/2405.15793"},
                        {"label": "τ-bench", "url": "https://arxiv.org/abs/2406.12045"},
                    ],
                },
                {
                    "period": "2025–2026",
                    "title": "The Second Half 与上下文学习评估（CL-bench）",
                    "summary": "质疑纯独立无交互任务设定，通过 Context Research 与 CL-bench / CL-bench Life 区分检索、上下文规则应用与长期记忆。",
                    "links": [
                        {"label": "The Second Half", "url": "https://ysymyth.github.io/The-Second-Half/"},
                        {"label": "CL-bench", "url": "https://arxiv.org/abs/2602.03587"},
                        {"label": "CL-bench Life", "url": "https://arxiv.org/abs/2604.27043"},
                    ],
                },
            ],
            "readingOrder": [
                _step("ysymyth_1", 1, "ReAct (2022 / ICLR 2023)", "https://arxiv.org/abs/2210.03629", "画出推理、行动与新观察如何交替更新计划。"),
                _step("ysymyth_2", 2, "CoALA (2023 / TMLR 2024)", "https://arxiv.org/abs/2309.02427", "用认知架构框架整理 Agent 记忆、动作空间与决策过程。"),
                _step("ysymyth_3", 3, "SWE-bench & SWE-agent (2023–2024)", "https://arxiv.org/abs/2405.15793", "分开阅读基准定义与解题系统，观察计算机接口对定位/编辑/测试的影响。"),
                _step("ysymyth_4", 4, "τ-bench (2024 / ICLR 2025)", "https://arxiv.org/abs/2406.12045", "学习如何以最终数据库状态与重复试验可靠性定义任务完成。"),
                _step("ysymyth_5", 5, "The Second Half (2025)", "https://ysymyth.github.io/The-Second-Half/", "理解作者关于效用、交互与评估设定的研究议程。"),
                _step("ysymyth_6", 6, "CL-bench & CL-bench Life (2026)", "https://arxiv.org/abs/2602.03587", "区分检索相关片段、应用新规则与真正长期记忆，检查模型评判器与 rubric 边界。", scope_note="作者报告成绩不等于独立复核；不含 WebShop/ToT 亦可补读。"),
            ],
            "openQuestions": [
                "模型能力与外部 harness 设计的贡献是否被分别评估？",
                "上下文修订与跨任务积累能否被独立评判器与重复试验支持？",
            ],
            "watchSignals": [
                "Context Research / CL-bench 独立复核与评判器偏差研究",
                "腾讯混元研究博客可核读的 Agent / Harness 公开技术报告",
            ],
            "channels": [
                _ch("obs_ysymyth_home", "website", "https://ysymyth.github.io/", source_role="homepage_identity", capture_status="unverified", verification_status="snapshot_only", checked_on="2026-11-02", note="页脚最后更新于 2025-02，任职信息滞后（仍写 OpenAI）。"),
                _ch("obs_ysymyth_tencent", "other", "https://www.tencent.com/en-us/articles/2202350.html", source_role="institution_author_page", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-02", note="2026-06-05 腾讯官方文章，当前身份依据。"),
                _ch("obs_ysymyth_github", "github", "https://github.com/ysymyth", source_role="code_repository", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_ysymyth_clbench", "website", "https://www.clbench.com/", source_role="official_blog", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_ysymyth_clbench_repo", "github", "https://github.com/Tencent-Hunyuan/CL-bench", source_role="code_repository", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_ysymyth_hy", "blog", "https://hy.tencent.com/research", source_role="official_blog", capture_status="manual_only", verification_status="unverified", checked_on="2026-11-02", note="2026-11-02 直接网页读取无正文，未宣称已读动态。"),
            ],
        },
        "person_dayi_fan": {
            "profileId": "person_dayi_fan",
            "name": "Dayi Fan (范达熠)",
            "kind": "person",
            "aliases": ["Dayi Fan", "范达熠", "Davis-Fan"],
            "noteFile": "dayi-fan.md",
            "noteItemId": "atlas-note-dayi-fan",
            "checkedOn": "2026-11-12",
            "status": "deep_reviewed",
            "autoCapture": "unverified",
            "why": "并行算法与算法工程研究者（OSU 博士生）：通过重组树/图不规则计算依赖暴露并行性（X-TED / X-Blossom / X-Wim）。",
            "topics": ["parallel algorithms", "algorithm engineering", "irregular computation", "graph matching"],
            "scholarId": None,
            "identityBoundary": "个人主页自述为俄亥俄州立大学（OSU）计算机科学与工程博士生，导师 Xiaodong Zhang，GitHub 账号 Davis-Fan。MIT CSAIL 2026-08-31 讲座已过去（非近期预告）；Julian Shun 仅为该讲座主持人（host），不是导师、不是共同作者，也不可据此将 Dayi Fan 记作 MIT 人员。",
            "disambiguation": None,
            "distinguishedFrom": [],
            "affiliations": [
                {
                    "institution": "The Ohio State University (CSE)",
                    "role": "PhD Student (Advisor: Xiaodong Zhang)",
                    "status": "current_reported",
                    "sourceUrl": "https://dayifan.com/",
                    "asOfDate": "2026-11-12",
                    "checkedOn": "2026-11-12",
                    "note": "主页自述；注意并非 MIT 任职人员。",
                }
            ],
            "citationSnapshot": None,
            "researchThreads": [
                {
                    "period": "2024–2026",
                    "title": "不规则计算的大规模并行化（X-TED / X-Blossom / X-Wim）",
                    "summary": "先重构树 DP 与图匹配的依赖结构暴露并行性，再映射至多核 CPU / GPU。三类问题不可混为一谈；仅 X-TED 仓库明确列出 GPU 版，X-Blossom 与 X-Wim 已核读 README 展示多线程原生实现。",
                    "links": [
                        {"label": "X-TED (VLDB 2024)", "url": "https://www.vldb.org/pvldb/vol17/p1683-fan.pdf"},
                        {"label": "X-Blossom (VLDB 2025)", "url": "https://www.vldb.org/pvldb/vol18/p3339-fan.pdf"},
                        {"label": "X-Wim (2026)", "url": "https://dayifan.com/assets/papers/p2643-fan.pdf"},
                    ],
                }
            ],
            "readingOrder": [
                _step("dfan_1", 1, "X-TED (PVLDB 2024) + GitHub release_code", "https://www.vldb.org/pvldb/vol17/p1683-fan.pdf", "从树编辑距离与 DP 依赖分批并行入手，仓库明确包含 CPU 与 GPU 两版。"),
                _step("dfan_2", 2, "X-Blossom (PVLDB 2025)", "https://www.vldb.org/pvldb/vol18/p3339-fan.pdf", "先补一般图最大匹配/增广路/奇环基础，再看无递归收缩如何暴露并行性。", scope_note="已核读 README 为多线程原生代码，不推定已核验 GPU 版。"),
                _step("dfan_3", 3, "X-Wim (2026)", "https://dayifan.com/assets/papers/p2643-fan.pdf", "二分图最大权完美匹配：理解 Hungarian 路径搜索与标号更新解耦。", scope_note="已核读 README 使用带权边列表和线程数，不推定已核验 GPU 版。"),
            ],
            "openQuestions": [
                "X-Blossom 与 X-Wim 的加速比在外部独立硬件与数据集上的可复现性如何？",
            ],
            "watchSignals": [
                "dayifan.com/publications/ 的新并行算法与 RDMA/gRPC 系统工作",
                "Fastcode Seminar 新发布的算法工程讲座",
            ],
            "channels": [
                _ch("obs_dfan_home", "website", "https://dayifan.com/", source_role="homepage_identity", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-12"),
                _ch("obs_dfan_pubs", "blog", "https://dayifan.com/publications/", source_role="personal_blog", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-12"),
                _ch("obs_dfan_talk", "other", "https://www.csail.mit.edu/event/massive-parallelization-irregular-computations-parallel-algorithm-design-and-hardware", source_role="seminar_directory", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-12", note="2026-08-31 历史讲座页；Julian Shun 为 host，非导师或共同作者。"),
                _ch("obs_dfan_xted", "github", "https://github.com/Davis-Fan/X-TED", source_role="code_repository", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-12", note="README 明确含 CPU 与 GPU 版本。"),
                _ch("obs_dfan_xblossom", "github", "https://github.com/Davis-Fan/X-Blossom", source_role="code_repository", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-12"),
                _ch("obs_dfan_xwim", "github", "https://github.com/Davis-Fan/X-Wim", source_role="code_repository", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-12"),
            ],
        },
        "person_julian_shun": {
            "profileId": "person_julian_shun",
            "name": "Julian Shun",
            "kind": "person",
            "aliases": ["Julian Shun", "MIT 6.506", "Fastcode"],
            "noteFile": "dayi-fan.md",
            "noteItemId": "atlas-note-dayi-fan",
            "checkedOn": "2026-11-12",
            "status": "candidate",
            "autoCapture": "unverified",
            "why": "MIT CSAIL 算法工程研究者；主持 Dayi Fan 2026-08-31 讲座，主讲 MIT 6.506 Algorithm Engineering，关联 Fastcode Seminar 发现入口。",
            "topics": ["algorithm engineering", "parallel graph algorithms", "Fastcode"],
            "scholarId": None,
            "identityBoundary": "在 dayi-fan.md 中作为 MIT CSAIL 讲座 host 及 MIT 6.506 课程负责人出现；与 Dayi Fan 仅为讲座主持关系，非博士导师或该三篇论文共同作者。",
            "disambiguation": None,
            "distinguishedFrom": [],
            "affiliations": [
                {
                    "institution": "MIT CSAIL",
                    "role": "Faculty (MIT 6.506 Algorithm Engineering)",
                    "status": "current_reported",
                    "sourceUrl": "https://jshun.csail.mit.edu/6506-f26/",
                    "asOfDate": "2026-11-12",
                    "checkedOn": "2026-11-12",
                }
            ],
            "citationSnapshot": None,
            "researchThreads": [
                {
                    "period": "课程与讲座生态",
                    "title": "Algorithm Engineering 与 Fastcode Seminar",
                    "summary": "将算法理论与底层硬件实现性能结合，适合作为高性能计算与并行算法发现入口。",
                    "links": [
                        {"label": "MIT 6.506", "url": "https://jshun.csail.mit.edu/6506-f26/"},
                        {"label": "Fastcode Seminar", "url": "https://fastcode.org/events/fastcode-seminar/"},
                    ],
                }
            ],
            "readingOrder": [
                _step("jshun_1", 1, "MIT 6.506 Algorithm Engineering (Fall 2026)", "https://jshun.csail.mit.edu/6506-f26/", "系统补齐并行算法理论与实现性能工程。"),
                _step("jshun_2", 2, "Fastcode Seminar 讲座目录", "https://fastcode.org/events/fastcode-seminar/", "持续从讲座反查并行与性能工程研究者（旧 MIT Fast Code 站已指向此新站）。"),
            ],
            "openQuestions": ["Fastcode Seminar 后续有哪些可核验的并行/AI Infra 讲座？"],
            "watchSignals": ["Fastcode Seminar 新排期公告"],
            "channels": [
                _ch("obs_jshun_6506", "website", "https://jshun.csail.mit.edu/6506-f26/", source_role="course_archive", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-12"),
                _ch("obs_jshun_fastcode", "website", "https://fastcode.org/events/fastcode-seminar/", source_role="seminar_directory", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-12", note="适合从讲座发现论文与研究者。"),
            ],
        },
        "lab_fai_seminar": {
            "profileId": "lab_fai_seminar",
            "name": "FAI Seminar",
            "kind": "organization",
            "aliases": ["FAI Seminar", "FAI-Seminar", "人工智能基础研究"],
            "noteFile": "fai-seminar.md",
            "noteItemId": "atlas-note-fai-seminar",
            "checkedOn": "2026-11-02",
            "status": "deep_reviewed",
            "autoCapture": "unverified",
            "why": "中文基础 AI 学术研讨班：从研究者自述动机与问答进入一个问题，再反查原论文与合作者网络。",
            "topics": ["ML theory", "optimizers", "formal proof", "world models", "Chinese seminar"],
            "scholarId": None,
            "identityBoundary": "属于学术交流邀请机制，不等于期刊同行评审；讲者可能是共同作者而非第一作者，且同一篇论文+讲座+解读不构成三次独立验证。",
            "disambiguation": None,
            "distinguishedFrom": [],
            "affiliations": [
                {
                    "institution": "International Seminar on Foundational AI",
                    "role": "Online Chinese Academic Seminar (Fridays 10:00-11:00 CST)",
                    "status": "current_reported",
                    "sourceUrl": "https://www.fai-seminar.ac.cn/index.html",
                    "asOfDate": "2026-08-28",
                    "checkedOn": "2026-11-02",
                    "note": "排期表 2026-08-28 不是网页更新日，也不能单凭它判断停更。",
                }
            ],
            "citationSnapshot": None,
            "researchThreads": [
                {
                    "period": "收集链",
                    "title": "一场讲座 → 一个问题 → 对应论文 → 讲者及合作者 → 后续工作",
                    "summary": "聚焦 scaling laws、Muon 优化器机理、Lean 4 形式化统计学习理论、世界模型扩散策略优化等基础问题。",
                    "links": [{"label": "往期讲座目录", "url": "https://www.fai-seminar.ac.cn/FAI/previous.html"}],
                }
            ],
            "readingOrder": [
                _step("fai_1", 1, "Effective Frontiers (刘勇 2026-03-13)", "https://arxiv.org/abs/2602.02593", "用长尾模式覆盖统一理解容量、数据与计算瓶颈。"),
                _step("fai_2", 2, "Muon 谱正交化预条件效应 (马鉴昊 2026-05-08)", "https://arxiv.org/abs/2601.13474", "理解简化 Muon 机制，注意保留简化模型假设范围。"),
                _step("fai_3", 3, "AI4SLT: Lean 4 与统计学习理论 (刘方辉 2026-06-26)", "https://arxiv.org/abs/2602.02285", "看人类策略+AI 辅助证明如何暴露教材省略的假设。"),
                _step("fai_4", 4, "世界模型扩散策略优化 (孙卓 2026-08-14)", "https://arxiv.org/abs/2605.26282", "衔接 LeCun 与高阳的世界模型阅读线。"),
            ],
            "openQuestions": ["哪些往期讲者值得进一步建立独立人物档案（须单独核查其当前所属与论文署名）？"],
            "watchSignals": ["往期目录新场次与对应 arXiv 原文（核对视频链接在首页与往期页的一致性）"],
            "channels": [
                _ch("obs_fai_home", "website", "https://www.fai-seminar.ac.cn/index.html", source_role="seminar_directory", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_fai_prev", "website", "https://www.fai-seminar.ac.cn/FAI/previous.html", source_role="seminar_directory", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_fai_bili", "other", "https://space.bilibili.com/3493277124790919", source_role="course_archive", capture_status="rate_limited", verification_status="verified_identity", checked_on="2026-11-02", note="官网指向录播账号，直接抓取返回 HTTP 412，未验证自动读取。"),
                _ch("obs_fai_oscholar", "other", "https://oscholar.cn/authors/8054", source_role="social_primary", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-02"),
            ],
        },
        "org_frontiers_ahead_of_ai": {
            "profileId": "org_frontiers_ahead_of_ai",
            "name": "Frontiers & Ahead of AI",
            "kind": "organization",
            "aliases": ["Frontiers", "Ahead of AI", "Sebastian Raschka"],
            "noteFile": "frontiers-and-ahead-of-ai.md",
            "noteItemId": "atlas-note-frontiers-and-ahead-of-ai",
            "checkedOn": "2026-11-02",
            "status": "deep_reviewed",
            "autoCapture": "unverified",
            "why": "来源类型与证据类型分工范例：Frontiers 为同行评审出版平台（查研究），Ahead of AI 为 Sebastian Raschka 主导的技术通讯（建立理解与代码实现）。",
            "topics": ["source methodology", "peer review vs newsletter", "LLM implementation", "KV cache"],
            "scholarId": None,
            "identityBoundary": "Frontiers 按出版社与期刊来源登记，不写进人物表，也不与 Microsoft Research AI Frontiers 混同。Ahead of AI 含公开与付费文章，RSS 能读不等于付费全文已读；Sebastian Raschka 历史 UW-Madison / Lightning AI 经历不自动等同当前雇佣。",
            "disambiguation": "注意区分开放获取出版社 Frontiers 与 Microsoft Research AI Frontiers 团队。",
            "distinguishedFrom": [
                {
                    "profileId": "atlas_team_ms_ai_frontiers",
                    "name": "Microsoft Research AI Frontiers",
                    "reason": "前者为开放获取学术出版社 Frontiers，后者为微软研究院子团队，严禁混同。",
                }
            ],
            "affiliations": [
                {
                    "institution": "Frontiers Media",
                    "role": "Open-access Peer-reviewed Publisher",
                    "status": "current_reported",
                    "sourceUrl": "https://www.frontiersin.org/about/how-we-publish",
                    "asOfDate": "2026-11-02",
                    "checkedOn": "2026-11-02",
                },
                {
                    "institution": "Ahead of AI (Sebastian Raschka)",
                    "role": "Independent Reader-supported Technical Newsletter",
                    "status": "current_reported",
                    "sourceUrl": "https://magazine.sebastianraschka.com/about",
                    "asOfDate": "2026-11-02",
                    "checkedOn": "2026-11-02",
                },
            ],
            "citationSnapshot": None,
            "researchThreads": [
                {
                    "period": "证据口径",
                    "title": "网站形态 ≠ 证据类型",
                    "summary": "Frontiers 需区分 Original Research 与 Review 并逐篇核对方法；Ahead of AI 适合借图解和 PyTorch 代码理解机制，转述外部论文仍须追回原文。",
                    "links": [
                        {"label": "KV Cache 从零实现", "url": "https://magazine.sebastianraschka.com/p/coding-the-kv-cache-in-llms"},
                        {"label": "Frontiers in AI", "url": "https://www.frontiersin.org/journals/artificial-intelligence"},
                    ],
                }
            ],
            "readingOrder": [
                _step("fa_1", 1, "Ahead of AI 按主题精选", "https://sebastianraschka.com/best-articles/", "按学习目标进入 LLM 机制，而非追全站更新。"),
                _step("fa_2", 2, "Coding the KV Cache in LLMs + LLMs-from-scratch", "https://magazine.sebastianraschka.com/p/coding-the-kv-cache-in-llms", "公开机制与代码对照范例。"),
                _step("fa_3", 3, "Frontiers in AI / Robotics & AI 细分栏目", "https://www.frontiersin.org/journals/artificial-intelligence", "按具体问题与文章类型筛选，不把全站更新灌入阅读流。"),
            ],
            "openQuestions": ["Ahead of AI 付费与免费条目的权限标识如何在本地采集前清晰区分？"],
            "watchSignals": ["Ahead of AI 架构比较长文与对应开源代码", "Frontiers Robotics & AI 专题文章"],
            "channels": [
                _ch("obs_fa_ahead_rss", "rss", "https://magazine.sebastianraschka.com/feed", source_role="rss_feed", capture_status="rss_verified", verification_status="verified_identity", checked_on="2026-11-02", note="单次 XML 解析成功返回 20 条（最新 2026-10-24）；付费全文权限与持续采集仍未验证。"),
                _ch("obs_fa_ahead_about", "blog", "https://magazine.sebastianraschka.com/about", source_role="newsletter", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_fa_rasbt_code", "github", "https://github.com/rasbt/LLMs-from-scratch", source_role="code_repository", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_fa_frontiers_ai", "website", "https://www.frontiersin.org/journals/artificial-intelligence", source_role="publisher_journal", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-02"),
                _ch("obs_fa_frontiers_rob", "website", "https://www.frontiersin.org/journals/robotics-and-ai", source_role="publisher_journal", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-02"),
            ],
        },
        "person_steph_ango": {
            "profileId": "person_steph_ango",
            "name": "Steph Ango",
            "kind": "person",
            "aliases": ["Steph Ango", "kepano", "Obsidian CEO"],
            "noteFile": "steph-ango.md",
            "noteItemId": "atlas-note-steph-ango",
            "checkedOn": "2026-11-03",
            "status": "deep_reviewed",
            "autoCapture": "unverified",
            "why": "Obsidian CEO、工具设计者：提出 File over app 与 Don't delegate understanding，其 defuddle / Web Clipper 模板可直接对照正文提取与身份核验的边界。",
            "topics": ["knowledge tools", "file over app", "content extraction", "defuddle", "UI craft"],
            "scholarId": None,
            "identityBoundary": "2023-02-06 起全职任 Obsidian CEO（Obsidian 最初共同创始人为 Shida Li 与 Erica Xu，不可误写为 Steph Ango）。区分个人仓库（github.com/kepano）与 obsidianmd 组织仓库（obsidian-clipper / knap / pele）；defuddle 提取了作者字段不等于核实了作者身份。",
            "disambiguation": None,
            "distinguishedFrom": [],
            "affiliations": [
                {
                    "institution": "Obsidian",
                    "role": "CEO (since 2023-02-06; not original co-founder)",
                    "status": "current_reported",
                    "sourceUrl": "https://obsidian.md/blog/kepano-ceo/",
                    "asOfDate": "2023-02-06",
                    "checkedOn": "2026-11-03",
                    "note": "最初共同创始人为 Shida Li 与 Erica Xu。",
                }
            ],
            "citationSnapshot": None,
            "researchThreads": [
                {
                    "period": "理念与工具对照",
                    "title": "原始资料 vs 个人解释 · 持久文件 vs 可替换应用 · 整理辅助 vs 研究判断",
                    "summary": "随笔与 kepano-obsidian / defuddle / clipper-templates 配套阅读；明确区分网页提取、模板渲染与研究真伪核验。",
                    "links": [
                        {"label": "File over app", "url": "https://stephango.com/file-over-app"},
                        {"label": "Don't delegate understanding", "url": "https://stephango.com/understand"},
                        {"label": "defuddle", "url": "https://github.com/kepano/defuddle"},
                    ],
                }
            ],
            "readingOrder": [
                _step("steph_1", 1, "File over app", "https://stephango.com/file-over-app", "理解内容寿命应长于应用寿命的可迁移与可导出原则。"),
                _step("steph_2", 2, "How I use Obsidian + kepano-obsidian 模板库", "https://stephango.com/vault", "对照文章与 Bases/Templates，理解文件位置与观察视角分离。"),
                _step("steph_3", 3, "Evergreen notes & Don't delegate understanding", "https://stephango.com/understand", "区分工具省下的整理劳动与不可外包的判断和核查责任。"),
                _step("steph_4", 4, "clipper-templates (arXiv 模板)", "https://github.com/kepano/clipper-templates", "检查提取作者/日期/URL 哪些字段易出错、哪些判断仍须人工核验。"),
                _step("steph_5", 5, "defuddle（旧 defuddle-cli 已归档迁入主仓）", "https://github.com/kepano/defuddle", "研究正文与元数据提取边界（维护者含 kepano 与 lishid）。"),
            ],
            "openQuestions": [
                "若评估接入 defuddle 类提取器，在少量获准页面上的公式/代码保留率与作者日期准确率如何？",
            ],
            "watchSignals": [
                "stephango.com 项目页新工具（即使博客最新文章停在 2025-10-20，项目页仍有 2026 更新）",
                "defuddle 与 obsidian-skills 的提取及 Agent 规范演进",
            ],
            "channels": [
                _ch("obs_steph_blog", "blog", "https://stephango.com/", source_role="personal_blog", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-03", note="最新文章 2025-10-20，但项目页有 2026 新项目。"),
                _ch("obs_steph_atom", "rss", "https://stephango.com/feed.xml", source_role="atom_feed", capture_status="rss_verified", verification_status="verified_identity", checked_on="2026-11-03", note="单次 XML 校验通过；持续采集未验证，不可把构建时间当新文章发布时间。"),
                _ch("obs_steph_defuddle", "github", "https://github.com/kepano/defuddle", source_role="content_extractor", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-03", note="正文与元数据提取工具；提取作者字段不等于核实作者身份。"),
                _ch("obs_steph_clipper_tpl", "github", "https://github.com/kepano/clipper-templates", source_role="content_extractor", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-03", note="含 arXiv HTML 摘录模板（非 PDF 通用解析器）。"),
                _ch("obs_steph_github", "github", "https://github.com/kepano", source_role="code_repository", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-03"),
                _ch("obs_steph_org_clipper", "github", "https://github.com/obsidianmd/obsidian-clipper", source_role="content_extractor", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-03", note="属 obsidianmd 组织仓库，非 kepano 个人仓库。"),
            ],
        },
        "atlas_neo_thinking_machines": {
            "profileId": "atlas_neo_thinking_machines",
            "name": "Thinking Machines Lab",
            "kind": "organization",
            "aliases": ["Thinking Machines Lab", "Connectionism", "Tinker", "Inkling"],
            "noteFile": "thinking-machines.md",
            "noteItemId": "atlas-note-thinking-machines",
            "checkedOn": "2026-11-04",
            "status": "deep_reviewed",
            "autoCapture": "unverified",
            "why": "后训练与推理系统高密度技术博客（Connectionism）：确定性批次不变推理、LoRA 公平对照、逐 token 在策蒸馏与 Tinker 训练原语。",
            "topics": ["post-training", "deterministic inference", "LoRA", "on-policy distillation", "AI systems"],
            "scholarId": None,
            "identityBoundary": "2026-03 官方公告将 Mira Murati 标为联合创始人兼 CEO。必须区分：开源 Tinker SDK ≠ 完整训练后台开源或算力免费；Inkling 开放权重模型卡（文本输出） ≠ Interaction Models 实时多模态研究预览。",
            "disambiguation": None,
            "distinguishedFrom": [],
            "affiliations": [
                {
                    "institution": "Thinking Machines Lab",
                    "role": "AI Research & Product Company (Co-founder & CEO: Mira Murati)",
                    "status": "current_reported",
                    "sourceUrl": "https://thinkingmachines.ai/news/nvidia-partnership/",
                    "asOfDate": "2026-03",
                    "checkedOn": "2026-11-04",
                    "note": "博客历史署名不直接等同今日任职名单。",
                }
            ],
            "citationSnapshot": None,
            "researchThreads": [
                {
                    "period": "后训练与推理系统三连线",
                    "title": "批次不变推理 → LoRA 容量取舍 → 逐 token 在策蒸馏",
                    "summary": "从底层 GPU 归约与浮点非确定性，到 LoRA 作用层与数据规模对照，再到学生自生成轨迹+教师逐 token 概率反馈，并与开源内核及 Tinker 文档对照。",
                    "links": [
                        {"label": "Defeating Nondeterminism", "url": "https://thinkingmachines.ai/blog/defeating-nondeterminism-in-llm-inference/"},
                        {"label": "LoRA Without Regret", "url": "https://thinkingmachines.ai/blog/lora/"},
                        {"label": "On-Policy Distillation", "url": "https://thinkingmachines.ai/blog/on-policy-distillation/"},
                    ],
                }
            ],
            "readingOrder": [
                _step("tm_1", 1, "Defeating Nondeterminism in LLM Inference (Horace He 等)", "https://thinkingmachines.ai/blog/defeating-nondeterminism-in-llm-inference/", "偏系统首选：追踪批次大小如何通过 GPU 归约顺序改变温度=0 下的输出。", scope_note="记录了性能代价，并非所有硬件/服务的确定性保证。"),
                _step("tm_2", 2, "LoRA Without Regret (John Schulman 等)", "https://thinkingmachines.ai/blog/lora/", "学习公平对照方法（容量/层/学习率/batch），而非简化成 LoRA 永远等价全量微调。"),
                _step("tm_3", 3, "On-Policy Distillation (Kevin Lu 等)", "https://thinkingmachines.ai/blog/on-policy-distillation/", "理清轨迹生成者、概率给出者与更新接受者三角色，警惕继承教师错误。"),
                _step("tm_4", 4, "Tinker Docs / Cookbook & Interaction Models", "https://tinker-docs.thinkingmachines.ai/", "区分本地循环+远端 GPU 训练原语，以及 Interaction Models 预览与 Inkling 模型卡的边界。"),
            ],
            "openQuestions": [
                "batch_invariant_ops 在真实大并发推理服务中的延迟开销是否可接受？",
                "Interaction Models 的实时打断与纠偏如何兼顾响应延迟与任务质量？",
            ],
            "watchSignals": [
                "Connectionism 新技术长文（比 News 商业公告优先级更高）",
                "batch_invariant_ops 与 tinker-cookbook 的独立第三方复核",
            ],
            "channels": [
                _ch("obs_tm_blog", "blog", "https://thinkingmachines.ai/blog/", source_role="official_blog", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-04", note="Connectionism 技术博客（最新可见 2026-07-31），优先慢读。"),
                _ch("obs_tm_news", "website", "https://thinkingmachines.ai/news/", source_role="official_blog", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-04", note="公司与客户公告（最新可见 2026-10-15），非独立复现。"),
                _ch("obs_tm_tinker_docs", "website", "https://tinker-docs.thinkingmachines.ai/", source_role="documentation", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-04"),
                _ch("obs_tm_inkling_card", "website", "https://thinkingmachines.ai/model-card/inkling/", source_role="documentation", capture_status="manual_only", verification_status="verified_identity", checked_on="2026-11-04", note="文本/图像/音频输入、文本输出；不可混入 Interaction Models 演示能力。"),
                _ch("obs_tm_batch_ops", "github", "https://github.com/thinking-machines-lab/batch_invariant_ops", source_role="code_repository", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-04"),
                _ch("obs_tm_cookbook", "github", "https://github.com/thinking-machines-lab/tinker-cookbook", source_role="code_repository", capture_status="unverified", verification_status="verified_identity", checked_on="2026-11-04"),
            ],
        },
    }


CURATED_DOSSIERS: dict[str, dict[str, Any]] = _curated_dossiers()

# Explainable cross-object Observatory relationships grounded in handoff-2026-12-02.md & 11 source-atlas/*.md
OBSERVATORY_RELATIONS: tuple[dict[str, Any], ...] = (
    {
        "id": "rel_yang_gao_yann_lecun_contrast",
        "source": "person_yang_gao",
        "target": "person_yann_lecun",
        "relationType": "thematic_contrast",
        "epistemic": "inference",
        "perspectives": ["knowledge", "progress"],
        "label": "主题对照（非合作）：行动表示路线",
        "note": (
            "主题对照，非合作关系：高阳的 ATM / General Flow 从二维点轨迹与三维物体点流切入，"
            "Yann LeCun 的 JEPA 从抽象预测表示与潜在动力学切入，适合并排比较「什么表示最有利于机器人行动」。"
            "未建立两人直接合作关系。"
        ),
        "sourceUrl": "https://arxiv.org/abs/2401.11439",
        "secondarySourceUrl": "https://arxiv.org/abs/2506.09985",
        "checkedOn": "2026-11-02",
        "noteItemId": "atlas-note-yang-gao",
        "isCollaboration": False,
    },
    {
        "id": "rel_julian_shun_dayi_fan_host",
        "source": "person_julian_shun",
        "target": "person_dayi_fan",
        "relationType": "talk_host",
        "epistemic": "supported",
        "perspectives": ["evidence", "knowledge"],
        "label": "MIT 讲座主持人（非导师/非共同作者）",
        "note": (
            "MIT CSAIL 2026-08-31 讲座页明确记录 Julian Shun 为主持人（host）；"
            "Dayi Fan 为俄亥俄州立大学博士生（导师 Xiaodong Zhang），"
            "严禁据此将 Julian Shun 标成共同作者或博士导师，亦不可把讲者记作 MIT 任职人员。"
        ),
        "sourceUrl": "https://www.csail.mit.edu/event/massive-parallelization-irregular-computations-parallel-algorithm-design-and-hardware",
        "secondarySourceUrl": "https://dayifan.com/",
        "checkedOn": "2026-11-12",
        "noteItemId": "atlas-note-dayi-fan",
        "isCollaboration": False,
    },
    {
        "id": "rel_shunyu_yao_disambiguation",
        "source": "person_shunyu_yao_alfred",
        "target": "person_shunyu_yao",
        "relationType": "homonym_distinction",
        "epistemic": "supported",
        "perspectives": ["evidence", "knowledge"],
        "label": "同名消歧（非同一人）",
        "note": (
            "两人英文名均写作 Shunyu Yao：姚顺宇 (alfredyao, Scholar i4kyLbwAAAAJ) 研究物理与大规模 RL，"
            "姚顺雨 (ysymyth) 研究语言智能体与评估（ReAct / SWE-agent / CL-bench）。"
            "已按 CV、清华物理系报道与论文署名独立分卡，严禁串论文。"
        ),
        "sourceUrl": "https://alfredyao.github.io/Shunyu_Yao_CV.pdf",
        "secondarySourceUrl": "https://www.tencent.com/en-us/articles/2202350.html",
        "checkedOn": "2026-11-02",
        "noteItemId": "atlas-note-shunyu-yao-alfred",
        "isCollaboration": False,
    },
    {
        "id": "rel_gabriel_wu_yann_lecun_contrast",
        "source": "person_gabriel_wu",
        "target": "person_yann_lecun",
        "relationType": "thematic_contrast",
        "epistemic": "inference",
        "perspectives": ["knowledge", "progress"],
        "label": "主题对照（非合作）：预测表示 vs 罕见错误监控",
        "note": (
            "主题对照，非合作关系：Yann LeCun 路线关注用于预测与规划的世界表示，"
            "Gabriel Wu 路线追问计算接口假设、罕见错误概率估计与诚实性监控。"
        ),
        "sourceUrl": "https://gabrieldwu.com/limitations-autoregressive",
        "secondarySourceUrl": "https://arxiv.org/abs/2301.08243",
        "checkedOn": "2026-11-02",
        "noteItemId": "atlas-note-gabriel-wu",
        "isCollaboration": False,
    },
    {
        "id": "rel_gabriel_wu_shunyu_yao_contrast",
        "source": "person_gabriel_wu",
        "target": "person_shunyu_yao",
        "relationType": "thematic_contrast",
        "epistemic": "inference",
        "perspectives": ["knowledge", "progress"],
        "label": "主题对照（非合作）：监控研究 vs 智能体评估",
        "note": (
            "主题互补，非合作关系：Gabriel Wu 研究罕见输出估计与 Confessions 监控，"
            "姚顺雨 (ysymyth) 研究 τ-bench 与 CL-bench 任务状态与上下文评估。"
        ),
        "sourceUrl": "https://alignment.openai.com/confessions/",
        "secondarySourceUrl": "https://arxiv.org/abs/2406.12045",
        "checkedOn": "2026-11-02",
        "noteItemId": "atlas-note-shunyu-yao-ysymyth",
        "isCollaboration": False,
    },
    {
        "id": "rel_steph_ango_thinking_machines_contrast",
        "source": "person_steph_ango",
        "target": "atlas_neo_thinking_machines",
        "relationType": "thematic_contrast",
        "epistemic": "inference",
        "perspectives": ["knowledge", "progress"],
        "label": "主题对照（非合作）：工具增强人而不替代判断",
        "note": (
            "阅读上的主题对照，非合作关系：Steph Ango 强调「Don't delegate understanding / File over app」，"
            "Thinking Machines 的 Interaction Models 探索人机持续协同与人类随时纠偏。"
        ),
        "sourceUrl": "https://stephango.com/understand",
        "secondarySourceUrl": "https://thinkingmachines.ai/blog/interaction-models/",
        "checkedOn": "2026-11-04",
        "noteItemId": "atlas-note-thinking-machines",
        "isCollaboration": False,
    },
    {
        "id": "rel_fai_frontiers_ahead_lineage",
        "source": "lab_fai_seminar",
        "target": "org_frontiers_ahead_of_ai",
        "relationType": "source_lineage",
        "epistemic": "supported",
        "perspectives": ["evidence", "knowledge"],
        "label": "信息源分工对照（讲座 / 期刊 / 技术通讯）",
        "note": (
            "Frontiers 侧重同行评审期刊出版与论文发现，Ahead of AI 侧重专家技术解读与代码实现，"
            "FAI Seminar 侧重研究者亲自讲解动机与问答；同一篇论文+讲座+解读不可计为三次独立验证。"
        ),
        "sourceUrl": "https://www.fai-seminar.ac.cn/index.html",
        "secondarySourceUrl": "https://magazine.sebastianraschka.com/about",
        "checkedOn": "2026-11-02",
        "noteItemId": "atlas-note-fai-seminar",
        "isCollaboration": False,
    },
)


def get_curated_dossiers() -> dict[str, dict[str, Any]]:
    """Return deep copies of all curated dossiers so callers never mutate module globals."""
    return deepcopy(CURATED_DOSSIERS)


def get_observatory_relations(*, include_snapshot_official: bool = False, snapshot_path: Path | None = None) -> list[dict[str, Any]]:
    """Return explainable cross-object relationships, optionally enriched with snapshot official_source edges."""
    rels = [deepcopy(r) for r in OBSERVATORY_RELATIONS]
    if include_snapshot_official:
        snap = load_public_snapshot(snapshot_path)
        items_by_id = {it["id"]: it for it in snap.get("publicItems", [])}
        for idx, ee in enumerate(snap.get("eventEntities", [])):
            item = items_by_id.get(ee["eventId"])
            if not item:
                continue
            role = ee.get("role") or "official_source"
            rels.append({
                "id": f"rel_snapshot_ee_{idx}",
                "source": ee["entityId"],
                "target": ee["eventId"],
                "relationType": "official_source" if role == "official_source" else "source_lineage",
                "epistemic": "supported",
                "perspectives": ["evidence", "knowledge"],
                "label": "官方来源归属",
                "note": f"依据公开元数据快照 event_entities（role={role}, confidence={ee.get('confidence')}）与版本 {item['versionId']}。",
                "sourceUrl": item.get("url"),
                "secondarySourceUrl": None,
                "checkedOn": (item.get("capturedAt") or "")[:10] or None,
                "noteItemId": None,
                "isCollaboration": False,
            })
    return rels


def relations_for_profile(profile_id: str, profiles_by_id: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Project cross-object Observatory relations touching a given profile ID."""
    out: list[dict[str, Any]] = []
    for rel in OBSERVATORY_RELATIONS:
        if rel["source"] == profile_id:
            other_id = rel["target"]
            direction = "outbound"
        elif rel["target"] == profile_id:
            other_id = rel["source"]
            direction = "inbound"
        else:
            continue
        other = profiles_by_id.get(other_id) or CURATED_DOSSIERS.get(other_id)
        out.append({
            "id": rel["id"],
            "otherProfileId": other_id,
            "otherName": other["name"] if other else other_id,
            "direction": direction,
            "relationType": rel["relationType"],
            "epistemic": rel["epistemic"],
            "label": rel["label"],
            "note": rel["note"],
            "sourceUrl": rel["sourceUrl"],
            "checkedOn": rel["checkedOn"],
            "isCollaboration": rel["isCollaboration"],
        })
    return out


def enrich_profile_with_observatory(
    profile: dict[str, Any],
    *,
    profiles_by_id: dict[str, dict[str, Any]] | None = None,
    reading_progress: dict[str, bool] | None = None,
    custom_dossier: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Enrich a LibraryProfile dict with three-axis channel statuses and structured Living Library Dossier."""
    pid = profile["id"]
    curated = CURATED_DOSSIERS.get(pid)
    progress = reading_progress or {}
    lookup = profiles_by_id or {}

    # 1. Merge & enrich channels with three-axis statuses (never collapsing into a single flag)
    enriched_channels: list[dict[str, Any]] = []
    seen_canon: set[str] = set()

    curated_by_canon: dict[str, dict[str, Any]] = {}
    if curated:
        for cch in curated["channels"]:
            curated_by_canon[normalize_channel_entry_url(cch["url"])] = deepcopy(cch)

    for ch in profile.get("channels") or []:
        url = str(ch.get("url") or "")
        canon = normalize_channel_entry_url(url)
        if canon in seen_canon:
            continue
        seen_canon.add(canon)
        if canon in curated_by_canon:
            merged_ch = {
                **curated_by_canon[canon],
                "id": ch.get("id") or curated_by_canon[canon]["id"],
                "url": url,
                "evidenceUrl": ch.get("evidenceUrl") if ch.get("evidenceUrl") is not None else curated_by_canon[canon]["evidenceUrl"],
            }
            enriched_channels.append(merged_ch)
        else:
            has_axes = all(k in ch and ch[k] for k in ("sourceRole", "captureStatus", "verificationStatus"))
            if has_axes:
                enriched_channels.append({
                    **ch,
                    "sourceRoleLabel": ch.get("sourceRoleLabel") or SOURCE_ROLE_LABELS.get(ch["sourceRole"], ch["sourceRole"]),
                    "dedupCanonicalUrl": ch.get("dedupCanonicalUrl") or canon,
                })
            else:
                inferred = infer_channel_axes(
                    str(ch.get("kind") or "other"),
                    url,
                    verified_identity=bool(ch.get("evidenceUrl")) and profile.get("status") == "deep_reviewed",
                    rss_verified=bool(
                        profile.get("refreshFeedUrl")
                        and normalize_channel_entry_url(str(profile["refreshFeedUrl"])) == canon
                    ),
                    checked_on=profile.get("checkedOn"),
                )
                enriched_channels.append({**ch, **inferred})

    # Append curated channels not already attached (e.g., Threads/LinkedIn for LeCun, ARC/Atom for Gabriel Wu)
    if curated:
        for cch in curated["channels"]:
            canon = normalize_channel_entry_url(cch["url"])
            if canon not in seen_canon:
                seen_canon.add(canon)
                enriched_channels.append(deepcopy(cch))

    # 2. Build dossier block
    dossier: dict[str, Any] | None = None
    if curated:
        reading_order = []
        for step in curated["readingOrder"]:
            step_copy = deepcopy(step)
            step_copy["completed"] = bool(progress.get(step_copy["id"], False))
            reading_order.append(step_copy)
        dossier = {
            "aliases": list(curated["aliases"]),
            "scholarId": curated.get("scholarId"),
            "checkedOn": curated["checkedOn"],
            "identityBoundary": curated["identityBoundary"],
            "disambiguation": curated.get("disambiguation"),
            "distinguishedFrom": deepcopy(curated.get("distinguishedFrom") or []),
            "affiliations": deepcopy(curated.get("affiliations") or []),
            "citationSnapshot": deepcopy(curated.get("citationSnapshot")),
            "researchThreads": deepcopy(curated.get("researchThreads") or []),
            "readingOrder": reading_order,
            "openQuestions": list(curated.get("openQuestions") or []),
            "watchSignals": list(curated.get("watchSignals") or []),
            "relations": relations_for_profile(pid, lookup),
            "sourceAtlasFile": curated.get("noteFile"),
        }
    elif custom_dossier:
        reading_order = []
        for idx, step in enumerate(custom_dossier.get("readingOrder") or [], start=1):
            sid = str(step.get("id") or f"step_{idx}")
            reading_order.append({
                "id": sid,
                "order": int(step.get("order") or idx),
                "title": str(step.get("title") or ""),
                "url": step.get("url") or None,
                "why": str(step.get("why") or ""),
                "scopeNote": step.get("scopeNote"),
                "completed": bool(progress.get(sid, False)),
            })
        dossier = {
            "aliases": list(custom_dossier.get("aliases") or []),
            "scholarId": custom_dossier.get("scholarId"),
            "checkedOn": custom_dossier.get("checkedOn") or profile.get("checkedOn"),
            "identityBoundary": custom_dossier.get("identityBoundary") or "",
            "disambiguation": custom_dossier.get("disambiguation"),
            "distinguishedFrom": list(custom_dossier.get("distinguishedFrom") or []),
            "affiliations": list(custom_dossier.get("affiliations") or []),
            "citationSnapshot": custom_dossier.get("citationSnapshot"),
            "researchThreads": list(custom_dossier.get("researchThreads") or []),
            "readingOrder": reading_order,
            "openQuestions": list(custom_dossier.get("openQuestions") or []),
            "watchSignals": list(custom_dossier.get("watchSignals") or []),
            "relations": relations_for_profile(pid, lookup),
            "sourceAtlasFile": None,
        }
    elif profile.get("why") or profile.get("atlasKind") or profile.get("topics"):
        # Minimal honest dossier for the 100 Source Atlas catalog entries
        dossier = {
            "aliases": [],
            "scholarId": None,
            "checkedOn": profile.get("checkedOn"),
            "identityBoundary": (
                "Source Atlas 精核档案（已核对公开身份入口与至少一项具体制品，自动采集状态仍为 unverified）。"
                if profile.get("status") == "deep_reviewed"
                else "Source Atlas 候选对象（仅定位公开身份入口，所属、代表作与自动采集待逐项核验）。"
            ),
            "disambiguation": None,
            "distinguishedFrom": [],
            "affiliations": [],
            "citationSnapshot": None,
            "researchThreads": (
                [{"period": "关注焦点", "title": profile["name"], "summary": profile["why"], "links": []}]
                if profile.get("why")
                else []
            ),
            "readingOrder": [],
            "openQuestions": (
                [profile["openQuestionsText"]]
                if profile.get("openQuestionsText")
                else ["核读至少一项一手原文/论文/代码，并核验当前所属与公开渠道后再晋级。"]
            ),
            "watchSignals": [],
            "relations": relations_for_profile(pid, lookup),
            "sourceAtlasFile": None,
        }

    result = {
        **profile,
        "channels": enriched_channels,
        "dossier": dossier,
    }
    if curated:
        if not result.get("why"):
            result["why"] = curated["why"]
        if not result.get("topics"):
            result["topics"] = list(curated["topics"])
        if not result.get("checkedOn"):
            result["checkedOn"] = curated["checkedOn"]
        if not result.get("status") or result.get("status") == "candidate":
            result["status"] = curated["status"]
    return result


def search_observatory_profiles(
    query: str,
    profiles: list[dict[str, Any]],
) -> dict[str, Any]:
    """Homonym-aware deterministic search across Library/Observatory profiles."""
    terms = [t for t in query.strip().casefold().split() if t]
    matches: list[dict[str, Any]] = []
    for prof in profiles:
        dossier = prof.get("dossier") or {}
        aliases = " ".join(dossier.get("aliases") or [])
        scholar_id = str(dossier.get("scholarId") or "")
        affs = " ".join(
            f"{a.get('institution', '')} {a.get('role', '')}"
            for a in (dossier.get("affiliations") or [])
        )
        ch_urls = " ".join(ch.get("url", "") for ch in (prof.get("channels") or []))
        topics = " ".join(prof.get("topics") or [])
        hay = " ".join([
            prof.get("id", ""),
            prof.get("name", ""),
            aliases,
            scholar_id,
            affs,
            ch_urls,
            prof.get("why") or "",
            topics,
        ]).casefold()
        if not terms or all(term in hay for term in terms):
            matches.append(prof)

    # Detect homonym groups among matched people (shared alias or distinguishedFrom cross-link)
    matched_ids = {m["id"] for m in matches}
    homonym_groups: list[dict[str, Any]] = []
    seen_pairs: set[frozenset[str]] = set()
    for m in matches:
        dossier = m.get("dossier") or {}
        for dist in dossier.get("distinguishedFrom") or []:
            other_id = dist.get("profileId")
            if other_id in matched_ids:
                pair = frozenset((m["id"], other_id))
                if pair not in seen_pairs:
                    seen_pairs.add(pair)
                    homonym_groups.append({
                        "profileIds": sorted(pair),
                        "reason": dist.get("reason") or "检测到同名不同人物，已分别保留独立档案与论文列表。",
                    })

    return {
        "query": query,
        "total": len(matches),
        "homonymWarning": bool(homonym_groups),
        "homonymGroups": homonym_groups,
        "matches": matches,
    }


def _issue_01_brief(issue_path: Path | None = None) -> dict[str, Any]:
    """Build the structured Observatory Issue 1 Brief anchored to issue-01-2026-11-23.md."""
    path = issue_path or ISSUE_01_PATH
    raw_markdown = path.read_text(encoding="utf-8") if path.is_file() else ""
    md_sha256 = hashlib.sha256(raw_markdown.encode("utf-8")).hexdigest() if raw_markdown else None

    return {
        "id": "issue-01-2026-11-23",
        "issueNumber": 1,
        "title": "Orbisarium 观察简报 第一期",
        "subtitle": "2026 年 11 月 23—29 日",
        "windowStart": "2026-11-23",
        "windowEnd": "2026-11-29",
        "windowTimezone": "Asia/Shanghai",
        "verifiedDate": "2026-12-02",
        "provenance": {
            "sourcePath": "app/docs/research/observatory/issue-01-2026-11-23.md",
            "sourceSha256": md_sha256,
            "referenceSample": True,
            "note": "固定参考样本（2026-12-02 历史核查截屏），用于验收事件去重、三日期拆分、主张证据标签与覆盖盲区；未执行文末建议的 PR 回放实验。",
        },
        "thesis": (
            "AI 工具开始连接「判断、修改、批准」的连续环节，但生成速度、流程吞吐量与最终成果质量仍是三种不同的指标。"
            "这是一组已核实样本呈现的问题，不是对整个行业的统计结论。"
        ),
        "events": [
            {
                "id": "E1",
                "title": "Strands Decider v2",
                "category": "决策模型",
                "eventDate": "2026-11-23",
                "publishedDate": "2026-11-23",
                "verifiedDate": "2026-12-02",
                "dateDivergenceNote": "发布稿中的部分内部降本案例来自 v1，严禁转记为 v2 的实测成绩。",
                "versionScope": "v2 模型家族发布；标识含 v2-2611，不把 v1 案例重复计入",
                "inheritsPriorVersionMetrics": False,
                "summary": (
                    "Strands 发布五个基于 Gemma 4 的开放权重路由/选择模型（Decider v2），返回选项与概率而非长解释文本。"
                    "有置信度输出不等于可安全自动执行，仍须检查校准、漏判与拒绝机制。"
                ),
                "primaryUrl": "https://strandsagents.com/blog/introducing-strands-decider-v2/",
                "mergedSourceUrls": ["https://strandsagents.com/blog/introducing-strands-decider-v2/"],
                "independentEvidenceCount": 1,
                "claims": [
                    {
                        "id": "E1-c1",
                        "text": "发布五个基于 Gemma 4 的开放权重路由/选择模型（v2-2611），面向请求路由、工具选择和分类。",
                        "evidenceTag": "vendor_claim",
                        "sourceUrl": "https://strandsagents.com/blog/introducing-strands-decider-v2/",
                        "scopeNote": "原始发布稿声明；文中部分降本案例属 v1，未继承至 v2。",
                    },
                    {
                        "id": "E1-c2",
                        "text": "Decider v2 在真实路由任务中的校准误差、漏判率与独立性能复现。",
                        "evidenceTag": "unverified",
                        "sourceUrl": "https://strandsagents.com/blog/introducing-strands-decider-v2/",
                        "scopeNote": "本期未做独立复现。",
                    },
                ],
            },
            {
                "id": "E2",
                "title": "Claude Ship",
                "category": "持续工作与权限管理",
                "eventDate": "2026-11-23",
                "publishedDate": "2026-11-23",
                "verifiedDate": "2026-12-02",
                "dateDivergenceNote": "产品文档边界核查于 2026-12-02，不回填为发布当天所有行为的运行验证。",
                "versionScope": "产品组合发布；PR Steward / Approvals 为 beta，既有 Code Review 不另算事件",
                "inheritsPriorVersionMetrics": False,
                "summary": (
                    "将既有 Code Review 与新进入 beta 的 PR Steward、Claude Approvals 组合，分别对应审查、修改与按政策批准。"
                    "不是三项独立新发布，也不意味着所有 PR 自动合并。"
                ),
                "primaryUrl": "https://claude.com/resources/articles/introducing-claude-ship",
                "mergedSourceUrls": [
                    "https://claude.com/resources/articles/introducing-claude-ship",
                    "https://code.claude.com/docs/en/claude-ship",
                    "https://code.claude.com/docs/en/approvals",
                ],
                "independentEvidenceCount": 1,
                "claims": [
                    {
                        "id": "E2-c1",
                        "text": "Anthropic 内部团队 6–9 月合并 PR 数增加、回退占比下降（非随机对照，AI 审查仅是一层）。",
                        "evidenceTag": "vendor_claim",
                        "sourceUrl": "https://claude.com/resources/articles/introducing-claude-ship",
                        "scopeNote": "不可将同期变化全部归因于 Ship；审批文档明确批准规则不直接读取 CI 结果。",
                    },
                    {
                        "id": "E2-c2",
                        "text": "Tahir Nazir (2026-11-24) 在 Windows 11 / Claude Code 2.1.330 本地 /ship 三次尝试：两次 PATH 阻挡，一次局部成功但持续 watch 被拒。",
                        "evidenceTag": "independent_user",
                        "sourceUrl": "https://www.its-tahir.com/blog/claude-code-ship",
                        "scopeNote": "未测试组织级代理，测试仓库未公开；不增加周内事件计数，作为 E2 追查材料。",
                    },
                    {
                        "id": "E2-c3",
                        "text": "Imbue (2026-04-29) 案例显示正确审查意见要求补测试，修复代理却改坏计算逻辑；总体均值无统计显著变化。",
                        "evidenceTag": "prior_counterexample",
                        "sourceUrl": "https://imbue.com/blog/2026-04-29-how-ai-code-review-can-make-correct-code-worse",
                        "scopeNote": "针对特定 reviewer/fixer 管线，非本周 Ship beta 直接评测，但值得纳入验收。",
                    },
                ],
            },
            {
                "id": "E3",
                "title": "Working with AI",
                "category": "企业访谈研究",
                "eventDate": "2026-11-23",
                "publishedDate": "2026-11-23",
                "verifiedDate": "2026-12-02",
                "dateDivergenceNote": "66 次访谈发生在报告发布前，不把此前访谈误记为本周发生；样本为 58 家供应商客户，非随机代表性抽样。",
                "versionScope": "新报告发布；不把此前访谈误记为本周发生",
                "inheritsPriorVersionMetrics": False,
                "summary": (
                    "基于 58 家 Anthropic 企业客户的 66 次访谈：受访者强调产出增加、工作加速与新服务，同时代码审查、协调与决策成为新瓶颈。"
                ),
                "primaryUrl": "https://www.anthropic.com/research/working-with-ai",
                "mergedSourceUrls": ["https://www.anthropic.com/research/working-with-ai"],
                "independentEvidenceCount": 1,
                "claims": [
                    {
                        "id": "E3-c1",
                        "text": "受访企业认为产出提升后瓶颈转移至审查、协调与决策；不可外推为全行业生产率或就业统计。",
                        "evidenceTag": "vendor_claim",
                        "sourceUrl": "https://www.anthropic.com/research/working-with-ai",
                        "scopeNote": "质性研究，供应商客户样本。",
                    }
                ],
            },
            {
                "id": "E4",
                "title": "Claude 的 MCP 集成更新",
                "category": "服务端工作流",
                "eventDate": "2026-11-24",
                "publishedDate": "2026-11-24",
                "verifiedDate": "2026-12-02",
                "dateDivergenceNote": "仅确认 Claude 对上述能力的集成状态，不是协议本周首次发明；File Uploads 仍为即将推出、不算交付。",
                "versionScope": "Skills over MCP 公开 beta、Tasks / Elicitation GA；未推出项不算交付",
                "inheritsPriorVersionMetrics": False,
                "summary": "面向服务端工作流的 MCP 能力在 Claude 中进入公开 beta / GA，不代表所有 MCP 客户端同时支持。",
                "primaryUrl": "https://claude.com/resources/articles/skills-over-mcp-tasks-and-more",
                "mergedSourceUrls": ["https://claude.com/resources/articles/skills-over-mcp-tasks-and-more"],
                "independentEvidenceCount": 1,
                "claims": [
                    {
                        "id": "E4-c1",
                        "text": "Skills over MCP 公开 beta，Tasks 与 Elicitation GA；File Uploads 尚未交付。",
                        "evidenceTag": "vendor_claim",
                        "sourceUrl": "https://claude.com/resources/articles/skills-over-mcp-tasks-and-more",
                        "scopeNote": "仅限 Claude 集成状态。",
                    }
                ],
            },
            {
                "id": "E5",
                "title": "Artifacts Install as app",
                "category": "桌面运行与权限边界",
                "eventDate": "2026-11-24",
                "publishedDate": "2026-11-24",
                "verifiedDate": "2026-12-02",
                "dateDivergenceNote": "Mac/Windows 滚动 beta，不保证所有账号同日获得。",
                "versionScope": "开始滚动 beta，授权绑定应用版本但外部网站内容可自行变化",
                "inheritsPriorVersionMetrics": False,
                "summary": "小工具开始取得通知、系统功能乃至文件操作权限；独立安装形态不能替代对外部依赖和权限的审查。",
                "primaryUrl": "https://claude.com/resources/articles/install-as-app",
                "mergedSourceUrls": ["https://claude.com/resources/articles/install-as-app"],
                "independentEvidenceCount": 1,
                "claims": [
                    {
                        "id": "E5-c1",
                        "text": "授权绑定应用版本并在更新后重询，但外部网站提供的部分可自行变化。",
                        "evidenceTag": "vendor_claim",
                        "sourceUrl": "https://claude.com/resources/articles/install-as-app",
                        "scopeNote": "需持续审查权限边界。",
                    }
                ],
            },
            {
                "id": "E6",
                "title": "DragonCam 集成与影像",
                "category": "域外观察 · 行星探测",
                "eventDate": "2026-11-01/2026-11-15",
                "photoCapturedDate": "2026-11-09",
                "publishedDate": "2026-11-24",
                "verifiedDate": "2026-12-02",
                "dateDivergenceNote": (
                    "旧事新证据：DragonCam 七台科学相机安装发生于 2026-11 上旬至中旬，"
                    "洁净室拼接图拍摄于 2026-11-09，任务团队于 2026-11-24 公开公告，"
                    "2026-12-02 完成复核；NASA 与 APL 报道合并为单一事件，非土卫六观测结果（2028 发射/2034 到达仍属计划）。"
                ),
                "versionScope": "旧事新证据：安装在上旬至中旬，图像拍于 11-09，本周 11-24 公布",
                "inheritsPriorVersionMetrics": False,
                "summary": "任务团队公布 DragonCam 七台科学相机完成安装、测试与集成，并发布 11 月 9 日拍摄的洁净室拼接图。",
                "primaryUrl": "https://www.jhuapl.edu/news/news-releases/261124-dragonfly-cameras",
                "mergedSourceUrls": [
                    "https://www.jhuapl.edu/news/news-releases/261124-dragonfly-cameras",
                ],
                "mergedSourceNotes": ["NASA 与 JHU APL 对 DragonCam 的同期报道合并计为同一事件（E6），不重复增加独立证据数。"],
                "independentEvidenceCount": 1,
                "claims": [
                    {
                        "id": "E6-c1",
                        "text": "七台科学相机已完成地面载荷安装、测试和集成，展示 11 月 9 日洁净室拼接图；尚未取得土卫六观测结果。",
                        "evidenceTag": "vendor_claim",
                        "sourceUrl": "https://www.jhuapl.edu/news/news-releases/261124-dragonfly-cameras",
                        "scopeNote": "任务团队一手公告；2028 发射与 2034 到达属计划。",
                    }
                ],
            },
        ],
        "deduplicationRules": [
            "NASA 与 JHU APL 对 DragonCam 的报道合并为一个事件（E6），媒体转述、客户引言和供应商多页面不增加独立证据数量。",
            "Tahir Nazir 独立使用者记录与 Imbue 旧研究归为 E2 的追查与反例材料，不增加周内事件数。",
            "HLS 虽在本周传播但原始博客标注 2026-11-20，不冒充本周首发；GLM-5.4 首发正文未读通，不纳入已核实正文。",
        ],
        "deepInvestigation": {
            "id": "inv-issue-01-auto-fix-approve",
            "title": "自动修复与自动批准，应该一起放权吗？",
            "question": "审查后的修改与批准接入自动链条，究竟缩短了总交付时间，还是让回归更难被发现？",
            "linkedEventId": "E2",
            "verdict": "先把审查、修改、批准的证据分开，不依据吞吐量宣传同时放开全部权限。",
            "verdictBoundary": (
                "审批文档（2026-12-02 核查）特别指出：批准规则不直接读取 CI 结果，CI 应作为独立必需检查；"
                "某些政策与分支设置组合会允许无人复核的合并。"
            ),
            "whatWouldChangeVerdict": (
                "固定产品版本、公开补丁和测试条件的端到端回放：同时报告漏检、错误修复、错误批准、人工返工时间与总成本，而不只报告审查数量。"
            ),
            "evidenceItems": [
                {
                    "id": "ev-vendor",
                    "roleLabel": "发布方证据",
                    "evidenceTag": "vendor_claim",
                    "sourceTitle": "Anthropic Claude Ship 发布稿 & 产品职责说明",
                    "sourceUrl": "https://claude.com/resources/articles/introducing-claude-ship",
                    "secondaryUrl": "https://code.claude.com/docs/en/claude-ship",
                    "summary": "报告内部团队 6–9 月合并 PR 数量增加、回退占比下降，但说明 AI 审查仅是更广流程一层；PR Steward 负责修改而非批准/合并，审批文档明确不直接读取 CI 结果。",
                    "limitation": "非随机对照，不可把同期变化全部归因于 Ship。",
                },
                {
                    "id": "ev-user",
                    "roleLabel": "独立使用者记录",
                    "evidenceTag": "independent_user",
                    "sourceTitle": "Tahir Nazir (2026-11-24) 本地 /ship 实测记录",
                    "sourceUrl": "https://www.its-tahir.com/blog/claude-code-ship",
                    "secondaryUrl": None,
                    "summary": "在 Windows 11、Claude Code 2.1.330 上三次本地 /ship 尝试：两次受 PATH 检查阻挡；一次完成提交/PR/审查，但持续 watch 被平台限制拒绝。明确未测试组织级代理。",
                    "limitation": "测试仓库未公开限制第三方复核；提醒区分「命令出现」「局部成功」与「完整流程可用」。",
                },
                {
                    "id": "ev-counterexample",
                    "roleLabel": "已有研究反例",
                    "evidenceTag": "prior_counterexample",
                    "sourceTitle": "Imbue (2026-04-29) How AI code review can make correct code worse",
                    "sourceUrl": "https://imbue.com/blog/2026-04-29-how-ai-code-review-can-make-correct-code-worse",
                    "secondaryUrl": None,
                    "summary": "展示正确审查意见要求补测试，修复代理却额外修改计算逻辑把原本通过的补丁改坏；总体均值无统计显著变化，既有改善也有回归。",
                    "limitation": "针对特定 reviewer/fixer 管线，不是本周 Ship beta 的直接评测，但「正确审查也可能诱发错误修复」值得纳入验收。",
                },
                {
                    "id": "ev-gap",
                    "roleLabel": "缺失证据",
                    "evidenceTag": "unverified",
                    "sourceTitle": "组织级 Claude Ship 公开端到端对照评测",
                    "sourceUrl": "https://code.claude.com/docs/en/approvals",
                    "secondaryUrl": None,
                    "summary": "本轮未找到可复核的组织级 Claude Ship 固定版本端到端对照，本地 /ship 记录不能补上这个缺口。",
                    "limitation": "待外部公开基准或经批准后的受控观察模式对照。",
                },
            ],
            "proposedExperiment": {
                "title": "5 个公开历史 PR 观察模式对照",
                "status": "not_executed",
                "statusLabel": "未执行",
                "executed": False,
                "note": "本期未执行该尝试，未连接仓库或启动模型任务；需另行批准后方可运行。",
                "prCategories": [
                    "已正确补丁",
                    "真实缺陷",
                    "权限变更",
                    "CI 变更",
                    "政策文件变更",
                ],
            },
        },
        "coverageGaps": [
            {
                "id": "gap-1",
                "title": "样本明显偏向 Anthropic 工作流与 Strands 决策模型",
                "detail": "不是 AI/CS 全景或模型排名；中文生态、数据库、分布式系统和安全更新覆盖不足。",
                "url": None,
            },
            {
                "id": "gap-2",
                "title": "GLM-5.4 未读通首发正文；HLS 原日期为 11 月 20 日",
                "detail": "未把转述中的 GLM-5.4 架构与成绩纳入已核实正文；HLS 虽在本周传播但原始博客标注 2026-11-20，不冒充本周首发。",
                "url": "https://syfi.cs.washington.edu/blog/2026-11-20-introducing-hls/",
            },
            {
                "id": "gap-3",
                "title": "缺少组织级 Claude Ship 独立对照与 Strands v2 复现",
                "detail": "本地 /ship 记录不能补上组织级自动审批评测缺口；Strands v2 性能主张也未在本期独立复现。",
                "url": None,
            },
            {
                "id": "gap-4",
                "title": "动态文档与历史日期稿边界分离",
                "detail": "动态文档可能在发布后修改；日期稿、产品版本和 12 月 2 日读到的文档状态已分开，未将现状倒推为历史可用状态。",
                "url": None,
            },
            {
                "id": "gap-5",
                "title": "域外覆盖与机会缺口",
                "detail": "域外仅覆盖一条行星探测进展（DragonCam）；未核实招聘或资助，因此没有列为机会。",
                "url": None,
            },
        ],
    }


def list_issue_briefs(issue_path: Path | None = None) -> list[dict[str, Any]]:
    """Return available Observatory Issue Briefs (currently fixed baseline Issue 1)."""
    brief = _issue_01_brief(issue_path)
    return [brief]


def get_issue_brief(issue_id: str, issue_path: Path | None = None) -> dict[str, Any] | None:
    for brief in list_issue_briefs(issue_path):
        if brief["id"] == issue_id:
            return brief
    return None


def _guess_name_from_url(url: str) -> tuple[str, Literal["person", "organization"]]:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    path_parts = [p for p in parts.path.split("/") if p]
    if "github.com" in host and path_parts:
        return path_parts[0], "person"
    if host in {"x.com", "twitter.com"} and path_parts:
        return f"@{path_parts[0]}", "person"
    if "scholar.google.com" in host:
        return "Google Scholar Researcher (待核对姓名)", "person"
    if host.endswith(".github.io"):
        return host.removesuffix(".github.io"), "person"
    base = host.removeprefix("www.").split(".")[0] if host else "Untitled Source"
    label = base.replace("-", " ").replace("_", " ").title()
    return label, "organization"


def build_observatory_draft(
    raw_input: str,
    *,
    kind: Literal["auto", "person", "organization"] = "auto",
    notes: str = "",
    existing_profiles: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build an offline, deterministic Observatory dossier draft pending human review.

    Never writes to DB, never calls external networks/LLMs, and never marks candidate
    channels as auto-subscribed or rss_verified.
    """
    text = raw_input.strip()
    if not text:
        raise ValueError("请输入人名、机构名或公开 URL。")

    profiles = existing_profiles or []
    is_url = bool(re.match(r"^https?://", text, re.IGNORECASE))
    input_url = text if is_url else None

    if is_url:
        inferred_name, inferred_kind = _guess_name_from_url(text)
    else:
        inferred_name = text
        org_hints = ("lab", "labs", "ai", "institute", "university", "seminar", "research", "group", "openai", "anthropic", "google", "meta", "nvidia", "实验室", "研究院", "研讨班")
        inferred_kind = "organization" if any(h in text.casefold() for h in org_hints) else "person"

    resolved_kind: Literal["person", "organization"] = inferred_kind if kind == "auto" else kind

    # Search existing profiles for matches & homonym alerts
    search_res = search_observatory_profiles(text if not is_url else (urlsplit(text).hostname or text), profiles)
    existing_matches = [
        {
            "profileId": m["id"],
            "name": m["name"],
            "kind": m["kind"],
            "disambiguation": (m.get("dossier") or {}).get("disambiguation"),
            "checkedOn": m.get("checkedOn"),
        }
        for m in search_res["matches"][:6]
    ]

    # Direct URL match check
    if input_url:
        norm_in = normalize_channel_entry_url(input_url)
        for p in profiles:
            if any(normalize_channel_entry_url(ch.get("url", "")) == norm_in for ch in (p.get("channels") or [])):
                if not any(em["profileId"] == p["id"] for em in existing_matches):
                    existing_matches.insert(0, {
                        "profileId": p["id"],
                        "name": p["name"],
                        "kind": p["kind"],
                        "disambiguation": (p.get("dossier") or {}).get("disambiguation"),
                        "checkedOn": p.get("checkedOn"),
                    })

    identity_checks: list[dict[str, str]] = []
    if search_res["homonymWarning"]:
        for grp in search_res["homonymGroups"]:
            identity_checks.append({
                "severity": "warning",
                "code": "homonym_detected",
                "message": f"同名消歧提醒：{grp['reason']} 请确认目标人物的 Scholar ID、个人主页或 CV 与论文署名后再建档。",
            })
    if existing_matches:
        names = "、".join(m["name"] for m in existing_matches[:4])
        identity_checks.append({
            "severity": "info",
            "code": "existing_match",
            "message": f"Library 中已有相关记录：{names}。如属同一对象请直接打开原档案补充，不要重复新建。",
        })
    if is_url and input_url:
        host = (urlsplit(input_url).hostname or "").lower()
        if "scholar.google.com" in host:
            identity_checks.append({
                "severity": "warning",
                "code": "scholar_rate_limit",
                "message": "Google Scholar 自动抓取易受限流（429），保存时标记为 rate_limited，且不要填入推测引用数。",
            })
        elif host in {"x.com", "twitter.com"}:
            identity_checks.append({
                "severity": "warning",
                "code": "social_not_sole_source",
                "message": "社交账号仅作线索发现（manual_only），请同时补充个人主页、论文页或官方博客。",
            })
        else:
            identity_checks.append({
                "severity": "info",
                "code": "verify_ownership",
                "message": "请人工核实该 URL 归属、当前所属机构及核查日期后再确认入库。",
            })
    else:
        identity_checks.append({
            "severity": "info",
            "code": "add_primary_identity",
            "message": "建议至少补充 1 个一手身份入口（个人主页 / CV / 机构页 / GitHub）并记录核查日期，避免仅凭姓名建档。",
        })

    candidate_channels: list[dict[str, Any]] = []
    if input_url:
        host = (urlsplit(input_url).hostname or "").lower()
        ch_kind: Literal["website", "blog", "x", "scholar", "github", "rss", "other"] = "website"
        if "github.com" in host:
            ch_kind = "github"
        elif host in {"x.com", "twitter.com"}:
            ch_kind = "x"
        elif "scholar.google.com" in host:
            ch_kind = "scholar"
        elif input_url.casefold().endswith((".xml", ".rss", "/feed", "/feed/")):
            ch_kind = "rss"
        elif "/blog" in input_url.casefold():
            ch_kind = "blog"
        axes = infer_channel_axes(ch_kind, input_url, verified_identity=False, rss_verified=False)
        candidate_channels.append({
            "id": f"draft_ch_{uuid4().hex[:8]}",
            "kind": ch_kind,
            "url": input_url,
            "sourceRole": axes["sourceRole"],
            "sourceRoleLabel": axes["sourceRoleLabel"],
            "captureStatus": axes["captureStatus"],
            "verificationStatus": axes["verificationStatus"],
            "note": axes["note"] or "来自建档输入，待人工核验身份归属；未自动订阅。",
            "selected": False,  # Never silently subscribe unreviewed channels!
        })

    reading_order_draft = (
        [
            {
                "id": "draft_step_1",
                "order": 1,
                "title": f"首读入口：{inferred_name}",
                "url": input_url,
                "why": "核读第一份原始材料（论文摘要、个人主页或技术博文），写清核心问题与适用边界。",
            }
        ]
        if input_url
        else [
            {
                "id": "draft_step_1",
                "order": 1,
                "title": f"核对 {inferred_name} 的一手代表作或主页",
                "url": None,
                "why": "补充明确原文链接后再开始按顺序阅读与记录进度。",
            }
        ]
    )

    return {
        "draftId": f"obs_draft_{uuid4().hex[:12]}",
        "status": "pending_review",
        "modelUsed": False,
        "creationMode": "deterministic_offline_template",
        "input": text,
        "suggestedName": inferred_name,
        "suggestedKind": resolved_kind,
        "disambiguationHint": (
            "检测到同名人物，请务必在名称或消歧说明中区分领域、主页或 Scholar ID。"
            if search_res["homonymWarning"]
            else ""
        ),
        "whyDraft": notes.strip() or f"待审 Observatory 关注对象：{inferred_name}（尚未核验自动采集）。",
        "researchThreadDraft": notes.strip() or "写明值得长期跟踪的核心研究问题，而非简单概括头衔。",
        "identityChecks": identity_checks,
        "homonymWarning": search_res["homonymWarning"],
        "existingMatches": existing_matches,
        "candidateChannels": candidate_channels,
        "readingOrderDraft": reading_order_draft,
        "openQuestionsDraft": [
            "该对象最近 12 个月最具代表性的一手材料与可核验边界是什么？",
            "除单一社媒外，有哪些可回点核验的论文页、代码仓库或机构作者页？",
        ],
    }
