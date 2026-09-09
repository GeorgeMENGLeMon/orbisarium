from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from typing import Any

from getinfo.collectors.common import trim_text


def _digest(*parts: object, size: int = 12) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


LAB_PATTERNS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("openai", "OpenAI", (r"\bopenai\b", r"\bchatgpt\b", r"\bcodex\b", r"\bsora\b")),
    ("anthropic", "Anthropic", (r"\banthropic\b", r"\bclaude\b", r"\bclaude code\b")),
    ("google_deepmind", "Google DeepMind", (r"\bdeepmind\b", r"\bgemini\b", r"\bgoogle ai\b", r"\bgoogle research\b")),
    ("meta_ai", "Meta AI", (r"\bmeta ai\b", r"\bfair\b", r"\bllama\b")),
    ("microsoft", "Microsoft / MSR", (r"\bmicrosoft\b", r"\bmsra\b", r"\bmicrosoft research\b", r"\bsemantic kernel\b", r"\bautogen\b")),
    ("nvidia", "NVIDIA", (r"\bnvidia\b", r"\bcuda\b", r"\bblackwell\b", r"\bdgx\b")),
    ("xai", "xAI", (r"\bxai\b", r"\bgrok\b")),
    ("mistral", "Mistral AI", (r"\bmistral\b",)),
    ("huggingface", "Hugging Face", (r"\bhugging face\b", r"\bhuggingface\b")),
    ("mit", "MIT / CSAIL", (r"\bmit\b", r"\bcsail\b")),
    ("cmu", "CMU", (r"\bcmu\b", r"\bcarnegie mellon\b")),
    ("stanford", "Stanford", (r"\bstanford\b", r"\bfei-fei li\b", r"\bworld labs\b")),
    ("berkeley", "Berkeley", (r"\bberkeley\b", r"\buc berkeley\b")),
)


MOVEMENT_PATTERNS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "agent_runtime",
        "Agent runtime and long-running coding/research workflows",
        (
            "agent",
            "codex",
            "claude code",
            "tool use",
            "computer use",
            "browser use",
            "automation",
            "workflow",
            "harness",
            "skill",
            "mcp",
        ),
    ),
    (
        "context_engineering",
        "Context engineering, memory, trace, and artifact grounding",
        ("context", "memory", "trace", "artifact", "retrieval", "rag", "document chunk", "grounding", "prompt"),
    ),
    (
        "world_models_spatial_intelligence",
        "World models, spatial intelligence, and interactive simulation",
        ("world model", "spatial", "3d", "robotics", "simulation", "video model", "environment", "embodied"),
    ),
    (
        "formal_reasoning_ai_for_science",
        "Formal reasoning and AI-for-science discovery loops",
        ("proof", "formal", "math", "lean", "theorem", "science", "discovery", "biology", "chemistry", "materials"),
    ),
    (
        "inference_infrastructure",
        "Inference infrastructure, serving cost, and compute bottlenecks",
        ("inference", "serving", "latency", "throughput", "gpu", "tpu", "datacenter", "data center", "kernel", "memory"),
    ),
    (
        "developer_platform",
        "Developer platform surfaces and API/productization pressure",
        ("api", "sdk", "developer", "docs", "release notes", "changelog", "github issue", "bug", "integration"),
    ),
    (
        "safety_eval_observability",
        "Safety, evals, observability, and reliability",
        ("safety", "eval", "benchmark", "observability", "audit", "jailbreak", "alignment", "reliability"),
    ),
)


RESOURCE_PATTERNS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "compute_capex",
        "Compute capex / datacenter buildout",
        ("capex", "datacenter", "data center", "gpu", "tpu", "cluster", "compute", "power", "blackwell", "h100", "b200"),
    ),
    (
        "hiring_research",
        "Hiring / research-team expansion",
        ("hiring", "job", "career", "role", "research scientist", "internship", "招聘", "实习", "职位"),
    ),
    (
        "product_integration",
        "Product/API integration resources",
        ("api", "sdk", "enterprise", "azure", "aws", "cloud", "workspace", "developer platform", "plugin"),
    ),
    (
        "financial_pressure",
        "Financial pressure / margin / shareholder constraint",
        ("earnings", "margin", "guidance", "shareholder", "buyback", "layoff", "section 174", "tax", "rates"),
    ),
)


