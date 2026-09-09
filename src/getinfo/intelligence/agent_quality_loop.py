from __future__ import annotations

import json
import hashlib
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections.abc import Callable
from pathlib import Path
from threading import BoundedSemaphore, Lock
from typing import Any

from getinfo.intelligence.context_allocator import (
    allocate_context_pack,
    validate_context_receipt,
    write_context_pack,
)
from getinfo.utils import append_jsonl, secure_atomic_write_json, utc_now


AgentGenerator = Callable[..., dict[str, Any]]
SemanticCritic = Callable[..., dict[str, Any]]
WorkerGenerator = Callable[..., dict[str, Any]]
ChildWorkflowOrchestrator = Callable[..., dict[str, Any]]

TASK_PACKET_FIELDS = (
    "task_id",
    "worker_agent_id",
    "model_tier",
    "objective",
    "input_refs",
    "required_output_fields",
    "scope_limits",
    "non_goals",
    "success_criteria",
)

CLAIM_TYPES = {"fact", "commentary", "inference", "forecast", "private_prior", "analysis"}
LIVE_AI_SUCCESS_STATUSES = {"pass", "completed", "success"}
_SAFE_BLOCKER_CODE = re.compile(
    r"^[a-z][a-z0-9_.-]{0,79}(?::[a-z0-9_.-]{1,80})?$"
)

_WORKER_MATCH_STOP_WORDS = {
    "a",
    "an",
    "and",
    "agent",
    "analysis",
    "for",
    "from",
    "in",
    "into",
    "of",
    "or",
    "return",
    "the",
    "to",
    "use",
    "with",
    "worker",
}

DEFAULT_WORKFLOW_POLICY: dict[str, Any] = {
    "max_dispatch_tasks": 16,
    "max_phases": 8,
    "max_concurrent_workers": 1,
    "provider_concurrency": {},
    "max_worker_attempts": 2,
    "resume_worker_outputs": True,
    "resume_primary_agent_outputs": True,
    "primary_agent_receipt_version": 2,
    "resume_semantic_critic_outputs": True,
    "semantic_critic_receipt_version": 2,
    "receipt_generation_epoch": 1,
    "resume_scope": "same_contract_artifacts",
    "max_child_depth": 2,
    "max_child_tasks_per_worker": 4,
    "allow_worker_child_workflows": True,
    "require_child_workflow_orchestrator": True,
    "execution": "sequential",
    "context_allocation": {
        "enabled": True,
        "require_receipt": False,
        "max_chars": 48_000,
        "max_chunks": 48,
        "reserve_prior_phase_outputs": True,
        "max_reserved_derived_chunks": 12,
    },
    "allow_independent_subagent_context": False,
}


def _merge_workflow_policy(policy: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(policy, dict):
        return {
            **DEFAULT_WORKFLOW_POLICY,
            "context_allocation": dict(DEFAULT_WORKFLOW_POLICY["context_allocation"]),
        }
    return {
        **DEFAULT_WORKFLOW_POLICY,
        **policy,
        "context_allocation": {
            **DEFAULT_WORKFLOW_POLICY["context_allocation"],
            **(policy.get("context_allocation") or {}),
        },
    }


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else json.dumps(part, ensure_ascii=False, sort_keys=True, default=str) for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:size]


def _text_size(value: Any) -> int:
    if isinstance(value, str):
        return len(value.strip())
    if isinstance(value, dict):
        return sum(_text_size(item) for item in value.values())
    if isinstance(value, list):
        return sum(_text_size(item) for item in value)
    return 0


def _collect_evidence_ids(value: Any) -> set[str]:
    evidence_ids: set[str] = set()
    if isinstance(value, dict):
        for key in ("id", "raw_event_id", "normalized_event_id", "source_event_id", "artifact_id", "chunk_id"):
            if key in value and value[key]:
                evidence_ids.add(str(value[key]))
        for key, item in value.items():
            if key in {"evidence_ids", "source_evidence_ids", "source_event_ids", "input_refs"} and isinstance(item, list):
                evidence_ids.update(str(part) for part in item if part)
            elif isinstance(item, (dict, list)):
                evidence_ids.update(_collect_evidence_ids(item))
    elif isinstance(value, list):
        for item in value:
            evidence_ids.update(_collect_evidence_ids(item))
    return evidence_ids


def _infer_context_privacy_scope(value: Any) -> str:
    """Return the most restrictive explicit scope, failing closed if absent."""

    markers: list[str] = []

    def walk(item: Any) -> None:
        if isinstance(item, dict):
            for key, child in item.items():
                if str(key).strip().lower() in {
                    "privacy_scope",
                    "privacy_level",
                    "access_scope",
                }:
                    markers.append(str(child or "").strip().lower())
                if isinstance(child, (dict, list, tuple, set)):
                    walk(child)
        elif isinstance(item, (list, tuple, set)):
            for child in item:
                walk(child)

    walk(value)
    if not markers:
        return "restricted"
    if any(
        marker in {"restricted", "secret", "credential", "credentials", ""}
        or marker not in {
            "public",
            "private",
            "private_personalized",
            "personalized_timeline",
            "private_prior",
            "local_private",
        }
        for marker in markers
    ):
        return "restricted"
    if any(marker != "public" for marker in markers):
        return "private_personalized"
    return "public"


def build_agent_shared_context(
    *,
    agent_id: str,
    task: str,
    run_id: str,
    evidence_pack: dict[str, Any],
    output_contract: dict[str, Any],
) -> dict[str, Any]:
    evidence_ids = sorted(_collect_evidence_ids(evidence_pack))
    topic = evidence_pack.get("topic") if isinstance(evidence_pack.get("topic"), dict) else {}
    source_documents = evidence_pack.get("source_documents") if isinstance(evidence_pack.get("source_documents"), list) else []
    raw_document_chunks = evidence_pack.get("document_chunks")
    if not isinstance(raw_document_chunks, list):
        raw_document_chunks = evidence_pack.get("source_document_chunks")
    document_chunks = raw_document_chunks if isinstance(raw_document_chunks, list) else []
    privacy_scope = _infer_context_privacy_scope(evidence_pack)
    raw_execution_signature = evidence_pack.get("execution_signature")
    verification_context = (
        dict(evidence_pack.get("verification_context"))
        if isinstance(evidence_pack.get("verification_context"), dict)
        else {}
    )
    specialist_lane_outputs = (
        dict(evidence_pack.get("specialist_lane_outputs"))
        if isinstance(evidence_pack.get("specialist_lane_outputs"), dict)
        else {}
    )
    verification_evidence_ids = sorted(_collect_evidence_ids(verification_context))
    execution_signature = (
        dict(raw_execution_signature)
        if isinstance(raw_execution_signature, dict)
        else {
            "schema_version": 1,
            "source": "direct_quality_loop",
            "output_contract_sha256": _digest(output_contract, size=64),
        }
    )
    context_seed = {
        "agent_id": agent_id,
        "task": task,
        "run_id": run_id,
        "topic": topic,
        "evidence_ids": evidence_ids,
        "privacy_scope": privacy_scope,
        "execution_signature": execution_signature,
    }
    context_id = f"ctx_{_digest(context_seed)}"
    return {
        "context_id": context_id,
        "agent_id": agent_id,
        "run_id": run_id,
        "task": task,
        "topic": topic,
        "source_documents": source_documents,
        "document_chunks": document_chunks,
        "evidence_ids": evidence_ids,
        "privacy_scope": privacy_scope,
        "execution_signature": execution_signature,
        "prior_analysis": evidence_pack.get("prior_analysis") or evidence_pack.get("fallback") or {},
        "specialist_lane_outputs": specialist_lane_outputs,
        "verification_context": verification_context,
        "verification_evidence_ids": verification_evidence_ids,
        "review_profile": (
            dict(evidence_pack.get("review_profile"))
            if isinstance(evidence_pack.get("review_profile"), dict)
            else {}
        ),
        "rubric": evidence_pack.get("rubric") or output_contract,
        "non_goals": evidence_pack.get("non_goals") or ["Do not invent sources.", "Do not create independent subagent context."],
        "allowed_scope": evidence_pack.get("allowed_scope") or ["Use only the shared context and cited evidence ids."],
        "worker_registry": evidence_pack.get("worker_registry") or {},
        "workflow_policy": _merge_workflow_policy(
            evidence_pack.get("workflow_policy") if isinstance(evidence_pack.get("workflow_policy"), dict) else None
        ),
    }


def write_shared_context(artifact_dir: Path, shared_context: dict[str, Any]) -> Path:
    path = artifact_dir / "agent-shared-context" / f"{shared_context['context_id']}.json"
    secure_atomic_write_json(path, shared_context)
    return path


def validate_task_packet(task_packet: dict[str, Any], *, shared_context: dict[str, Any]) -> dict[str, Any]:
    blockers: list[str] = []
    blockers.extend(str(item) for item in task_packet.get("_compile_blockers") or [] if item)
    for field in TASK_PACKET_FIELDS:
        value = task_packet.get(field)
        if value is None or value == "" or value == []:
            blockers.append(f"missing_task_field:{field}")
    for ref in task_packet.get("input_refs") or []:
        if str(ref) not in set(shared_context.get("evidence_ids") or []):
            blockers.append(f"unknown_input_ref:{ref}")
    if str(task_packet.get("model_tier") or "") not in {"xhigh", "high", "mid", "gemini"}:
        blockers.append("invalid_model_tier")
    worker_id = str(task_packet.get("worker_agent_id") or "")
    registry = shared_context.get("worker_registry") if isinstance(shared_context.get("worker_registry"), dict) else {}
    worker_spec = registry.get(worker_id) if isinstance(registry.get(worker_id), dict) else None
    if not registry:
        blockers.append("worker_registry_missing")
    elif worker_spec is None:
        blockers.append(f"unknown_worker_agent:{worker_id}")
    requested_tools = [str(tool) for tool in task_packet.get("allowed_tools") or []]
    if requested_tools:
        if worker_spec is not None:
            allowed_tools = set(str(tool) for tool in worker_spec.get("allowed_tools") or [])
        else:
            allowed_tools = {
                str(tool)
                for spec in registry.values()
                if isinstance(spec, dict)
                for tool in spec.get("allowed_tools") or []
            }
        for tool in requested_tools:
            if tool not in allowed_tools:
                blockers.append(f"disallowed_tool:{tool}")
    return {
        "status": "pass" if not blockers else "fail",
        "blockers": sorted(set(blockers)),
    }


def _match_tokens(value: Any) -> set[str]:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).lower()
    tokens = set(re.findall(r"[a-z0-9]+", text.replace("_", " ").replace("-", " ")))
    return {token for token in tokens if len(token) > 2 and token not in _WORKER_MATCH_STOP_WORDS}


def _infer_worker_agent_id(
    task_packet: dict[str, Any],
    *,
    shared_context: dict[str, Any],
) -> tuple[str | None, str, list[dict[str, Any]]]:
    registry = shared_context.get("worker_registry") if isinstance(shared_context.get("worker_registry"), dict) else {}
    if not registry:
        return None, "worker_registry_missing", []

    required_fields = {str(item) for item in task_packet.get("required_output_fields") or [] if item}
    envelope_fields = {
        "action_id",
        "context_receipt",
        "evidence_ids",
        "execution_summary",
        "new_questions",
        "next_actions",
        "outputs",
        "stop_or_continue",
        "uncertainty",
        "uncertainties",
        "claim_type",
        "source_evidence_ids",
    }
    semantic_required_fields = required_fields - envelope_fields
    requested_tools = {str(item) for item in task_packet.get("allowed_tools") or [] if item}
    task_tier = str(task_packet.get("model_tier") or "")
    task_text = {
        "objective": task_packet.get("objective"),
        "required_output_fields": sorted(required_fields),
        "success_criteria": task_packet.get("success_criteria") or [],
    }
    task_tokens = _match_tokens(task_text)
    candidates: list[dict[str, Any]] = []

    for worker_id, worker_spec in sorted(registry.items()):
        if not isinstance(worker_spec, dict):
            continue
        worker_tier = str(worker_spec.get("model_tier") or "")
        if task_tier and worker_tier and task_tier != worker_tier:
            continue
        worker_tools = {str(item) for item in worker_spec.get("allowed_tools") or [] if item}
        if requested_tools and worker_tools and not requested_tools.issubset(worker_tools):
            continue

        declared_outputs = {str(item) for item in worker_spec.get("output_fields") or [] if item}
        output_matches = sorted(semantic_required_fields & declared_outputs)
        output_coverage = (
            len(output_matches) / len(semantic_required_fields)
            if semantic_required_fields
            else 0.0
        )
        task_text_normalized = " ".join(sorted(task_tokens))
        pattern_matches: list[str] = []
        for pattern in worker_spec.get("task_patterns") or []:
            pattern_tokens = _match_tokens(str(pattern))
            if pattern_tokens and pattern_tokens.issubset(task_tokens):
                pattern_matches.append(str(pattern))
        worker_tokens = _match_tokens(
            {
                "worker_id": worker_id,
                "description": worker_spec.get("description") or "",
            }
        )
        lexical_matches = sorted(task_tokens & worker_tokens)

        has_output_capability = bool(output_matches) and (
            len(semantic_required_fields) <= 2
            or output_coverage >= 0.35
            or len(output_matches) >= 3
            or bool(pattern_matches)
        )
        if semantic_required_fields and declared_outputs and not has_output_capability:
            continue

        score = (
            len(output_matches) * 100
            + int(output_coverage * 20)
            + len(pattern_matches) * 25
        )
        if len(lexical_matches) >= 2:
            score += len(lexical_matches)
        if task_tier and task_tier == worker_tier:
            score += 1
        if requested_tools and requested_tools == worker_tools:
            score += 1
        if score < 4 or (not output_matches and not pattern_matches and len(lexical_matches) < 2):
            continue
        candidates.append(
            {
                "worker_agent_id": str(worker_id),
                "score": score,
                "output_matches": output_matches,
                "output_coverage": round(output_coverage, 4),
                "pattern_matches": pattern_matches,
                "lexical_matches": lexical_matches,
                "task_terms": task_text_normalized,
            }
        )

    candidates.sort(key=lambda item: (-int(item["score"]), str(item["worker_agent_id"])))
    if not candidates:
        return None, "worker_assignment_no_match", []
    if len(candidates) > 1 and int(candidates[0]["score"]) - int(candidates[1]["score"]) < 2:
        return None, "worker_assignment_ambiguous", candidates[:4]
    return str(candidates[0]["worker_agent_id"]), "assigned", candidates[:4]


