from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict
from typing import Any

from getinfo.harness.blackboard import ResearchBlackboard
from getinfo.microkernel.models import to_plain_json
from getinfo.microkernel.repository import SQLMicrokernelRepository


_VOLATILE_CHECKPOINT_FIELDS = frozenset(
    {
        "runtime_claim_expires_at",
        "runtime_claim_id",
    }
)
_VOLATILE_EVENT_TYPES = frozenset(
    {
        "boot.recovery_checkpoint_reanchored",
        "runtime.recovery_claimed",
    }
)


def _plain_mapping(value: Mapping[str, Any]) -> dict[str, Any]:
    plain = to_plain_json(value)
    if not isinstance(plain, dict):
        raise TypeError("stored JSON mapping did not decode to an object")
    return plain


def _sha256(value: object) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _stable_checkpoint(value: Mapping[str, Any]) -> dict[str, Any]:
    checkpoint = _plain_mapping(value)
    return {
        key: item
        for key, item in checkpoint.items()
        if key not in _VOLATILE_CHECKPOINT_FIELDS
    }


def _process_projection(repository: SQLMicrokernelRepository) -> list[dict[str, Any]]:
    rows = repository._read_all("SELECT id FROM research_processes ORDER BY id")
    projected: list[dict[str, Any]] = []
    for row in rows:
        process = repository.get_process(str(row["id"]))
        projected.append(
            {
                "attempts": process.attempts,
                "autonomy_lease_id": process.autonomy_lease_id,
                "blockers": list(process.blockers),
                "budget": {
                    "max_compute_cost_usd": process.budget.max_compute_cost_usd,
                    "max_model_cost_usd": process.budget.max_model_cost_usd,
                    "max_wall_seconds": process.budget.max_wall_seconds,
                },
                "checkpoint": _stable_checkpoint(process.checkpoint),
                "context_snapshot_id": process.context_snapshot_id,
                "dependencies": list(process.dependencies),
                "dossier_id": process.dossier_id,
                "evidence_ids": list(process.evidence_ids),
                "objective": process.objective,
                "parent_process_id": process.parent_process_id,
                "priority": {
                    "score": process.priority.score,
                    "tier": process.priority.tier,
                },
                "process_id": process.id,
                "process_type": process.process_type,
                "raw": _plain_mapping(process.raw),
                "result_refs": list(process.result_refs),
                "state": process.state.value,
            }
        )
    return projected


def _interrupt_projection(repository: SQLMicrokernelRepository) -> list[dict[str, Any]]:
    rows = repository._read_all("SELECT id FROM research_interrupts ORDER BY id")
    projected: list[dict[str, Any]] = []
    for row in rows:
        interrupt = repository.get_interrupt(str(row["id"]))
        projected.append(
            {
                "consumed_by_process_id": interrupt.consumed_by_process_id,
                "dedupe_key": interrupt.dedupe_key,
                "dossier_id": interrupt.dossier_id,
                "interrupt_id": interrupt.id,
                "interrupt_type": interrupt.interrupt_type,
                "occurrence_count": interrupt.occurrence_count,
                "payload": _plain_mapping(interrupt.payload),
                "priority_score": interrupt.priority.score,
                "source_ref": interrupt.source_ref,
                "state": interrupt.state.value,
            }
        )
    return projected


def _lease_projection(repository: SQLMicrokernelRepository) -> list[dict[str, Any]]:
    rows = repository._read_all("SELECT id FROM autonomy_leases ORDER BY id")
    projected: list[dict[str, Any]] = []
    for row in rows:
        lease = repository.get_lease(str(row["id"]))
        projected.append(
            {
                "allowed_capabilities": list(lease.allowed_capabilities),
                "allowed_network_scopes": list(lease.allowed_network_scopes),
                "allowed_paths": list(lease.allowed_paths),
                "allowed_services": list(lease.allowed_services),
                "dossier_ids": list(lease.dossier_ids),
                "lease_id": lease.id,
                "limits": {
                    "max_compute_cost_usd": lease.max_compute_cost_usd,
                    "max_model_cost_usd": lease.max_model_cost_usd,
                    "max_wall_seconds": lease.max_wall_seconds,
                },
                "parent_lease_id": lease.parent_lease_id,
                "principal": lease.principal,
                "privacy_scopes": list(lease.privacy_scopes),
                "public_side_effects": lease.public_side_effects,
                "purpose": lease.purpose,
                "raw": _plain_mapping(lease.raw),
                "rollback_anchor": lease.rollback_anchor,
                "state": lease.state.value,
            }
        )
    return projected


def _decision_projection(repository: SQLMicrokernelRepository) -> list[dict[str, Any]]:
    rows = repository._read_all(
        "SELECT id FROM cognitive_decisions ORDER BY process_id, created_at, id"
    )
    projected: list[dict[str, Any]] = []
    for row in rows:
        decision = repository.get_decision(str(row["id"]))
        projected.append(
            {
                "child_workflow_requests": to_plain_json(
                    decision.child_workflow_requests
                ),
                "decision_id": decision.id,
                "decision_summary": decision.decision_summary,
                "evidence_ids": list(decision.evidence_ids),
                "expected_information_gain": decision.expected_information_gain,
                "operation": decision.operation,
                "process_id": decision.process_id,
                "proposed_syscalls": to_plain_json(decision.proposed_syscalls),
                "raw": _plain_mapping(decision.raw),
                "stop_or_continue": decision.stop_or_continue,
                "uncertainty": decision.uncertainty,
            }
        )
    return projected


