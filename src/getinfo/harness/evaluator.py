from __future__ import annotations

from getinfo.harness.contracts import (
    ContextEnvelope,
    EvaluationDecision,
    ExecutionPermit,
    TaskNode,
    WorkerExecution,
    WorkerOutput,
)


def _output_blockers(
    output: WorkerOutput,
    envelope: ContextEnvelope,
    task: TaskNode,
    current_blackboard_sequence: int | None,
) -> list[str]:
    blockers: list[str] = []
    if output.task_id != envelope.task_id:
        blockers.append("task_id_mismatch")
    if output.dossier_id != envelope.dossier_id:
        blockers.append("dossier_id_mismatch")
    if output.context_id != envelope.context_id:
        blockers.append("context_id_mismatch")
    if output.context_receipt_sha256 != envelope.receipt.receipt_sha256:
        blockers.append("context_receipt_mismatch")
    if current_blackboard_sequence is not None and current_blackboard_sequence != envelope.sequence_no:
        blockers.append("context_drift")

    output_evidence = set(output.evidence_ids)
    context_evidence = set(envelope.evidence_ids)
    if not output_evidence <= context_evidence:
        blockers.append("evidence_outside_context")
    child = output.child_workflow_request
    if child is not None and not set(child.evidence_ids) <= context_evidence:
        blockers.append("child_evidence_outside_scope")

    completed = output.status in {"completed", "completed_validated", "completed_with_gaps"}
    present_fields = {str(key) for result in output.results for key in result.payload.keys()}
    if completed:
        for field in task.required_output_fields:
            if field not in present_fields:
                blockers.append(f"missing_result_field:{field}")
        for result in output.results:
            result_evidence = set(result.evidence_ids)
            if not result_evidence <= context_evidence:
                blockers.append(f"result_evidence_outside_context:{result.result_id}")
            if not result_evidence <= output_evidence:
                blockers.append(f"result_evidence_outside_output:{result.result_id}")
    if output.status == "completed" and (output.uncertainty or output.missing_context):
        blockers.append("completed_has_gaps")
    if output.status == "completed_with_gaps" and not (output.uncertainty or output.missing_context):
        blockers.append("invalid_terminal_semantics")
    if output.status.startswith("blocked_") and output.results:
        blockers.append("invalid_terminal_semantics")
    if output.fallback_used and completed:
        blockers.append("fallback_as_success")
    if output.status == "completed_validated":
        blockers.append("worker_claimed_validated_terminal")
    return blockers


def evaluate_worker_execution(
    execution: WorkerExecution,
    envelope: ContextEnvelope,
    permit: ExecutionPermit,
    *,
    task: TaskNode,
    current_blackboard_sequence: int | None = None,
) -> EvaluationDecision:
    blockers = _output_blockers(output=execution.output, envelope=envelope, task=task,
                                current_blackboard_sequence=current_blackboard_sequence)
    if execution.permit_id != permit.permit_id:
        blockers.append("execution_permit_mismatch")
    if execution.context_receipt_sha256 != permit.context_receipt_sha256:
        blockers.append("execution_context_receipt_mismatch")
    if (
        permit.task_id != task.task_id
        or permit.task_type != task.task_type
        or permit.context_id != envelope.context_id
        or permit.context_receipt_sha256 != envelope.receipt.receipt_sha256
        or permit.evidence_ids != envelope.evidence_ids
        or permit.allowed_tools != task.allowed_tools
    ):
        blockers.append("invalid_execution_permit")

    model_receipt = execution.model_receipt
    if model_receipt is None and execution.output.status != "blocked_unknown_external_outcome":
        blockers.append("missing_model_call_receipt")
    elif model_receipt is not None:
        if model_receipt.permit_id != permit.permit_id:
            blockers.append("model_receipt_permit_mismatch")
        if model_receipt.context_receipt_sha256 != permit.context_receipt_sha256:
            blockers.append("model_receipt_context_mismatch")
        if model_receipt.cost_usd > permit.max_cost_usd:
            blockers.append("model_cost_exceeds_permit")
        if model_receipt.status != "completed" and execution.output.status.startswith("completed"):
            blockers.append("model_receipt_not_completed")

    for receipt in execution.tool_receipts:
        if receipt.permit_id != permit.permit_id:
            blockers.append(f"tool_receipt_permit_mismatch:{receipt.tool_name}")
        if receipt.context_receipt_sha256 != permit.context_receipt_sha256:
            blockers.append(f"tool_receipt_context_mismatch:{receipt.tool_name}")
        if receipt.tool_name not in permit.allowed_tools:
            blockers.append(f"tool_overreach:{receipt.tool_name}")
        if not set(receipt.evidence_ids) <= set(permit.evidence_ids):
            blockers.append(f"tool_evidence_outside_scope:{receipt.tool_name}")
    if execution.failure_kind and execution.output.status.startswith("completed"):
        blockers.append(f"execution_failure:{execution.failure_kind}")

    if blockers:
        return EvaluationDecision("failed_quality_gate", tuple(sorted(set(blockers))))
    if execution.output.status == "completed":
        if model_receipt is not None and model_receipt.accounting_uncertain:
            return EvaluationDecision(
                "completed_with_gaps", ("model_cost_accounting_uncertain",)
            )
        return EvaluationDecision("completed_validated")
    if execution.output.status == "needs_more_context":
        return EvaluationDecision("blocked_missing_evidence", ("worker_needs_more_context",))
    return EvaluationDecision(execution.output.status)


def evaluate_worker_output(
    output: WorkerOutput,
    envelope: ContextEnvelope,
    *,
    task: TaskNode | None = None,
    current_blackboard_sequence: int | None = None,
) -> EvaluationDecision:
    """Evaluate output grounding without granting execution-receipt trust."""
    expected_task = task or TaskNode(
        envelope.task_id,
        envelope.dossier_id,
        "Evaluate output.",
        evidence_ids=envelope.evidence_ids,
    )
    blockers = _output_blockers(output, envelope, expected_task, current_blackboard_sequence)
    if blockers:
        return EvaluationDecision("failed_quality_gate", tuple(sorted(set(blockers))))
    if output.status == "completed":
        return EvaluationDecision("completed_validated")
    return EvaluationDecision(output.status)