def compile_agent_workflow(
    workflow: dict[str, Any],
    *,
    shared_context: dict[str, Any],
) -> dict[str, Any]:
    """Compile semantic workflow tasks into stable, registry-bounded task packets."""

    workflow_id = str(workflow.get("workflow_id") or f"wf_{shared_context['context_id']}")
    compiled_phases: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    workflow_blockers: list[str] = []

    generated_task_ids: set[str] = set()
    for phase_index, phase in enumerate(workflow.get("phases") or [], start=1):
        if not isinstance(phase, dict):
            blocker = "malformed_workflow_phase"
            workflow_blockers.append(blocker)
            events.append(
                {
                    "phase_id": f"phase_{phase_index}",
                    "task_id": None,
                    "hydrated_fields": [],
                    "worker_agent_id": None,
                    "worker_assignment_status": "blocked",
                    "worker_candidates": [],
                    "blockers": [blocker],
                }
            )
            continue
        phase_id = str(phase.get("phase_id") or f"phase_{phase_index}")
        compiled_tasks: list[dict[str, Any]] = []
        for task_index, task in enumerate(phase.get("tasks") or [], start=1):
            if not isinstance(task, dict):
                compiled_task = {"_malformed_task_type": type(task).__name__}
                malformed_task = True
            else:
                compiled_task = dict(task)
                malformed_task = False
            compiled_task.pop("_compile_blockers", None)
            hydrated_fields: list[str] = []
            compile_blockers: list[str] = ["malformed_task_packet"] if malformed_task else []
            worker_candidates: list[dict[str, Any]] = []
            original_worker_agent_id = str(compiled_task.get("worker_agent_id") or "") or None

            if not malformed_task:
                worker_id, assignment_status, worker_candidates = _infer_worker_agent_id(
                    compiled_task,
                    shared_context=shared_context,
                )
                if worker_id and not original_worker_agent_id:
                    compiled_task["worker_agent_id"] = worker_id
                    hydrated_fields.append("worker_agent_id")
                elif worker_id and worker_id != original_worker_agent_id:
                    compiled_task["worker_agent_id"] = worker_id
                    hydrated_fields.append("worker_agent_id")
                    assignment_status = "reassigned"
                elif original_worker_agent_id:
                    assignment_status = "explicit"
                elif not worker_id:
                    compile_blockers.append(assignment_status)
            else:
                assignment_status = "blocked"

            if not compiled_task.get("task_id"):
                semantic_identity = {
                    key: compiled_task.get(key)
                    for key in (
                        "worker_agent_id",
                        "model_tier",
                        "objective",
                        "input_refs",
                        "required_output_fields",
                        "scope_limits",
                        "non_goals",
                        "success_criteria",
                        "allowed_tools",
                        "_malformed_task_type",
                    )
                }
                compiled_task["task_id"] = f"task_{_digest(workflow_id, phase_id, semantic_identity, size=20)}"
                hydrated_fields.append("task_id")
            task_id = str(compiled_task["task_id"])
            if task_id in generated_task_ids:
                compile_blockers.append("duplicate_compiled_task_id")
            generated_task_ids.add(task_id)

            if compile_blockers:
                compiled_task["_compile_blockers"] = sorted(set(compile_blockers))
                workflow_blockers.extend(compile_blockers)
            if hydrated_fields or compile_blockers:
                ordered_hydrated_fields = [
                    field
                    for field in ("task_id", "worker_agent_id")
                    if field in hydrated_fields
                ]
                events.append(
                    {
                        "phase_id": phase_id,
                        "task_id": compiled_task.get("task_id"),
                        "hydrated_fields": ordered_hydrated_fields,
                        "worker_agent_id": compiled_task.get("worker_agent_id"),
                        "original_worker_agent_id": (
                            original_worker_agent_id
                            if assignment_status == "reassigned"
                            else None
                        ),
                        "worker_assignment_status": assignment_status,
                        "worker_candidates": [
                            {
                                "worker_agent_id": candidate["worker_agent_id"],
                                "score": candidate["score"],
                            }
                            for candidate in worker_candidates
                        ],
                        "blockers": sorted(set(compile_blockers)),
                    }
                )
            compiled_tasks.append(compiled_task)
        compiled_phases.append(
            {
                **phase,
                "phase_id": phase_id,
                "tasks": compiled_tasks,
            }
        )

    return {
        **workflow,
        "workflow_id": workflow_id,
        "context_id": shared_context["context_id"],
        "phases": compiled_phases,
        "phase_count": len(compiled_phases),
        "task_count": sum(len(phase["tasks"]) for phase in compiled_phases),
        "compilation": {
            "status": "blocked" if workflow_blockers else "pass",
            "blockers": sorted(set(workflow_blockers)),
            "events": events,
        },
    }


def validate_worker_output(
    output: dict[str, Any],
    *,
    shared_context: dict[str, Any],
    task_packet: dict[str, Any],
) -> dict[str, Any]:
    blockers: list[str] = []
    registry = (
        shared_context.get("worker_registry")
        if isinstance(shared_context.get("worker_registry"), dict)
        else {}
    )
    worker_spec = registry.get(str(task_packet.get("worker_agent_id") or ""))
    worker_spec = worker_spec if isinstance(worker_spec, dict) else {}
    allow_empty_fields = {
        str(item) for item in worker_spec.get("allow_empty_output_fields") or []
    }
    if output.get("context_id") != shared_context.get("context_id"):
        blockers.append("context_id_mismatch")
    if output.get("task_id") != task_packet.get("task_id"):
        blockers.append("task_id_mismatch")
    evidence_ids = output.get("evidence_ids")
    if not isinstance(evidence_ids, list) or not evidence_ids:
        blockers.append("missing_evidence_ids")
    else:
        known = set(shared_context.get("evidence_ids") or [])
        for evidence_id in evidence_ids:
            if str(evidence_id) not in known:
                blockers.append(f"unknown_evidence_id:{evidence_id}")
    if output.get("claim_type") not in CLAIM_TYPES:
        blockers.append("missing_or_invalid_claim_type")
    if not output.get("uncertainty"):
        blockers.append("missing_uncertainty")
    for field in task_packet.get("required_output_fields") or []:
        field = str(field)
        value = output.get(field)
        missing = field not in output or value in (None, "")
        empty_collection = value in ([], {}) and field not in allow_empty_fields
        if missing or empty_collection:
            blockers.append(f"missing_worker_field:{field}")
    if output.get("dispatch_tasks"):
        blockers.append("worker_may_not_create_direct_dispatch_tasks")
    child_workflow = output.get("child_workflow_request")
    proposed_child_tasks = output.get("proposed_child_tasks")
    if child_workflow is not None and not isinstance(child_workflow, dict):
        blockers.append("invalid_child_workflow_request")
    if proposed_child_tasks is not None and not isinstance(proposed_child_tasks, list):
        blockers.append("invalid_proposed_child_tasks")
    if output.get("needs_more_context") is True:
        if output.get("context_request") in (None, "", [], {}):
            blockers.append("missing_context_request")
    ai_status = output.get("_ai", {}).get("status") if isinstance(output.get("_ai"), dict) else None
    if ai_status in {"skipped", "skipped_missing_credentials", "fallback"}:
        blockers.append("worker_ai_unavailable")
    if task_packet.get("require_context_receipt"):
        context_pack = task_packet.get("context_pack") if isinstance(task_packet.get("context_pack"), dict) else None
        receipt = output.get("context_receipt") if isinstance(output.get("context_receipt"), dict) else None
        if context_pack is None:
            blockers.append("missing_context_pack")
        if receipt is None:
            blockers.append("missing_context_receipt")
        if context_pack is not None and receipt is not None:
            receipt_status = validate_context_receipt(receipt, context_pack=context_pack)
            if receipt_status["status"] != "pass":
                blockers.extend(receipt_status["blockers"])
    return {
        "status": "pass" if not blockers else "fail",
        "blockers": sorted(set(blockers)),
    }


def _normalize_worker_output_fields(
    output: dict[str, Any],
    *,
    shared_context: dict[str, Any],
    task_packet: dict[str, Any],
) -> dict[str, Any]:
    """Apply configured field aliases without creating new research content."""

    registry = (
        shared_context.get("worker_registry")
        if isinstance(shared_context.get("worker_registry"), dict)
        else {}
    )
    worker_spec = registry.get(str(task_packet.get("worker_agent_id") or ""))
    worker_spec = worker_spec if isinstance(worker_spec, dict) else {}
    alias_map = worker_spec.get("output_aliases")
    if not isinstance(alias_map, dict):
        return output

    normalized = dict(output)
    audit: list[dict[str, str]] = []
    required_fields = {
        str(item) for item in task_packet.get("required_output_fields") or []
    }
    for target, raw_sources in alias_map.items():
        target = str(target)
        if target not in required_fields or normalized.get(target) not in (None, "", [], {}):
            continue
        sources = raw_sources if isinstance(raw_sources, list) else [raw_sources]
        for raw_source in sources:
            source = str(raw_source)
            value = normalized.get(source)
            if value in (None, "", [], {}):
                continue
            normalized[target] = value
            audit.append({"target": target, "source": source})
            break
    if audit:
        normalized["_normalized_worker_fields"] = [
            *(normalized.get("_normalized_worker_fields") or []),
            *audit,
        ]
    return normalized


def evaluate_agent_output_quality(
    payload: dict[str, Any],
    *,
    required_fields: list[str] | tuple[str, ...],
    allow_empty_fields: list[str] | tuple[str, ...] = (),
    min_total_text_chars: int = 500,
    min_list_items: int = 1,
    strict_research_quality: bool = False,
    require_live_ai: bool = False,
) -> dict[str, Any]:
    """Deterministically reject empty/template-like agent outputs."""

    blockers: list[str] = []
    detail_requests: list[str] = []
    allowed_empty = {str(field) for field in allow_empty_fields}
    for field in required_fields:
        value = payload.get(field)
        if value is None or value == "":
            blockers.append(f"missing_field:{field}")
            detail_requests.append(f"Fill `{field}` with concrete, evidence-grounded content.")
            continue
        if field not in allowed_empty and isinstance(value, list) and len(value) < min_list_items:
            blockers.append(f"empty_list:{field}")
            detail_requests.append(f"Add at least {min_list_items} concrete item(s) to `{field}`.")
        if field not in allowed_empty and isinstance(value, dict) and not value:
            blockers.append(f"empty_object:{field}")
            detail_requests.append(f"Populate `{field}` with specific keys and values.")
    total_text = _text_size({key: value for key, value in payload.items() if not str(key).startswith("_")})
    if total_text < min_total_text_chars:
        blockers.append("too_little_detail")
        detail_requests.append(
            f"Increase concrete detail: current text signal is {total_text} chars, target is {min_total_text_chars}+."
        )
    if "source_urls" in payload and isinstance(payload.get("source_urls"), list) and not payload["source_urls"]:
        blockers.append("missing_source_urls")
        detail_requests.append("Add source URLs or mark the claim as unresolved.")
    if require_live_ai:
        ai_receipt = payload.get("_ai") if isinstance(payload.get("_ai"), dict) else {}
        ai_status = str(ai_receipt.get("status") or "missing").strip().lower()
        if ai_status not in LIVE_AI_SUCCESS_STATUSES:
            blockers.append(f"ai_execution_not_completed:{ai_status}")
            detail_requests.append(
                "Run this research lane with a completed live AI model invocation; keep fallback output diagnostic-only."
            )
    if strict_research_quality:
        strict = _strict_research_quality_gaps(payload)
        blockers.extend(strict["blockers"])
        detail_requests.extend(strict["detail_requests"])
    score = max(0.0, min(1.0, total_text / max(1, min_total_text_chars)))
    if blockers:
        score = min(score, 0.59)
    if require_live_ai and any(str(item).startswith("ai_execution_not_completed:") for item in blockers):
        score = min(score, 0.49)
    return {
        "status": "pass" if not blockers else "fail",
        "score": round(score, 4),
        "blockers": sorted(set(blockers)),
        "detail_requests": detail_requests,
        "total_text_chars": total_text,
        "required_fields": list(required_fields),
        "allow_empty_fields": sorted(allowed_empty),
    }


