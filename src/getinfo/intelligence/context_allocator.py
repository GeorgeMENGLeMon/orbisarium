from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from getinfo.utils import secure_atomic_write_json


DEFAULT_CONTEXT_POLICY: dict[str, Any] = {
    "max_chars": 48_000,
    "max_chunks": 48,
    "max_omitted_chunks": 40,
    "max_evidence_ids_per_chunk": 8,
    "reserve_prior_phase_outputs": True,
    "max_reserved_derived_chunks": 12,
    "weights": {
        "task_relevance": 0.34,
        "evidence_trust": 0.18,
        "recency_or_lineage_need": 0.08,
        "graph_centrality": 0.08,
        "novelty": 0.08,
        "required_by_rubric": 0.18,
        "redundancy_penalty": 0.05,
        "privacy_risk_penalty": 0.06,
        "token_cost_penalty": 0.03,
    },
    "allowed_privacy_scopes": ["public", "private", "local_private", "personal"],
}


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join(json.dumps(part, ensure_ascii=False, sort_keys=True, default=str) for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:size]


def _terms(value: object) -> set[str]:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str) if not isinstance(value, str) else value
    return {part.lower() for part in re.findall(r"[A-Za-z][A-Za-z0-9_+-]{2,}", text)}


def _as_float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _merge_policy(policy: dict[str, Any] | None) -> dict[str, Any]:
    merged = {**DEFAULT_CONTEXT_POLICY, **(policy or {})}
    merged["weights"] = {
        **DEFAULT_CONTEXT_POLICY["weights"],
        **((policy or {}).get("weights") or {}),
    }
    return merged


def _chunk_id(raw: dict[str, Any], index: int) -> str:
    return str(raw.get("chunk_id") or raw.get("id") or f"chunk_{index}")


def _chunk_text(raw: dict[str, Any]) -> str:
    value = raw.get("text")
    if value is None:
        value = raw.get("chunk_text")
    return str(value or "")


def _normalize_chunk(
    raw: dict[str, Any],
    *,
    index: int,
    input_refs: list[str],
    max_evidence_ids: int,
) -> dict[str, Any]:
    chunk_id = _chunk_id(raw, index)
    evidence_ids = raw.get("evidence_ids")
    if not isinstance(evidence_ids, list) or not evidence_ids:
        evidence_ids = list(input_refs)
    all_evidence_ids = list(
        dict.fromkeys(str(item) for item in evidence_ids if str(item).strip())
    )
    bounded_evidence_ids = all_evidence_ids[:max_evidence_ids]
    normalized = {
        "chunk_id": chunk_id,
        "document_id": str(raw.get("document_id") or raw.get("source_document_id") or ""),
        "text": _chunk_text(raw),
        "source_url": raw.get("source_url") or raw.get("url"),
        "source_type": raw.get("source_type") or raw.get("type"),
        "privacy_scope": raw.get("privacy_scope") or raw.get("privacy_level") or "public",
        "trust_score": _as_float(raw.get("trust_score"), 0.5),
        "novelty": _as_float(raw.get("novelty"), 0.5),
        "graph_centrality": _as_float(raw.get("graph_centrality"), 0.0),
        "recency_score": _as_float(raw.get("recency_score"), 0.5),
        "evidence_ids": bounded_evidence_ids,
        "evidence_id_count": len(all_evidence_ids),
        "evidence_ids_truncated": len(all_evidence_ids) > len(bounded_evidence_ids),
        "char_count": len(_chunk_text(raw)),
        "candidate_index": index,
        "phase_id": raw.get("phase_id"),
        "worker_agent_id": raw.get("worker_agent_id"),
    }
    record_id = str(raw.get("record_id") or raw.get("normalized_event_id") or "").strip()
    if record_id:
        normalized["record_id"] = record_id
    return normalized


def _candidate_chunks(
    shared_context: dict[str, Any],
    *,
    input_refs: list[str],
    max_evidence_ids: int,
) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    candidates = [
        *(shared_context.get("document_chunks") or []),
        *(shared_context.get("derived_worker_outputs") or []),
    ]
    for index, raw in enumerate(candidates, start=1):
        if isinstance(raw, dict):
            normalized = _normalize_chunk(
                raw,
                index=index,
                input_refs=input_refs,
                max_evidence_ids=max_evidence_ids,
            )
            if normalized["text"].strip():
                chunks.append(normalized)
    return chunks


def _source_type_boost(chunk: dict[str, Any], task_terms: set[str]) -> float:
    source_type = str(chunk.get("source_type") or "").lower()
    if "paper" in task_terms or "lineage" in task_terms or "research" in task_terms:
        if source_type in {"paper", "publication", "arxiv", "openalex", "semantic_scholar"}:
            return 0.9
        if source_type in {"lab_blog", "official", "research_page"}:
            return 0.65
    if "market" in task_terms or "finance" in task_terms:
        return 0.8 if source_type in {"market", "finance"} else 0.0
    if "people" in task_terms or "graph" in task_terms:
        return 0.7 if source_type in {"profile", "people", "paper", "lab_blog"} else 0.0
    return 0.0


