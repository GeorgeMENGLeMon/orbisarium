from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
import time
from collections.abc import Mapping
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any, Callable

from filelock import FileLock

from getinfo.harness.blackboard import ResearchBlackboard
from getinfo.harness.capabilities import (
    CapabilityRequirements,
    CostEstimate,
    ModelCapabilities,
    ModelRequest,
    ModelResponse,
    ProviderHealth,
    RoutingPolicy,
)
from getinfo.harness.context import ContextAllocator
from getinfo.harness.contracts import (
    ContextBudget,
    ContextEnvelope,
    ExecutionPermit,
    Observation,
    OrchestrationPolicy,
    ResearchContract,
    TaskNode,
    ToolCallRequest,
    ToolCallResult,
)
from getinfo.harness.drivers import ModelRegistry
from getinfo.harness.orchestrator import ResearchOrchestrator, WorkerProgram
from getinfo.harness.research_operators import (
    OperatorContribution,
    OperatorDebate,
    build_operator_debate_prompt,
    build_operator_tasks,
    build_research_operators,
    select_research_operators,
    validate_operator_contribution,
    validate_operator_debate,
)
from getinfo.intelligence.expert_corpus import build_source_chunks_from_expert_corpus
from getinfo.intelligence.expert_lens import load_expert_lens_profiles
from getinfo.intelligence.expert_lens_depth_loop import (
    _canonical_sha256,
    _depth_non_loop_evaluation_sha256,
    _depth_state_projection_sha256,
    _loop_closure_attestation_hmac,
    evaluate_expert_lens_depth,
    write_depth_loop_evaluation,
)
from getinfo.intelligence.expert_lens_rag import build_expert_lens_rag_workflow
from getinfo.intelligence import ai_agents
from getinfo.utils import load_data, secure_atomic_write_json, utc_now, write_json


AIRunner = Callable[..., dict[str, Any]]
run_ai_json_agent = ai_agents.run_ai_json_agent

_MAX_STAGE_CHARS = 250_000
_MAX_STAGE_CHUNKS = 48
_MAX_STAGE_TOKENS = 60_000
_FIXED_MODEL_CALL_COST_USD = 0.05
_RETRYABLE_MODEL_FAILURE_KINDS = frozenset(
    {
        "connection_error",
        "fallback",
        "gateway_error",
        "http_5xx",
        "network_error",
        "provider_unavailable",
        "server_error",
        "timeout",
    }
)
_DEFAULT_CONTEXT_POLICY_PATH = Path(__file__).resolve().parents[3] / "config" / "context-policies.yaml"
_CONTEXT_TERM_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_+-]{2,}")


def _expert_lens_context_policy(signal_context: dict[str, Any]) -> dict[str, int]:
    configured = str(
        signal_context.get("context_policy_path")
        or os.environ.get("GETINFO_CONTEXT_POLICY_CONFIG")
        or _DEFAULT_CONTEXT_POLICY_PATH
    ).strip()
    max_chars = 18_000
    max_chunks = 36
    if configured:
        try:
            raw = load_data(configured)
            default = raw.get("default") if isinstance(raw.get("default"), dict) else {}
            pack_types = raw.get("pack_types") if isinstance(raw.get("pack_types"), dict) else {}
            pack = pack_types.get("expert_lens_pack") if isinstance(pack_types.get("expert_lens_pack"), dict) else {}
            max_chars = int(pack.get("max_chars") or default.get("max_chars") or max_chars)
            max_chunks = int(pack.get("max_chunks") or default.get("max_chunks") or max_chunks)
        except (FileNotFoundError, TypeError, ValueError):
            pass
    return {
        "max_chars": max(1, min(max_chars, _MAX_STAGE_CHARS)),
        "max_chunks": max(1, min(max_chunks, _MAX_STAGE_CHUNKS)),
        "max_tokens": _MAX_STAGE_TOKENS,
    }


def _context_terms(value: object) -> set[str]:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return {match.group(0).lower() for match in _CONTEXT_TERM_PATTERN.finditer(text)}


def _trust_score(value: object) -> float:
    return {
        "official": 1.0,
        "primary": 0.95,
        "direct": 0.9,
        "paper": 0.85,
        "research": 0.8,
        "secondary": 0.55,
        "commentary": 0.35,
    }.get(str(value or "").strip().lower(), 0.6)


def _record_rank(record: dict[str, Any], *, task_terms: set[str]) -> tuple[float, float, int, str]:
    overlap = len(task_terms & _context_terms(record["text"]))
    relevance = min(1.0, overlap / max(3, min(12, len(task_terms) or 1)))
    trust = float(record["trust_score"])
    expert_boost = 0.15 if record["kind"] == "expert" else 0.08
    polarity_boost = 0.06 if record.get("negative_evidence") else 0.0
    score = relevance * 0.56 + trust * 0.24 + expert_boost + polarity_boost
    record["selection_score"] = round(score, 6)
    return (-score, -trust, int(record["char_count"]), str(record["canonical_chunk_id"]))