def classify_formal_agent_output(
    payload: dict[str, Any],
    *,
    require_live_ai: bool,
    require_semantic_review: bool,
) -> dict[str, Any]:
    """Classify whether an AI lane may contribute to formal research state."""

    blockers: list[str] = []
    quality = payload.get("_quality") if isinstance(payload.get("_quality"), dict) else {}
    quality_status = str(quality.get("status") or "missing").strip().lower()
    ai_receipt = payload.get("_ai") if isinstance(payload.get("_ai"), dict) else {}
    ai_status = str(ai_receipt.get("status") or "missing").strip().lower()
    semantic_status = str(quality.get("semantic_status") or "missing").strip().lower()

    if not require_live_ai and not require_semantic_review:
        return {
            "accepted": True,
            "status": "completed",
            "blockers": [],
            "ai_status": ai_status,
            "quality_status": quality_status,
            "semantic_status": semantic_status,
            "execution_mode": "deterministic",
        }

    if quality_status != "pass":
        blockers.extend(str(item) for item in quality.get("blockers") or [])
        blockers.append(f"agent_quality_not_passed:{quality_status}")
    if require_live_ai and ai_status not in LIVE_AI_SUCCESS_STATUSES:
        blockers.append(f"ai_execution_not_completed:{ai_status}")
    if require_semantic_review and semantic_status not in {"pass", "pass_after_dispatch"}:
        blockers.append(f"semantic_review_not_passed:{semantic_status}")

    if not blockers:
        status = "completed"
    elif require_live_ai and ai_status not in LIVE_AI_SUCCESS_STATUSES:
        status = "blocked_model_unavailable"
    else:
        status = "failed_quality_gate"
    return {
        "accepted": not blockers,
        "status": status,
        "blockers": sorted(set(blockers)),
        "ai_status": ai_status,
        "quality_status": quality_status,
        "semantic_status": semantic_status,
    }


def _record_dossier_v2_quality_gaps(payload: dict[str, Any]) -> dict[str, list[str]]:
    """Validate the source-traceable fields introduced by record dossier v2."""

    blockers: list[str] = []
    detail_requests: list[str] = []

    def require_text(container: dict[str, Any], field: str, prefix: str) -> None:
        if not str(container.get(field) or "").strip():
            blockers.append(f"{prefix}:missing_{field}")
            detail_requests.append(f"Populate `{prefix}.{field}` from a traceable source.")

    def require_evidence_ids(container: dict[str, Any], prefix: str) -> None:
        evidence_ids = container.get("evidence_ids")
        if not isinstance(evidence_ids, list) or not any(str(item).strip() for item in evidence_ids):
            blockers.append(f"{prefix}:missing_evidence_ids")
            detail_requests.append(f"Attach source document or chunk ids to `{prefix}`.")

    provenance = payload.get("source_provenance")
    if not isinstance(provenance, dict):
        blockers.append("source_provenance:missing_object")
        detail_requests.append("Return source_provenance with publisher, date, canonical URL, status, and evidence ids.")
    else:
        for field in ("publisher", "artifact_type", "title", "published_at", "primary_source_url", "source_status"):
            require_text(provenance, field, "source_provenance")
        require_evidence_ids(provenance, "source_provenance")

    quotes = payload.get("evidence_quotes")
    if not isinstance(quotes, list) or not quotes:
        blockers.append("evidence_quotes:missing_items")
        detail_requests.append("Add at least one short source quote with URL, locator, supported fact, and evidence ids.")
    else:
        for index, quote in enumerate(quotes):
            prefix = f"evidence_quotes[{index}]"
            if not isinstance(quote, dict):
                blockers.append(f"{prefix}:invalid_item")
                continue
            for field in ("quote", "source_url", "locator", "supports"):
                require_text(quote, field, prefix)
            require_evidence_ids(quote, prefix)

    figures = payload.get("source_figures")
    if not isinstance(figures, dict):
        blockers.append("source_figures:missing_object")
        detail_requests.append("Return source_figures with available items or a traceable not-available reason.")
    else:
        status = str(figures.get("status") or "").strip()
        items = figures.get("items") if isinstance(figures.get("items"), list) else []
        if status not in {"available", "not_available", "needs_capture"}:
            blockers.append("source_figures:invalid_status")
        if status == "available" and not items:
            blockers.append("source_figures:available_without_items")
            detail_requests.append("Attach at least one source figure when source_figures.status is available.")
        if status in {"not_available", "needs_capture"} and not str(figures.get("reason") or "").strip():
            blockers.append("source_figures:missing_reason")
        for index, figure in enumerate(items):
            prefix = f"source_figures.items[{index}]"
            if not isinstance(figure, dict):
                blockers.append(f"{prefix}:invalid_item")
                continue
            for field in ("title", "asset_url", "source_url", "locator", "caption"):
                require_text(figure, field, prefix)
            require_evidence_ids(figure, prefix)

    lineage = payload.get("people_institution_lineage")
    if not isinstance(lineage, dict):
        blockers.append("people_institution_lineage:missing_object")
        detail_requests.append("Return evidence-bound entities, relations, and unresolved relations.")
    else:
        entities = lineage.get("entities") if isinstance(lineage.get("entities"), list) else []
        relations = lineage.get("relations") if isinstance(lineage.get("relations"), list) else []
        for index, entity in enumerate(entities):
            prefix = f"people_institution_lineage.entities[{index}]"
            if not isinstance(entity, dict):
                blockers.append(f"{prefix}:invalid_item")
                continue
            for field in ("entity_id", "name", "entity_type", "role_in_event"):
                require_text(entity, field, prefix)
            official_url = str(entity.get("official_url") or "").strip()
            identity_status = str(entity.get("identity_status") or "").strip()
            if identity_status and identity_status not in {
                "verified_official",
                "unresolved_official_url",
            }:
                blockers.append(f"{prefix}:invalid_identity_status")
            if not official_url:
                if identity_status != "unresolved_official_url":
                    blockers.append(f"{prefix}:missing_official_url")
                    detail_requests.append(
                        f"Add a first-party URL to `{prefix}` or mark identity_status as unresolved_official_url."
                    )
                elif not str(entity.get("resolution_query") or "").strip():
                    blockers.append(f"{prefix}:missing_resolution_query")
                    detail_requests.append(
                        f"Add a bounded profile-resolution query to `{prefix}.resolution_query`."
                    )
            require_evidence_ids(entity, prefix)
        for index, relation in enumerate(relations):
            prefix = f"people_institution_lineage.relations[{index}]"
            if not isinstance(relation, dict):
                blockers.append(f"{prefix}:invalid_item")
                continue
            for field in ("source_entity", "target_entity", "relation_type", "claim"):
                require_text(relation, field, prefix)
            source_entity = str(relation.get("source_entity") or "").strip()
            target_entity = str(relation.get("target_entity") or "").strip()
            if source_entity and source_entity == target_entity:
                blockers.append(f"{prefix}:self_relation")
                detail_requests.append(
                    f"Remove the self-relation in `{prefix}` or move an uncertain edge to unresolved_relations."
                )
            require_evidence_ids(relation, prefix)
            if relation.get("confidence") is None:
                blockers.append(f"{prefix}:missing_confidence")

    field_map = payload.get("field_map")
    if not isinstance(field_map, dict):
        blockers.append("field_map:missing_object")
        detail_requests.append("Return an evidence-bound field map with nodes, edges, and frontier gaps.")
    else:
        require_text(field_map, "field_question", "field_map")
        nodes = field_map.get("nodes") if isinstance(field_map.get("nodes"), list) else []
        edges = field_map.get("edges") if isinstance(field_map.get("edges"), list) else []
        for index, node in enumerate(nodes):
            prefix = f"field_map.nodes[{index}]"
            if not isinstance(node, dict):
                blockers.append(f"{prefix}:invalid_item")
                continue
            for field in ("node_id", "label", "node_type"):
                require_text(node, field, prefix)
            require_evidence_ids(node, prefix)
        for index, edge in enumerate(edges):
            prefix = f"field_map.edges[{index}]"
            if not isinstance(edge, dict):
                blockers.append(f"{prefix}:invalid_item")
                continue
            for field in ("source", "target", "relation"):
                require_text(edge, field, prefix)
            require_evidence_ids(edge, prefix)

    return {
        "blockers": sorted(set(blockers)),
        "detail_requests": detail_requests,
    }


