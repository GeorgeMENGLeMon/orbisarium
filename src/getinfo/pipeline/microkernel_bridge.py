from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from getinfo.microkernel.models import (
    PriorityVector,
    ProcessBudget,
    ProcessState,
    ResearchProcess,
    to_plain_json,
)
from getinfo.microkernel.repository import SQLMicrokernelRepository


_MANAGED_STEP_FAMILIES = (
    "research_expansion",
    "research_invention",
    "exploration",
    "daily_heavy",
    "experiment",
    "golden_dossier",
)


def _canonical_json(value: object) -> str:
    return json.dumps(
        to_plain_json(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _stable_process_id(
    *,
    contract_id: str,
    step_payload: object,
    dossier_id: str,
) -> str:
    payload = {
        "contract_id": contract_id,
        "dossier_id": dossier_id,
        "step": step_payload,
    }
    digest = hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()
    return f"process_bridge_{digest[:32]}"


def _is_managed_step(step_type: str) -> bool:
    return any(
        step_type.startswith(f"{family}.") for family in _MANAGED_STEP_FAMILIES
    )


def _string_tuple(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,) if value.strip() else ()
    if not isinstance(value, Sequence):
        return ()
    return tuple(
        dict.fromkeys(
            item.strip()
            for item in value
            if isinstance(item, str) and item.strip()
        )
    )


@dataclass(frozen=True)
class MicrokernelBridgeContext:
    repository: SQLMicrokernelRepository
    contract_id: str
    resolve_dossier_ids: Callable[[Mapping[str, Any]], Sequence[str]]
    priority: PriorityVector
    budget: ProcessBudget
    now: Callable[[], str]

    def __post_init__(self) -> None:
        if not isinstance(self.repository, SQLMicrokernelRepository):
            raise TypeError("repository must be SQLMicrokernelRepository")
        if not isinstance(self.contract_id, str) or not self.contract_id.strip():
            raise ValueError("contract_id is required")
        if not callable(self.resolve_dossier_ids):
            raise TypeError("resolve_dossier_ids must be callable")
        if not isinstance(self.priority, PriorityVector):
            raise TypeError("priority must be PriorityVector")
        if not isinstance(self.budget, ProcessBudget):
            raise TypeError("budget must be ProcessBudget")
        if not callable(self.now):
            raise TypeError("now must be callable")


@dataclass(frozen=True)
class BridgeSubmissionResult:
    status: str
    completed: bool = False
    process_ids: tuple[str, ...] = ()
    research_status: str | None = None
    result_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.status, str) or not self.status.strip():
            raise ValueError("status is required")
        if self.completed:
            raise ValueError("Stage A bridge submissions cannot report completion")
        if self.research_status is not None or self.result_refs:
            raise ValueError(
                "Stage A bridge submissions cannot expose terminal research results"
            )


def submit_contract_step_to_microkernel(
    step: Mapping[str, Any],
    context: MicrokernelBridgeContext,
) -> BridgeSubmissionResult:
    """Submit one cognitive contract step without executing it synchronously."""
    if not isinstance(step, Mapping):
        raise TypeError("step must be a mapping")
    if not isinstance(context, MicrokernelBridgeContext):
        raise TypeError("context must be MicrokernelBridgeContext")

    step_type = step.get("type")
    if not isinstance(step_type, str) or not _is_managed_step(step_type):
        return BridgeSubmissionResult(status="not_microkernel_managed")

    step_id = step.get("id")
    if not isinstance(step_id, str) or not step_id.strip():
        return BridgeSubmissionResult(status="rejected_invalid_step")

    resolved_dossiers = context.resolve_dossier_ids(step)
    if resolved_dossiers is None:
        return BridgeSubmissionResult(status="rejected_unresolved_dossier")
    if isinstance(resolved_dossiers, str) or not isinstance(
        resolved_dossiers, Sequence
    ):
        return BridgeSubmissionResult(status="rejected_invalid_dossier_resolution")
    original_dossiers = tuple(resolved_dossiers)
    if not original_dossiers:
        return BridgeSubmissionResult(status="rejected_unresolved_dossier")
    if any(
        not isinstance(item, str) or not item.strip()
        for item in original_dossiers
    ):
        return BridgeSubmissionResult(status="rejected_invalid_dossier_resolution")
    if len(original_dossiers) != 1:
        return BridgeSubmissionResult(status="rejected_ambiguous_dossier")
    dossier_id = original_dossiers[0].strip()

    step_payload = to_plain_json(step)
    input_payload = to_plain_json(step.get("input", {}))
    process_id = _stable_process_id(
        contract_id=context.contract_id,
        step_payload=step_payload,
        dossier_id=dossier_id,
    )
    objective = step.get("objective")
    if not isinstance(objective, str) or not objective.strip():
        objective = f"Execute {step_type} for dossier {dossier_id}."
    evidence_ids = _string_tuple(step.get("evidence_ids"))
    created_at = context.now()
    process = ResearchProcess.create(
        process_id=process_id,
        dossier_id=dossier_id,
        process_type=step_type,
        objective=objective,
        priority=context.priority,
        budget=context.budget,
        state=ProcessState.QUEUED,
        evidence_ids=evidence_ids,
        created_at=created_at,
        updated_at=created_at,
        raw={
            "submission_kind": "contract_step",
            "source_contract_id": context.contract_id,
            "source_step_id": step_id,
            "source_step_type": step_type,
            "source_input": input_payload,
            "source_step": step_payload,
        },
    )
    context.repository.create_process_if_absent(process)
    return BridgeSubmissionResult(status="queued", process_ids=(process_id,))


__all__ = [
    "BridgeSubmissionResult",
    "MicrokernelBridgeContext",
    "submit_contract_step_to_microkernel",
]