PAIN_PATTERNS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "context_memory_fragility",
        "Context and memory fragility",
        ("context lost", "context window", "memory", "forgot", "missing context", "上下文", "记忆"),
    ),
    (
        "tool_permission_friction",
        "Tool permissions and environment friction",
        ("permission", "auth", "login", "captcha", "credential", "cookie", "tool failed", "权限", "登录态"),
    ),
    (
        "agent_reliability_traceability",
        "Agent reliability, traceability, and recovery",
        ("trace", "resume", "retry", "failed run", "hang", "unstable", "reliability", "恢复", "失败"),
    ),
    (
        "api_sdk_breakage",
        "API/SDK breakage and integration pain",
        ("api error", "sdk", "breaking change", "rate limit", "quota", "timeout", "bug", "issue"),
    ),
    (
        "evaluation_blind_spot",
        "Evaluation and benchmark blind spots",
        ("eval", "benchmark", "metric", "regression", "test gap", "quality", "评测"),
    ),
)


OFFICIAL_SOURCE_TYPES = {
    "official_blog",
    "official_docs",
    "official_news",
    "research_page",
    "developer_platform",
    "changelog",
    "release_notes",
}


def _text_blob(item: dict[str, Any]) -> str:
    fields = (
        item.get("title"),
        item.get("summary"),
        item.get("source_name"),
        item.get("source_type"),
        item.get("source_platform"),
        item.get("url"),
        item.get("source_url"),
        item.get("chunk_text"),
        item.get("text"),
        item.get("excerpt"),
    )
    quote = item.get("quote")
    if isinstance(quote, dict):
        fields = (*fields, quote.get("text"), quote.get("title"))
    return " ".join(str(value or "") for value in fields).lower()


def _match_patterns(text: str, patterns: tuple[str, ...]) -> bool:
    return any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in patterns)


def _match_terms(text: str, terms: tuple[str, ...]) -> bool:
    return any(term.lower() in text for term in terms)


def _evidence_id(item: dict[str, Any], fallback: str) -> str:
    for key in ("normalized_event_id", "chunk_id", "document_id", "id"):
        value = str(item.get(key) or "").strip()
        if value:
            return value
    return fallback


def _source_url(item: dict[str, Any]) -> str:
    return str(item.get("url") or item.get("source_url") or "").strip()


def _source_type(item: dict[str, Any]) -> str:
    return str(item.get("source_type") or item.get("extraction_method") or "source_document").strip() or "unknown"


def _title(item: dict[str, Any]) -> str:
    return trim_text(str(item.get("title") or item.get("summary") or item.get("source_name") or "Untitled evidence"), 160)


def _context_evidence(context: dict[str, Any]) -> list[dict[str, Any]]:
    evidence: list[dict[str, Any]] = []
    for index, signal in enumerate(context.get("signals", [])):
        if isinstance(signal, dict):
            item = dict(signal)
            item["_evidence_kind"] = "signal"
            item["_fallback_id"] = f"signal_{index}"
            evidence.append(item)
    for index, row in enumerate(context.get("source_documents", [])):
        if isinstance(row, dict):
            item = dict(row)
            item["_evidence_kind"] = "source_document_chunk"
            item["_fallback_id"] = f"chunk_{index}"
            evidence.append(item)
    for index, publication in enumerate(context.get("publications", [])):
        if isinstance(publication, dict):
            item = dict(publication)
            item["_evidence_kind"] = "publication"
            item["_fallback_id"] = f"publication_{index}"
            evidence.append(item)
    return evidence


def _confidence(evidence_count: int, source_type_count: int = 1, lab_count: int = 1) -> str:
    if evidence_count >= 5 and source_type_count >= 2 and lab_count >= 2:
        return "high"
    if evidence_count >= 2 and (source_type_count >= 2 or lab_count >= 2):
        return "medium"
    return "low"