def _strict_research_quality_gaps(payload: dict[str, Any]) -> dict[str, list[str]]:
    blockers: list[str] = []
    detail_requests: list[str] = []

    record_insights = payload.get("record_insights")
    if isinstance(record_insights, list):
        required_record_fields = (
            "normalized_event_id",
            "reader_brief",
            "mechanism_explanation",
            "research_problem_reframe",
            "novelty_gap_map",
            "method_transfer_candidates",
            "invention_hypotheses",
            "experiment_blueprints",
            "implementation_architecture",
            "personal_research_fit",
            "failure_modes",
            "next_build_tasks",
            "next_exploration_tasks",
        )
        for index, item in enumerate(record_insights):
            prefix = f"record_insights[{index}]"
            if not isinstance(item, dict):
                blockers.append(f"{prefix}:invalid_record_insight")
                detail_requests.append(f"Return `{prefix}` as one structured record insight object.")
                continue
            for field in required_record_fields:
                if item.get(field) in (None, "", [], {}):
                    blockers.append(f"{prefix}:missing_field:{field}")
                    detail_requests.append(f"Populate `{prefix}.{field}` with record-specific content.")
            if int(item.get("record_insight_contract_version") or 0) >= 2:
                dossier_gaps = _record_dossier_v2_quality_gaps(item)
                blockers.extend(f"{prefix}:{value}" for value in dossier_gaps["blockers"])
                detail_requests.extend(f"{prefix}: {value}" for value in dossier_gaps["detail_requests"])
            nested = _strict_research_quality_gaps(
                {key: value for key, value in item.items() if key != "record_insights"}
            )
            blockers.extend(f"{prefix}:{value}" for value in nested["blockers"])
            detail_requests.extend(f"{prefix}: {value}" for value in nested["detail_requests"])

    blueprints = payload.get("experiment_blueprints")
    if isinstance(blueprints, list):
        has_specific_blueprint = False
        for item in blueprints:
            if not isinstance(item, dict):
                continue
            has_title = bool(item.get("title") or item.get("name"))
            has_dataset = bool(item.get("dataset") or item.get("data") or item.get("fixture"))
            has_metric = bool(item.get("evaluation_metric") or item.get("metric") or item.get("metrics"))
            has_first_step = bool(
                item.get("minimal_experiment")
                or item.get("code_plan")
                or item.get("implementation_path")
                or item.get("steps")
            )
            has_falsification = bool(item.get("falsification_criteria") or item.get("falsification"))
            if has_title and has_dataset and has_metric and has_first_step and has_falsification:
                has_specific_blueprint = True
                break
        if not has_specific_blueprint:
            blockers.append("experiment_blueprint_too_abstract")
            detail_requests.append(
                "Add at least one experiment blueprint with title, dataset/fixture, metric, first runnable step, and falsification criteria."
            )

    hypotheses = payload.get("invention_hypotheses")
    if isinstance(hypotheses, list):
        has_specific_hypothesis = False
        for item in hypotheses:
            if not isinstance(item, dict):
                continue
            has_claim = bool(item.get("claim") or item.get("testable_claim") or item.get("hypothesis"))
            has_title = bool(item.get("title") or item.get("name"))
            has_evidence = bool(item.get("evidence_ids") or item.get("source_ids") or item.get("evidence"))
            has_uncertainty = item.get("confidence") is not None or bool(item.get("uncertainty") or item.get("layer"))
            if has_title and has_claim and has_evidence and has_uncertainty:
                has_specific_hypothesis = True
                break
        if not has_specific_hypothesis:
            blockers.append("invention_hypothesis_too_abstract")
            detail_requests.append(
                "Add at least one hypothesis with title, testable claim, evidence ids, and confidence/uncertainty layer."
            )

    if isinstance(hypotheses, list) and isinstance(blueprints, list):
        hypothesis_ids = {
            str(item.get("id") or item.get("hypothesis_id") or "").strip()
            for item in hypotheses
            if isinstance(item, dict)
            and str(item.get("id") or item.get("hypothesis_id") or "").strip()
        }
        for index, item in enumerate(blueprints):
            if not isinstance(item, dict):
                continue
            targets = [
                str(target).strip()
                for target in item.get("target_hypothesis_ids") or []
                if str(target).strip()
            ]
            if not targets:
                blockers.append(f"experiment_blueprints[{index}]:missing_target_hypothesis_ids")
                detail_requests.append(
                    f"Bind experiment_blueprints[{index}] to one or more named invention hypothesis ids."
                )
            elif any(target not in hypothesis_ids for target in targets):
                blockers.append(f"experiment_blueprints[{index}]:unknown_target_hypothesis_id")
                detail_requests.append(
                    f"Use only hypothesis ids declared in invention_hypotheses for experiment_blueprints[{index}]."
                )
            if not str(item.get("research_question_alignment") or "").strip():
                blockers.append(f"experiment_blueprints[{index}]:missing_research_question_alignment")
                detail_requests.append(
                    f"Explain how experiment_blueprints[{index}] directly tests the accepted research question."
                )
        targeted_hypothesis_ids = {
            str(target).strip()
            for item in blueprints
            if isinstance(item, dict)
            for target in item.get("target_hypothesis_ids") or []
            if str(target).strip()
        }
        for index, item in enumerate(hypotheses):
            if not isinstance(item, dict):
                continue
            hypothesis_id = str(
                item.get("id") or item.get("hypothesis_id") or ""
            ).strip()
            if hypothesis_id and hypothesis_id not in targeted_hypothesis_ids:
                blockers.append(
                    f"invention_hypotheses[{index}]:missing_bound_experiment"
                )
                detail_requests.append(
                    f"Bind invention_hypotheses[{index}] to at least one experiment_blueprint through target_hypothesis_ids."
                )

    coherence = payload.get("coherence_review")
    if isinstance(coherence, dict):
        if str(coherence.get("status") or "").strip().lower() not in {
            "pass",
            "pass_with_caveats",
        }:
            blockers.append("coherence_review_not_passed")
            detail_requests.append(
                "Repair cross-lane mismatches or return a blocked synthesis instead of promoting the artifact."
            )
        if not str(coherence.get("alignment_summary") or "").strip():
            blockers.append("coherence_review_missing_alignment_summary")
            detail_requests.append(
                "Explain how the research question, hypotheses, experiments, and implementation architecture align."
            )

    transfers = payload.get("method_transfer_candidates")
    if isinstance(transfers, list):
        has_specific_transfer = any(
            isinstance(item, dict)
            and (item.get("target_domain") or item.get("target"))
            and (item.get("how_to_try") or item.get("experiment") or item.get("validation"))
            and _text_size(item) >= 80
            for item in transfers
        )
        if not has_specific_transfer:
            blockers.append("method_transfer_too_abstract")
            detail_requests.append("Add a method transfer with target domain and a concrete how_to_try/validation experiment.")

    novelty = payload.get("novelty_gap_map")
    if isinstance(novelty, dict):
        gap_text = _text_size(
            {
                "gaps": novelty.get("gaps") or [],
                "ignored_variables": novelty.get("ignored_variables") or [],
                "unresolved_questions": novelty.get("unresolved_questions") or [],
            }
        )
        if gap_text < 80:
            blockers.append("novelty_gap_map_too_abstract")
            detail_requests.append(
                "Explain concrete novelty gaps, ignored variables, or unresolved questions for this exact source."
            )

    personal = payload.get("personal_research_fit")
    if isinstance(personal, dict):
        if _text_size(personal) < 120:
            blockers.append("personal_research_fit_too_abstract")
            detail_requests.append(
                "Explain how this exact item changes the user's research, StudyOS learning path, project, or experiment backlog."
            )

    implementation = payload.get("implementation_architecture")
    if isinstance(implementation, dict):
        build_path = implementation.get("build_path")
        has_build_path = isinstance(build_path, list) and len([step for step in build_path if str(step).strip()]) >= 2
        if not has_build_path:
            blockers.append("implementation_architecture_too_abstract")
            detail_requests.append("Add at least two concrete build_path steps with data/code/evaluation implications.")

    next_build = payload.get("next_build_tasks")
    if isinstance(next_build, list):
        has_build_task = any(isinstance(item, dict) and _text_size(item) >= 50 for item in next_build)
        if not has_build_task:
            blockers.append("next_build_task_too_abstract")
            detail_requests.append("Add at least one concrete next_build_task that can enter the experiment backlog.")

    next_explore = payload.get("next_exploration_tasks")
    if isinstance(next_explore, list):
        has_next = any(
            isinstance(item, dict)
            and (item.get("query") or item.get("task") or item.get("title"))
            and (item.get("rationale") or item.get("why") or item.get("success_criteria"))
            and _text_size(item) >= 80
            for item in next_explore
        )
        if not has_next:
            blockers.append("next_exploration_task_too_abstract")
            detail_requests.append("Add a next exploration task with query/task, rationale, and expected evidence target.")

    reading = payload.get("source_document_reading")
    if isinstance(reading, dict):
        key_claims = reading.get("key_claims") if isinstance(reading.get("key_claims"), list) else []
        excerpts = reading.get("evidence_excerpts") if isinstance(reading.get("evidence_excerpts"), list) else []
        if not key_claims and not excerpts and not str(reading.get("content_digest") or "").strip():
            blockers.append("source_document_reading_too_abstract")
            detail_requests.append("Extract concrete key claims or evidence excerpts from the source chunks.")

    return {"blockers": sorted(set(blockers)), "detail_requests": detail_requests}


def _semantic_quality_result(
    semantic: dict[str, Any],
    *,
    default_score: float = 1.0,
    semantic_threshold: float = 0.7,
    require_live_ai: bool = False,
) -> dict[str, Any]:
    score = float(semantic.get("semantic_score", default_score) or 0.0)
    blockers = [
        raw
        if _SAFE_BLOCKER_CODE.fullmatch(raw := str(item).strip())
        else f"semantic_blocker_{_digest(raw, size=16)}"
        for item in semantic.get("blockers") or []
        if str(item).strip()
    ]
    if require_live_ai:
        ai_receipt = semantic.get("_ai") if isinstance(semantic.get("_ai"), dict) else {}
        ai_status = str(ai_receipt.get("status") or "missing").strip().lower()
        if ai_status not in LIVE_AI_SUCCESS_STATUSES:
            blockers.append(f"semantic_critic_ai_not_completed:{ai_status}")
            score = min(score, 0.49)
    status = str(semantic.get("status") or ("pass" if score >= semantic_threshold and not blockers else "semantic_fail"))
    if status in {"pass", "accepted"} and score >= semantic_threshold and not blockers:
        return {
            "status": "pass",
            "semantic_score": round(score, 4),
            "critic_findings": list(semantic.get("critic_findings") or []),
            "blockers": [],
            "detail_requests": list(semantic.get("detail_requests") or []),
        }
    return {
        "status": status if status != "pass" else "semantic_fail",
        "semantic_score": round(score, 4),
        "critic_findings": list(semantic.get("critic_findings") or []),
        "blockers": blockers or ["semantic_score_below_threshold"],
        "detail_requests": list(semantic.get("detail_requests") or []),
        "dispatch_tasks": list(semantic.get("dispatch_tasks") or []),
        "workflow_plan": semantic.get("workflow_plan") if isinstance(semantic.get("workflow_plan"), dict) else None,
    }


def _workflow_from_semantic(semantic: dict[str, Any], *, shared_context: dict[str, Any]) -> dict[str, Any]:
    workflow = semantic.get("workflow_plan") if isinstance(semantic.get("workflow_plan"), dict) else None
    phases: list[Any] = []
    if workflow:
        phases = list(workflow.get("phases") or [])
        workflow_id = str(workflow.get("workflow_id") or f"wf_{shared_context['context_id']}")
        description = str(workflow.get("description") or "")
    else:
        tasks = list(semantic.get("dispatch_tasks") or [])
        phases = [{"phase_id": "dispatch", "description": "Single-phase dispatch repair.", "tasks": tasks}]
        workflow_id = f"wf_{shared_context['context_id']}"
        description = "Generated from dispatch_tasks."
    task_count = sum(
        len(phase.get("tasks") or [])
        for phase in phases
        if isinstance(phase, dict)
    )
    return compile_agent_workflow({
        "workflow_id": workflow_id,
        "context_id": shared_context["context_id"],
        "description": description,
        "phases": phases,
        "phase_count": len(phases),
        "task_count": task_count,
    }, shared_context=shared_context)


def _workflow_from_worker_child_request(
    output: dict[str, Any],
    *,
    shared_context: dict[str, Any],
    parent_workflow_id: str,
    parent_task_id: str,
    child_depth: int,
) -> dict[str, Any] | None:
    request = output.get("child_workflow_request") if isinstance(output.get("child_workflow_request"), dict) else None
    if request:
        phases: list[Any] = list(request.get("phases") or [])
        workflow_id = str(request.get("workflow_id") or f"{parent_workflow_id}.{parent_task_id}.child_{child_depth}")
        description = str(request.get("description") or "Worker-requested child workflow.")
    else:
        tasks = list(output.get("proposed_child_tasks") or [])
        if not tasks:
            return None
        phases = [{"phase_id": "child_dispatch", "description": "Worker-proposed child dispatch.", "tasks": tasks}]
        workflow_id = f"{parent_workflow_id}.{parent_task_id}.child_{child_depth}"
        description = "Generated from worker proposed_child_tasks."

    task_count = sum(
        len(phase.get("tasks") or [])
        for phase in phases
        if isinstance(phase, dict)
    )
    if task_count == 0:
        return None
    return compile_agent_workflow({
        "workflow_id": workflow_id,
        "context_id": shared_context["context_id"],
        "description": description,
        "phases": phases,
        "phase_count": len(phases),
        "task_count": task_count,
        "parent_workflow_id": parent_workflow_id,
        "parent_task_id": parent_task_id,
        "child_depth": child_depth,
    }, shared_context=shared_context)


def _workflow_from_child_orchestration(
    orchestration: dict[str, Any],
    *,
    fallback_child_workflow: dict[str, Any],
    shared_context: dict[str, Any],
    parent_workflow_id: str,
    parent_task_id: str,
    child_depth: int,
) -> tuple[dict[str, Any] | None, list[str]]:
    status = str(orchestration.get("status") or "").strip().lower()
    if status in {"rejected", "blocked", "fail", "failed"}:
        return None, list(orchestration.get("blockers") or ["child_workflow_orchestrator_rejected"])
    if status not in {"approved", "approve", "approved_rewritten", "rewritten", "revised", "pass"}:
        return None, ["invalid_child_workflow_orchestrator_status"]

    plan = orchestration.get("workflow_plan") if isinstance(orchestration.get("workflow_plan"), dict) else None
    if plan is None:
        return fallback_child_workflow, []

    phases: list[dict[str, Any]] = []
    for index, phase in enumerate(plan.get("phases") or [], start=1):
        if not isinstance(phase, dict):
            continue
        tasks = [task for task in phase.get("tasks") or [] if isinstance(task, dict)]
        phases.append(
            {
                "phase_id": str(phase.get("phase_id") or f"orchestrated_child_phase_{index}"),
                "description": str(phase.get("description") or ""),
                "tasks": tasks,
            }
        )
    task_count = sum(len(phase["tasks"]) for phase in phases)
    if not task_count:
        return None, ["empty_child_workflow_orchestrator_plan"]
    return compile_agent_workflow({
        "workflow_id": str(plan.get("workflow_id") or fallback_child_workflow.get("workflow_id") or f"{parent_workflow_id}.{parent_task_id}.approved_child_{child_depth}"),
        "context_id": shared_context["context_id"],
        "description": str(plan.get("description") or orchestration.get("reason") or "Orchestrator-approved child workflow."),
        "phases": phases,
        "phase_count": len(phases),
        "task_count": task_count,
        "parent_workflow_id": parent_workflow_id,
        "parent_task_id": parent_task_id,
        "child_depth": child_depth,
    }, shared_context=shared_context), []


def _write_workflow_plan(artifact_dir: Path, workflow: dict[str, Any]) -> Path:
    file_stem = str(workflow["context_id"])
    if workflow.get("parent_workflow_id"):
        file_stem = f"{file_stem}.{_digest(workflow.get('workflow_id'))}"
    path = artifact_dir / "agent-workflow" / f"{file_stem}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(workflow, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    return path


def _worker_input_sha256(*, shared_context: dict[str, Any], task_packet: dict[str, Any]) -> str:
    stable_packet = {
        key: value
        for key, value in task_packet.items()
        if key not in {"worker_attempt", "revision_requirements", "_worker_resumed"}
    }
    return _digest(
        {
            "context_id": shared_context["context_id"],
            "task_packet": stable_packet,
            "candidate_payload": shared_context.get("dispatch_candidate_payload") or {},
            "review_profile": shared_context.get("review_profile") or {},
            "verification_context": shared_context.get("verification_context") or {},
        },
        size=64,
    )


def _worker_result_path(artifact_dir: Path, *, context_id: str, task_id: str) -> Path:
    return artifact_dir / "agent-worker-results" / context_id / f"{_digest(task_id, size=24)}.json"