def _score_chunk(
    chunk: dict[str, Any],
    *,
    task_terms: set[str],
    required_refs: set[str],
    policy: dict[str, Any],
    seen_documents: set[str],
) -> dict[str, Any]:
    weights = policy["weights"]
    chunk_terms = _terms({"text": chunk["text"], "source_type": chunk.get("source_type")})
    overlap = len(task_terms & chunk_terms)
    task_relevance = min(1.0, overlap / max(4, min(12, len(task_terms) or 1)))
    task_relevance = max(task_relevance, _source_type_boost(chunk, task_terms))
    evidence_trust = max(0.0, min(1.0, _as_float(chunk.get("trust_score"), 0.5)))
    recency_or_lineage_need = max(_as_float(chunk.get("recency_score"), 0.5), _source_type_boost(chunk, task_terms) * 0.6)
    graph_centrality = max(0.0, min(1.0, _as_float(chunk.get("graph_centrality"), 0.0)))
    novelty = max(0.0, min(1.0, _as_float(chunk.get("novelty"), 0.5)))
    required_by_rubric = 1.0 if required_refs & set(chunk.get("evidence_ids") or []) else 0.0
    redundancy_penalty = 1.0 if chunk.get("document_id") and chunk["document_id"] in seen_documents else 0.0
    allowed_privacy = set(str(item) for item in policy.get("allowed_privacy_scopes") or [])
    privacy_scope = str(chunk.get("privacy_scope") or "public")
    privacy_risk_penalty = 0.0 if privacy_scope in allowed_privacy else 1.0
    token_cost_penalty = min(1.0, _as_float(chunk.get("char_count"), 0.0) / max(1.0, float(policy.get("max_chars") or 1)))
    score = (
        weights["task_relevance"] * task_relevance
        + weights["evidence_trust"] * evidence_trust
        + weights["recency_or_lineage_need"] * recency_or_lineage_need
        + weights["graph_centrality"] * graph_centrality
        + weights["novelty"] * novelty
        + weights["required_by_rubric"] * required_by_rubric
        - weights["redundancy_penalty"] * redundancy_penalty
        - weights["privacy_risk_penalty"] * privacy_risk_penalty
        - weights["token_cost_penalty"] * token_cost_penalty
    )
    return {
        "score": round(score, 6),
        "features": {
            "task_relevance": round(task_relevance, 4),
            "evidence_trust": round(evidence_trust, 4),
            "recency_or_lineage_need": round(recency_or_lineage_need, 4),
            "graph_centrality": round(graph_centrality, 4),
            "novelty": round(novelty, 4),
            "required_by_rubric": round(required_by_rubric, 4),
            "redundancy_penalty": round(redundancy_penalty, 4),
            "privacy_risk_penalty": round(privacy_risk_penalty, 4),
            "token_cost_penalty": round(token_cost_penalty, 4),
        },
    }