def _compact_governed_records(
    *,
    signal_context: dict[str, Any],
    source_document_chunks: list[dict[str, Any]],
    expert_chunks: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    policy = _expert_lens_context_policy(signal_context)
    task_terms = _context_terms(
        {
            "title": signal_context.get("title"),
            "summary": signal_context.get("summary") or signal_context.get("evidence_summary"),
            "topics": signal_context.get("topics"),
        }
    )
    inputs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    def add_record(raw: dict[str, Any], *, kind: str, index: int) -> None:
        chunk_id = str(raw.get("chunk_id") or "").strip()
        text = str(raw.get("text") or raw.get("text_excerpt") or "").strip()
        source_ref = str(raw.get("source_url") or raw.get("source_ref") or "").strip()
        if not chunk_id or not text or not source_ref:
            raise ValueError(f"{kind}_chunks[{index}] lacks exact chunk_id, text, or source URL")
        if chunk_id in seen_ids:
            raise ValueError(f"duplicate governed chunk ID: {chunk_id}")
        seen_ids.add(chunk_id)
        evidence_id = str(
            raw.get("evidence_id")
            or raw.get("document_id")
            or _stable_id("source_evidence_", {"chunk_id": chunk_id, "source_ref": source_ref})
        ).strip()
        if not evidence_id:
            raise ValueError(f"{kind}_chunks[{index}] lacks evidence identity")
        lens_id = str(raw.get("lens_id") or "").strip()
        semantic_scope = (
            f"expert:{lens_id}:{bool(raw.get('primary_source'))}:{bool(raw.get('negative_evidence'))}:"
            f"{str(raw.get('trust_tier') or '').lower()}"
            if kind == "expert"
            else "source"
        )
        inputs.append(
            {
                "input_chunk_id": chunk_id,
                "kind": kind,
                "semantic_scope": semantic_scope,
                "text": text,
                "content_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "source_ref": source_ref,
                "evidence_id": evidence_id,
                "document_id": str(raw.get("document_id") or ""),
                "lens_id": lens_id,
                "trust_score": _trust_score(raw.get("trust_tier") or raw.get("source_type")),
                "primary_source": bool(raw.get("primary_source", False)),
                "negative_evidence": bool(raw.get("negative_evidence", False)),
                "raw": dict(raw),
            }
        )

    for index, chunk in enumerate(source_document_chunks):
        add_record(chunk, kind="source", index=index)
    for index, chunk in enumerate(expert_chunks):
        if chunk.get("method_evidence_eligible") is not True:
            continue
        if str(chunk.get("corpus_role") or "") == "profile_discovery_seed":
            continue
        add_record(chunk, kind="expert", index=index)

    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for item in inputs:
        key = (item["content_sha256"], item["source_ref"], item["semantic_scope"])
        grouped.setdefault(key, []).append(item)

    unique_records: list[dict[str, Any]] = []
    for members in grouped.values():
        members = sorted(members, key=lambda item: item["input_chunk_id"])
        canonical = members[0]
        unique_records.append(
            {
                **canonical,
                "canonical_chunk_id": canonical["input_chunk_id"],
                "alias_chunk_ids": [item["input_chunk_id"] for item in members],
                "evidence_ids": sorted({item["evidence_id"] for item in members}),
                "document_ids": sorted({item["document_id"] for item in members if item["document_id"]}),
                "char_count": len(canonical["text"]),
            }
        )
    unique_records.sort(key=lambda item: item["canonical_chunk_id"])
    for record in unique_records:
        _record_rank(record, task_terms=task_terms)

    selected: list[dict[str, Any]] = []
    selected_ids: set[str] = set()
    used_chars = 0

    def select(record: dict[str, Any], *, reason: str, char_cap: int | None = None) -> bool:
        nonlocal used_chars
        chunk_id = str(record["canonical_chunk_id"])
        if chunk_id in selected_ids:
            return True
        if len(selected) >= policy["max_chunks"]:
            return False
        if used_chars + int(record["char_count"]) > policy["max_chars"]:
            return False
        if char_cap is not None and used_chars + int(record["char_count"]) > char_cap:
            return False
        record["selection_reason"] = reason
        selected.append(record)
        selected_ids.add(chunk_id)
        used_chars += int(record["char_count"])
        return True

    source_records = [item for item in unique_records if item["kind"] == "source"]
    expert_records = [item for item in unique_records if item["kind"] == "expert" and item.get("lens_id")]
    if not source_records:
        raise ValueError("neutral baseline requires at least one exact source document chunk")

    best_source = sorted(source_records, key=lambda item: _record_rank(item, task_terms=task_terms))[0]
    if not select(best_source, reason="neutral_source_anchor"):
        raise ValueError("no exact source document chunk fits expert_lens_pack")

    by_lens: dict[str, list[dict[str, Any]]] = {}
    for record in expert_records:
        by_lens.setdefault(str(record["lens_id"]), []).append(record)
    ranked_lenses = sorted(
        by_lens,
        key=lambda lens_id: (
            min(_record_rank(item, task_terms=task_terms) for item in by_lens[lens_id]),
            lens_id,
        ),
    )
    expert_char_cap = max(used_chars, int(policy["max_chars"] * 0.68))
    for lens_id in ranked_lenses[:4]:
        lens_records = by_lens[lens_id]
        positive = sorted(
            [item for item in lens_records if item.get("primary_source") and not item.get("negative_evidence")],
            key=lambda item: _record_rank(item, task_terms=task_terms),
        )
        negative = sorted(
            [item for item in lens_records if item.get("negative_evidence")],
            key=lambda item: _record_rank(item, task_terms=task_terms),
        )
        for evidence_kind, candidates in (("primary", positive), ("contrasting", negative)):
            for candidate in candidates:
                if select(
                    candidate,
                    reason=f"expert_{evidence_kind}_anchor:{lens_id}",
                    char_cap=expert_char_cap,
                ):
                    break

    source_anchors: dict[str, dict[str, Any]] = {}
    for record in source_records:
        current = source_anchors.get(str(record["source_ref"]))
        if current is None or _record_rank(record, task_terms=task_terms) < _record_rank(current, task_terms=task_terms):
            source_anchors[str(record["source_ref"])] = record
    for source_ref in sorted(source_anchors):
        select(source_anchors[source_ref], reason="distinct_source_anchor")

    for record in sorted(unique_records, key=lambda item: _record_rank(item, task_terms=task_terms)):
        select(record, reason="ranked_budget_fill")

    selected.sort(key=lambda item: item["canonical_chunk_id"])
    selected_ids = {str(item["canonical_chunk_id"]) for item in selected}
    ledger: list[dict[str, Any]] = []
    for record in unique_records:
        selected_record = str(record["canonical_chunk_id"]) in selected_ids
        for alias in record["alias_chunk_ids"]:
            if selected_record and alias == record["canonical_chunk_id"]:
                disposition = "selected_canonical"
            elif selected_record:
                disposition = "exact_duplicate_of_selected"
            elif alias == record["canonical_chunk_id"]:
                disposition = "omitted_budget"
            else:
                disposition = "exact_duplicate_of_omitted"
            ledger.append(
                {
                    "input_chunk_id": alias,
                    "canonical_chunk_id": record["canonical_chunk_id"],
                    "kind": record["kind"],
                    "lens_id": record.get("lens_id") or None,
                    "source_ref": record["source_ref"],
                    "content_sha256": record["content_sha256"],
                    "disposition": disposition,
                }
            )
    ledger.sort(key=lambda item: item["input_chunk_id"])
    manifest_core = {
        "algorithm": "exact_identity_then_anchor_preserving_budget_v2",
        "dedupe_identity": ["content_sha256", "source_ref", "semantic_scope"],
        "policy": policy,
        "input_chunk_count": len(inputs),
        "unique_chunk_count": len(unique_records),
        "duplicate_chunk_count": len(inputs) - len(unique_records),
        "selected_chunk_count": len(selected),
        "selected_char_count": used_chars,
        "selected_chunks": [
            {
                "canonical_chunk_id": item["canonical_chunk_id"],
                "alias_chunk_ids": item["alias_chunk_ids"],
                "kind": item["kind"],
                "lens_id": item.get("lens_id") or None,
                "source_ref": item["source_ref"],
                "content_sha256": item["content_sha256"],
                "selection_score": item["selection_score"],
                "selection_reason": item.get("selection_reason"),
            }
            for item in selected
        ],
        "omitted_chunks": [
            {
                "canonical_chunk_id": item["canonical_chunk_id"],
                "alias_chunk_ids": item["alias_chunk_ids"],
                "kind": item["kind"],
                "lens_id": item.get("lens_id") or None,
                "source_ref": item["source_ref"],
                "content_sha256": item["content_sha256"],
                "selection_score": item["selection_score"],
                "reason": "context_budget_exhausted",
            }
            for item in unique_records
            if str(item["canonical_chunk_id"]) not in selected_ids
        ],
        "chunk_ledger": ledger,
    }
    manifest_sha256 = hashlib.sha256(
        json.dumps(manifest_core, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return selected, {**manifest_core, "manifest_sha256": manifest_sha256}


def _contract(required_fields: list[str]) -> dict[str, Any]:
    return {
        "required_fields": required_fields,
        "properties": {field: "required" for field in required_fields},
    }


def _ai_event(agent_id: str, output: dict[str, Any], *, critic: bool = False) -> dict[str, Any]:
    ai = output.get("_ai") if isinstance(output.get("_ai"), dict) else {}
    status = str(ai.get("status") or "unknown")
    if status == "pass":
        event = "expert_lens.critic_completed" if critic else "ai_agent.completed"
    elif status in {"skipped_missing_credentials", "skipped"}:
        event = "ai_agent.skipped_missing_credentials" if status == "skipped_missing_credentials" else "ai_agent.skipped"
    else:
        event = "ai_agent.failed_fallback"
    return {
        "event": event,
        "agent_id": agent_id,
        "status": status,
        "provider": ai.get("provider"),
        "model": ai.get("model"),
        "api_style": ai.get("api_style"),
    }


def _provider_trace_summary(execution_trace: list[dict[str, Any]]) -> dict[str, Any]:
    statuses: dict[str, int] = {}
    providers: dict[str, int] = {}
    failed_or_skipped: list[dict[str, Any]] = []
    for event in execution_trace:
        status = str(event.get("status") or "unknown")
        provider = str(event.get("provider") or "unknown")
        statuses[status] = statuses.get(status, 0) + 1
        providers[provider] = providers.get(provider, 0) + 1
        if status != "pass":
            failed_or_skipped.append(
                {
                    "agent_id": event.get("agent_id"),
                    "status": status,
                    "provider": event.get("provider"),
                    "model": event.get("model"),
                }
            )
    if not execution_trace:
        provider_status = "missing_trace"
        blocked_reason = "expert_lens_execution_trace_missing"
    elif any(
        item.get("status") == "skipped_missing_credentials"
        or (item.get("status") == "skipped" and str(item.get("provider") or "") in {"off", "none", "disabled", ""})
        for item in failed_or_skipped
    ):
        provider_status = "blocked"
        blocked_reason = "ai_provider_missing_credentials"
    elif failed_or_skipped:
        provider_status = "degraded"
        blocked_reason = "ai_provider_or_agent_execution_failed"
    else:
        provider_status = "ready"
        blocked_reason = ""
    next_action = (
        "Configure a high-reasoning AI provider, then run scripts/activate_ai_provider_after_auth.py --profile vps_public --execute."
        if provider_status in {"blocked", "missing_trace"}
        else "Inspect failed AI trace events before rerunning Expert Lens acceptance."
        if provider_status == "degraded"
        else ""
    )
    return {
        "provider_status": provider_status,
        "blocked_reason": blocked_reason,
        "next_action": next_action,
        "status_counts": statuses,
        "provider_counts": providers,
        "failed_or_skipped": failed_or_skipped[:8],
    }


def _dynamic_provider_preflight(agent_ids: list[str], *, mode: str, ai_runner: AIRunner) -> dict[str, Any]:
    """Return a blocked status before creating shallow fallback lens outputs.

    Fake runners used in tests still execute normally. The preflight applies to
    the production dynamic path where missing credentials otherwise cause every
    agent call to return deterministic fallback JSON that looks like a run but
    cannot produce genuine research invention.
    """

    if ai_runner is not run_ai_json_agent or str(mode or "").strip().lower() != "dynamic":
        return {"status": "pass", "agents": []}
    agents: list[dict[str, Any]] = []
    for agent_id in agent_ids:
        route = ai_agents._agent_route(agent_id)  # stable internal routing primitive used by readiness checks
        chain = ai_agents._provider_chain(route)
        candidates: list[dict[str, Any]] = []
        selected: dict[str, Any] | None = None
        for provider in chain:
            available = ai_agents._provider_available(provider)
            item = {
                "provider": provider,
                "available": available,
                "model": ai_agents._route_model_for_provider(route, provider),
            }
            candidates.append(item)
            if selected is None and available:
                selected = item
                break
        agents.append(
            {
                "agent_id": agent_id,
                "route_id": route.get("route_id") or agent_id,
                "provider_chain": candidates,
                "selected_provider": selected.get("provider") if selected else "",
                "selected_model": selected.get("model") if selected else "",
                "status": "pass" if selected else "fail",
            }
        )
    missing = [agent["agent_id"] for agent in agents if agent["status"] != "pass"]
    return {
        "status": "pass" if not missing else "blocked",
        "agents": agents,
        "missing_agent_ids": missing,
        "blocked_reason": "" if not missing else "ai_provider_missing_credentials",
        "next_action": ""
        if not missing
        else "Configure CPA/Gemini/Vertex/Codex provider, then run scripts/activate_ai_provider_after_auth.py --profile vps_public --execute.",
    }


def _write_provider_blocked_artifacts(
    *,
    artifact_root: Path,
    run_artifact_dir: Path,
    run_id: str,
    iteration_id: str,
    workflow: dict[str, Any],
    signal_context: dict[str, Any],
    expert_corpus_documents: list[dict[str, Any]],
    source_document_chunks: list[dict[str, Any]],
    idea_signatures: list[dict[str, Any]],
    preflight: dict[str, Any],
    governed_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    execution_trace = [
        {
            "event": "expert_lens.provider_preflight_blocked",
            "agent_id": agent.get("agent_id"),
            "status": agent.get("status"),
            "provider": "",
            "model": "",
        }
        for agent in preflight.get("agents") or []
    ]
    state = {
        "workflow": workflow,
        "context_envelope": governed_context or {},
        "operator_selection": workflow.get("operator_selection") or {},
        "contributions": [],
        "operator_debate": {},
        "neutral_output": {},
        "lens_outputs": [],
        "debate_output": {},
        "analysis_artifact": {},
        "expert_corpus_documents": expert_corpus_documents,
        "source_document_chunks": source_document_chunks,
        "idea_signatures": idea_signatures,
        "loop_history": [],
        "execution_trace": execution_trace,
        "provider_preflight": preflight,
    }
    run_artifact_dir.mkdir(parents=True, exist_ok=True)
    write_json(run_artifact_dir / "state.json", state)
    write_json(run_artifact_dir / "execution_trace.json", execution_trace)
    write_json(run_artifact_dir / "analysis_artifact.json", {})
    evaluation = {
        "status": "fail",
        "overall_score": 0.0,
        "average_score": 0.0,
        "dimensions": [
            {
                "dimension": "live_execution_trace",
                "status": "fail",
                "score": 0.0,
                "reason": preflight.get("blocked_reason") or "ai_provider_preflight_blocked",
            }
        ],
        "next_loop_tasks": [
            {
                "task_id": "expert_lens_ai_provider_readiness",
                "task_type": "ai_provider_readiness_repair",
                "objective": "Configure at least one high-reasoning provider before running Expert Lens RAG + Debate.",
                "readiness_command": "python3 scripts/ai_provider_readiness.py --profile vps_public",
                "activation_command": "python3 scripts/activate_ai_provider_after_auth.py --profile vps_public --execute",
                "acceptable_provider_paths": [
                    "CPA_API_KEY + optional CPA_BASE_URL",
                    "GEMINI_API_KEY + optional GETINFO_GEMINI_API_MODEL",
                    "Vertex ADC via gcloud auth application-default login --no-launch-browser",
                    "Codex CLI authenticated on the VPS service account",
                ],
            }
        ],
    }
    evaluation_path = write_depth_loop_evaluation(artifact_root, evaluation, iteration_id=iteration_id)
    summary = {
        "status": "blocked",
        "run_id": run_id,
        "iteration_id": iteration_id,
        "overall_score": 0.0,
        "average_score": 0.0,
        "lens_count": len(workflow.get("lens_packets") or []),
        "combined_experiment_count": 0,
        "next_exploration_task_count": 0,
        "provider_status": "blocked",
        "blocked_reason": preflight.get("blocked_reason") or "ai_provider_missing_credentials",
        "next_action": preflight.get("next_action") or "",
        "ai_trace_summary": {
            "provider_status": "blocked",
            "blocked_reason": preflight.get("blocked_reason") or "ai_provider_missing_credentials",
            "next_action": preflight.get("next_action") or "",
            "missing_agent_ids": preflight.get("missing_agent_ids") or [],
            "agents": preflight.get("agents") or [],
        },
        "state_path": str(run_artifact_dir / "state.json"),
        "evaluation_path": str(evaluation_path),
    }
    write_json(artifact_root / "expert-lens-debate.json", summary)
    return {
        "status": "fail",
        "iteration_id": iteration_id,
        "overall_score": 0.0,
        "average_score": 0.0,
        "provider_status": "blocked",
        "blocked_reason": summary["blocked_reason"],
        "state_path": str(run_artifact_dir / "state.json"),
        "evaluation_path": str(evaluation_path),
        "evaluation": evaluation,
        "provider_preflight": preflight,
    }


def _write_governance_blocked_artifacts(
    *,
    artifact_root: Path,
    run_artifact_dir: Path,
    run_id: str,
    iteration_id: str,
    reason: str,
    detail: str,
    workflow: dict[str, Any] | None = None,
    governed_context: dict[str, Any] | None = None,
    neutral_output: dict[str, Any] | None = None,
    lens_outputs: list[dict[str, Any]] | None = None,
    contributions: tuple[OperatorContribution, ...] = (),
    debate_output: dict[str, Any] | None = None,
    expert_corpus_documents: list[dict[str, Any]] | None = None,
    source_document_chunks: list[dict[str, Any]] | None = None,
    idea_signatures: list[dict[str, Any]] | None = None,
    loop_history: list[dict[str, Any]] | None = None,
    execution_trace: list[dict[str, Any]] | None = None,
    governed_executions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    workflow = workflow or {}
    provider_blocked = reason == "ai_provider_missing_credentials"
    provider_summary = _provider_trace_summary(execution_trace or []) if provider_blocked else {}
    state = {
        "workflow": workflow,
        "context_envelope": governed_context or {},
        "operator_selection": workflow.get("operator_selection") or {},
        "contributions": [item.to_dict() for item in contributions],
        "operator_debate": {},
        "neutral_output": neutral_output or {},
        "lens_outputs": lens_outputs or [],
        "debate_output": debate_output or {},
        "analysis_artifact": {},
        "expert_corpus_documents": expert_corpus_documents or [],
        "source_document_chunks": source_document_chunks or [],
        "idea_signatures": idea_signatures or [],
        "loop_history": loop_history or [],
        "execution_trace": execution_trace or [],
        "governed_executions": governed_executions or [],
        "blocked_reason": reason,
        "blocked_detail": detail,
    }
    run_artifact_dir.mkdir(parents=True, exist_ok=True)
    write_json(run_artifact_dir / "state.json", state)
    write_json(run_artifact_dir / "execution_trace.json", state["execution_trace"])
    write_json(run_artifact_dir / "analysis_artifact.json", {})
    next_loop_tasks = (
        [
            {
                "task_id": "expert_lens_ai_provider_readiness",
                "task_type": "ai_provider_readiness_repair",
                "objective": "Configure at least one high-reasoning provider before running governed research operators.",
                "readiness_command": "python3 scripts/ai_provider_readiness.py --profile vps_public",
                "activation_command": "python3 scripts/activate_ai_provider_after_auth.py --profile vps_public --execute",
                "acceptable_provider_paths": [
                    "CPA_API_KEY + optional CPA_BASE_URL",
                    "GEMINI_API_KEY + optional GETINFO_GEMINI_API_MODEL",
                    "Vertex ADC via gcloud auth application-default login --no-launch-browser",
                    "Codex CLI authenticated on the VPS service account",
                ],
            }
        ]
        if provider_blocked
        else [
            {
                "task_id": "repair_governed_research_operator_contracts",
                "status": "queued",
                "objective": detail,
            }
        ]
    )
    evaluation = {
        "status": "fail",
        "overall_score": 0.0,
        "average_score": 0.0,
        "dimensions": [
            {
                "dimension": "live_execution_trace" if provider_blocked else "governed_research_operator_contracts",
                "status": "fail",
                "score": 0.0,
                "reason": reason,
                "blockers": [reason, detail],
            }
        ],
        "next_loop_tasks": next_loop_tasks,
    }
    evaluation_path = write_depth_loop_evaluation(artifact_root, evaluation, iteration_id=iteration_id)
    summary = {
        "status": "blocked",
        "run_id": run_id,
        "iteration_id": iteration_id,
        "overall_score": 0.0,
        "average_score": 0.0,
        "lens_count": len(lens_outputs or []),
        "combined_experiment_count": 0,
        "next_exploration_task_count": 0,
        "provider_status": "blocked",
        "blocked_reason": reason,
        "next_action": (
            "Configure a high-reasoning AI provider, then run scripts/activate_ai_provider_after_auth.py --profile vps_public --execute."
            if provider_blocked
            else detail
        ),
        "ai_trace_summary": provider_summary,
        "state_path": str(run_artifact_dir / "state.json"),
        "evaluation_path": str(evaluation_path),
    }
    write_json(artifact_root / "expert-lens-debate.json", summary)
    return {
        "status": "fail",
        "iteration_id": iteration_id,
        "overall_score": 0.0,
        "average_score": 0.0,
        "provider_status": "blocked",
        "blocked_reason": reason,
        "state_path": summary["state_path"],
        "evaluation_path": str(evaluation_path),
        "evaluation": evaluation,
    }


class _NoToolBroker:
    def execute(
        self,
        *,
        request: ToolCallRequest,
        permit: ExecutionPermit,
        context: ContextEnvelope,
    ) -> ToolCallResult:
        raise RuntimeError("Task 11 model stages do not permit tools")


class _AIRunnerDriver:
    def __init__(
        self,
        *,
        ai_runner: AIRunner,
        agent_id: str,
        task: str,
        evidence_pack: dict[str, Any],
        output_contract: dict[str, Any],
        artifact_dir: Path,
        run_id: str,
        mode: str,
        fallback: dict[str, Any],
        timeout: float,
        reasoning_tier: str,
        max_provider_cost_usd: float,
    ) -> None:
        self.ai_runner = ai_runner
        self.agent_id = agent_id
        self.task = task
        self.evidence_pack = evidence_pack
        self.output_contract = output_contract
        self.artifact_dir = artifact_dir
        self.run_id = run_id
        self.mode = mode
        self.fallback = fallback
        self.timeout = timeout
        self.reasoning_tier = reasoning_tier
        self.max_provider_cost_usd = max_provider_cost_usd
        self.raw_output: dict[str, Any] | None = None
        self.governed_scope: dict[str, Any] | None = None

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            "task11_ai_runner",
            self.agent_id,
            self.reasoning_tier,  # type: ignore[arg-type]
            True,
            context_tokens=_MAX_STAGE_TOKENS,
        )

    def healthcheck(self) -> ProviderHealth:
        return ProviderHealth(
            "task11_ai_runner",
            self.agent_id,
            "available",
            date.today().isoformat(),
        )

    def estimate(self, request: ModelRequest) -> CostEstimate:
        return CostEstimate(
            "task11_ai_runner",
            self.agent_id,
            max(1, len(request.prompt) // 4),
            4_000,
            _FIXED_MODEL_CALL_COST_USD,
            "exact",
            "Task 11 fixed governed adapter cost policy",
        )

    def generate_json(self, request: ModelRequest) -> ModelResponse:
        marker = "\n\nGOVERNED_CONTEXT_JSON:\n"
        if marker not in request.prompt:
            return ModelResponse(
                "failed",
                "task11_ai_runner",
                self.agent_id,
                error_type="missing_governed_context",
            )
        canonical = json.loads(request.prompt.split(marker, 1)[1])
        context = canonical["context"]
        chunks = context["chunks"]
        scope = {
            "permit_id": request.request_id,
            "context_id": context["context_id"],
            "context_receipt_sha256": request.metadata["context_receipt_sha256"],
            "chunk_ids": [str(chunk["chunk_id"]) for chunk in chunks],
            "evidence_ids": list(context["evidence_ids"]),
            "allowed_tools": sorted(request.tools),
        }
        self.governed_scope = scope
        governed_context = {
            "context_id": context["context_id"],
            "evidence_ids": list(context["evidence_ids"]),
            "chunks": chunks,
            "receipt": {
                "receipt_sha256": request.metadata["context_receipt_sha256"],
                "chunk_ids": scope["chunk_ids"],
                "evidence_ids": scope["evidence_ids"],
            },
        }
        evidence_pack = dict(self.evidence_pack)
        task_text = self.task
        lens_packet = evidence_pack.get("lens_packet")
        if isinstance(lens_packet, dict):
            lens_packet = dict(lens_packet)
            typed_contract = lens_packet.get("typed_contribution_contract")
            if isinstance(typed_contract, dict):
                typed_contract = dict(typed_contract)
                old_context_id = str(typed_contract.get("context_id") or "")
                old_receipt = str(typed_contract.get("context_receipt_sha256") or "")
                typed_contract["context_id"] = scope["context_id"]
                typed_contract["context_receipt_sha256"] = scope["context_receipt_sha256"]
                lens_packet["typed_contribution_contract"] = typed_contract
                for old_value, new_value in (
                    (old_context_id, scope["context_id"]),
                    (old_receipt, scope["context_receipt_sha256"]),
                ):
                    if old_value:
                        task_text = task_text.replace(old_value, str(new_value))
                packet_task = str(lens_packet.get("task") or "")
                if packet_task:
                    for old_value, new_value in (
                        (old_context_id, scope["context_id"]),
                        (old_receipt, scope["context_receipt_sha256"]),
                    ):
                        if old_value:
                            packet_task = packet_task.replace(old_value, str(new_value))
                    lens_packet["task"] = packet_task
            evidence_pack["lens_packet"] = lens_packet
        evidence_pack = {
            **evidence_pack,
            "governed_scope": scope,
            "governed_context": governed_context,
        }
        task = "\n".join(
            [
                task_text,
                "The governed_scope in the evidence pack is authoritative for this execution.",
                "Copy its context_id and context_receipt_sha256 exactly; do not reuse an earlier receipt.",
            ]
        )
        previous_cost_cap = os.environ.get("GETINFO_MODEL_MAX_COST_USD")
        effective_cost_cap = self.max_provider_cost_usd
        if previous_cost_cap:
            try:
                effective_cost_cap = min(effective_cost_cap, float(previous_cost_cap))
            except ValueError:
                pass
        os.environ["GETINFO_MODEL_MAX_COST_USD"] = f"{effective_cost_cap:.12g}"
        try:
            output = self.ai_runner(
                agent_id=self.agent_id,
                task=task,
                evidence_pack=evidence_pack,
                output_contract=self.output_contract,
                artifact_dir=self.artifact_dir,
                run_id=self.run_id,
                mode=self.mode,
                fallback=self.fallback,
                timeout=self.timeout,
            )
        finally:
            if previous_cost_cap is None:
                os.environ.pop("GETINFO_MODEL_MAX_COST_USD", None)
            else:
                os.environ["GETINFO_MODEL_MAX_COST_USD"] = previous_cost_cap
        self.raw_output = output if isinstance(output, dict) else dict(self.fallback)
        ai = self.raw_output.get("_ai") if isinstance(self.raw_output.get("_ai"), dict) else {}
        if str(ai.get("status") or "") != "pass" or ai.get("fallback_used"):
            return ModelResponse(
                "blocked",
                "task11_ai_runner",
                self.agent_id,
                error_type=str(ai.get("status") or "model_output_not_validated"),
            )
        return ModelResponse(
            "completed",
            "task11_ai_runner",
            self.agent_id,
            output={"status": "completed", "analysis": self.raw_output},
        )

    def record_health(self, response: ModelResponse) -> None:
        return None


def _resolve_integrity_key(integrity_key: bytes | None) -> bytes:
    if integrity_key is not None:
        if len(integrity_key) < 32:
            raise ValueError("integrity key must be at least 32 bytes")
        return integrity_key
    raw = os.environ.get("GETINFO_HARNESS_INTEGRITY_KEY", "").strip()
    if not raw:
        raise ValueError("GETINFO_HARNESS_INTEGRITY_KEY is required for governed model execution")
    try:
        value = bytes.fromhex(raw) if len(raw) % 2 == 0 else raw.encode("utf-8")
    except ValueError:
        value = raw.encode("utf-8")
    if len(value) < 32:
        raise ValueError("GETINFO_HARNESS_INTEGRITY_KEY must contain at least 32 bytes")
    return value


def _governance_wall_budget(timeout: float) -> float:
    """Bound the orchestrator slightly beyond its governed provider deadline."""

    provider_deadline = max(1.0, float(timeout))
    return min(960.0, provider_deadline + 30.0)


def _governed_stage_id(
    *,
    run_id: str,
    stage: str,
    observations: list[Observation],
    task: str,
    output_contract: dict[str, Any],
    timeout: float,
    reasoning_tier: str,
) -> str:
    observation_receipts = sorted(
        (
            {
                "observation_id": item.observation_id,
                "chunk_id": item.chunk_id,
                "evidence_ids": list(item.evidence_ids),
                "source_ref": item.source_ref,
                "text_sha256": hashlib.sha256(item.text.encode("utf-8")).hexdigest(),
            }
            for item in observations
        ),
        key=lambda item: (item["observation_id"], item["chunk_id"]),
    )
    return _stable_id(
        "stage_",
        {
            "schema_version": 2,
            "run_id": run_id,
            "stage": stage,
            "observations": observation_receipts,
            "task_sha256": hashlib.sha256(task.encode("utf-8")).hexdigest(),
            "output_contract": output_contract,
            "provider_timeout_seconds": float(timeout),
            "governance_wall_seconds": _governance_wall_budget(timeout),
            "reasoning_tier": reasoning_tier,
        },
    )


def _governed_ai_call(
    *,
    stage: str,
    dossier_id: str,
    observations: list[Observation],
    ai_runner: AIRunner,
    agent_id: str,
    task: str,
    evidence_pack: dict[str, Any],
    output_contract: dict[str, Any],
    artifact_dir: Path,
    run_id: str,
    mode: str,
    fallback: dict[str, Any],
    timeout: float,
    integrity_key: bytes,
    max_cost_usd: float,
    reasoning_tier: str = "high",
) -> tuple[dict[str, Any], ContextEnvelope, dict[str, Any]]:
    if max_cost_usd < _FIXED_MODEL_CALL_COST_USD:
        raise ValueError("governed model cost budget is exhausted")
    if not observations:
        raise ValueError(f"{stage} has no governed evidence")
    total_chars = sum(len(item.text) for item in observations)
    total_tokens = sum((len(item.text) + 3) // 4 for item in observations)
    if (
        total_chars > _MAX_STAGE_CHARS
        or len(observations) > _MAX_STAGE_CHUNKS
        or total_tokens > _MAX_STAGE_TOKENS
    ):
        raise ValueError(f"{stage} exceeds its finite governed context budget")
    stage_id = _governed_stage_id(
        run_id=run_id,
        stage=stage,
        observations=observations,
        task=task,
        output_contract=output_contract,
        timeout=timeout,
        reasoning_tier=reasoning_tier,
    )
    logical_stage_dir = artifact_dir / "governance" / stage_id
    try:
        max_recovery_attempts = int(os.environ.get("GETINFO_EXPERT_LENS_MODEL_RECOVERY_ATTEMPTS", "2"))
    except ValueError:
        max_recovery_attempts = 2
    attempt = _select_governed_stage_attempt(
        logical_stage_dir=logical_stage_dir,
        integrity_key=integrity_key,
        max_recovery_attempts=max_recovery_attempts,
    )
    attempt_id = str(attempt["attempt_id"])
    stage_dir = Path(str(attempt["attempt_dir"]))
    prior_model_cost_usd = float(attempt["prior_model_cost_usd"] or 0.0)
    if bool(attempt["created"]) and max_cost_usd < prior_model_cost_usd + _FIXED_MODEL_CALL_COST_USD:
        raise ValueError("governed model recovery cost budget is exhausted")
    blackboard = ResearchBlackboard(stage_dir / "blackboard")
    for observation in observations:
        blackboard.ensure_observation(observation)
    evidence_ids = tuple(
        sorted({evidence_id for observation in observations for evidence_id in observation.evidence_ids})
    )
    contract = ResearchContract(
        contract_id=f"task11_{stage_id}_{attempt_id}",
        dossier_id=dossier_id,
        objective=task,
        task_type=f"task11_{stage.split(':', 1)[0]}",
        output_schema=("analysis",),
        allowed_tools=(),
        allowed_child_task_types=(),
        required_evidence_ids=evidence_ids,
        max_depth=0,
        max_tasks=1,
    )
    stage_budget = min(max_cost_usd, _FIXED_MODEL_CALL_COST_USD)
    driver = _AIRunnerDriver(
        ai_runner=ai_runner,
        agent_id=agent_id,
        task=task,
        evidence_pack=evidence_pack,
        output_contract=output_contract,
        artifact_dir=artifact_dir,
        run_id=run_id if attempt_id == "initial" else f"{run_id}_{attempt_id}",
        mode=mode,
        fallback=fallback,
        timeout=timeout,
        reasoning_tier=reasoning_tier,
        max_provider_cost_usd=stage_budget,
    )
    program = WorkerProgram(
        instruction=task,
        capability_requirements=CapabilityRequirements(
            reasoning_tier,  # type: ignore[arg-type]
            requires_structured_output=True,
            minimum_context_tokens=min(_MAX_STAGE_TOKENS, max(1, total_tokens)),
        ),
        routing_policy=RoutingPolicy(
            preferred_providers=("task11_ai_runner",),
            max_estimated_cost_usd=stage_budget,
            allow_escalation=False,
        ),
        required_output_fields=("analysis",),
    )
    orchestrator = ResearchOrchestrator(
        state_dir=stage_dir / "orchestrator",
        blackboard=blackboard,
        worker_program=program,
        model_registry=ModelRegistry((driver,)),
        tool_broker=_NoToolBroker(),
        gateway_state_dir=stage_dir / "gateway",
        policy=OrchestrationPolicy(
            max_wall_seconds=_governance_wall_budget(timeout),
            max_model_cost_usd=stage_budget,
            max_children_per_task=0,
            max_retries=0,
        ),
        context_budget=ContextBudget(
            max_chars=max(1, total_chars + 1),
            max_chunks=len(observations),
            max_tokens=max(1, total_tokens + 1),
        ),
        integrity_key=integrity_key,
    )
    result = orchestrator.execute(contract, dossier_id=dossier_id)
    attempt_snapshot = _record_governed_stage_attempt(
        logical_stage_dir=logical_stage_dir,
        attempt_id=attempt_id,
        integrity_key=integrity_key,
    )
    if not result.context_envelopes:
        raise ValueError(f"{stage} did not receive a governed context envelope")
    context = result.context_envelopes[-1]
    checkpoint = json.loads(orchestrator.checkpoint_path.read_text(encoding="utf-8"))
    task_id = result.task_graph.nodes[0].task_id
    permits = checkpoint.get("permits_by_task", {}).get(task_id, [])
    permit = permits[-1] if permits else {}
    raw_output = driver.raw_output
    if raw_output is None:
        for worker_output in reversed(result.worker_outputs):
            if worker_output.task_id != task_id:
                continue
            for worker_result in reversed(worker_output.results):
                persisted = worker_result.payload.get("analysis")
                if not isinstance(persisted, Mapping):
                    continue
                thawed = _thaw_json(persisted)
                if isinstance(thawed, dict):
                    raw_output = thawed
                    break
            if raw_output is not None:
                break
    if raw_output is None:
        raw_output = {
            **fallback,
            "_ai": {"status": "gateway_blocked", "provider": "task11_ai_runner"},
        }
    record = {
        "stage": stage,
        "logical_stage_id": stage_id,
        "attempt_id": attempt_id,
        "recovery_attempt_count": int(attempt["recovery_attempt_count"] or 0),
        "status": result.status,
        "task_id": task_id,
        "task_type": contract.task_type,
        "task_depth": 0,
        "max_depth": contract.max_depth,
        "permit_id": permit.get("permit_id", ""),
        "context_id": context.context_id,
        "context_receipt_sha256": context.receipt.receipt_sha256,
        "chunk_ids": list(context.receipt.chunk_ids),
        "evidence_ids": list(context.receipt.evidence_ids),
        "allowed_tools": list(permit.get("allowed_tools") or []),
        "max_cost_usd": float(permit.get("max_cost_usd") or stage_budget),
        "model_cost_usd": float(attempt_snapshot.get("model_cost_usd") or 0.0),
        "logical_stage_model_cost_usd": round(
            prior_model_cost_usd + float(attempt_snapshot.get("model_cost_usd") or 0.0),
            10,
        ),
        "physical_call_id": str(attempt_snapshot.get("call_id") or ""),
        "failure_kind": str(attempt_snapshot.get("failure_kind") or ""),
        "provider": "task11_ai_runner",
    }
    return raw_output, context, record


def _thaw_json(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _thaw_json(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_thaw_json(item) for item in value]
    return value


def _coerce_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return [value]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _normalize_ai_output_shape(output: dict[str, Any], *, list_fields: list[str]) -> dict[str, Any]:
    normalized = dict(output)
    for field in list_fields:
        normalized[field] = _coerce_list(normalized.get(field))
    uncertainty = normalized.get("uncertainty")
    if isinstance(uncertainty, (dict, list)):
        normalized["uncertainty"] = json.dumps(uncertainty, ensure_ascii=False, sort_keys=True)
    if isinstance(normalized.get("cognitive_operator_output"), str):
        normalized["cognitive_operator_output"] = {"summary": normalized["cognitive_operator_output"]}
    elif isinstance(normalized.get("cognitive_operator_output"), list):
        first_operator = next(
            (item for item in normalized["cognitive_operator_output"] if isinstance(item, dict)),
            None,
        )
        normalized["cognitive_operator_output"] = first_operator or {}
    return normalized


def _stable_id(prefix: str, value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return prefix + hashlib.sha256(encoded).hexdigest()[:20]


def _state_binding_hmac(integrity_key: bytes, binding: dict[str, Any]) -> str:
    content = json.dumps(
        binding,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hmac.new(integrity_key, content, hashlib.sha256).hexdigest()


def load_verified_expert_lens_iteration_state(
    *,
    path: str | Path,
    expected_topic_id: str,
    expected_outer_run_id: str,
    expected_iteration_id: str,
    expected_dossier_id: str,
    expected_dossier_snapshot_sha256: str,
    integrity_key: bytes | None = None,
) -> dict[str, Any]:
    """Load a state whose identity and complete analysis artifact are attested."""

    expected_binding = {
        "topic_id": str(expected_topic_id or "").strip(),
        "run_id": str(expected_outer_run_id or "").strip(),
        "iteration_id": str(expected_iteration_id or "").strip(),
        "dossier_id": str(expected_dossier_id or "").strip(),
        "dossier_snapshot_sha256": str(
            expected_dossier_snapshot_sha256 or ""
        ).strip(),
    }
    if any(not value for value in expected_binding.values()):
        raise ValueError("explicit expected Expert Lens state binding is required")
    try:
        state_path = Path(path).expanduser().resolve(strict=True)
        if state_path.stat().st_size > 20_000_000:
            raise ValueError("Expert Lens state attestation exceeds size limit")
        loaded = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("Expert Lens state attestation file is missing or invalid") from exc
    if not isinstance(loaded, dict):
        raise ValueError("Expert Lens state attestation payload must be a mapping")

    state = dict(loaded)
    state_binding = state.get("state_binding")
    analysis_artifact = state.get("analysis_artifact")
    attestation = state.get("state_attestation")
    supplied_attestation_hmac = str(
        state.get("state_attestation_hmac_sha256") or ""
    )
    if (
        not isinstance(state_binding, dict)
        or not isinstance(analysis_artifact, dict)
        or not isinstance(attestation, dict)
        or not supplied_attestation_hmac
    ):
        raise ValueError("Expert Lens state attestation is missing or unsigned")

    resolved_integrity_key = _resolve_integrity_key(integrity_key)
    if not hmac.compare_digest(
        supplied_attestation_hmac,
        _state_binding_hmac(resolved_integrity_key, attestation),
    ):
        raise ValueError("Expert Lens state attestation HMAC mismatch")
    if (
        attestation.get("schema_version") != 1
        or attestation.get("state_binding") != state_binding
    ):
        raise ValueError("Expert Lens state attestation binding mismatch")
    if not hmac.compare_digest(
        str(attestation.get("analysis_artifact_sha256") or ""),
        _canonical_sha256(analysis_artifact),
    ):
        raise ValueError("Expert Lens analysis artifact attestation mismatch")

    supplied_binding_hmac = str(state.get("state_binding_hmac_sha256") or "")
    if not supplied_binding_hmac or not hmac.compare_digest(
        supplied_binding_hmac,
        _state_binding_hmac(resolved_integrity_key, state_binding),
    ):
        raise ValueError("Expert Lens state binding HMAC mismatch")
    for field, expected_value in expected_binding.items():
        if str(state_binding.get(field) or "") != expected_value:
            raise ValueError(f"Expert Lens state binding mismatch for {field}")
    return state


def _read_verified_checkpoint(attempt_dir: Path, integrity_key: bytes) -> dict[str, Any] | None:
    path = attempt_dir / "orchestrator" / "orchestration-checkpoint.json"
    if not path.exists():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("governed stage checkpoint must be a mapping")
    supplied = payload.pop("checkpoint_hmac_sha256", None)
    if not hmac.compare_digest(str(supplied), _state_binding_hmac(integrity_key, payload)):
        raise ValueError("governed stage checkpoint HMAC mismatch")
    return payload


def _read_verified_model_events(attempt_dir: Path, integrity_key: bytes) -> list[dict[str, Any]]:
    path = attempt_dir / "gateway" / "external-calls.jsonl"
    if not path.exists():
        return []
    events: list[dict[str, Any]] = []
    for sequence_no, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1):
        if not line.strip():
            continue
        event = json.loads(line)
        if not isinstance(event, dict):
            raise ValueError("governed model event must be a mapping")
        supplied = event.pop("event_hmac_sha256", None)
        expected_sequence = len(events) + 1
        expected_previous = events[-1]["event_hmac_sha256"] if events else ""
        if (
            event.get("sequence_no") != expected_sequence
            or event.get("previous_event_hmac_sha256") != expected_previous
            or not hmac.compare_digest(str(supplied), _state_binding_hmac(integrity_key, event))
        ):
            raise ValueError(f"governed model event HMAC mismatch at line {sequence_no}")
        event["event_hmac_sha256"] = supplied
        events.append(event)
    return events


def _governed_attempt_snapshot(attempt_dir: Path, integrity_key: bytes) -> dict[str, Any]:
    checkpoint = _read_verified_checkpoint(attempt_dir, integrity_key)
    if checkpoint is None:
        return {
            "status": "pending",
            "failure_kind": "",
            "model_cost_usd": 0.0,
            "call_id": "",
            "permit_id": "",
            "retryable": False,
        }
    status = str(checkpoint.get("run_status") or "failed_quality_gate")
    model_events = _read_verified_model_events(attempt_dir, integrity_key)
    latest_completed = next(
        (
            item
            for item in reversed(model_events)
            if item.get("kind") == "model" and item.get("state") == "completed"
        ),
        None,
    )
    result = latest_completed.get("result") if isinstance(latest_completed, dict) else None
    result = result if isinstance(result, dict) else {}
    failure_kind = str(result.get("error_type") or "")
    permits_by_task = checkpoint.get("permits_by_task")
    permit_id = ""
    if isinstance(permits_by_task, dict):
        for permits in permits_by_task.values():
            if isinstance(permits, list) and permits and isinstance(permits[-1], dict):
                permit_id = str(permits[-1].get("permit_id") or "")
    return {
        "status": status,
        "failure_kind": failure_kind,
        "model_cost_usd": float(checkpoint.get("cumulative_model_cost_usd") or 0.0),
        "call_id": str(latest_completed.get("call_id") or "") if latest_completed else "",
        "permit_id": permit_id,
        "retryable": (
            status == "blocked_model_unavailable"
            and latest_completed is not None
            and failure_kind in _RETRYABLE_MODEL_FAILURE_KINDS
        ),
    }


def _attempt_ledger_core(logical_stage_dir: Path, integrity_key: bytes) -> dict[str, Any]:
    path = logical_stage_dir / "attempt-ledger.json"
    if not path.exists():
        return {
            "schema_version": 1,
            "logical_stage_id": logical_stage_dir.name,
            "attempts": [],
        }
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("governed attempt ledger must be a mapping")
    supplied = payload.pop("ledger_hmac_sha256", None)
    if not hmac.compare_digest(str(supplied), _state_binding_hmac(integrity_key, payload)):
        raise ValueError("governed attempt ledger HMAC mismatch")
    if payload.get("logical_stage_id") != logical_stage_dir.name:
        raise ValueError("governed attempt ledger stage mismatch")
    if not isinstance(payload.get("attempts"), list):
        raise ValueError("governed attempt ledger attempts must be a list")
    return payload


def _write_attempt_ledger(
    logical_stage_dir: Path,
    integrity_key: bytes,
    payload: dict[str, Any],
) -> None:
    core = dict(payload)
    core["ledger_hmac_sha256"] = _state_binding_hmac(integrity_key, core)
    secure_atomic_write_json(logical_stage_dir / "attempt-ledger.json", core)


def _attempt_path(logical_stage_dir: Path, attempt_id: str) -> Path:
    if attempt_id == "initial":
        return logical_stage_dir
    return logical_stage_dir / "attempts" / attempt_id


def _select_governed_stage_attempt(
    *,
    logical_stage_dir: Path,
    integrity_key: bytes,
    max_recovery_attempts: int,
) -> dict[str, Any]:
    """Select one physical execution attempt without weakening exactly-once calls.

    A completed transient provider failure may receive a new permit-bound attempt.
    Completed successes, non-transient failures, and unknown external outcomes keep
    their existing identity forever.
    """

    logical_stage_dir.mkdir(parents=True, exist_ok=True)
    lock_path = logical_stage_dir.parent / f".{logical_stage_dir.name}.attempts.lock"
    with FileLock(str(lock_path)):
        ledger = _attempt_ledger_core(logical_stage_dir, integrity_key)
        attempts = [dict(item) for item in ledger["attempts"] if isinstance(item, dict)]
        known_ids = {str(item.get("attempt_id") or "") for item in attempts}
        if "initial" not in known_ids:
            attempts.insert(
                0,
                {
                    "attempt_id": "initial",
                    "relative_path": ".",
                    "created_at": utc_now(),
                    "reason": "initial_execution",
                },
            )
        attempts_dir = logical_stage_dir / "attempts"
        if attempts_dir.exists():
            for path in sorted(attempts_dir.glob("retry_[0-9][0-9]")):
                if path.name not in {str(item.get("attempt_id") or "") for item in attempts}:
                    attempts.append(
                        {
                            "attempt_id": path.name,
                            "relative_path": str(Path("attempts") / path.name),
                            "created_at": utc_now(),
                            "reason": "recovered_existing_attempt",
                        }
                    )
        attempts.sort(
            key=lambda item: (
                0
                if str(item.get("attempt_id") or "") == "initial"
                else int(str(item.get("attempt_id") or "retry_00").rsplit("_", 1)[-1])
            )
        )
        snapshots: list[dict[str, Any]] = []
        for item in attempts:
            attempt_id = str(item.get("attempt_id") or "initial")
            snapshot = _governed_attempt_snapshot(
                _attempt_path(logical_stage_dir, attempt_id),
                integrity_key,
            )
            item.update(snapshot)
            snapshots.append(snapshot)

        current = attempts[-1]
        current_id = str(current.get("attempt_id") or "initial")
        current_status = str(current.get("status") or "pending")
        created = False
        recovery_count = sum(
            1 for item in attempts if str(item.get("attempt_id") or "").startswith("retry_")
        )
        if (
            current_status == "blocked_model_unavailable"
            and bool(current.get("retryable"))
            and recovery_count < max(0, max_recovery_attempts)
        ):
            current_id = f"retry_{recovery_count + 1:02d}"
            current_path = _attempt_path(logical_stage_dir, current_id)
            current_path.mkdir(parents=True, exist_ok=True)
            current = {
                "attempt_id": current_id,
                "relative_path": str(Path("attempts") / current_id),
                "created_at": utc_now(),
                "reason": "completed_transient_model_failure",
                "predecessor_attempt_id": str(attempts[-1].get("attempt_id") or "initial"),
                "predecessor_failure_kind": str(attempts[-1].get("failure_kind") or ""),
                "status": "pending",
                "failure_kind": "",
                "model_cost_usd": 0.0,
                "call_id": "",
                "permit_id": "",
                "retryable": False,
            }
            attempts.append(current)
            created = True

        ledger["attempts"] = attempts
        ledger["updated_at"] = utc_now()
        _write_attempt_ledger(logical_stage_dir, integrity_key, ledger)
        prior_cost = sum(
            float(item.get("model_cost_usd") or 0.0)
            for item in attempts
            if str(item.get("attempt_id") or "") != current_id
        )
        return {
            "attempt_id": current_id,
            "attempt_dir": str(_attempt_path(logical_stage_dir, current_id)),
            "status": str(current.get("status") or "pending"),
            "failure_kind": str(current.get("failure_kind") or ""),
            "created": created,
            "recovery_attempt_count": recovery_count + (1 if created else 0),
            "prior_model_cost_usd": round(prior_cost, 10),
        }


def _record_governed_stage_attempt(
    *,
    logical_stage_dir: Path,
    attempt_id: str,
    integrity_key: bytes,
) -> dict[str, Any]:
    lock_path = logical_stage_dir.parent / f".{logical_stage_dir.name}.attempts.lock"
    with FileLock(str(lock_path)):
        ledger = _attempt_ledger_core(logical_stage_dir, integrity_key)
        snapshot = _governed_attempt_snapshot(
            _attempt_path(logical_stage_dir, attempt_id),
            integrity_key,
        )
        for item in ledger["attempts"]:
            if isinstance(item, dict) and str(item.get("attempt_id") or "") == attempt_id:
                item.update(snapshot)
                item["completed_at"] = utc_now()
                break
        ledger["updated_at"] = utc_now()
        _write_attempt_ledger(logical_stage_dir, integrity_key, ledger)
        return snapshot


def _context_payload(context: ContextEnvelope) -> dict[str, Any]:
    return {
        "context_id": context.context_id,
        "dossier_id": context.dossier_id,
        "task_id": context.task_id,
        "sequence_no": context.sequence_no,
        "evidence_ids": list(context.evidence_ids),
        "chunks": [
            {
                "chunk_id": chunk.chunk_id,
                "evidence_ids": list(chunk.evidence_ids),
                "source_ref": chunk.source_ref,
                "text": chunk.text,
                "observation_id": chunk.observation_id,
                "content_sha256": chunk.content_sha256,
            }
            for chunk in context.chunks
        ],
        "receipt": {
            "receipt_sha256": context.receipt.receipt_sha256,
            "chunk_ids": list(context.receipt.chunk_ids),
            "source_refs": list(context.receipt.source_refs),
            "evidence_ids": list(context.receipt.evidence_ids),
        },
    }


def _governed_source_document_chunks(
    *,
    source_document_chunks: list[dict[str, Any]],
    source_chunk_ids: list[str],
    context: ContextEnvelope,
) -> list[dict[str, Any]]:
    """Materialize only source chunks admitted by the governed context allocator."""

    selected_ids = {str(value) for value in source_chunk_ids if str(value)}
    originals = {
        str(item.get("chunk_id") or item.get("id") or ""): item
        for item in source_document_chunks
        if isinstance(item, dict)
    }
    governed: list[dict[str, Any]] = []
    for chunk in context.chunks:
        if chunk.chunk_id not in selected_ids:
            continue
        original = originals.get(chunk.chunk_id) or {}
        governed.append(
            {
                **original,
                "chunk_id": chunk.chunk_id,
                "document_id": str(
                    original.get("document_id")
                    or (chunk.evidence_ids[0] if chunk.evidence_ids else chunk.chunk_id)
                ),
                "evidence_ids": list(chunk.evidence_ids),
                "source_url": str(original.get("source_url") or chunk.source_ref),
                "text": chunk.text,
                "content_sha256": chunk.content_sha256,
            }
        )
    return governed


def _context_observations(
    context: ContextEnvelope,
    chunk_ids: list[str] | tuple[str, ...],
) -> list[Observation]:
    requested = set(chunk_ids)
    chunks = [chunk for chunk in context.chunks if chunk.chunk_id in requested]
    if {chunk.chunk_id for chunk in chunks} != requested:
        raise ValueError("governed stage requested chunks outside the selected context")
    return [
        Observation(
            dossier_id=context.dossier_id,
            observation_id=chunk.observation_id,
            evidence_ids=chunk.evidence_ids,
            chunk_id=chunk.chunk_id,
            text=chunk.text,
            source_ref=chunk.source_ref,
        )
        for chunk in chunks
    ]


def _output_observation(
    *,
    dossier_id: str,
    label: str,
    payload: dict[str, Any],
) -> Observation:
    evidence_id = _stable_id("governed_output_evidence_", {"label": label, "payload": payload})
    return Observation(
        dossier_id=dossier_id,
        observation_id=_stable_id("governed_output_observation_", {"label": label}),
        evidence_ids=(evidence_id,),
        chunk_id=_stable_id("governed_output_chunk_", {"label": label}),
        text=json.dumps(payload, ensure_ascii=False, sort_keys=True),
        source_ref=f"urn:getinfo:task11:{label}",
    )


def _build_governed_context(
    *,
    signal_context: dict[str, Any],
    source_document_chunks: list[dict[str, Any]],
    expert_corpus_documents: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]], ContextEnvelope, dict[str, Any]]:
    dossier_id = str(signal_context.get("dossier_id") or "").strip() or _stable_id(
        "dossier_expert_lens_",
        {
            "title": signal_context.get("title"),
            "source_chunk_ids": [chunk.get("chunk_id") for chunk in source_document_chunks],
        },
    )
    for index, document in enumerate(expert_corpus_documents):
        if document.get("method_evidence_eligible") is not True:
            continue
        if str(document.get("corpus_role") or "") == "profile_discovery_seed":
            continue
        if not str(document.get("text") or document.get("abstract_or_summary") or "").strip():
            raise ValueError(f"eligible expert_corpus_documents[{index}] lacks fetched text")
        if not str(document.get("source_url") or "").strip() or not str(
            document.get("evidence_id") or document.get("source_id") or ""
        ).strip():
            raise ValueError(f"eligible expert_corpus_documents[{index}] lacks source or evidence identity")
    all_expert_chunks = build_source_chunks_from_expert_corpus(
        expert_corpus_documents,
        max_chunks=max(80, len(expert_corpus_documents) * 8),
    )
    selected_records, compaction_manifest = _compact_governed_records(
        signal_context=signal_context,
        source_document_chunks=source_document_chunks,
        expert_chunks=all_expert_chunks,
    )
    observations = [
        Observation(
            dossier_id=dossier_id,
            observation_id=_stable_id(
                "observation_",
                {
                    "chunk_id": record["canonical_chunk_id"],
                    "evidence_ids": record["evidence_ids"],
                    "content_sha256": record["content_sha256"],
                },
            ),
            evidence_ids=tuple(record["evidence_ids"]),
            chunk_id=str(record["canonical_chunk_id"]),
            text=str(record["text"]),
            source_ref=str(record["source_ref"]),
        )
        for record in selected_records
    ]
    selected_chunk_ids = {str(record["canonical_chunk_id"]) for record in selected_records}
    source_chunk_ids = [
        str(record["canonical_chunk_id"])
        for record in selected_records
        if record["kind"] == "source"
    ]
    expert_chunks: list[dict[str, Any]] = []
    for record in selected_records:
        if record["kind"] != "expert":
            continue
        expert_chunk = dict(record["raw"])
        expert_chunk.update(
            {
                "chunk_id": record["canonical_chunk_id"],
                "text": record["text"],
                "source_url": record["source_ref"],
                "evidence_id": record["evidence_ids"][0],
                "document_id": record["document_ids"][0] if record["document_ids"] else expert_chunk.get("document_id"),
                "compacted_alias_chunk_ids": list(record["alias_chunk_ids"]),
            }
        )
        expert_chunks.append(expert_chunk)
    expert_chunks.sort(key=lambda item: (str(item.get("lens_id") or ""), str(item.get("chunk_id") or "")))
    evidence_ids = tuple(sorted({value for item in observations for value in item.evidence_ids}))
    total_chars = sum(len(item.text) for item in observations)
    total_tokens = sum((len(item.text) + 3) // 4 for item in observations)
    policy = compaction_manifest["policy"]
    if total_chars > policy["max_chars"] or len(observations) > policy["max_chunks"]:
        raise ValueError("compacted operator-selection context exceeds expert_lens_pack")
    task = TaskNode(
        task_id=_stable_id("task_research_operators_", {"dossier_id": dossier_id, "chunks": sorted(selected_chunk_ids)}),
        dossier_id=dossier_id,
        objective="Select and govern evidence-backed research operators for this dossier.",
        task_type="research_operator_selection",
        evidence_ids=evidence_ids,
        required_output_fields=("operator_selection", "contributions", "debate"),
    )
    context = ContextAllocator().allocate(
        task=task,
        observations=observations,
        budget=ContextBudget(
            max_chars=int(policy["max_chars"]),
            max_chunks=int(policy["max_chunks"]),
            max_tokens=max(total_tokens + 1, int(policy["max_tokens"])),
        ),
        sequence_no=int(signal_context.get("context_sequence_no") or 0),
    )
    if set(context.receipt.chunk_ids) != selected_chunk_ids:
        raise ValueError("governed context did not preserve every selected exact evidence chunk")
    governed_signal = {
        **signal_context,
        "dossier_id": dossier_id,
        "as_of": str(signal_context.get("as_of") or date.today().isoformat()),
        "source_chunk_ids": source_chunk_ids,
        "context_compaction_manifest_sha256": compaction_manifest["manifest_sha256"],
    }
    return governed_signal, expert_chunks, context, compaction_manifest


def _validated_execution(
    output: dict[str, Any],
    *,
    governance_status: str = "completed_validated",
) -> tuple[str, bool]:
    if governance_status != "completed_validated":
        return governance_status, True
    trace = output.get("_ai") if isinstance(output.get("_ai"), dict) else {}
    status = str(trace.get("status") or "unknown")
    fallback_used = bool(trace.get("fallback_used")) or status != "pass"
    return ("completed_validated" if status == "pass" else status), fallback_used


def _legacy_lens_output(
    *,
    contribution: OperatorContribution,
    profile_id: str,
) -> dict[str, Any]:
    typed = contribution.to_dict()
    experiment = contribution.experiment.to_dict()
    output: dict[str, Any] = {
        **typed,
        "lens_id": profile_id,
        "answer_markdown": "\n\n".join([contribution.mechanism, contribution.hypothesis]),
        "key_claims": [claim.to_dict() for claim in contribution.claims],
        "research_hypotheses": [{"hypothesis": contribution.hypothesis}],
        "experiment_ideas": [experiment],
        "method_transfer": [{"next_question": value} for value in contribution.next_questions],
        "cognitive_operator_output": {
            "operator_id": contribution.operator_id,
            "research_object": contribution.research_object_kind,
            "operator_steps": list(experiment["variables"]),
            "unique_contribution": contribution.mechanism,
            "experiment_shape": experiment,
            "falsification": list(experiment["falsifiers"]),
        },
        "blind_spots": [{"uncertainty": value} for value in contribution.uncertainty]
        + [{"conflict": value} for value in contribution.conflicts],
        "source_urls": [citation.source_url for citation in contribution.corpus_citations],
        "uncertainty": list(contribution.uncertainty),
    }
    return output


def _legacy_debate_output(
    *,
    debate: OperatorDebate,
) -> dict[str, Any]:
    typed = debate.to_dict()
    return {
        **typed,
        "disagreement": typed["disagreements"],
        "winning_lens_contributions": typed["winning_contribution_fragments"],
        "rejected_lens_claims": typed["rejected_claims"],
        "next_exploration_tasks": [
            {
                "task": item["text"],
                "operator_ids": item["operator_ids"],
                "evidence_chunk_ids": item["evidence_chunk_ids"],
            }
            for item in typed["next_questions"]
        ],
        "critic_score": typed["critic"],
    }


def _analysis_from_validated_outputs(
    *,
    neutral_output: dict[str, Any],
    lens_outputs: list[dict[str, Any]],
    debate_output: dict[str, Any],
    operator_selection: dict[str, Any],
    contributions: tuple[OperatorContribution, ...],
    debate: OperatorDebate,
) -> dict[str, Any]:
    hypotheses = [{"hypothesis": item.hypothesis} for item in contributions]
    method_transfer = [
        {"operator_id": item.operator_id, "next_question": question}
        for item in contributions
        for question in item.next_questions
    ]
    failure_modes = [
        *debate_output.get("blind_spots", []),
        *debate_output.get("rejected_claims", []),
        *[item for output in lens_outputs for item in _coerce_list(output.get("blind_spots"))],
    ]
    return {
        "research_problem_reframe": neutral_output.get("research_problem_reframe") or neutral_output.get("answer_markdown"),
        "novelty_gap_map": debate_output.get("consensus", []),
        "invention_hypotheses": hypotheses,
        "experiment_blueprints": debate_output.get("combined_experiments", []),
        "method_transfer_candidates": method_transfer,
        "failure_modes": failure_modes,
        "next_exploration_tasks": debate_output.get("next_exploration_tasks", []),
        "lens_trace": {
            "operator_ids": [item.operator_id for item in contributions],
            "source_contribution_ids": [item.contribution_id for item in contributions],
            "context_receipt_sha256": contributions[0].context_receipt_sha256 if contributions else "",
        },
        "operator_selection": operator_selection,
        "contributions": [item.to_dict() for item in contributions],
        "operator_debate": debate.to_dict(),
        "source_urls": list(
            dict.fromkeys(
                citation.source_url
                for contribution in contributions
                for citation in contribution.corpus_citations
            )
        ),
    }


def run_expert_lens_depth_iteration(
    *,
    signal_context: dict[str, Any],
    expert_corpus_documents: list[dict[str, Any]],
    source_document_chunks: list[dict[str, Any]],
    idea_signatures: list[dict[str, Any]],
    artifact_dir: str | Path,
    run_id: str,
    profiles: list[dict[str, Any]] | None = None,
    mode: str = "dynamic",
    ai_runner: AIRunner = run_ai_json_agent,
    timeout: float = 900.0,
    min_lenses: int = 3,
    max_lenses: int = 6,
    loop_history: list[dict[str, Any]] | None = None,
    iteration_id: str = "latest",
    integrity_key: bytes | None = None,
    max_model_cost_usd: float = 1.0,
    require_explicit_topic_id: bool = False,
) -> dict[str, Any]:
    """Run one executable Expert Lens RAG + Debate depth iteration.

    This runner does not fake success. If AI credentials are missing, the AI
    outputs carry fallback/skipped status, live_execution_trace fails, and the
    evaluator emits concrete next loop tasks.
    """

    explicit_topic_id = str(signal_context.get("topic_id") or "").strip()
    if require_explicit_topic_id and not explicit_topic_id:
        raise ValueError("explicit topic_id is required for Expert Lens state generation")

    artifact_root = Path(artifact_dir)
    run_artifact_dir = artifact_root / "expert-lens-depth-run" / iteration_id
    run_artifact_dir.mkdir(parents=True, exist_ok=True)
    profiles = profiles if profiles is not None else load_expert_lens_profiles()
    execution_trace: list[dict[str, Any]] = []
    governed_executions: list[dict[str, Any]] = []
    try:
        governed_signal, expert_chunks, context, context_compaction = _build_governed_context(
            signal_context=signal_context,
            source_document_chunks=source_document_chunks,
            expert_corpus_documents=expert_corpus_documents,
        )
    except ValueError as exc:
        return _write_governance_blocked_artifacts(
            artifact_root=artifact_root,
            run_artifact_dir=run_artifact_dir,
            run_id=run_id,
            iteration_id=iteration_id,
            reason="invalid_governed_context",
            detail=str(exc),
            expert_corpus_documents=expert_corpus_documents,
            source_document_chunks=source_document_chunks,
            idea_signatures=idea_signatures,
            loop_history=loop_history,
        )
    compaction_path = run_artifact_dir / "governance" / "context-compaction.json"
    write_json(compaction_path, context_compaction)
    governed_context = {
        **_context_payload(context),
        "compaction_manifest_path": str(compaction_path),
        "compaction_manifest_sha256": context_compaction["manifest_sha256"],
    }
    governed_source_chunks = _governed_source_document_chunks(
        source_document_chunks=source_document_chunks,
        source_chunk_ids=list(governed_signal["source_chunk_ids"]),
        context=context,
    )
    try:
        research_operators = build_research_operators(
            profiles=profiles,
            expert_chunks=expert_chunks,
            as_of=str(governed_signal["as_of"]),
        )
        selection = select_research_operators(
            dossier_id=context.dossier_id,
            signal_context=governed_signal,
            research_operators=research_operators,
            context=context,
            min_operators=min_lenses,
            max_operators=max_lenses,
        )
        operator_tasks = build_operator_tasks(
            selection=selection,
            research_operators=research_operators,
            context=context,
            signal_context=governed_signal,
        )
        workflow = build_expert_lens_rag_workflow(
            signal_context=governed_signal,
            profiles=profiles,
            expert_documents=expert_chunks,
            context_envelope=context,
            min_lenses=min_lenses,
            max_lenses=max_lenses,
        )
    except ValueError as exc:
        return _write_governance_blocked_artifacts(
            artifact_root=artifact_root,
            run_artifact_dir=run_artifact_dir,
            run_id=run_id,
            iteration_id=iteration_id,
            reason="operator_selection_validation_failed",
            detail=str(exc),
            governed_context=governed_context,
            expert_corpus_documents=expert_corpus_documents,
            source_document_chunks=source_document_chunks,
            idea_signatures=idea_signatures,
            loop_history=loop_history,
        )
    if selection.status != "ready" or len(selection.selected_operator_ids) < 3 or len(workflow["lens_packets"]) < 3:
        gap = selection.coverage_gap.to_dict() if selection.coverage_gap is not None else {}
        return _write_governance_blocked_artifacts(
            artifact_root=artifact_root,
            run_artifact_dir=run_artifact_dir,
            run_id=run_id,
            iteration_id=iteration_id,
            reason="insufficient_evidence_backed_operators",
            detail=json.dumps(gap, ensure_ascii=False, sort_keys=True) or "Fewer than three governed operators are available.",
            workflow=workflow,
            governed_context=governed_context,
            expert_corpus_documents=expert_corpus_documents,
            source_document_chunks=source_document_chunks,
            idea_signatures=idea_signatures,
            loop_history=loop_history,
        )

    preflight = _dynamic_provider_preflight(
        [
            workflow["neutral_baseline"]["agent_id"],
            "expert_lens_worker",
            "expert_lens_cross_debate_critic",
        ],
        mode=mode,
        ai_runner=ai_runner,
    )
    if preflight.get("status") == "blocked":
        return _write_provider_blocked_artifacts(
            artifact_root=artifact_root,
            run_artifact_dir=run_artifact_dir,
            run_id=run_id,
            iteration_id=iteration_id,
            workflow=workflow,
            signal_context=signal_context,
            expert_corpus_documents=expert_corpus_documents,
            source_document_chunks=source_document_chunks,
            idea_signatures=idea_signatures,
            preflight=preflight,
            governed_context=governed_context,
        )

    try:
        harness_integrity_key = _resolve_integrity_key(integrity_key)
    except ValueError as exc:
        return _write_governance_blocked_artifacts(
            artifact_root=artifact_root,
            run_artifact_dir=run_artifact_dir,
            run_id=run_id,
            iteration_id=iteration_id,
            reason="governed_execution_configuration_failed",
            detail=str(exc),
            workflow=workflow,
            governed_context=governed_context,
            expert_corpus_documents=expert_corpus_documents,
            source_document_chunks=source_document_chunks,
            idea_signatures=idea_signatures,
            loop_history=loop_history,
        )
    required_model_calls = len(workflow["lens_packets"]) + 2
    if max_model_cost_usd < _FIXED_MODEL_CALL_COST_USD * required_model_calls:
        return _write_governance_blocked_artifacts(
            artifact_root=artifact_root,
            run_artifact_dir=run_artifact_dir,
            run_id=run_id,
            iteration_id=iteration_id,
            reason="governed_execution_budget_insufficient",
            detail=(
                "Task 11 requires bounded budget for baseline, every selected operator, and debate "
                f"({required_model_calls} governed calls)."
            ),
            workflow=workflow,
            governed_context=governed_context,
            expert_corpus_documents=expert_corpus_documents,
            source_document_chunks=source_document_chunks,
            idea_signatures=idea_signatures,
            loop_history=loop_history,
        )
    remaining_cost_usd = max_model_cost_usd

    neutral_contract = _contract(workflow["neutral_baseline"]["required_output_fields"])
    neutral_observations = _context_observations(context, governed_signal["source_chunk_ids"])
    neutral_output, neutral_context, neutral_governance = _governed_ai_call(
        stage="neutral_baseline",
        dossier_id=context.dossier_id,
        observations=neutral_observations,
        ai_runner=ai_runner,
        agent_id=workflow["neutral_baseline"]["agent_id"],
        task=workflow["neutral_baseline"]["task"],
        evidence_pack={
            "signal_context": governed_signal,
            "source_document_chunks": governed_source_chunks,
        },
        output_contract=neutral_contract,
        artifact_dir=run_artifact_dir,
        run_id=run_id,
        mode=mode,
        fallback={field: [] if field.endswith("s") else "" for field in neutral_contract["required_fields"]},
        timeout=timeout,
        integrity_key=harness_integrity_key,
        max_cost_usd=remaining_cost_usd,
    )
    governed_executions.append(neutral_governance)
    remaining_cost_usd -= float(
        neutral_governance.get("logical_stage_model_cost_usd")
        or neutral_governance["model_cost_usd"]
    )
    neutral_output = _normalize_ai_output_shape(
        neutral_output,
        list_fields=["key_claims", "research_hypotheses", "experiment_ideas", "source_urls"],
    )
    execution_trace.append(_ai_event(workflow["neutral_baseline"]["agent_id"], neutral_output))
    neutral_status, neutral_fallback = _validated_execution(
        neutral_output,
        governance_status=str(neutral_governance["status"]),
    )
    if neutral_status != "completed_validated" or neutral_fallback:
        neutral_ai = neutral_output.get("_ai") if isinstance(neutral_output.get("_ai"), dict) else {}
        provider_blocked = str(neutral_ai.get("status") or "") in {
            "skipped_missing_credentials",
            "skipped",
        }
        return _write_governance_blocked_artifacts(
            artifact_root=artifact_root,
            run_artifact_dir=run_artifact_dir,
            run_id=run_id,
            iteration_id=iteration_id,
            reason="ai_provider_missing_credentials" if provider_blocked else "neutral_baseline_not_validated",
            detail=f"neutral baseline status: {neutral_status}",
            workflow=workflow,
            governed_context=governed_context,
            neutral_output=neutral_output,
            expert_corpus_documents=expert_corpus_documents,
            source_document_chunks=source_document_chunks,
            idea_signatures=idea_signatures,
            loop_history=loop_history,
            execution_trace=execution_trace,
            governed_executions=governed_executions,
        )

    lens_outputs: list[dict[str, Any]] = []
    contributions: list[OperatorContribution] = []
    operator_by_id = {item.operator_id: item for item in research_operators}
    task_by_id = {item.operator_id: item for item in operator_tasks if not item.neutral_baseline}
    for packet in workflow["lens_packets"]:
        lens_contract = _contract(packet["required_output_fields"])
        operator_id = str(packet.get("operator_id") or "")
        task = task_by_id.get(operator_id)
        research_operator = operator_by_id.get(operator_id)
        if task is None or research_operator is None:
            return _write_governance_blocked_artifacts(
                artifact_root=artifact_root,
                run_artifact_dir=run_artifact_dir,
                run_id=run_id,
                iteration_id=iteration_id,
                reason="operator_contribution_validation_failed",
                detail=f"workflow packet references unknown operator {operator_id}",
                workflow=workflow,
                governed_context=governed_context,
                neutral_output=neutral_output,
                lens_outputs=lens_outputs,
                contributions=tuple(contributions),
                expert_corpus_documents=expert_corpus_documents,
                source_document_chunks=source_document_chunks,
                idea_signatures=idea_signatures,
                loop_history=loop_history,
                execution_trace=execution_trace,
                governed_executions=governed_executions,
            )
        operator_observations = _context_observations(context, task.required_evidence_chunk_ids)
        lens_output, operator_context, operator_governance = _governed_ai_call(
            stage=f"operator:{operator_id}",
            dossier_id=context.dossier_id,
            observations=operator_observations,
            ai_runner=ai_runner,
            agent_id="expert_lens_worker",
            task=packet["task"],
            evidence_pack={
                "signal_context": governed_signal,
                "source_document_chunks": governed_source_chunks,
                "expert_corpus_chunks": packet.get("expert_corpus_chunks") or [],
                "lens_packet": packet,
            },
            output_contract=lens_contract,
            artifact_dir=run_artifact_dir,
            run_id=run_id,
            mode=mode,
            fallback={field: [] if field.endswith("s") else "" for field in lens_contract["required_fields"]},
            timeout=timeout,
            integrity_key=harness_integrity_key,
            max_cost_usd=remaining_cost_usd,
        )
        governed_executions.append(operator_governance)
        remaining_cost_usd -= float(
            operator_governance.get("logical_stage_model_cost_usd")
            or operator_governance["model_cost_usd"]
        )
        execution_trace.append(_ai_event("expert_lens_worker", lens_output))
        runtime_task = replace(
            task,
            required_evidence_chunk_ids=operator_context.receipt.chunk_ids,
            context_id=operator_context.context_id,
            context_receipt_sha256=operator_context.receipt.receipt_sha256,
        )
        status, fallback_used = _validated_execution(
            lens_output,
            governance_status=str(operator_governance["status"]),
        )
        try:
            contribution = validate_operator_contribution(
                lens_output,
                task=runtime_task,
                research_operator=research_operator,
                execution_status=status,
                fallback_used=fallback_used,
            )
        except ValueError as exc:
            return _write_governance_blocked_artifacts(
                artifact_root=artifact_root,
                run_artifact_dir=run_artifact_dir,
                run_id=run_id,
                iteration_id=iteration_id,
                reason="operator_contribution_validation_failed",
                detail=f"{operator_id}: {exc}",
                workflow=workflow,
                governed_context=governed_context,
                neutral_output=neutral_output,
                lens_outputs=lens_outputs,
                contributions=tuple(contributions),
                expert_corpus_documents=expert_corpus_documents,
                source_document_chunks=source_document_chunks,
                idea_signatures=idea_signatures,
                loop_history=loop_history,
                execution_trace=execution_trace,
                governed_executions=governed_executions,
            )
        contributions.append(contribution)
        lens_outputs.append(
            _legacy_lens_output(
                contribution=contribution,
                profile_id=str(packet["lens_id"]),
            )
        )

    typed_contributions = tuple(contributions)
    workflow["contributions"] = [item.to_dict() for item in typed_contributions]
    debate_task = build_operator_debate_prompt(
        signal_context=governed_signal,
        neutral_baseline=neutral_output,
        contributions=typed_contributions,
        context=context,
    )
    debate_contract = _contract(
        [
            "debate_id",
            "context_id",
            "context_receipt_sha256",
            "consensus",
            "disagreements",
            "rejected_claims",
            "blind_spots",
            "combined_experiments",
            "operator_contribution_matrix",
            "winning_contribution_fragments",
            "next_questions",
            "critic",
            "source_contribution_ids",
        ]
    )
    debate_chunk_ids = list(governed_signal["source_chunk_ids"])
    debate_chunk_ids.extend(
        chunk_id
        for contribution in typed_contributions
        for chunk_id in contribution.evidence_chunk_ids
    )
    debate_observations = _context_observations(context, list(dict.fromkeys(debate_chunk_ids)))
    debate_observations.append(
        _output_observation(
            dossier_id=context.dossier_id,
            label="neutral_baseline",
            payload=neutral_output,
        )
    )
    debate_observations.extend(
        _output_observation(
            dossier_id=context.dossier_id,
            label=contribution.contribution_id,
            payload=contribution.to_dict(),
        )
        for contribution in typed_contributions
    )
    debate_output, debate_context, debate_governance = _governed_ai_call(
        stage="operator_debate",
        dossier_id=context.dossier_id,
        observations=debate_observations,
        ai_runner=ai_runner,
        agent_id="expert_lens_cross_debate_critic",
        task=debate_task,
        evidence_pack={
            "signal_context": governed_signal,
            "neutral_output": neutral_output,
            "contributions": [item.to_dict() for item in typed_contributions],
        },
        output_contract=debate_contract,
        artifact_dir=run_artifact_dir,
        run_id=run_id,
        mode=mode,
        fallback={field: [] for field in debate_contract["required_fields"]},
        timeout=timeout,
        integrity_key=harness_integrity_key,
        max_cost_usd=remaining_cost_usd,
        reasoning_tier="xhigh",
    )
    governed_executions.append(debate_governance)
    execution_trace.append(_ai_event("expert_lens_cross_debate_critic", debate_output, critic=True))
    debate_status, debate_fallback = _validated_execution(
        debate_output,
        governance_status=str(debate_governance["status"]),
    )
    try:
        typed_debate = validate_operator_debate(
            debate_output,
            contributions=typed_contributions,
            context=debate_context,
            debate_model_status=debate_status,
            debate_fallback_used=debate_fallback,
            critic_model_status=debate_status,
            critic_fallback_used=debate_fallback,
        )
    except ValueError as exc:
        return _write_governance_blocked_artifacts(
            artifact_root=artifact_root,
            run_artifact_dir=run_artifact_dir,
            run_id=run_id,
            iteration_id=iteration_id,
            reason="operator_debate_validation_failed",
            detail=str(exc),
            workflow=workflow,
            governed_context=governed_context,
            neutral_output=neutral_output,
            lens_outputs=lens_outputs,
            contributions=typed_contributions,
            debate_output=debate_output,
            expert_corpus_documents=expert_corpus_documents,
            source_document_chunks=source_document_chunks,
            idea_signatures=idea_signatures,
            loop_history=loop_history,
            execution_trace=execution_trace,
            governed_executions=governed_executions,
        )
    validated_debate_output = _legacy_debate_output(
        debate=typed_debate,
    )
    workflow["debate"] = typed_debate.to_dict()
    analysis_artifact = _analysis_from_validated_outputs(
        neutral_output=neutral_output,
        lens_outputs=lens_outputs,
        debate_output=validated_debate_output,
        operator_selection=selection.to_dict(),
        contributions=typed_contributions,
        debate=typed_debate,
    )

    topic_id = explicit_topic_id
    if not topic_id:
        topic_id = "topic_" + _canonical_sha256(
            {
                "title": str(signal_context.get("title") or ""),
                "topics": list(signal_context.get("topics") or []),
            }
        )[:24]
    dossier_snapshot_sha256 = str(
        signal_context.get("dossier_snapshot_sha256") or ""
    ).strip()
    if not dossier_snapshot_sha256:
        dossier_snapshot_sha256 = _canonical_sha256(
            {
                "dossier_id": context.dossier_id,
                "signal": {
                    "title": str(signal_context.get("title") or ""),
                    "summary": str(signal_context.get("summary") or ""),
                    "topics": list(signal_context.get("topics") or []),
                    "source_url": str(signal_context.get("source_url") or ""),
                    "as_of": str(signal_context.get("as_of") or ""),
                },
                "context_receipt_sha256": context.receipt.receipt_sha256,
            }
        )
    state_binding = {
        "run_id": str(signal_context.get("run_id") or run_id),
        "execution_run_id": run_id,
        "iteration_id": iteration_id,
        "topic_id": topic_id,
        "dossier_id": context.dossier_id,
        "dossier_snapshot_sha256": dossier_snapshot_sha256,
        "context_compaction_manifest_sha256": context_compaction["manifest_sha256"],
    }
    state_attestation = {
        "schema_version": 1,
        "state_binding": state_binding,
        "analysis_artifact_sha256": _canonical_sha256(analysis_artifact),
    }
    state = {
        "state_binding": state_binding,
        "state_binding_hmac_sha256": _state_binding_hmac(
            harness_integrity_key,
            state_binding,
        ),
        "state_attestation": state_attestation,
        "state_attestation_hmac_sha256": _state_binding_hmac(
            harness_integrity_key,
            state_attestation,
        ),
        "workflow": workflow,
        "context_envelope": governed_context,
        "context_compaction": context_compaction,
        "operator_selection": selection.to_dict(),
        "contributions": [item.to_dict() for item in typed_contributions],
        "operator_debate": typed_debate.to_dict(),
        "neutral_output": neutral_output,
        "lens_outputs": lens_outputs,
        "debate_output": validated_debate_output,
        "analysis_artifact": analysis_artifact,
        "expert_corpus_documents": expert_corpus_documents,
        "source_document_chunks": source_document_chunks,
        "idea_signatures": idea_signatures,
        "loop_history": loop_history or [],
        "execution_trace": execution_trace,
        "governed_executions": governed_executions,
    }
    write_json(run_artifact_dir / "state.json", state)
    write_json(run_artifact_dir / "execution_trace.json", execution_trace)
    write_json(run_artifact_dir / "analysis_artifact.json", analysis_artifact)

    evaluation = evaluate_expert_lens_depth(
        **{
            key: value
            for key, value in state.items()
            if key
            not in {"state_attestation", "state_attestation_hmac_sha256"}
        },
        loop_history_integrity_key=harness_integrity_key,
    )
    evaluation_path = write_depth_loop_evaluation(artifact_root, evaluation, iteration_id=iteration_id)
    provider_summary = _provider_trace_summary(execution_trace)
    write_json(
        artifact_root / "expert-lens-debate.json",
        {
            "status": evaluation["status"],
            "run_id": run_id,
            "iteration_id": iteration_id,
            "overall_score": evaluation["overall_score"],
            "average_score": evaluation["average_score"],
            "lens_count": len(lens_outputs),
            "combined_experiment_count": len(validated_debate_output.get("combined_experiments") or []),
            "next_exploration_task_count": len(validated_debate_output.get("next_exploration_tasks") or []),
            "provider_status": provider_summary["provider_status"],
            "blocked_reason": provider_summary["blocked_reason"],
            "next_action": provider_summary["next_action"],
            "ai_trace_summary": provider_summary,
            "state_path": str(run_artifact_dir / "state.json"),
            "evaluation_path": str(evaluation_path),
        },
    )
    return {
        "status": evaluation["status"],
        "iteration_id": iteration_id,
        "overall_score": evaluation["overall_score"],
        "average_score": evaluation["average_score"],
        "provider_status": provider_summary["provider_status"],
        "blocked_reason": provider_summary["blocked_reason"],
        "state_path": str(run_artifact_dir / "state.json"),
        "evaluation_path": str(evaluation_path),
        "evaluation": evaluation,
    }


def _loop_evidence_identity_ids(
    *,
    expert_corpus_documents: list[dict[str, Any]],
    source_document_chunks: list[dict[str, Any]],
    idea_signatures: list[dict[str, Any]],
) -> set[str]:
    ids: set[str] = set()
    for document in expert_corpus_documents:
        for key in ("id", "document_id", "evidence_id", "source_id"):
            value = document.get(key)
            if value:
                ids.add(str(value))
        document_id = str(document.get("id") or document.get("document_id") or "").strip()
        text = str(document.get("text") or document.get("abstract_or_summary") or "").strip()
        if document_id and text:
            content_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()[:20]
            ids.add(f"{document_id}:content:{content_sha}")
    for chunk in source_document_chunks:
        for key in ("chunk_id", "document_id", "evidence_id"):
            value = chunk.get(key)
            if value:
                ids.add(str(value))
    for signature in idea_signatures:
        for key in ("id", "signature_id"):
            value = signature.get(key)
            if value:
                ids.add(str(value))
    return ids


def _evidence_text(item: dict[str, Any]) -> str:
    for key in (
        "text",
        "full_text",
        "body_text",
        "clean_text",
        "abstract_or_summary",
        "abstract",
        "summary",
        "content",
    ):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return re.sub(r"\s+", " ", value).strip()
    return ""


def _evidence_catalog(
    *,
    expert_corpus_documents: list[dict[str, Any]],
    source_document_chunks: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    catalog: dict[str, list[dict[str, Any]]] = {}
    records: list[tuple[str, dict[str, Any]]] = [
        *(('expert_document', item) for item in expert_corpus_documents if isinstance(item, dict)),
        *(('source_chunk', item) for item in source_document_chunks if isinstance(item, dict)),
    ]
    for kind, item in records:
        text = _evidence_text(item)
        source_ref = str(item.get("source_url") or item.get("url") or "").strip()
        if not text or not source_ref:
            continue
        normalized_content_sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
        raw_text = str(
            item.get("text")
            or item.get("full_text")
            or item.get("body_text")
            or item.get("clean_text")
            or item.get("abstract_or_summary")
            or item.get("abstract")
            or item.get("summary")
            or item.get("content")
            or ""
        ).strip()
        raw_content_sha256 = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
        identities = {
            str(item.get(key)).strip()
            for key in ("id", "chunk_id", "document_id", "evidence_id", "source_id")
            if item.get(key) and str(item.get(key)).strip()
        }
        document_id = str(item.get("id") or item.get("document_id") or "").strip()
        if kind == "expert_document" and document_id:
            identities.add(f"{document_id}:content:{raw_content_sha256[:20]}")
        if not identities:
            continue
        semantic_scope = {
            "kind": kind,
            "lens_id": str(item.get("lens_id") or ""),
            "source_type": str(item.get("document_type") or item.get("source_type") or ""),
            "title": str(item.get("title") or ""),
        }
        record = {
            "identities": sorted(identities),
            "content_sha256": normalized_content_sha256,
            "source_ref": source_ref,
            "semantic_scope": semantic_scope,
            "fingerprint_sha256": _canonical_sha256(
                {
                    "content_sha256": normalized_content_sha256,
                    "source_ref": source_ref,
                    "semantic_scope": semantic_scope,
                }
            ),
        }
        for identity in identities:
            catalog.setdefault(identity, []).append(record)
    return catalog


def _normalized_loop_causal_binding(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    string_fields = (
        "topic_id",
        "dossier_id",
        "dossier_snapshot_sha256",
        "origin_run_id",
        "parent_run_id",
        "iteration_id",
        "iteration_state_binding_sha256",
    )
    normalized: dict[str, Any] = {}
    for field in string_fields:
        field_value = str(value.get(field) or "").strip()
        if not field_value:
            return None
        normalized[field] = field_value
    for digest_field in (
        "dossier_snapshot_sha256",
        "iteration_state_binding_sha256",
    ):
        if not re.fullmatch(r"[0-9a-f]{64}", normalized[digest_field]):
            return None

    task_ids = sorted(
        {
            str(item).strip()
            for item in value.get("exploration_task_ids") or []
            if str(item).strip()
        }
    )
    receipt_ids = sorted(
        {
            str(item).strip()
            for item in value.get("investigation_receipt_ids") or []
            if str(item).strip()
        }
    )
    raw_event_map = value.get("normalized_event_ids_by_task")
    if not task_ids or not receipt_ids or not isinstance(raw_event_map, dict):
        return None
    event_map: dict[str, list[str]] = {}
    for task_id in task_ids:
        event_ids = sorted(
            {
                str(item).strip()
                for item in raw_event_map.get(task_id) or []
                if str(item).strip()
            }
        )
        if not event_ids:
            return None
        event_map[task_id] = event_ids
    if set(str(key) for key in raw_event_map) != set(task_ids):
        return None
    normalized["exploration_task_ids"] = task_ids
    normalized["investigation_receipt_ids"] = receipt_ids
    normalized["normalized_event_ids_by_task"] = event_map
    return normalized


def write_improvement_evidence_bundle(
    *,
    artifact_dir: Path,
    task_id: str,
    new_evidence_ids: list[str],
    expert_corpus_documents: list[dict[str, Any]],
    source_document_chunks: list[dict[str, Any]],
    causal_binding: dict[str, Any] | None = None,
) -> dict[str, str] | None:
    catalog = _evidence_catalog(
        expert_corpus_documents=expert_corpus_documents,
        source_document_chunks=source_document_chunks,
    )
    records: list[dict[str, str]] = []
    fingerprints: dict[str, str] = {}
    ordered_ids = list(
        dict.fromkeys(str(value) for value in new_evidence_ids if str(value).strip())
    )
    for evidence_id in ordered_ids:
        candidates = sorted(
            catalog.get(evidence_id, []),
            key=lambda record: (
                str(record.get("fingerprint_sha256") or ""),
                str(record.get("source_ref") or ""),
            ),
        )
        if not candidates:
            return None
        selected = candidates[0]
        source_url = str(selected.get("source_ref") or "")
        if not source_url.startswith(("http://", "https://")):
            return None
        fingerprint = str(selected.get("fingerprint_sha256") or "")
        content_sha256 = str(selected.get("content_sha256") or "")
        if len(fingerprint) != 64 or len(content_sha256) != 64:
            return None
        fingerprints[evidence_id] = fingerprint
        records.append(
            {
                "evidence_id": evidence_id,
                "source_url": source_url,
                "content_sha256": content_sha256,
                "fingerprint_sha256": fingerprint,
            }
        )
    if not records:
        return None
    normalized_causal_binding = None
    if causal_binding is not None:
        normalized_causal_binding = _normalized_loop_causal_binding(causal_binding)
        if normalized_causal_binding is None:
            return None
    payload = {
        "schema_version": 2 if normalized_causal_binding is not None else 1,
        "status": "completed_validated",
        "task_id": task_id,
        "evidence_ids": ordered_ids,
        "evidence_fingerprints": fingerprints,
        "records": records,
    }
    if normalized_causal_binding is not None:
        payload["causal_binding"] = normalized_causal_binding
    bundle_dir = artifact_dir / "evidence-bundles"
    bundle_dir.mkdir(parents=True, exist_ok=True)
    bundle_path = bundle_dir / f"{_canonical_sha256(payload)[:24]}.json"
    secure_atomic_write_json(bundle_path, payload)
    bundle_bytes = bundle_path.read_bytes()
    return {
        "evidence_bundle_path": str(bundle_path.resolve()),
        "evidence_bundle_sha256": hashlib.sha256(bundle_bytes).hexdigest(),
    }


def _validated_improvement_result(
    *,
    raw: dict[str, Any],
    evaluation: dict[str, Any],
    prior_evidence_ids: set[str],
    receipt_root: Path | None = None,
    expected_causal_binding: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    if raw.get("status") not in {"completed", "pass", "completed_validated"}:
        return None
    completed_tasks = list(
        dict.fromkeys(
            str(value)
            for value in raw.get("completed_task_ids") or raw.get("completed_tasks") or []
            if str(value).strip()
        )
    )
    queued_task_ids = {
        str(task.get("task_id"))
        for task in evaluation.get("next_loop_tasks") or []
        if isinstance(task, dict) and task.get("task_id")
    }
    if not completed_tasks or not set(completed_tasks).issubset(queued_task_ids):
        return None
    documents = raw.get("expert_corpus_documents")
    chunks = raw.get("source_document_chunks")
    signatures = raw.get("idea_signatures")
    if not isinstance(documents, list) or not isinstance(chunks, list) or not isinstance(signatures, list):
        return None
    updated_evidence_ids = _loop_evidence_identity_ids(
        expert_corpus_documents=documents,
        source_document_chunks=chunks,
        idea_signatures=signatures,
    )
    new_evidence_ids = list(
        dict.fromkeys(
            str(value)
            for value in raw.get("new_evidence_ids") or []
            if str(value).strip()
        )
    )
    if (
        not new_evidence_ids
        or not set(new_evidence_ids).issubset(updated_evidence_ids)
        or set(new_evidence_ids) & prior_evidence_ids
    ):
        return None
    evidence_catalog = _evidence_catalog(
        expert_corpus_documents=[dict(item) for item in documents if isinstance(item, dict)],
        source_document_chunks=[dict(item) for item in chunks if isinstance(item, dict)],
    )
    prior_content_sha256s = {
        str(record["content_sha256"])
        for identity in prior_evidence_ids
        for record in evidence_catalog.get(identity, [])
    }
    new_evidence_fingerprints: dict[str, str] = {}
    selected_evidence_records: dict[str, dict[str, Any]] = {}
    claimed_content_sha256s: set[str] = set()
    for evidence_id in new_evidence_ids:
        candidates = [
            record
            for record in evidence_catalog.get(evidence_id, [])
            if not set(record["identities"]).intersection(prior_evidence_ids)
            and record["content_sha256"] not in prior_content_sha256s
        ]
        if not candidates:
            return None
        selected = sorted(
            candidates,
            key=lambda record: (
                str(record["fingerprint_sha256"]),
                str(record["source_ref"]),
            ),
        )[0]
        content_sha256 = str(selected["content_sha256"])
        if content_sha256 in claimed_content_sha256s:
            return None
        claimed_content_sha256s.add(content_sha256)
        new_evidence_fingerprints[evidence_id] = str(selected["fingerprint_sha256"])
        selected_evidence_records[evidence_id] = selected
    receipts = [
        dict(receipt)
        for receipt in raw.get("receipts") or []
        if isinstance(receipt, dict)
        and receipt.get("status") in {"validated", "completed_validated", "pass"}
        and str(receipt.get("task_id") or "") in set(completed_tasks)
    ]
    receipt_evidence_ids = {
        str(value)
        for receipt in receipts
        for value in (receipt.get("evidence_ids") or receipt.get("new_evidence_ids") or [])
        if str(value).strip()
    }
    if not receipts or not set(new_evidence_ids).issubset(receipt_evidence_ids):
        return None
    if receipt_root is None:
        return None
    try:
        trusted_receipt_root = receipt_root.resolve(strict=True)
    except OSError:
        return None
    bundle_covered_evidence_ids: set[str] = set()
    raw_causal_binding = _normalized_loop_causal_binding(
        (raw.get("metadata") or {}).get("causal_binding")
        if isinstance(raw.get("metadata"), dict)
        else None
    )
    for receipt in receipts:
        bundle_path_value = str(receipt.get("evidence_bundle_path") or "").strip()
        bundle_sha256 = str(receipt.get("evidence_bundle_sha256") or "").strip()
        if not bundle_path_value or len(bundle_sha256) != 64:
            return None
        try:
            bundle_path = Path(bundle_path_value).expanduser().resolve(strict=True)
            bundle_path.relative_to(trusted_receipt_root)
            bundle_bytes = bundle_path.read_bytes()
        except (OSError, ValueError):
            return None
        if len(bundle_bytes) > 10_000_000:
            return None
        if not hmac.compare_digest(
            hashlib.sha256(bundle_bytes).hexdigest(),
            bundle_sha256,
        ):
            return None
        try:
            bundle = json.loads(bundle_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        if not isinstance(bundle, dict):
            return None
        bundle_evidence_ids = {
            str(value)
            for value in bundle.get("evidence_ids") or []
            if str(value).strip()
        }
        receipt_ids = {
            str(value)
            for value in (
                receipt.get("evidence_ids")
                or receipt.get("new_evidence_ids")
                or []
            )
            if str(value).strip()
        }
        receipt_task_id = str(receipt.get("task_id") or "")
        is_loop_closure = receipt_task_id == "depth_loop_loop_closure"
        receipt_causal_binding = _normalized_loop_causal_binding(
            receipt.get("causal_binding")
        )
        bundle_causal_binding = _normalized_loop_causal_binding(
            bundle.get("causal_binding")
        )
        expected_schema_version = 2 if is_loop_closure else 1
        if (
            bundle.get("schema_version") != expected_schema_version
            or bundle.get("status") != "completed_validated"
            or str(bundle.get("task_id") or "")
            != receipt_task_id
            or not bundle_evidence_ids
            or bundle_evidence_ids != receipt_ids
            or not bundle_evidence_ids.issubset(set(new_evidence_ids))
        ):
            return None
        if is_loop_closure:
            if (
                expected_causal_binding is None
                or receipt_causal_binding is None
                or bundle_causal_binding is None
                or raw_causal_binding is None
                or receipt_causal_binding != bundle_causal_binding
                or receipt_causal_binding != raw_causal_binding
            ):
                return None
            for field, expected_value in expected_causal_binding.items():
                if (
                    not str(expected_value or "").strip()
                    or str(receipt_causal_binding.get(field) or "")
                    != str(expected_value)
                ):
                    return None
            receipt_investigation_ids = sorted(
                str(value)
                for value in receipt.get("investigation_receipt_ids") or []
                if str(value).strip()
            )
            if receipt_investigation_ids != receipt_causal_binding.get(
                "investigation_receipt_ids"
            ):
                return None
        bundle_fingerprints = {
            str(key): str(value)
            for key, value in (bundle.get("evidence_fingerprints") or {}).items()
            if str(key).strip() and str(value).strip()
        }
        bundle_records = {
            str(record.get("evidence_id") or ""): record
            for record in bundle.get("records") or []
            if isinstance(record, dict) and record.get("evidence_id")
        }
        for evidence_id in bundle_evidence_ids:
            selected = selected_evidence_records.get(evidence_id)
            record = bundle_records.get(evidence_id)
            if (
                selected is None
                or record is None
                or bundle_fingerprints.get(evidence_id)
                != new_evidence_fingerprints.get(evidence_id)
                or str(record.get("fingerprint_sha256") or "")
                != str(selected.get("fingerprint_sha256") or "")
                or str(record.get("content_sha256") or "")
                != str(selected.get("content_sha256") or "")
                or str(record.get("source_url") or "")
                != str(selected.get("source_ref") or "")
                or not str(record.get("source_url") or "").startswith(
                    ("http://", "https://")
                )
            ):
                return None
        bundle_covered_evidence_ids.update(bundle_evidence_ids)
    if not set(new_evidence_ids).issubset(bundle_covered_evidence_ids):
        return None
    return {
        "completed_tasks": completed_tasks,
        "new_evidence_ids": new_evidence_ids,
        "receipts": receipts,
        "expert_corpus_documents": [dict(item) for item in documents if isinstance(item, dict)],
        "source_document_chunks": [dict(item) for item in chunks if isinstance(item, dict)],
        "idea_signatures": [dict(item) for item in signatures if isinstance(item, dict)],
        "new_evidence_fingerprints": new_evidence_fingerprints,
        "metadata": dict(raw.get("metadata") or {}),
    }


def _refresh_iteration_with_loop_history(
    *,
    result: dict[str, Any],
    loop_history: list[dict[str, Any]],
    artifact_dir: str | Path,
    integrity_key: bytes,
) -> dict[str, Any]:
    state_path = Path(str(result.get("state_path") or ""))
    if not state_path.exists():
        return result
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["loop_history"] = loop_history
    write_json(state_path, state)
    evaluation = evaluate_expert_lens_depth(
        **{
            key: value
            for key, value in state.items()
            if key
            not in {"state_attestation", "state_attestation_hmac_sha256"}
        },
        loop_history_integrity_key=integrity_key,
    )
    evaluation_path = write_depth_loop_evaluation(
        artifact_dir,
        evaluation,
        iteration_id=str(result.get("iteration_id") or "latest"),
    )
    refreshed = dict(result)
    refreshed.update(
        {
            "status": evaluation["status"],
            "overall_score": evaluation["overall_score"],
            "average_score": evaluation["average_score"],
            "evaluation_path": str(evaluation_path),
            "evaluation": evaluation,
            "loop_history": loop_history,
        }
    )
    return refreshed


def _non_loop_average_score(evaluation: dict[str, Any]) -> float:
    scores = [
        float(item.get("score") or 0.0)
        for item in evaluation.get("dimensions") or []
        if isinstance(item, dict) and item.get("dimension") != "loop_closure"
    ]
    return sum(scores) / len(scores) if scores else 0.0


_OUTPUT_EVIDENCE_SINGLE_KEYS = frozenset(
    {"chunk_id", "document_id", "evidence_id", "source_id"}
)
_OUTPUT_EVIDENCE_LIST_KEYS = frozenset(
    {
        "chunk_ids",
        "document_ids",
        "evidence_ids",
        "evidence_chunk_ids",
        "source_evidence_ids",
    }
)
_SUBSTANTIVE_EVIDENCE_FIELDS = {
    "neutral_output": (
        "key_claims",
        "research_hypotheses",
        "experiment_ideas",
    ),
    "contributions": (
        "claims",
        "mechanism",
        "hypothesis",
        "experiment",
        "uncertainty",
        "conflicts",
    ),
    "operator_debate": (
        "consensus",
        "disagreements",
        "rejected_claims",
        "blind_spots",
        "combined_experiments",
    ),
    "analysis_artifact": (
        "research_problem_reframe",
        "novelty_gap_map",
        "invention_hypotheses",
        "experiment_blueprints",
        "method_transfer_candidates",
        "failure_modes",
    ),
}
_NON_SUBSTANTIVE_EVIDENCE_SUBTREES = frozenset(
    {
        "citations",
        "corpus_citations",
        "governance",
        "lens_trace",
        "metadata",
        "next_exploration_tasks",
        "next_loop_tasks",
        "next_questions",
        "operator_selection",
        "provenance",
        "receipts",
        "source_inventory",
        "source_inventories",
        "source_urls",
        "sources",
        "trace",
    }
)


def _output_evidence_reference_paths(
    value: Any,
    *,
    path: str,
    references: dict[str, list[str]],
) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else str(key)
            normalized_key = str(key).strip().lower()
            if (
                normalized_key in _NON_SUBSTANTIVE_EVIDENCE_SUBTREES
                or normalized_key.endswith(
                    ("_governance", "_inventory", "_inventories", "_metadata", "_trace")
                )
            ):
                continue
            if key in _OUTPUT_EVIDENCE_SINGLE_KEYS and child:
                references.setdefault(str(child), []).append(child_path)
            elif key in _OUTPUT_EVIDENCE_LIST_KEYS and isinstance(child, list):
                for index, identity in enumerate(child):
                    if identity:
                        references.setdefault(str(identity), []).append(
                            f"{child_path}[{index}]"
                        )
            else:
                _output_evidence_reference_paths(
                    child,
                    path=child_path,
                    references=references,
                )
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _output_evidence_reference_paths(
                child,
                path=f"{path}[{index}]",
                references=references,
            )


def _reanalyzed_new_evidence_references(
    *,
    result: dict[str, Any],
    new_evidence_ids: list[str],
) -> dict[str, list[str]]:
    state_path = Path(str(result.get("state_path") or ""))
    if not state_path.exists():
        return {}
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    output_references: dict[str, list[str]] = {}
    for root_field, substantive_fields in _SUBSTANTIVE_EVIDENCE_FIELDS.items():
        root_value = state.get(root_field)
        containers = root_value if isinstance(root_value, list) else [root_value]
        for index, container in enumerate(containers):
            if not isinstance(container, dict):
                continue
            root_path = (
                f"{root_field}[{index}]"
                if isinstance(root_value, list)
                else root_field
            )
            for substantive_field in substantive_fields:
                _output_evidence_reference_paths(
                    container.get(substantive_field),
                    path=f"{root_path}.{substantive_field}",
                    references=output_references,
                )
    chunk_identity_groups: list[set[str]] = []
    context_envelope = state.get("context_envelope") or {}
    for chunk in context_envelope.get("chunks") or []:
        if not isinstance(chunk, dict):
            continue
        identities = {
            str(chunk.get("chunk_id") or "").strip(),
            *(str(value).strip() for value in chunk.get("evidence_ids") or []),
        }
        identities.discard("")
        if identities:
            chunk_identity_groups.append(identities)
    admitted_context_ids = {
        identity for identities in chunk_identity_groups for identity in identities
    }
    reanalyzed: dict[str, list[str]] = {}
    for new_evidence_id in dict.fromkeys(str(value) for value in new_evidence_ids if value):
        if new_evidence_id not in admitted_context_ids:
            continue
        paths = list(output_references.get(new_evidence_id, []))
        for identities in chunk_identity_groups:
            if new_evidence_id not in identities:
                continue
            for identity in identities:
                paths.extend(output_references.get(identity, []))
        if paths:
            reanalyzed[new_evidence_id] = sorted(set(paths))
    return reanalyzed


def _reanalyzed_new_evidence_ids(
    *,
    result: dict[str, Any],
    new_evidence_ids: list[str],
) -> list[str]:
    return sorted(
        _reanalyzed_new_evidence_references(
            result=result,
            new_evidence_ids=new_evidence_ids,
        )
    )


def _state_projection_sha256(result: dict[str, Any]) -> str:
    state_path = Path(str(result.get("state_path") or ""))
    if not state_path.exists():
        return ""
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    return _depth_state_projection_sha256(state)


def _non_loop_evaluation_sha256(evaluation: dict[str, Any]) -> str:
    return _depth_non_loop_evaluation_sha256(evaluation)


def run_expert_lens_depth_loop(
    *,
    signal_context: dict[str, Any],
    expert_corpus_documents: list[dict[str, Any]],
    source_document_chunks: list[dict[str, Any]],
    idea_signatures: list[dict[str, Any]],
    artifact_dir: str | Path,
    run_id: str,
    profiles: list[dict[str, Any]] | None = None,
    mode: str = "dynamic",
    ai_runner: AIRunner = run_ai_json_agent,
    timeout: float = 900.0,
    min_lenses: int = 3,
    max_lenses: int = 6,
    max_iterations: int = 4,
    iteration_prefix: str = "expert_lens_depth_loop",
    integrity_key: bytes | None = None,
    max_model_cost_usd: float = 1.0,
    require_explicit_topic_id: bool = False,
    initial_loop_history: list[dict[str, Any]] | None = None,
    improvement_executor: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run depth iterations only when a real executor adds receipt-backed evidence."""

    if require_explicit_topic_id and not str(
        signal_context.get("topic_id") or ""
    ).strip():
        raise ValueError("explicit topic_id is required for Expert Lens state generation")
    loop_wall_seconds = float(timeout)
    if not math.isfinite(loop_wall_seconds) or loop_wall_seconds <= 0:
        raise ValueError("Expert Lens loop timeout must be finite and positive")
    deadline_monotonic = time.monotonic() + loop_wall_seconds
    try:
        loop_integrity_key = _resolve_integrity_key(integrity_key)
    except ValueError:
        loop_integrity_key = None
    loop_history: list[dict[str, Any]] = [
        dict(item) for item in (initial_loop_history or []) if isinstance(item, dict)
    ]
    current_documents = [dict(item) for item in expert_corpus_documents]
    current_chunks = [dict(item) for item in source_document_chunks]
    current_signatures = [dict(item) for item in idea_signatures]
    pending_history_index: int | None = None
    latest: dict[str, Any] | None = None
    best: dict[str, Any] | None = None
    for iteration_index in range(max(1, max_iterations)):
        remaining_wall_seconds = max(0.0, deadline_monotonic - time.monotonic())
        iteration_timeout_seconds = float(math.floor(remaining_wall_seconds))
        if iteration_timeout_seconds < 1.0:
            if latest is None:
                raise TimeoutError("Expert Lens loop deadline exhausted before execution")
            latest["improvement_status"] = "deadline_exhausted"
            break
        iteration_id = f"{iteration_prefix}_{iteration_index + 1:02d}"
        iteration_context = dict(signal_context)
        iteration_context["run_id"] = run_id
        if loop_history:
            iteration_context["depth_loop_feedback"] = {
                "completed_improvements": loop_history,
                "instruction": (
                    "Use the newly added evidence and address the recorded failed dimensions. "
                    "Do not repeat the previous answer without showing what changed."
                ),
            }
        latest = run_expert_lens_depth_iteration(
            signal_context=iteration_context,
            profiles=profiles,
            expert_corpus_documents=current_documents,
            source_document_chunks=current_chunks,
            idea_signatures=current_signatures,
            artifact_dir=artifact_dir,
            run_id=f"{run_id}_{iteration_index + 1:02d}",
            mode=mode,
            ai_runner=ai_runner,
            timeout=iteration_timeout_seconds,
            min_lenses=min_lenses,
            max_lenses=max_lenses,
            loop_history=loop_history,
            iteration_id=iteration_id,
            integrity_key=integrity_key,
            max_model_cost_usd=max_model_cost_usd,
            require_explicit_topic_id=require_explicit_topic_id,
        )
        current_average = float(latest.get("average_score") or 0.0)
        if pending_history_index is not None:
            history_item = loop_history[pending_history_index]
            baseline_average = float(history_item.get("baseline_average_score") or 0.0)
            observed_non_loop_average = _non_loop_average_score(latest["evaluation"])
            baseline_non_loop_average = float(
                history_item.get("baseline_non_loop_average_score") or 0.0
            )
            quality_target = float(
                latest["evaluation"].get("target_score")
                or history_item.get("quality_target_score")
                or 0.0
            )
            reanalyzed_evidence_references = _reanalyzed_new_evidence_references(
                result=latest,
                new_evidence_ids=list(history_item.get("new_evidence_ids") or []),
            )
            reanalyzed_evidence_ids = sorted(reanalyzed_evidence_references)
            history_item["observed_average_score"] = current_average
            history_item["score_delta"] = (
                observed_non_loop_average - baseline_non_loop_average
            )
            history_item["observed_non_loop_average_score"] = observed_non_loop_average
            history_item["non_loop_score_delta"] = (
                observed_non_loop_average - baseline_non_loop_average
            )
            history_item["quality_target_score"] = quality_target
            history_item["quality_preserved_at_target"] = bool(
                quality_target > 0
                and baseline_non_loop_average >= quality_target
                and observed_non_loop_average >= quality_target
                and observed_non_loop_average >= baseline_non_loop_average
            )
            history_item["reanalyzed_evidence_ids"] = reanalyzed_evidence_ids
            history_item["reanalyzed_evidence_count"] = len(reanalyzed_evidence_ids)
            history_item["reanalyzed_with_new_evidence"] = bool(reanalyzed_evidence_ids)
            history_item["evidence_references"] = reanalyzed_evidence_references
            history_item["observed_iteration_id"] = iteration_id
            if loop_integrity_key is not None:
                observed_state: dict[str, Any] = {}
                observed_state_path = Path(str(latest.get("state_path") or ""))
                if observed_state_path.exists():
                    try:
                        loaded_state = json.loads(
                            observed_state_path.read_text(encoding="utf-8")
                        )
                    except (OSError, json.JSONDecodeError):
                        loaded_state = {}
                    if isinstance(loaded_state, dict):
                        observed_state = loaded_state
                observed_state_binding = dict(
                    observed_state.get("state_binding") or {}
                )
                validated_receipts = [
                    dict(receipt)
                    for receipt in history_item.get("receipts") or []
                    if isinstance(receipt, dict)
                    and receipt.get("status")
                    in {"validated", "completed_validated", "pass"}
                    and str(receipt.get("task_id") or "")
                    in set(history_item.get("completed_tasks") or [])
                ]
                attestation = {
                    "schema_version": 2,
                    "state_binding": observed_state_binding,
                    "baseline_iteration_id": str(
                        history_item.get("iteration_id") or ""
                    ),
                    "observed_iteration_id": iteration_id,
                    "completed_tasks": list(history_item.get("completed_tasks") or []),
                    "new_evidence_ids": list(history_item.get("new_evidence_ids") or []),
                    "reanalyzed_evidence_ids": reanalyzed_evidence_ids,
                    "reanalyzed_evidence_count": len(reanalyzed_evidence_ids),
                    "evidence_references": reanalyzed_evidence_references,
                    "score_delta": history_item["score_delta"],
                    "baseline_non_loop_average_score": baseline_non_loop_average,
                    "observed_non_loop_average_score": observed_non_loop_average,
                    "quality_target_score": quality_target,
                    "baseline_state_projection_sha256": str(
                        history_item.get("baseline_state_projection_sha256") or ""
                    ),
                    "observed_state_projection_sha256": _state_projection_sha256(
                        latest
                    ),
                    "baseline_non_loop_evaluation_sha256": str(
                        history_item.get("baseline_non_loop_evaluation_sha256")
                        or ""
                    ),
                    "observed_non_loop_evaluation_sha256": (
                        _non_loop_evaluation_sha256(latest["evaluation"])
                    ),
                    "improvement_receipt_sha256": str(
                        history_item.get("improvement_receipt_sha256") or ""
                    ),
                    "receipts_sha256": _canonical_sha256(validated_receipts),
                }
                history_item["closure_attestation"] = attestation
                history_item["closure_attestation_hmac_sha256"] = (
                    _loop_closure_attestation_hmac(loop_integrity_key, attestation)
                )
            latest = _refresh_iteration_with_loop_history(
                result=latest,
                loop_history=loop_history,
                artifact_dir=artifact_dir,
                integrity_key=loop_integrity_key or b"",
            )
            current_average = float(latest.get("average_score") or 0.0)
            pending_history_index = None
        if latest.get("status") == "pass":
            latest["loop_history"] = loop_history
            return latest
        if best is None or float(latest.get("average_score") or 0.0) > float(best.get("average_score") or 0.0):
            best = dict(latest)
        if improvement_executor is None or iteration_index + 1 >= max(1, max_iterations):
            break
        prior_evidence_ids = _loop_evidence_identity_ids(
            expert_corpus_documents=current_documents,
            source_document_chunks=current_chunks,
            idea_signatures=current_signatures,
        )
        remaining_wall_seconds = max(0.0, deadline_monotonic - time.monotonic())
        if remaining_wall_seconds <= 0:
            latest["improvement_status"] = "deadline_exhausted"
            break
        raw_improvement = improvement_executor(
            evaluation=latest["evaluation"],
            iteration_result=latest,
            signal_context=iteration_context,
            expert_corpus_documents=current_documents,
            source_document_chunks=current_chunks,
            idea_signatures=current_signatures,
            artifact_dir=Path(artifact_dir),
            run_id=run_id,
            iteration_id=iteration_id,
            deadline_monotonic=deadline_monotonic,
            remaining_wall_seconds=remaining_wall_seconds,
        )
        validated_improvement = _validated_improvement_result(
            raw=raw_improvement if isinstance(raw_improvement, dict) else {},
            evaluation=latest["evaluation"],
            prior_evidence_ids=prior_evidence_ids,
            receipt_root=Path(artifact_dir),
            expected_causal_binding={
                "topic_id": str(iteration_context.get("topic_id") or ""),
                "dossier_id": str(iteration_context.get("dossier_id") or ""),
                "dossier_snapshot_sha256": str(
                    iteration_context.get("dossier_snapshot_sha256") or ""
                ),
                "parent_run_id": run_id,
                "iteration_id": iteration_id,
            },
        )
        improvement_dir = Path(artifact_dir) / "expert-lens-depth-loop" / "improvements"
        improvement_dir.mkdir(parents=True, exist_ok=True)
        write_json(
            improvement_dir / f"{iteration_id}.json",
            {
                "status": "validated" if validated_improvement else "rejected",
                "evaluation_path": latest.get("evaluation_path"),
                "requested_tasks": latest["evaluation"].get("next_loop_tasks") or [],
                "result": raw_improvement,
            },
        )
        if validated_improvement is None:
            latest["improvement_status"] = "rejected_no_validated_new_evidence"
            break
        current_documents = validated_improvement["expert_corpus_documents"]
        current_chunks = validated_improvement["source_document_chunks"]
        current_signatures = validated_improvement["idea_signatures"]
        current_non_loop_average = _non_loop_average_score(latest["evaluation"])
        quality_target = float(latest["evaluation"].get("target_score") or 0.0)
        loop_history.append(
            {
                "iteration_id": iteration_id,
                "status": "completed",
                "completed_tasks": validated_improvement["completed_tasks"],
                "new_evidence_ids": validated_improvement["new_evidence_ids"],
                "receipts": validated_improvement["receipts"],
                "score_delta": 0.0,
                "baseline_average_score": current_average,
                "observed_average_score": None,
                "baseline_non_loop_average_score": current_non_loop_average,
                "observed_non_loop_average_score": None,
                "non_loop_score_delta": None,
                "quality_target_score": quality_target,
                "quality_preserved_at_target": False,
                "reanalyzed_evidence_ids": [],
                "reanalyzed_evidence_count": 0,
                "reanalyzed_with_new_evidence": False,
                "evaluation_path": latest.get("evaluation_path"),
                "state_path": latest.get("state_path"),
                "revision_requirements": latest["evaluation"].get("next_loop_tasks") or [],
                "metadata": validated_improvement.get("metadata") or {},
                "new_evidence_fingerprints": validated_improvement.get(
                    "new_evidence_fingerprints"
                )
                or {},
                "baseline_state_projection_sha256": _state_projection_sha256(
                    latest
                ),
                "baseline_non_loop_evaluation_sha256": (
                    _non_loop_evaluation_sha256(latest["evaluation"])
                ),
                "improvement_receipt_sha256": _canonical_sha256(
                    {
                        "completed_tasks": validated_improvement["completed_tasks"],
                        "new_evidence_ids": validated_improvement["new_evidence_ids"],
                        "new_evidence_fingerprints": validated_improvement.get(
                            "new_evidence_fingerprints"
                        )
                        or {},
                        "receipts": validated_improvement["receipts"],
                    }
                ),
            }
        )
        pending_history_index = len(loop_history) - 1
    assert latest is not None
    if best and loop_history:
        best_state_path = Path(str(best["state_path"]))
        if best_state_path.exists():
            state = json.loads(best_state_path.read_text(encoding="utf-8"))
            state["loop_history"] = loop_history
            best_final_id = f"{iteration_prefix}_best_final"
            best_dir = Path(artifact_dir) / "expert-lens-depth-run" / best_final_id
            best_dir.mkdir(parents=True, exist_ok=True)
            write_json(best_dir / "state.json", state)
            write_json(best_dir / "analysis_artifact.json", state.get("analysis_artifact") or {})
            write_json(best_dir / "execution_trace.json", state.get("execution_trace") or [])
            evaluation = evaluate_expert_lens_depth(
                **{
                    key: value
                    for key, value in state.items()
                    if key
                    not in {"state_attestation", "state_attestation_hmac_sha256"}
                },
                loop_history_integrity_key=loop_integrity_key,
            )
            evaluation_path = write_depth_loop_evaluation(artifact_dir, evaluation, iteration_id=best_final_id)
            best_final = {
                "status": evaluation["status"],
                "iteration_id": best_final_id,
                "overall_score": evaluation["overall_score"],
                "average_score": evaluation["average_score"],
                "state_path": str(best_dir / "state.json"),
                "evaluation_path": str(evaluation_path),
                "evaluation": evaluation,
                "loop_history": loop_history,
            }
            if best_final["status"] == "pass" or float(best_final["average_score"] or 0.0) > float(latest.get("average_score") or 0.0):
                return best_final
    latest["loop_history"] = loop_history
    return latest