def _worker_output_context_chunk(
    *,
    shared_context: dict[str, Any],
    task_packet: dict[str, Any],
    output: dict[str, Any],
) -> dict[str, Any]:
    """Convert an accepted worker result into bounded derived context.

    The chunk remains explicitly typed as analysis and retains the original
    evidence ids.  It is useful to later phases, but it never becomes a new
    primary-source claim merely because a worker produced it.
    """

    excluded = {
        "_ai",
        "_quality",
        "_workflow",
        "child_workflow_request",
        "proposed_child_tasks",
        "context_request",
        "context_receipt",
    }
    body = {
        key: value
        for key, value in output.items()
        if key not in excluded and not str(key).startswith("_")
    }
    text = json.dumps(body, ensure_ascii=False, sort_keys=True, default=str)
    max_chars = 6_000
    if len(text) > max_chars:
        text = text[:max_chars] + "...<derived-output-truncated>"
    task_id = str(task_packet.get("task_id") or "unknown")
    evidence_ids = sorted(
        {str(item) for item in output.get("evidence_ids") or [] if str(item)}
    )
    return {
        "chunk_id": "chunk_worker_" + _digest(
            shared_context.get("context_id"), task_id, body, size=24
        ),
        "document_id": f"agent-worker-output:{task_id}",
        "text": text,
        "source_url": f"getinfo://agent-worker-output/{task_id}",
        "source_type": "derived_analysis",
        "privacy_scope": str(shared_context.get("privacy_scope") or "restricted"),
        "trust_score": 0.4,
        "novelty": 0.75,
        "graph_centrality": 0.0,
        "recency_score": 1.0,
        "evidence_ids": evidence_ids,
        "worker_agent_id": task_packet.get("worker_agent_id"),
        "phase_id": task_packet.get("phase_id"),
        "claim_type": output.get("claim_type") or "analysis",
    }


def _admit_worker_output_to_shared_context(
    *,
    shared_context: dict[str, Any],
    task_packet: dict[str, Any],
    output: dict[str, Any],
) -> dict[str, Any]:
    chunk = _worker_output_context_chunk(
        shared_context=shared_context,
        task_packet=task_packet,
        output=output,
    )
    admitted = shared_context.setdefault("derived_worker_outputs", [])
    document_id = chunk["document_id"]
    admitted[:] = [
        item
        for item in admitted
        if not isinstance(item, dict) or item.get("document_id") != document_id
    ]
    admitted.append(chunk)
    return chunk


def _load_worker_result(
    artifact_dir: Path,
    *,
    shared_context: dict[str, Any],
    task_packet: dict[str, Any],
) -> dict[str, Any] | None:
    path = _worker_result_path(
        artifact_dir,
        context_id=str(shared_context["context_id"]),
        task_id=str(task_packet.get("task_id") or ""),
    )
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None
    output = receipt.get("output")
    if not isinstance(output, dict):
        return None
    if receipt.get("schema_version") != 1:
        return None
    if receipt.get("context_id") != shared_context["context_id"]:
        return None
    if receipt.get("task_id") != task_packet.get("task_id"):
        return None
    if receipt.get("input_sha256") != _worker_input_sha256(shared_context=shared_context, task_packet=task_packet):
        return None
    if receipt.get("output_sha256") != _digest(output, size=64):
        return None
    if receipt.get("execution_signature_sha256") != _digest(
        shared_context.get("execution_signature") or {}, size=64
    ):
        return None
    return receipt


def _write_worker_result(
    artifact_dir: Path,
    *,
    shared_context: dict[str, Any],
    task_packet: dict[str, Any],
    output: dict[str, Any],
    worker_attempt: int,
) -> Path:
    path = _worker_result_path(
        artifact_dir,
        context_id=str(shared_context["context_id"]),
        task_id=str(task_packet.get("task_id") or ""),
    )
    receipt = {
        "schema_version": 1,
        "context_id": shared_context["context_id"],
        "task_id": task_packet.get("task_id"),
        "worker_agent_id": task_packet.get("worker_agent_id"),
        "input_sha256": _worker_input_sha256(shared_context=shared_context, task_packet=task_packet),
        "output_sha256": _digest(output, size=64),
        "execution_signature_sha256": _digest(
            shared_context.get("execution_signature") or {}, size=64
        ),
        "worker_attempt": worker_attempt,
        "privacy_scope": str(shared_context.get("privacy_scope") or "restricted"),
        "export_policy": "non_exportable",
        "completed_at": utc_now(),
        "output": output,
    }
    secure_atomic_write_json(path, receipt)
    return path