def _event_projection(repository: SQLMicrokernelRepository) -> list[dict[str, Any]]:
    process_rows = repository._read_all("SELECT id FROM research_processes ORDER BY id")
    projected: list[dict[str, Any]] = []
    for process_row in process_rows:
        process_id = str(process_row["id"])
        stable_ordinal = 0
        for event in repository.list_events(process_id):
            if event.event_type in _VOLATILE_EVENT_TYPES:
                continue
            stable_ordinal += 1
            payload = _plain_mapping(event.payload)
            if event.event_type == "boot.worker_receipt_persisted":
                payload.pop("checkpoint_sha256", None)
            projected.append(
                {
                    "actor_id": event.actor_id,
                    "actor_type": event.actor_type,
                    "event_type": event.event_type,
                    "ordinal": stable_ordinal,
                    "payload": payload,
                    "process_id": event.process_id,
                }
            )
    return projected


def _checkpoint_records(
    processes: list[dict[str, Any]],
    field: str,
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for process in processes:
        checkpoint = process.get("checkpoint")
        if not isinstance(checkpoint, dict):
            continue
        record = checkpoint.get(field)
        if not isinstance(record, dict):
            continue
        records.append({"process_id": process["process_id"], **record})
    return sorted(records, key=lambda item: str(item["process_id"]))


def _worker_receipt_projection(
    repository: SQLMicrokernelRepository,
) -> list[dict[str, Any]]:
    rows = repository._read_all("SELECT id FROM research_processes ORDER BY id")
    receipts: list[dict[str, Any]] = []
    for row in rows:
        process_id = str(row["id"])
        for event in repository.list_events(process_id):
            if event.event_type != "boot.worker_receipt_persisted":
                continue
            payload = _plain_mapping(event.payload)
            payload.pop("checkpoint_sha256", None)
            receipts.append(
                {
                    "process_id": process_id,
                    **payload,
                }
            )
    return sorted(
        receipts,
        key=lambda item: (str(item.get("role")), str(item["process_id"])),
    )


def _worker_output_records(
    receipts: list[dict[str, Any]],
    field: str,
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for receipt in receipts:
        output = receipt.get("output")
        if not isinstance(output, dict):
            continue
        record = output.get(field)
        if not isinstance(record, dict):
            continue
        records.append({"process_id": receipt["process_id"], **record})
    return sorted(records, key=lambda item: str(item["process_id"]))


def _blackboard_projection(
    blackboard: ResearchBlackboard,
    dossier_id: str,
) -> dict[str, Any]:
    snapshot = blackboard.snapshot(dossier_id)
    snapshot_payload = asdict(snapshot)
    observations: list[dict[str, Any]] = []
    for sequence_no, observation in enumerate(snapshot.observations, start=1):
        payload = asdict(observation)
        observations.append(
            {
                **payload,
                "observation_sha256": _sha256(payload),
                "passage_anchor_sha256": _sha256(
                    {
                        "chunk_id": observation.chunk_id,
                        "evidence_ids": list(observation.evidence_ids),
                        "observation_id": observation.observation_id,
                        "source_ref": observation.source_ref,
                        "text": observation.text,
                    }
                ),
                "sequence_no": sequence_no,
            }
        )
    return {
        "dossier_id": snapshot.dossier_id,
        "observations": observations,
        "sequence_no": snapshot.sequence_no,
        "snapshot_sha256": _sha256(snapshot_payload),
    }


def build_kernel_snapshot(
    repository: SQLMicrokernelRepository,
    *,
    blackboard: ResearchBlackboard | None = None,
    dossier_id: str | None = None,
    invocation_witness: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Return a canonical projection of durable microkernel state.

    Wall-clock fields, filesystem roots, random event IDs, optimistic versions,
    and recovery-only claims are intentionally absent. Durable process/run
    identity, context anchors, evidence, leases, syscalls, experiments, and
    proposal state remain in the projection.
    """

    if not isinstance(repository, SQLMicrokernelRepository):
        raise TypeError("repository must be SQLMicrokernelRepository")
    if (blackboard is None) != (dossier_id is None):
        raise ValueError("blackboard and dossier_id must be supplied together")
    processes = _process_projection(repository)
    worker_receipts = _worker_receipt_projection(repository)
    checkpoint_artifact_reviews = _checkpoint_records(processes, "artifact_review")
    checkpoint_experiments = _checkpoint_records(processes, "experiment")
    checkpoint_proposals = _checkpoint_records(processes, "proposal")
    return {
        "artifact_reviews": (
            _worker_output_records(worker_receipts, "artifact_review")
            or checkpoint_artifact_reviews
        ),
        "blackboard": (
            _blackboard_projection(blackboard, dossier_id)
            if blackboard is not None and dossier_id is not None
            else None
        ),
        "cognitive_decisions": _decision_projection(repository),
        "events": _event_projection(repository),
        "experiments": (
            _worker_output_records(worker_receipts, "experiment")
            or checkpoint_experiments
        ),
        "interrupts": _interrupt_projection(repository),
        "invocation_witness": (
            _plain_mapping(invocation_witness)
            if invocation_witness is not None
            else None
        ),
        "leases": _lease_projection(repository),
        "processes": processes,
        "proposals": (
            _worker_output_records(worker_receipts, "proposal")
            or checkpoint_proposals
        ),
        "schema_version": 1,
        "worker_receipts": worker_receipts,
    }


__all__ = ["build_kernel_snapshot"]