def _lab_records(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    labs: dict[str, dict[str, Any]] = {}
    for item in evidence:
        text = _text_blob(item)
        evidence_id = _evidence_id(item, str(item.get("_fallback_id") or "evidence"))
        for lab_id, name, patterns in LAB_PATTERNS:
            if not _match_patterns(text, patterns):
                continue
            record = labs.setdefault(
                lab_id,
                {
                    "lab_id": lab_id,
                    "name": name,
                    "evidence_count": 0,
                    "evidence_ids": [],
                    "source_types": set(),
                    "source_urls": [],
                    "official_evidence_count": 0,
                },
            )
            record["evidence_count"] += 1
            if evidence_id not in record["evidence_ids"]:
                record["evidence_ids"].append(evidence_id)
            source_type = _source_type(item)
            record["source_types"].add(source_type)
            url = _source_url(item)
            if url and url not in record["source_urls"]:
                record["source_urls"].append(url)
            if source_type in OFFICIAL_SOURCE_TYPES:
                record["official_evidence_count"] += 1
    output: list[dict[str, Any]] = []
    for record in sorted(labs.values(), key=lambda row: (-int(row["evidence_count"]), str(row["name"]))):
        source_types = sorted(str(item) for item in record["source_types"])
        output.append(
            {
                "lab_id": record["lab_id"],
                "name": record["name"],
                "evidence_count": record["evidence_count"],
                "official_evidence_count": record["official_evidence_count"],
                "source_types": source_types,
                "source_urls": record["source_urls"][:6],
                "evidence_ids": record["evidence_ids"][:12],
                "confidence": _confidence(record["evidence_count"], len(source_types), 1),
            }
        )
    return output


def _movement_vectors(evidence: list[dict[str, Any]], labs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    lab_by_id = {str(lab["lab_id"]): lab for lab in labs}
    vectors: list[dict[str, Any]] = []
    for vector_id, label, terms in MOVEMENT_PATTERNS:
        matched_items: list[dict[str, Any]] = []
        matched_labs: set[str] = set()
        source_types: set[str] = set()
        urls: list[str] = []
        for item in evidence:
            text = _text_blob(item)
            if not _match_terms(text, terms):
                continue
            matched_items.append(item)
            source_types.add(_source_type(item))
            url = _source_url(item)
            if url and url not in urls:
                urls.append(url)
            for lab_id, _, patterns in LAB_PATTERNS:
                if _match_patterns(text, patterns):
                    matched_labs.add(lab_id)
        if not matched_items:
            continue
        evidence_ids = [_evidence_id(item, str(item.get("_fallback_id") or "")) for item in matched_items]
        lab_names = [lab_by_id.get(lab_id, {"name": lab_id})["name"] for lab_id in sorted(matched_labs)]
        vectors.append(
            {
                "vector_id": vector_id,
                "label": label,
                "labs": lab_names,
                "lab_ids": sorted(matched_labs),
                "evidence_count": len(matched_items),
                "evidence_ids": evidence_ids[:12],
                "source_types": sorted(source_types),
                "source_urls": urls[:6],
                "confidence": _confidence(len(matched_items), len(source_types), len(matched_labs) or 1),
                "interpretation": trim_text(
                    f"{label} appears across {len(matched_items)} evidence items"
                    + (f" involving {', '.join(lab_names[:4])}." if lab_names else "."),
                    240,
                ),
            }
        )
    return sorted(vectors, key=lambda row: (-int(row["evidence_count"]), row["vector_id"]))


def _resource_signal(evidence: list[dict[str, Any]]) -> dict[str, Any]:
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in evidence:
        text = _text_blob(item)
        for bucket_id, _, terms in RESOURCE_PATTERNS:
            if _match_terms(text, terms):
                buckets[bucket_id].append(item)
    sections: dict[str, list[dict[str, Any]]] = {}
    for bucket_id, label, _ in RESOURCE_PATTERNS:
        rows = []
        for item in buckets.get(bucket_id, [])[:8]:
            rows.append(
                {
                    "evidence_id": _evidence_id(item, str(item.get("_fallback_id") or "")),
                    "title": _title(item),
                    "source_url": _source_url(item),
                    "source_type": _source_type(item),
                }
            )
        sections[bucket_id] = rows
    total = sum(len(items) for items in buckets.values())
    strongest = max(buckets.items(), key=lambda pair: len(pair[1]))[0] if buckets else ""
    summary = (
        "No concrete resource-allocation signal is visible yet; keep this topic at strategy-watch level."
        if not total
        else f"Detected {total} resource-allocation clues; strongest bucket is {strongest}."
    )
    source_types = sorted({_source_type(item) for items in buckets.values() for item in items})
    return {
        "summary": summary,
        "strongest_bucket": strongest,
        "compute_capex_signals": sections.get("compute_capex", []),
        "hiring_signals": sections.get("hiring_research", []),
        "product_integration_signals": sections.get("product_integration", []),
        "financial_pressure_signals": sections.get("financial_pressure", []),
        "evidence_count": total,
        "confidence": _confidence(total, len(source_types), 1),
        "next_backfill": [
            "Check earnings calls, investor presentations, job postings, and cloud/datacenter announcements.",
            "Cross-check whether product/release signals correspond to hiring, capex, API usage, or research-paper repetition.",
        ],
    }


def _developer_pain_points(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    points: list[dict[str, Any]] = []
    for pain_id, label, terms in PAIN_PATTERNS:
        matched: list[dict[str, Any]] = []
        source_types: set[str] = set()
        urls: list[str] = []
        for item in evidence:
            text = _text_blob(item)
            if not _match_terms(text, terms):
                continue
            matched.append(item)
            source_types.add(_source_type(item))
            url = _source_url(item)
            if url and url not in urls:
                urls.append(url)
        if not matched:
            continue
        severity = "high" if len(matched) >= 4 or any(st in {"github_issue", "community_forum"} for st in source_types) else "medium"
        points.append(
            {
                "pain_point_id": pain_id,
                "label": label,
                "severity": severity,
                "evidence_count": len(matched),
                "evidence_ids": [_evidence_id(item, str(item.get("_fallback_id") or "")) for item in matched[:12]],
                "source_types": sorted(source_types),
                "source_urls": urls[:6],
                "research_value": (
                    "Use this as a product/research bottleneck: if multiple labs expose the same pain, it may indicate "
                    "a new infra, eval, or agent-runtime opportunity."
                ),
                "recommended_backfill_task": {
                    "task_type": "developer_pain_backfill",
                    "query": f"{label} AI agents developer bug GitHub issue forum workaround",
                    "rationale": "Find whether this is a local complaint or a repeated developer bottleneck across platforms.",
                },
            }
        )
    return sorted(points, key=lambda row: (-int(row["evidence_count"]), row["pain_point_id"]))


def build_corporate_lab_strategy(
    context: dict[str, Any],
    *,
    topic: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Derive lab strategy, cross-lab movement, resource, and developer-pain objects.

    The builder is intentionally deterministic. It converts collector/daily-heavy
    evidence into agent-readable objects that can later be refined by AI lanes.
    """

    topic = topic or {}
    topic_id = str(topic.get("id") or context.get("topic_id") or "")
    topic_title = str(topic.get("title") or context.get("topic_title") or topic_id or "Untitled topic")
    evidence = _context_evidence(context)
    labs = _lab_records(evidence)
    movement_vectors = _movement_vectors(evidence, labs)
    resource_signal = _resource_signal(evidence)
    pain_points = _developer_pain_points(evidence)
    primary_vectors = movement_vectors[:5]
    source_types = sorted({_source_type(item) for item in evidence})
    evidence_ids = [_evidence_id(item, str(item.get("_fallback_id") or "")) for item in evidence[:24]]
    top_labs = [lab["name"] for lab in labs[:5]]
    lab_strategy_card = {
        "card_id": f"lab_strategy_{_digest(topic_id, topic_title)}",
        "topic_id": topic_id,
        "topic_title": topic_title,
        "summary": trim_text(
            (
                f"{topic_title} is a lab-strategy signal involving {', '.join(top_labs)}. "
                f"Primary movement vectors: {', '.join(vector['label'] for vector in primary_vectors[:3])}."
            )
            if labs or primary_vectors
            else f"{topic_title} has not yet produced a concrete lab-strategy signature; collect official, paper, developer, and resource evidence first.",
            520,
        ),
        "labs": labs[:8],
        "current_research_vectors": primary_vectors,
        "developer_pain_points": pain_points[:6],
        "resource_allocation_signal": resource_signal,
        "evidence_count": len(evidence),
        "source_types": source_types,
        "evidence_ids": evidence_ids,
        "confidence": _confidence(len(evidence), len(source_types), len(labs) or 1),
        "next_questions": [
            "Which official/product/research signals repeat across multiple labs rather than one isolated announcement?",
            "Do developer complaints, GitHub issues, docs updates, and release notes point to the same bottleneck?",
            "Are hiring, capex, infra, or financial disclosures confirming that the lab is allocating real resources here?",
        ],
    }
    cross_lab_movement_map = {
        "map_id": f"cross_lab_{_digest(topic_id, topic_title)}",
        "topic_id": topic_id,
        "summary": trim_text(
            (
                f"{len(movement_vectors)} movement vectors detected across {len(labs)} resolved labs. "
                "Use this map to distinguish one-off news from repeated frontier-lab allocation."
            )
            if movement_vectors
            else "No cross-lab movement vector has enough evidence yet.",
            360,
        ),
        "movement_vectors": movement_vectors,
        "lab_comparisons": [
            {
                "lab_id": lab["lab_id"],
                "name": lab["name"],
                "evidence_count": lab["evidence_count"],
                "official_evidence_count": lab["official_evidence_count"],
                "vectors": [
                    vector["vector_id"]
                    for vector in movement_vectors
                    if lab["lab_id"] in set(vector.get("lab_ids") or [])
                ],
            }
            for lab in labs[:10]
        ],
    }
    return {
        "lab_strategy_card": lab_strategy_card,
        "cross_lab_movement_map": cross_lab_movement_map,
        "resource_allocation_signal": resource_signal,
        "developer_pain_points": pain_points,
    }