def _run_dispatch_tasks(
    *,
    payload: dict[str, Any],
    shared_context: dict[str, Any],
    semantic: dict[str, Any],
    worker_generate: WorkerGenerator | None,
    child_workflow_orchestrator: ChildWorkflowOrchestrator | None = None,
    artifact_dir: Path,
    run_id: str,
    attempt: int,
) -> dict[str, Any]:
    # Phase admission is execution-local.  Keep the caller's frozen shared
    # context stable so verified worker receipts remain resumable across
    # process runs; downstream task packets still hash their allocated context
    # packs, which include any admitted upstream output they actually saw.
    shared_context = {
        **shared_context,
        "derived_worker_outputs": list(
            shared_context.get("derived_worker_outputs") or []
        ),
        "dispatch_candidate_payload": {
            key: value
            for key, value in payload.items()
            if key not in {"_ai", "_quality", "_dispatch", "worker_outputs"}
        },
    }
    dispatch_dir = artifact_dir / "agent-dispatch"
    dispatch_dir.mkdir(parents=True, exist_ok=True)
    trace_path = dispatch_dir / f"{shared_context['context_id']}.jsonl"
    workflow = _workflow_from_semantic(semantic, shared_context=shared_context)
    _write_workflow_plan(artifact_dir, workflow)
    workflow_policy = shared_context.get("workflow_policy") if isinstance(shared_context.get("workflow_policy"), dict) else {}
    max_dispatch_tasks = int(workflow_policy.get("max_dispatch_tasks") or 16)
    max_phases = int(workflow_policy.get("max_phases") or 8)
    max_child_depth = int(workflow_policy.get("max_child_depth") or 2)
    max_child_tasks_per_worker = int(workflow_policy.get("max_child_tasks_per_worker") or 4)
    allow_worker_child_workflows = bool(workflow_policy.get("allow_worker_child_workflows", True))
    require_child_workflow_orchestrator = bool(workflow_policy.get("require_child_workflow_orchestrator", False))
    if workflow["task_count"] > max_dispatch_tasks:
        return {
            "context_id": shared_context["context_id"],
            "workflow_id": workflow["workflow_id"],
            "task_count": workflow["task_count"],
            "worker_outputs": [],
            "blockers": ["workflow_task_limit_exceeded"],
        }
    if workflow["phase_count"] > max_phases:
        return {
            "context_id": shared_context["context_id"],
            "workflow_id": workflow["workflow_id"],
            "task_count": workflow["task_count"],
            "worker_outputs": [],
            "blockers": ["workflow_phase_limit_exceeded"],
        }
    worker_outputs: list[dict[str, Any]] = []
    blockers: list[str] = []
    if workflow["task_count"] and worker_generate is None:
        blockers.append("missing_worker_generate")
    max_concurrent_workers = max(1, int(workflow_policy.get("max_concurrent_workers") or 1))
    raw_provider_concurrency = workflow_policy.get("provider_concurrency")
    provider_concurrency: dict[str, int] = {}
    if isinstance(raw_provider_concurrency, dict):
        for pool, raw_limit in raw_provider_concurrency.items():
            try:
                provider_concurrency[str(pool)] = max(1, int(raw_limit))
            except (TypeError, ValueError):
                blockers.append(f"invalid_provider_concurrency:{pool}")
    capacity_semaphores = {
        pool: BoundedSemaphore(limit)
        for pool, limit in provider_concurrency.items()
    }
    capacity_trace_lock = Lock()
    max_worker_attempts = max(1, int(workflow_policy.get("max_worker_attempts") or 2))
    resume_worker_outputs = bool(workflow_policy.get("resume_worker_outputs", True))
    execution_mode = str(workflow_policy.get("execution") or "sequential").strip().lower()
    allow_parallel = execution_mode in {"parallel", "phase_parallel", "bounded_parallel"} and max_concurrent_workers > 1
    planned_task_count = int(workflow["task_count"])
    executed_task_count = 0
    phase_count_seen = 0
    child_workflow_count = 0
    child_orchestration_count = 0
    child_orchestrations: list[dict[str, Any]] = []
    context_requests: list[dict[str, Any]] = []

    def run_worker_unbounded(task_packet: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        assert worker_generate is not None
        if resume_worker_outputs:
            receipt = _load_worker_result(
                artifact_dir,
                shared_context=shared_context,
                task_packet=task_packet,
            )
            if receipt is not None:
                resumed_packet = {
                    **task_packet,
                    "worker_attempt": int(receipt.get("worker_attempt") or 1),
                    "revision_requirements": [],
                    "_worker_resumed": True,
                }
                resumed_output = _normalize_worker_output_fields(
                    receipt["output"],
                    shared_context=shared_context,
                    task_packet=resumed_packet,
                )
                resumed_status = validate_worker_output(
                    resumed_output,
                    shared_context=shared_context,
                    task_packet=resumed_packet,
                )
                if resumed_status["status"] == "pass":
                    append_jsonl(
                        trace_path,
                        {
                            "event": "agent_dispatch.worker_resumed",
                            "run_id": run_id,
                            "context_id": shared_context["context_id"],
                            "workflow_id": task_packet.get("workflow_id"),
                            "phase_id": task_packet.get("phase_id"),
                            "task_id": task_packet.get("task_id"),
                            "worker_agent_id": task_packet.get("worker_agent_id"),
                            "input_sha256": receipt["input_sha256"],
                            "output_sha256": receipt["output_sha256"],
                            "at": utc_now(),
                        },
                    )
                    return resumed_packet, resumed_output, resumed_status
        revision_requirements: list[str] = []
        for worker_attempt in range(1, max_worker_attempts + 1):
            attempt_packet = {
                **task_packet,
                "worker_attempt": worker_attempt,
                "revision_requirements": revision_requirements,
            }
            try:
                output = worker_generate(task_packet=attempt_packet, shared_context=shared_context, attempt=attempt)
            except Exception as exc:  # pragma: no cover - defensive trace path
                output = {
                    "context_id": shared_context["context_id"],
                    "task_id": task_packet.get("task_id"),
                    "evidence_ids": task_packet.get("input_refs") or [],
                    "claim_type": "analysis",
                    "uncertainty": "Worker raised an exception before producing a valid output.",
                    "_worker_error": {"type": exc.__class__.__name__, "message": str(exc)[:300]},
                }
            output = _normalize_worker_output_fields(
                output,
                shared_context=shared_context,
                task_packet=attempt_packet,
            )
            output_status = validate_worker_output(output, shared_context=shared_context, task_packet=attempt_packet)
            if output.get("_worker_error"):
                output_status = {
                    **output_status,
                    "status": "fail",
                    "blockers": sorted(set([*output_status.get("blockers", []), "worker_exception"])),
                }
            if output_status["status"] == "pass" or worker_attempt >= max_worker_attempts:
                if output_status["status"] == "pass" and resume_worker_outputs:
                    _write_worker_result(
                        artifact_dir,
                        shared_context=shared_context,
                        task_packet=attempt_packet,
                        output=output,
                        worker_attempt=worker_attempt,
                    )
                return attempt_packet, output, output_status
            revision_requirements = list(output_status.get("blockers") or [])
            append_jsonl(
                trace_path,
                {
                    "event": "agent_dispatch.worker_retry_scheduled",
                    "run_id": run_id,
                    "context_id": shared_context["context_id"],
                    "workflow_id": task_packet.get("workflow_id"),
                    "phase_id": task_packet.get("phase_id"),
                    "task_id": task_packet.get("task_id"),
                    "worker_agent_id": task_packet.get("worker_agent_id"),
                    "completed_worker_attempt": worker_attempt,
                    "next_worker_attempt": worker_attempt + 1,
                    "revision_requirements": revision_requirements,
                    "at": utc_now(),
                },
            )
        raise AssertionError("worker retry loop exhausted without a result")

    def run_worker(task_packet: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        registry = shared_context.get("worker_registry")
        registry = registry if isinstance(registry, dict) else {}
        worker_spec = registry.get(str(task_packet.get("worker_agent_id") or ""))
        worker_spec = worker_spec if isinstance(worker_spec, dict) else {}
        capacity_pool = str(worker_spec.get("capacity_pool") or "").strip()
        semaphore = capacity_semaphores.get(capacity_pool)
        if semaphore is None:
            return run_worker_unbounded(task_packet)
        semaphore.acquire()
        try:
            with capacity_trace_lock:
                append_jsonl(
                    trace_path,
                    {
                        "event": "agent_dispatch.capacity_acquired",
                        "run_id": run_id,
                        "context_id": shared_context["context_id"],
                        "workflow_id": task_packet.get("workflow_id"),
                        "phase_id": task_packet.get("phase_id"),
                        "task_id": task_packet.get("task_id"),
                        "worker_agent_id": task_packet.get("worker_agent_id"),
                        "capacity_pool": capacity_pool,
                        "capacity_limit": provider_concurrency[capacity_pool],
                        "at": utc_now(),
                    },
                )
            return run_worker_unbounded(task_packet)
        finally:
            semaphore.release()

    def execute_workflow(current_workflow: dict[str, Any], *, child_depth: int) -> None:
        nonlocal planned_task_count, executed_task_count, phase_count_seen, child_workflow_count, child_orchestration_count
        compilation = current_workflow.get("compilation") if isinstance(current_workflow.get("compilation"), dict) else {}
        for compilation_event in compilation.get("events") or []:
            append_jsonl(
                trace_path,
                {
                    "event": "agent_dispatch.task_hydrated"
                    if compilation_event.get("hydrated_fields")
                    else "agent_dispatch.task_compile_blocked",
                    "run_id": run_id,
                    "context_id": shared_context["context_id"],
                    "workflow_id": current_workflow["workflow_id"],
                    "phase_id": compilation_event.get("phase_id"),
                    "task_id": compilation_event.get("task_id"),
                    "worker_agent_id": compilation_event.get("worker_agent_id"),
                    "hydrated_fields": compilation_event.get("hydrated_fields") or [],
                    "worker_assignment_status": compilation_event.get("worker_assignment_status"),
                    "worker_candidates": compilation_event.get("worker_candidates") or [],
                    "blockers": compilation_event.get("blockers") or [],
                    "child_depth": child_depth,
                    "at": utc_now(),
                },
            )
        if phase_count_seen + int(current_workflow["phase_count"]) > max_phases:
            blockers.append("workflow_phase_limit_exceeded")
            append_jsonl(
                trace_path,
                {
                    "event": "agent_dispatch.workflow_blocked",
                    "run_id": run_id,
                    "context_id": shared_context["context_id"],
                    "workflow_id": current_workflow["workflow_id"],
                    "blockers": ["workflow_phase_limit_exceeded"],
                    "at": utc_now(),
                },
            )
            return
        phase_count_seen += int(current_workflow["phase_count"])
        for phase in current_workflow["phases"]:
            append_jsonl(
                trace_path,
                {
                    "event": "agent_dispatch.phase_started",
                    "run_id": run_id,
                    "context_id": shared_context["context_id"],
                    "workflow_id": current_workflow["workflow_id"],
                    "parent_workflow_id": current_workflow.get("parent_workflow_id"),
                    "parent_task_id": current_workflow.get("parent_task_id"),
                    "child_depth": child_depth,
                    "phase_id": phase["phase_id"],
                    "at": utc_now(),
                },
            )
            valid_tasks: list[dict[str, Any]] = []
            for task_packet in phase["tasks"]:
                task_packet = {
                    **task_packet,
                    "phase_id": phase["phase_id"],
                    "workflow_id": current_workflow["workflow_id"],
                    "parent_workflow_id": current_workflow.get("parent_workflow_id"),
                    "parent_task_id": current_workflow.get("parent_task_id"),
                    "child_depth": child_depth,
                }
                task_status = validate_task_packet(task_packet, shared_context=shared_context)
                append_jsonl(
                    trace_path,
                    {
                        "event": "agent_dispatch.task_validated",
                        "run_id": run_id,
                        "context_id": shared_context["context_id"],
                        "workflow_id": current_workflow["workflow_id"],
                        "phase_id": phase["phase_id"],
                        "task_id": task_packet.get("task_id"),
                        "parent_task_id": task_packet.get("parent_task_id"),
                        "child_depth": child_depth,
                        "status": task_status["status"],
                        "blockers": task_status["blockers"],
                        "at": utc_now(),
                    },
                )
                if task_status["status"] != "pass":
                    blockers.extend(task_status["blockers"])
                    continue
                context_allocation = workflow_policy.get("context_allocation")
                if isinstance(context_allocation, dict) and context_allocation.get("enabled"):
                    context_pack = allocate_context_pack(
                        shared_context=shared_context,
                        task_packet=task_packet,
                        policy=context_allocation,
                    )
                    write_context_pack(artifact_dir, context_pack)
                    task_packet = {
                        **task_packet,
                        "context_pack_id": context_pack["context_pack_id"],
                        "context_pack": context_pack,
                        "require_context_receipt": bool(context_allocation.get("require_receipt", False)),
                    }
                    append_jsonl(
                        trace_path,
                        {
                            "event": "agent_dispatch.context_pack_allocated",
                            "run_id": run_id,
                            "context_id": shared_context["context_id"],
                            "context_pack_id": context_pack["context_pack_id"],
                            "task_id": task_packet.get("task_id"),
                            "included_chunk_count": context_pack["budget"]["included_chunk_count"],
                            "used_chars": context_pack["budget"]["used_chars"],
                            "at": utc_now(),
                        },
                    )
                if worker_generate is None:
                    continue
                valid_tasks.append(task_packet)

            worker_results: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = []
            if allow_parallel and len(valid_tasks) > 1:
                with ThreadPoolExecutor(max_workers=min(max_concurrent_workers, len(valid_tasks))) as executor:
                    future_to_index = {executor.submit(run_worker, task_packet): index for index, task_packet in enumerate(valid_tasks)}
                    completed: list[tuple[int, tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]] = []
                    for future in as_completed(future_to_index):
                        completed.append((future_to_index[future], future.result()))
                    worker_results = [result for _, result in sorted(completed, key=lambda item: item[0])]
            else:
                worker_results = [run_worker(task_packet) for task_packet in valid_tasks]

            for task_packet, output, output_status in worker_results:
                executed_task_count += 1
                child_request = _workflow_from_worker_child_request(
                    output,
                    shared_context=shared_context,
                    parent_workflow_id=str(task_packet.get("workflow_id") or current_workflow["workflow_id"]),
                    parent_task_id=str(task_packet.get("task_id") or ""),
                    child_depth=child_depth + 1,
                )
                append_jsonl(
                    trace_path,
                    {
                        "event": "agent_dispatch.worker_completed",
                        "run_id": run_id,
                        "context_id": shared_context["context_id"],
                        "workflow_id": current_workflow["workflow_id"],
                        "phase_id": phase["phase_id"],
                        "task_id": task_packet.get("task_id"),
                        "parent_task_id": task_packet.get("parent_task_id"),
                        "worker_agent_id": task_packet.get("worker_agent_id"),
                        "execution": "phase_parallel" if allow_parallel and len(valid_tasks) > 1 else "sequential",
                        "status": output_status["status"],
                        "blockers": output_status["blockers"],
                        "child_workflow_requested": child_request is not None,
                        "child_depth": child_depth,
                        "worker_attempt": task_packet.get("worker_attempt", 1),
                        "worker_resumed": bool(task_packet.get("_worker_resumed")),
                        "at": utc_now(),
                    },
                )
                if output_status["status"] != "pass":
                    blockers.append("worker_validation_failed")
                    blockers.extend(output_status["blockers"])
                    continue
                if output.get("needs_more_context") is True and isinstance(output.get("context_request"), dict):
                    context_requests.append(
                        {
                            "task_id": task_packet.get("task_id"),
                            "workflow_id": current_workflow["workflow_id"],
                            "context_request": output["context_request"],
                        }
                    )
                admitted_chunk = _admit_worker_output_to_shared_context(
                    shared_context=shared_context,
                    task_packet=task_packet,
                    output=output,
                )
                write_shared_context(artifact_dir, shared_context)
                append_jsonl(
                    trace_path,
                    {
                        "event": "agent_dispatch.worker_output_admitted",
                        "run_id": run_id,
                        "context_id": shared_context["context_id"],
                        "workflow_id": current_workflow["workflow_id"],
                        "phase_id": phase["phase_id"],
                        "task_id": task_packet.get("task_id"),
                        "worker_agent_id": task_packet.get("worker_agent_id"),
                        "derived_chunk_id": admitted_chunk["chunk_id"],
                        "evidence_ids": admitted_chunk["evidence_ids"],
                        "at": utc_now(),
                    },
                )
                worker_outputs.append(
                    {
                        **output,
                        "_workflow": {
                            "workflow_id": current_workflow["workflow_id"],
                            "phase_id": phase["phase_id"],
                            "parent_workflow_id": task_packet.get("parent_workflow_id"),
                            "parent_task_id": task_packet.get("parent_task_id"),
                            "child_depth": child_depth,
                        },
                    }
                )
                if child_request is None:
                    continue
                if not allow_worker_child_workflows:
                    blockers.append("worker_child_workflows_disabled")
                    continue
                if child_workflow_orchestrator is None and require_child_workflow_orchestrator:
                    blockers.append("missing_child_workflow_orchestrator")
                    append_jsonl(
                        trace_path,
                        {
                            "event": "agent_dispatch.child_workflow_blocked",
                            "run_id": run_id,
                            "context_id": shared_context["context_id"],
                            "workflow_id": child_request["workflow_id"],
                            "parent_workflow_id": child_request.get("parent_workflow_id"),
                            "parent_task_id": child_request.get("parent_task_id"),
                            "child_depth": child_depth + 1,
                            "blockers": ["missing_child_workflow_orchestrator"],
                            "at": utc_now(),
                        },
                    )
                    continue
                if child_workflow_orchestrator is not None:
                    orchestration = child_workflow_orchestrator(
                        child_workflow=child_request,
                        worker_output=output,
                        shared_context=shared_context,
                        task_packet=task_packet,
                        attempt=attempt,
                    )
                    child_orchestration_count += 1
                    orchestrated_workflow, orchestration_blockers = _workflow_from_child_orchestration(
                        orchestration,
                        fallback_child_workflow=child_request,
                        shared_context=shared_context,
                        parent_workflow_id=str(task_packet.get("workflow_id") or current_workflow["workflow_id"]),
                        parent_task_id=str(task_packet.get("task_id") or ""),
                        child_depth=child_depth + 1,
                    )
                    child_orchestrations.append(
                        {
                            "parent_task_id": task_packet.get("task_id"),
                            "requested_workflow_id": child_request["workflow_id"],
                            "approved_workflow_id": orchestrated_workflow.get("workflow_id") if orchestrated_workflow else None,
                            "status": orchestration.get("status"),
                            "blockers": orchestration_blockers,
                            "reason": orchestration.get("reason"),
                        }
                    )
                    append_jsonl(
                        trace_path,
                        {
                            "event": "agent_dispatch.child_workflow_orchestrated",
                            "run_id": run_id,
                            "context_id": shared_context["context_id"],
                            "requested_workflow_id": child_request["workflow_id"],
                            "approved_workflow_id": orchestrated_workflow.get("workflow_id") if orchestrated_workflow else None,
                            "parent_task_id": task_packet.get("task_id"),
                            "status": orchestration.get("status"),
                            "blockers": orchestration_blockers,
                            "at": utc_now(),
                        },
                    )
                    if orchestration_blockers:
                        blockers.extend(orchestration_blockers)
                        continue
                    if orchestrated_workflow is None:
                        blockers.append("child_workflow_orchestrator_returned_empty_plan")
                        continue
                    child_request = orchestrated_workflow
                if child_depth >= max_child_depth:
                    blockers.append("worker_child_depth_exceeded")
                    continue
                if int(child_request["task_count"]) > max_child_tasks_per_worker:
                    blockers.append("worker_child_task_limit_exceeded")
                    continue
                if planned_task_count + int(child_request["task_count"]) > max_dispatch_tasks:
                    blockers.append("workflow_task_limit_exceeded")
                    continue
                planned_task_count += int(child_request["task_count"])
                child_workflow_count += 1
                _write_workflow_plan(artifact_dir, child_request)
                append_jsonl(
                    trace_path,
                    {
                        "event": "agent_dispatch.child_workflow_started",
                        "run_id": run_id,
                        "context_id": shared_context["context_id"],
                        "workflow_id": child_request["workflow_id"],
                        "parent_workflow_id": child_request.get("parent_workflow_id"),
                        "parent_task_id": child_request.get("parent_task_id"),
                        "child_depth": child_depth + 1,
                        "task_count": child_request["task_count"],
                        "at": utc_now(),
                    },
                )
                execute_workflow(child_request, child_depth=child_depth + 1)
                append_jsonl(
                    trace_path,
                    {
                        "event": "agent_dispatch.child_workflow_completed",
                        "run_id": run_id,
                        "context_id": shared_context["context_id"],
                        "workflow_id": child_request["workflow_id"],
                        "parent_workflow_id": child_request.get("parent_workflow_id"),
                        "parent_task_id": child_request.get("parent_task_id"),
                        "child_depth": child_depth + 1,
                        "at": utc_now(),
                    },
                )
            append_jsonl(
                trace_path,
                {
                    "event": "agent_dispatch.phase_completed",
                    "run_id": run_id,
                    "context_id": shared_context["context_id"],
                    "workflow_id": current_workflow["workflow_id"],
                    "phase_id": phase["phase_id"],
                    "valid_task_count": len(valid_tasks),
                    "worker_output_count": len(worker_outputs),
                    "execution": "phase_parallel" if allow_parallel and len(valid_tasks) > 1 else "sequential",
                    "child_depth": child_depth,
                    "at": utc_now(),
                },
            )

    execute_workflow(workflow, child_depth=0)
    dispatch = {
        "context_id": shared_context["context_id"],
        "workflow_id": workflow["workflow_id"],
        "task_count": planned_task_count,
        "executed_task_count": executed_task_count,
        "child_workflow_count": child_workflow_count,
        "child_orchestration_count": child_orchestration_count,
        "child_orchestrations": child_orchestrations,
        "context_requests": context_requests,
        "worker_outputs": worker_outputs,
        "blockers": sorted(set(blockers)),
        "execution": "phase_parallel" if allow_parallel else "sequential",
        "max_concurrent_workers": max_concurrent_workers,
        "provider_concurrency": provider_concurrency,
        "max_worker_attempts": max_worker_attempts,
        "resume_worker_outputs": resume_worker_outputs,
        "max_child_depth": max_child_depth,
    }
    if worker_outputs:
        payload["_dispatch"] = dispatch
        payload["worker_outputs"] = worker_outputs
    return dispatch


def _revision_suffix(feedback: dict[str, Any]) -> str:
    requests = feedback.get("detail_requests") or []
    blockers = feedback.get("blockers") or []
    return "\n".join(
        [
            "",
            "Revision requirements from evaluator:",
            f"- Blockers: {', '.join(blockers) if blockers else 'none'}",
            *[f"- {request}" for request in requests],
            "- Replace shallow/template content with specific mechanism, experiment, evidence, and next-step details.",
        ]
    )


def _semantic_critic_result_path(
    artifact_dir: Path,
    *,
    context_id: str,
    stage: str,
    attempt: int,
) -> Path:
    return (
        artifact_dir
        / "agent-critic-results"
        / context_id
        / f"{stage}-attempt-{attempt}.json"
    )


def _primary_agent_result_path(
    artifact_dir: Path,
    *,
    context_id: str,
    attempt: int,
) -> Path:
    return (
        artifact_dir
        / "agent-primary-results"
        / context_id
        / f"attempt-{attempt}.json"
    )


def _primary_agent_input_sha256(
    *,
    attempt_task: str,
    feedback: dict[str, Any] | None,
    shared_context: dict[str, Any],
    attempt: int,
) -> str:
    workflow_policy = (
        shared_context.get("workflow_policy")
        if isinstance(shared_context.get("workflow_policy"), dict)
        else {}
    )
    return _digest(
        {
            "attempt": attempt,
            "attempt_task": attempt_task,
            "feedback": feedback,
            "shared_context": shared_context,
            "receipt_version": int(
                workflow_policy.get("primary_agent_receipt_version") or 1
            ),
        },
        size=64,
    )


def _load_primary_agent_result(
    artifact_dir: Path,
    *,
    attempt_task: str,
    feedback: dict[str, Any] | None,
    shared_context: dict[str, Any],
    attempt: int,
) -> dict[str, Any] | None:
    path = _primary_agent_result_path(
        artifact_dir,
        context_id=str(shared_context["context_id"]),
        attempt=attempt,
    )
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None
    output = receipt.get("output")
    if not isinstance(output, dict):
        return None
    if receipt.get("schema_version") != 1:
        return None
    if receipt.get("context_id") != shared_context["context_id"]:
        return None
    if int(receipt.get("attempt") or 0) != attempt:
        return None
    expected_input = _primary_agent_input_sha256(
        attempt_task=attempt_task,
        feedback=feedback,
        shared_context=shared_context,
        attempt=attempt,
    )
    if receipt.get("input_sha256") != expected_input:
        return None
    if receipt.get("output_sha256") != _digest(output, size=64):
        return None
    if receipt.get("quality_disposition") != "accepted":
        return None
    if receipt.get("execution_signature_sha256") != _digest(
        shared_context.get("execution_signature") or {}, size=64
    ):
        return None
    return receipt


def _primary_agent_output_is_resumable(output: dict[str, Any]) -> bool:
    ai = output.get("_ai") if isinstance(output.get("_ai"), dict) else None
    if ai is not None:
        status = str(ai.get("status") or "").strip().lower()
        fallback_used = bool(ai.get("fallback_used") or ai.get("fallback"))
        return status in LIVE_AI_SUCCESS_STATUSES and not fallback_used
    cache = output.get("_cache") if isinstance(output.get("_cache"), dict) else {}
    return bool(
        cache.get("kind") == "deterministic"
        and cache.get("version")
        and str(cache.get("status") or "").strip().lower() in LIVE_AI_SUCCESS_STATUSES
    )


def load_accepted_primary_agent_receipts(
    artifact_dir: Path,
    *,
    agent_id: str,
    run_id: str,
    topic_id: str,
) -> list[dict[str, Any]]:
    """Return hash-verified accepted receipts for one lane and topic.

    This is deliberately broader than exact-input resume: a downstream formal
    gate may recover an immutable result after its schema changes or its
    canonical checkpoint is damaged. The caller must revalidate every output
    against the current evidence context before promoting it again.
    """

    context_dir = artifact_dir / "agent-shared-context"
    result_dir = artifact_dir / "agent-primary-results"
    receipts: list[dict[str, Any]] = []
    if not context_dir.is_dir() or not result_dir.is_dir():
        return receipts
    for context_path in context_dir.glob("ctx_*.json"):
        try:
            shared_context = json.loads(context_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if not isinstance(shared_context, dict):
            continue
        context_id = str(shared_context.get("context_id") or "")
        topic = shared_context.get("topic") if isinstance(shared_context.get("topic"), dict) else {}
        if (
            not context_id
            or context_id != context_path.stem
            or str(shared_context.get("agent_id") or "") != agent_id
            or str(shared_context.get("run_id") or "") != run_id
            or str(topic.get("id") or "") != topic_id
        ):
            continue
        execution_signature = (
            shared_context.get("execution_signature")
            if isinstance(shared_context.get("execution_signature"), dict)
            else {}
        )
        expected_signature = _digest(execution_signature, size=64)
        expected_privacy = str(shared_context.get("privacy_scope") or "restricted")
        for receipt_path in (result_dir / context_id).glob("attempt-*.json"):
            try:
                receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            output = receipt.get("output") if isinstance(receipt.get("output"), dict) else None
            if output is None:
                continue
            if (
                receipt.get("schema_version") != 1
                or str(receipt.get("context_id") or "") != context_id
                or str(receipt.get("quality_disposition") or "") != "accepted"
                or str(receipt.get("privacy_scope") or "restricted") != expected_privacy
                or str(receipt.get("output_sha256") or "") != _digest(output, size=64)
                or str(receipt.get("execution_signature_sha256") or "") != expected_signature
                or not _primary_agent_output_is_resumable(output)
            ):
                continue
            receipts.append(
                {
                    "context_id": context_id,
                    "completed_at": str(receipt.get("completed_at") or ""),
                    "attempt": int(receipt.get("attempt") or 0),
                    "receipt_path": str(receipt_path),
                    "privacy_scope": expected_privacy,
                    "output": dict(output),
                }
            )
    return sorted(
        receipts,
        key=lambda item: (str(item.get("completed_at") or ""), str(item.get("context_id") or "")),
        reverse=True,
    )


def _write_primary_agent_result(
    artifact_dir: Path,
    *,
    attempt_task: str,
    feedback: dict[str, Any] | None,
    shared_context: dict[str, Any],
    attempt: int,
    output: dict[str, Any],
) -> Path:
    path = _primary_agent_result_path(
        artifact_dir,
        context_id=str(shared_context["context_id"]),
        attempt=attempt,
    )
    receipt = {
        "schema_version": 1,
        "context_id": shared_context["context_id"],
        "attempt": attempt,
        "input_sha256": _primary_agent_input_sha256(
            attempt_task=attempt_task,
            feedback=feedback,
            shared_context=shared_context,
            attempt=attempt,
        ),
        "output_sha256": _digest(output, size=64),
        "execution_signature_sha256": _digest(
            shared_context.get("execution_signature") or {}, size=64
        ),
        "quality_disposition": "accepted",
        "privacy_scope": str(shared_context.get("privacy_scope") or "restricted"),
        "export_policy": "non_exportable",
        "completed_at": utc_now(),
        "output": output,
    }
    secure_atomic_write_json(path, receipt)
    return path


def _run_primary_agent_with_receipt(
    *,
    generate: AgentGenerator,
    attempt_task: str,
    feedback: dict[str, Any] | None,
    shared_context: dict[str, Any],
    attempt: int,
    artifact_dir: Path,
    trace_path: Path,
    agent_id: str,
    run_id: str,
) -> tuple[dict[str, Any], bool]:
    workflow_policy = (
        shared_context.get("workflow_policy")
        if isinstance(shared_context.get("workflow_policy"), dict)
        else {}
    )
    resume = bool(workflow_policy.get("resume_primary_agent_outputs", True))
    receipt = None
    if resume:
        receipt = _load_primary_agent_result(
            artifact_dir,
            attempt_task=attempt_task,
            feedback=feedback,
            shared_context=shared_context,
            attempt=attempt,
        )
    if receipt is not None:
        append_jsonl(
            trace_path,
            {
                "event": "agent_quality_loop.generator_resumed",
                "agent_id": agent_id,
                "run_id": run_id,
                "context_id": shared_context["context_id"],
                "attempt": attempt,
                "input_sha256": receipt["input_sha256"],
                "output_sha256": receipt["output_sha256"],
                "at": utc_now(),
            },
        )
        return dict(receipt["output"]), True

    output = generate(task=attempt_task, feedback=feedback, attempt=attempt)
    return output, False


def _semantic_critic_input_sha256(
    *,
    payload: dict[str, Any],
    shared_context: dict[str, Any],
    deterministic_quality: dict[str, Any],
    attempt: int,
    stage: str,
) -> str:
    stable_payload = {
        key: value
        for key, value in payload.items()
        if key not in {"_ai", "_quality"}
    }
    workflow_policy = (
        shared_context.get("workflow_policy")
        if isinstance(shared_context.get("workflow_policy"), dict)
        else {}
    )
    return _digest(
        {
            "stage": stage,
            "attempt": attempt,
            "payload": stable_payload,
            "shared_context": shared_context,
            "deterministic_quality": deterministic_quality,
            "receipt_version": int(
                workflow_policy.get("semantic_critic_receipt_version") or 1
            ),
        },
        size=64,
    )


def _load_semantic_critic_result(
    artifact_dir: Path,
    *,
    shared_context: dict[str, Any],
    payload: dict[str, Any],
    deterministic_quality: dict[str, Any],
    attempt: int,
    stage: str,
) -> dict[str, Any] | None:
    path = _semantic_critic_result_path(
        artifact_dir,
        context_id=str(shared_context["context_id"]),
        stage=stage,
        attempt=attempt,
    )
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None
    output = receipt.get("output")
    if not isinstance(output, dict):
        return None
    if not _semantic_critic_output_is_resumable(output):
        return None
    if receipt.get("schema_version") != 1:
        return None
    if receipt.get("context_id") != shared_context["context_id"]:
        return None
    if receipt.get("stage") != stage or int(receipt.get("attempt") or 0) != attempt:
        return None
    expected_input = _semantic_critic_input_sha256(
        payload=payload,
        shared_context=shared_context,
        deterministic_quality=deterministic_quality,
        attempt=attempt,
        stage=stage,
    )
    if receipt.get("input_sha256") != expected_input:
        return None
    if receipt.get("output_sha256") != _digest(output, size=64):
        return None
    return receipt


def _semantic_critic_output_is_resumable(output: dict[str, Any]) -> bool:
    ai = output.get("_ai") if isinstance(output.get("_ai"), dict) else None
    if ai is None:
        return False
    status = str(ai.get("status") or "").strip().lower()
    fallback_used = bool(ai.get("fallback_used") or ai.get("fallback"))
    semantic_status = str(output.get("status") or "").strip().lower()
    has_bounded_dispatch = bool(
        output.get("dispatch_tasks") or output.get("workflow_plan")
    )
    reusable_semantic_result = semantic_status in {
        "pass",
        "completed",
        "success",
        "needs_dispatch",
    } or has_bounded_dispatch
    return (
        status in LIVE_AI_SUCCESS_STATUSES
        and not fallback_used
        and reusable_semantic_result
    )


def _write_semantic_critic_result(
    artifact_dir: Path,
    *,
    shared_context: dict[str, Any],
    payload: dict[str, Any],
    deterministic_quality: dict[str, Any],
    attempt: int,
    stage: str,
    output: dict[str, Any],
) -> Path:
    path = _semantic_critic_result_path(
        artifact_dir,
        context_id=str(shared_context["context_id"]),
        stage=stage,
        attempt=attempt,
    )
    receipt = {
        "schema_version": 1,
        "context_id": shared_context["context_id"],
        "stage": stage,
        "attempt": attempt,
        "input_sha256": _semantic_critic_input_sha256(
            payload=payload,
            shared_context=shared_context,
            deterministic_quality=deterministic_quality,
            attempt=attempt,
            stage=stage,
        ),
        "output_sha256": _digest(output, size=64),
        "execution_signature_sha256": _digest(
            shared_context.get("execution_signature") or {}, size=64
        ),
        "quality_disposition": str(output.get("status") or "unknown"),
        "privacy_scope": str(shared_context.get("privacy_scope") or "restricted"),
        "export_policy": "non_exportable",
        "completed_at": utc_now(),
        "output": output,
    }
    secure_atomic_write_json(path, receipt)
    return path


def _run_semantic_critic_with_receipt(
    *,
    semantic_critic: SemanticCritic,
    payload: dict[str, Any],
    shared_context: dict[str, Any],
    deterministic_quality: dict[str, Any],
    attempt: int,
    stage: str,
    artifact_dir: Path,
    review_trace_path: Path,
    agent_id: str,
    run_id: str,
) -> dict[str, Any]:
    workflow_policy = (
        shared_context.get("workflow_policy")
        if isinstance(shared_context.get("workflow_policy"), dict)
        else {}
    )
    resume = bool(workflow_policy.get("resume_semantic_critic_outputs", True))
    receipt = None
    if resume:
        receipt = _load_semantic_critic_result(
            artifact_dir,
            shared_context=shared_context,
            payload=payload,
            deterministic_quality=deterministic_quality,
            attempt=attempt,
            stage=stage,
        )
    if receipt is not None:
        append_jsonl(
            review_trace_path,
            {
                "event": "agent_semantic_critic.resumed",
                "agent_id": agent_id,
                "run_id": run_id,
                "context_id": shared_context["context_id"],
                "attempt": attempt,
                "stage": stage,
                "input_sha256": receipt["input_sha256"],
                "output_sha256": receipt["output_sha256"],
                "at": utc_now(),
            },
        )
        return dict(receipt["output"])

    output = semantic_critic(
        payload=payload,
        shared_context=shared_context,
        deterministic_quality=deterministic_quality,
        attempt=attempt,
    )
    if _semantic_critic_output_is_resumable(output):
        path = _write_semantic_critic_result(
            artifact_dir,
            shared_context=shared_context,
            payload=payload,
            deterministic_quality=deterministic_quality,
            attempt=attempt,
            stage=stage,
            output=output,
        )
        append_jsonl(
            review_trace_path,
            {
                "event": "agent_semantic_critic.receipt_written",
                "agent_id": agent_id,
                "run_id": run_id,
                "context_id": shared_context["context_id"],
                "attempt": attempt,
                "stage": stage,
                "receipt_path": str(path),
                "at": utc_now(),
            },
        )
    return output


def run_agent_quality_loop(
    *,
    agent_id: str,
    task: str,
    required_fields: list[str] | tuple[str, ...],
    allow_empty_fields: list[str] | tuple[str, ...] = (),
    artifact_dir: Path,
    run_id: str,
    generate: AgentGenerator,
    max_attempts: int = 3,
    min_total_text_chars: int = 500,
    min_list_items: int = 1,
    shared_context: dict[str, Any] | None = None,
    semantic_critic: SemanticCritic | None = None,
    worker_generate: WorkerGenerator | None = None,
    child_workflow_orchestrator: ChildWorkflowOrchestrator | None = None,
    semantic_threshold: float = 0.7,
    strict_research_quality: bool = False,
    require_live_ai: bool = False,
    require_post_dispatch_review: bool = False,
) -> dict[str, Any]:
    artifact_dir.mkdir(parents=True, exist_ok=True)
    trace_path = artifact_dir / "agent-quality-loop.jsonl"
    if shared_context is not None:
        write_shared_context(artifact_dir, shared_context)
    feedback: dict[str, Any] | None = None
    best_payload: dict[str, Any] = {}
    best_quality: dict[str, Any] = {
        "status": "fail",
        "score": 0.0,
        "blockers": ["not_run"],
        "detail_requests": [],
    }
    attempts_run = 0
    for attempt in range(1, max_attempts + 1):
        attempts_run = attempt
        attempt_task = task if feedback is None else task + _revision_suffix(feedback)
        primary_resumed = False
        if shared_context is not None:
            payload, primary_resumed = _run_primary_agent_with_receipt(
                generate=generate,
                attempt_task=attempt_task,
                feedback=feedback,
                shared_context=shared_context,
                attempt=attempt,
                artifact_dir=artifact_dir,
                trace_path=trace_path,
                agent_id=agent_id,
                run_id=run_id,
            )
        else:
            payload = generate(task=attempt_task, feedback=feedback, attempt=attempt)
        quality = evaluate_agent_output_quality(
            payload,
            required_fields=required_fields,
            allow_empty_fields=allow_empty_fields,
            min_total_text_chars=min_total_text_chars,
            min_list_items=min_list_items,
            strict_research_quality=strict_research_quality,
            require_live_ai=require_live_ai,
        )
        append_jsonl(
            trace_path,
            {
                "event": "agent_quality_loop.attempt",
                "agent_id": agent_id,
                "run_id": run_id,
                "attempt": attempt,
                "status": quality["status"],
                "score": quality["score"],
                "blockers": quality["blockers"],
                "at": utc_now(),
            },
        )
        if quality["score"] >= best_quality.get("score", 0.0):
            best_payload = payload
            best_quality = quality
        if quality["status"] == "pass":
            semantic_result: dict[str, Any] | None = None
            if semantic_critic is not None and shared_context is not None:
                review_dir = artifact_dir / "agent-review"
                review_dir.mkdir(parents=True, exist_ok=True)
                review_trace_path = review_dir / f"{shared_context['context_id']}.jsonl"
                semantic = _run_semantic_critic_with_receipt(
                    semantic_critic=semantic_critic,
                    payload=payload,
                    shared_context=shared_context,
                    deterministic_quality=quality,
                    attempt=attempt,
                    stage="initial",
                    artifact_dir=artifact_dir,
                    review_trace_path=review_trace_path,
                    agent_id=agent_id,
                    run_id=run_id,
                )
                append_jsonl(
                    review_trace_path,
                    {
                        "event": "agent_semantic_critic.completed",
                        "agent_id": agent_id,
                        "run_id": run_id,
                        "context_id": shared_context["context_id"],
                        "attempt": attempt,
                        "semantic_score": semantic.get("semantic_score"),
                        "status": semantic.get("status"),
                        "dispatch_task_count": len(semantic.get("dispatch_tasks") or []),
                        "at": utc_now(),
                    },
                )
                semantic_result = _semantic_quality_result(
                    semantic,
                    default_score=quality["score"],
                    semantic_threshold=semantic_threshold,
                    require_live_ai=require_live_ai,
                )
                if semantic_result["status"] != "pass" and (
                    semantic_result.get("dispatch_tasks") or semantic_result.get("workflow_plan")
                ):
                    dispatch = _run_dispatch_tasks(
                        payload=payload,
                        shared_context=shared_context,
                        semantic=semantic_result,
                        worker_generate=worker_generate,
                        child_workflow_orchestrator=child_workflow_orchestrator,
                        artifact_dir=artifact_dir,
                        run_id=run_id,
                        attempt=attempt,
                    )
                    if dispatch["worker_outputs"] and not dispatch["blockers"]:
                        if require_post_dispatch_review:
                            post_dispatch_semantic = _run_semantic_critic_with_receipt(
                                semantic_critic=semantic_critic,
                                payload=payload,
                                shared_context=shared_context,
                                deterministic_quality={
                                    **quality,
                                    "review_stage": "post_dispatch",
                                    "dispatch_worker_output_count": len(dispatch["worker_outputs"]),
                                    "dispatch_executed_task_count": dispatch.get("executed_task_count", 0),
                                },
                                attempt=attempt,
                                stage="post_dispatch",
                                artifact_dir=artifact_dir,
                                review_trace_path=review_trace_path,
                                agent_id=agent_id,
                                run_id=run_id,
                            )
                            append_jsonl(
                                review_trace_path,
                                {
                                    "event": "agent_semantic_critic.post_dispatch_completed",
                                    "agent_id": agent_id,
                                    "run_id": run_id,
                                    "context_id": shared_context["context_id"],
                                    "attempt": attempt,
                                    "semantic_score": post_dispatch_semantic.get("semantic_score"),
                                    "status": post_dispatch_semantic.get("status"),
                                    "worker_output_count": len(dispatch["worker_outputs"]),
                                    "at": utc_now(),
                                },
                            )
                            post_dispatch_result = _semantic_quality_result(
                                post_dispatch_semantic,
                                default_score=quality["score"],
                                semantic_threshold=semantic_threshold,
                                require_live_ai=require_live_ai,
                            )
                            if post_dispatch_result["status"] == "pass":
                                semantic_result = {
                                    **post_dispatch_result,
                                    "status": "pass_after_dispatch",
                                    "semantic_score": max(
                                        semantic_threshold,
                                        float(post_dispatch_result["semantic_score"]),
                                    ),
                                    "critic_findings": [
                                        *list(semantic_result.get("critic_findings") or []),
                                        *list(post_dispatch_result.get("critic_findings") or []),
                                    ],
                                    "blockers": [],
                                }
                            else:
                                semantic_result = {
                                    **post_dispatch_result,
                                    "critic_findings": [
                                        *list(semantic_result.get("critic_findings") or []),
                                        *list(post_dispatch_result.get("critic_findings") or []),
                                    ],
                                }
                        else:
                            semantic_result = {
                                **semantic_result,
                                "status": "pass_after_dispatch",
                                "semantic_score": max(semantic_threshold, float(semantic_result["semantic_score"])),
                                "blockers": [],
                            }
                    else:
                        semantic_result = {
                            **semantic_result,
                            "blockers": sorted(set(list(semantic_result.get("blockers") or []) + dispatch["blockers"])),
                        }
                if semantic_result["status"] not in {"pass", "pass_after_dispatch"}:
                    quality = {
                        **quality,
                        "status": "fail",
                        "semantic_status": semantic_result["status"],
                        "semantic_score": semantic_result["semantic_score"],
                        "critic_findings": semantic_result.get("critic_findings", []),
                        "blockers": sorted(set(list(quality.get("blockers") or []) + list(semantic_result.get("blockers") or []))),
                        "detail_requests": list(quality.get("detail_requests") or []) + list(semantic_result.get("detail_requests") or []),
                        "dispatch_worker_outputs": list(payload.get("worker_outputs") or []),
                    }
                    feedback = quality
                    if quality["score"] >= best_quality.get("score", 0.0):
                        best_payload = payload
                        best_quality = quality
                    critic_unavailable = any(
                        str(blocker).startswith("semantic_critic_ai_not_completed:")
                        for blocker in semantic_result.get("blockers") or []
                    )
                    if critic_unavailable:
                        append_jsonl(
                            trace_path,
                            {
                                "event": "agent_quality_loop.blocked",
                                "agent_id": agent_id,
                                "run_id": run_id,
                                "attempt": attempt,
                                "reason": "semantic_critic_unavailable",
                                "blockers": quality["blockers"],
                                "at": utc_now(),
                            },
                        )
                        break
                    if attempt < max_attempts:
                        append_jsonl(
                            trace_path,
                            {
                                "event": "agent_quality_loop.retry",
                                "agent_id": agent_id,
                                "run_id": run_id,
                                "next_attempt": attempt + 1,
                                "blockers": quality["blockers"],
                                "semantic_score": quality["semantic_score"],
                                "at": utc_now(),
                            },
                        )
                        continue
                    break
            quality = {**quality, "attempt_count": attempt, "max_attempts": max_attempts}
            if semantic_result is not None:
                quality.update(
                    {
                        "semantic_status": semantic_result["status"],
                        "semantic_score": semantic_result["semantic_score"],
                        "critic_findings": semantic_result.get("critic_findings", []),
                    }
                )
            payload["_quality"] = quality
            if (
                shared_context is not None
                and not primary_resumed
                and _primary_agent_output_is_resumable(payload)
            ):
                path = _write_primary_agent_result(
                    artifact_dir,
                    attempt_task=attempt_task,
                    feedback=feedback,
                    shared_context=shared_context,
                    attempt=attempt,
                    output=payload,
                )
                append_jsonl(
                    trace_path,
                    {
                        "event": "agent_quality_loop.generator_receipt_written",
                        "agent_id": agent_id,
                        "run_id": run_id,
                        "context_id": shared_context["context_id"],
                        "attempt": attempt,
                        "receipt_path": str(path),
                        "at": utc_now(),
                    },
                )
            append_jsonl(
                trace_path,
                {
                    "event": "agent_quality_loop.completed",
                    "agent_id": agent_id,
                    "run_id": run_id,
                    "attempt_count": attempt,
                    "status": "pass",
                    "at": utc_now(),
                },
            )
            return payload
        feedback = quality
        if attempt < max_attempts:
            append_jsonl(
                trace_path,
                {
                    "event": "agent_quality_loop.retry",
                    "agent_id": agent_id,
                    "run_id": run_id,
                    "next_attempt": attempt + 1,
                    "blockers": quality["blockers"],
                    "at": utc_now(),
                },
            )
    best_quality = {**best_quality, "attempt_count": attempts_run, "max_attempts": max_attempts}
    best_payload["_quality"] = best_quality
    append_jsonl(
        trace_path,
        {
            "event": "agent_quality_loop.completed",
            "agent_id": agent_id,
            "run_id": run_id,
            "attempt_count": attempts_run,
            "status": best_quality["status"],
            "blockers": best_quality.get("blockers", []),
            "at": utc_now(),
        },
    )
    return best_payload


def quality_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload.get("_quality") or {}, ensure_ascii=False, sort_keys=True)