def allocate_context_pack(
    *,
    shared_context: dict[str, Any],
    task_packet: dict[str, Any],
    policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Allocate a bounded, task-specific context pack for one worker.

    This is intentionally deterministic. AI agents may judge the content later,
    but the runtime owns which evidence is made available to each worker.
    """

    effective_policy = _merge_policy(policy)
    input_refs = [str(item) for item in task_packet.get("input_refs") or [] if item]
    required_refs = set(input_refs)
    task_terms = _terms(
        {
            "agent_id": task_packet.get("worker_agent_id"),
            "objective": task_packet.get("objective"),
            "required_output_fields": task_packet.get("required_output_fields"),
            "success_criteria": task_packet.get("success_criteria"),
            "topic": shared_context.get("topic"),
            "rubric": shared_context.get("rubric"),
        }
    )
    max_evidence_ids = max(
        1,
        int(
            effective_policy.get("max_evidence_ids_per_chunk")
            or DEFAULT_CONTEXT_POLICY["max_evidence_ids_per_chunk"]
        ),
    )
    chunks = _candidate_chunks(
        shared_context,
        input_refs=input_refs,
        max_evidence_ids=max_evidence_ids,
    )
    scored: list[dict[str, Any]] = []
    seen_for_scoring: set[str] = set()
    for chunk in chunks:
        score_info = _score_chunk(
            chunk,
            task_terms=task_terms,
            required_refs=required_refs,
            policy=effective_policy,
            seen_documents=seen_for_scoring,
        )
        scored.append({**chunk, **score_info})
        if chunk.get("document_id"):
            seen_for_scoring.add(str(chunk["document_id"]))
    scored.sort(key=lambda item: (item["score"], item.get("trust_score", 0.0), -item.get("char_count", 0)), reverse=True)

    max_chars = int(effective_policy.get("max_chars") or DEFAULT_CONTEXT_POLICY["max_chars"])
    max_chunks = int(effective_policy.get("max_chunks") or DEFAULT_CONTEXT_POLICY["max_chunks"])
    included: list[dict[str, Any]] = []
    omitted: list[dict[str, Any]] = []
    used_chars = 0
    reserved_ids: set[str] = set()
    if effective_policy.get("reserve_prior_phase_outputs", True):
        derived = [item for item in scored if item.get("source_type") == "derived_analysis"]
        phase_order: list[str] = []
        by_phase: dict[str, list[dict[str, Any]]] = {}
        for item in sorted(derived, key=lambda value: int(value.get("candidate_index") or 0)):
            phase_id = str(item.get("phase_id") or "unphased")
            if phase_id not in by_phase:
                phase_order.append(phase_id)
                by_phase[phase_id] = []
            by_phase[phase_id].append(item)
        reserved: list[dict[str, Any]] = []
        if phase_order:
            # Preserve every output from the immediately preceding phase. For
            # older phases, preserve the newest representative so the worker
            # receives a cumulative blackboard instead of disconnected prompts.
            latest_phase = phase_order[-1]
            reserved.extend(by_phase[latest_phase])
            for phase_id in reversed(phase_order[:-1]):
                reserved.append(by_phase[phase_id][-1])
        reserved = reserved[: int(effective_policy.get("max_reserved_derived_chunks") or 0)]
        for item in reserved:
            would_fit = used_chars + int(item["char_count"]) <= max_chars
            if len(included) < max_chunks and (would_fit or not included):
                included.append(item)
                reserved_ids.add(str(item["chunk_id"]))
                used_chars += int(item["char_count"])

    for item in scored:
        if str(item["chunk_id"]) in reserved_ids:
            continue
        would_fit = used_chars + int(item["char_count"]) <= max_chars
        if len(included) < max_chunks and (would_fit or not included):
            included.append(item)
            used_chars += int(item["char_count"])
        else:
            omitted.append(item)
    max_omitted = int(effective_policy.get("max_omitted_chunks") or DEFAULT_CONTEXT_POLICY["max_omitted_chunks"])
    omitted = omitted[:max_omitted]
    included_evidence_ids = sorted(
        set(input_refs)
        | {
            str(evidence_id)
            for item in included
            for evidence_id in (item.get("evidence_ids") or [])
            if evidence_id
        }
    )
    context_pack_id = f"cp_{_digest(shared_context.get('context_id'), task_packet.get('task_id'), included_evidence_ids, [item['chunk_id'] for item in included])}"
    return {
        "context_pack_id": context_pack_id,
        "context_id": shared_context.get("context_id"),
        "task_id": task_packet.get("task_id"),
        "worker_agent_id": task_packet.get("worker_agent_id"),
        "budget": {
            "max_chars": max_chars,
            "max_chunks": max_chunks,
            "used_chars": used_chars,
            "included_chunk_count": len(included),
            "omitted_chunk_count": len(omitted),
            "reserved_derived_chunk_count": len(reserved_ids),
        },
        "topic": shared_context.get("topic") or {},
        "rubric": shared_context.get("rubric") or {},
        "non_goals": task_packet.get("non_goals") or shared_context.get("non_goals") or [],
        "scope_limits": task_packet.get("scope_limits") or shared_context.get("allowed_scope") or [],
        "included_evidence_ids": included_evidence_ids,
        "included_chunks": included,
        "omitted_chunks": [
            {
                "chunk_id": item["chunk_id"],
                "document_id": item.get("document_id"),
                "score": item.get("score"),
                "reason": "budget_or_rank",
            }
            for item in omitted
        ],
        "allocation_policy": {
            key: value for key, value in effective_policy.items() if key != "weights"
        },
    }


def write_context_pack(artifact_dir: Path, context_pack: dict[str, Any]) -> Path:
    path = artifact_dir / "agent-context-packs" / f"{context_pack['context_pack_id']}.json"
    secure_atomic_write_json(path, context_pack)
    return path


def validate_context_receipt(receipt: dict[str, Any], *, context_pack: dict[str, Any]) -> dict[str, Any]:
    blockers: list[str] = []
    if receipt.get("context_pack_id") != context_pack.get("context_pack_id"):
        blockers.append("context_pack_id_mismatch")
    known_evidence = {str(item) for item in context_pack.get("included_evidence_ids") or []}
    for evidence_id in receipt.get("used_evidence_ids") or []:
        if str(evidence_id) not in known_evidence:
            blockers.append(f"unknown_receipt_evidence_id:{evidence_id}")
    known_chunks = {str(item.get("chunk_id")) for item in context_pack.get("included_chunks") or [] if item.get("chunk_id")}
    for chunk_id in receipt.get("used_chunk_ids") or []:
        if str(chunk_id) not in known_chunks:
            blockers.append(f"unknown_receipt_chunk_id:{chunk_id}")
    if receipt.get("used_evidence_ids") in (None, []):
        blockers.append("receipt_missing_used_evidence_ids")
    return {
        "status": "pass" if not blockers else "fail",
        "blockers": sorted(set(blockers)),
    }
