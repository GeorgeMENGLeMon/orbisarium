from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from getinfo.experiments.models import (
    ArtifactRef,
    ComputeApproval,
    ExperimentFailure,
    ExperimentRun,
    ExternalComputeRequest,
    ExternalComputeResult,
    RunnerReceipt,
    canonical_sha256,
)


class ExternalResultVerificationError(ValueError):
    pass


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("external compute timestamps must be timezone-aware")
    return parsed.astimezone(UTC)


def _artifact(path: Path, *, producer_run_id: str) -> ArtifactRef:
    content = path.read_bytes()
    return ArtifactRef(
        content_sha256=hashlib.sha256(content).hexdigest(),
        location=str(path),
        producer_run_id=producer_run_id,
        media_type="application/vnd.getinfo.external-job+json",
        size_bytes=len(content),
    )


def compile_external_compute_request(
    *,
    blueprint,
    run_id: str,
    missing_capabilities: tuple[str, ...],
    artifact_root: Path,
    adapter_name: str,
    provider: str,
    data_egress_policy: str,
    expires_in_seconds: int = 3_600,
) -> ExternalComputeRequest:
    request_seed = canonical_sha256(
        {
            "run_id": run_id,
            "blueprint_sha256": blueprint.blueprint_sha256,
            "missing_capabilities": list(missing_capabilities),
            "adapter_name": adapter_name,
            "provider": provider,
        }
    )
    request_id = f"external-request-{request_seed[:24]}"
    request_dir = Path(artifact_root) / "external-requests" / request_id
    request_dir.mkdir(parents=True, exist_ok=True)
    job_path = request_dir / "job-bundle.json"
    job_payload = {
        "schema_version": 1,
        "request_id": request_id,
        "run_id": run_id,
        "blueprint_id": blueprint.blueprint_id,
        "blueprint_sha256": blueprint.blueprint_sha256,
        "dossier_id": blueprint.dossier_id,
        "hypothesis_id": blueprint.hypothesis_id,
        "source_snapshot_id": blueprint.source_snapshot_id,
        "source_snapshot_sha256": blueprint.source_snapshot_sha256,
        "evidence_ids": list(blueprint.evidence_ids),
        "dataset_manifest_sha256": blueprint.dataset.manifest_sha256,
        "dataset_inputs": [
            {
                "logical_name": item.logical_name,
                "content_sha256": item.artifact.content_sha256,
                "size_bytes": item.artifact.size_bytes,
            }
            for item in blueprint.dataset.inputs
        ],
        "baseline_artifact_sha256": blueprint.baseline.artifact.content_sha256,
        "candidate_artifact_sha256": blueprint.candidate.artifact.content_sha256,
        "environment_manifest_sha256": blueprint.environment.manifest_sha256,
        "baseline_command": list(blueprint.baseline.command),
        "candidate_command": list(blueprint.candidate.command),
        "validation_command": list(blueprint.validation_command),
        "metrics": [metric.name for metric in blueprint.metrics],
        "falsification_rule": blueprint.falsification_rule,
        "budget": {
            "cpu_cores": blueprint.budget.cpu_cores,
            "gpu_count": blueprint.budget.gpu_count,
            "memory_mb": blueprint.budget.memory_mb,
            "disk_mb": blueprint.budget.disk_mb,
            "wall_time_seconds": blueprint.budget.wall_time_seconds,
            "max_processes": blueprint.budget.max_processes,
            "network_allowed": blueprint.budget.network_allowed,
            "max_cost_usd": blueprint.budget.max_cost_usd,
        },
        "data_egress_policy": data_egress_policy,
    }
    job_path.write_text(
        json.dumps(job_payload, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    job_bundle = _artifact(job_path, producer_run_id=run_id)
    callback_contract_sha256 = canonical_sha256(
        {
            "request_id": request_id,
            "job_bundle_sha256": job_bundle.content_sha256,
            "required_artifact_hash_verification": True,
            "required_raw_observations": True,
            "required_provider_receipt": True,
        }
    )
    return ExternalComputeRequest(
        request_id=request_id,
        run_id=run_id,
        blueprint=blueprint,
        missing_capabilities=missing_capabilities,
        job_bundle=job_bundle,
        adapter_name=adapter_name,
        provider=provider,
        maximum_cost_usd=blueprint.budget.max_cost_usd,
        data_egress_policy=data_egress_policy,
        callback_contract_sha256=callback_contract_sha256,
        expires_at=(datetime.now(UTC) + timedelta(seconds=expires_in_seconds)).isoformat(),
        status="blocked_pending_approval",
        approval=None,
    )


def approve_external_compute_request(
    request: ExternalComputeRequest,
    approval: ComputeApproval,
) -> ExternalComputeRequest:
    if request.adapter_name != approval.adapter_name:
        raise ValueError("approval adapter does not match external request")
    if request.blueprint.dataset.manifest_sha256 not in approval.allowed_data_sha256:
        raise ValueError("approval does not cover the immutable dataset manifest")
    if _parse_time(approval.expires_at) <= datetime.now(UTC):
        raise ValueError("external compute approval has expired")
    return replace(
        request,
        maximum_cost_usd=min(
            request.maximum_cost_usd,
            approval.maximum_cost_usd,
        ),
        expires_at=min(
            _parse_time(request.expires_at),
            _parse_time(approval.expires_at),
        ).isoformat(),
        status="approved_unexecuted",
        approval=approval,
    )


def _complete_observations(request: ExternalComputeRequest, result: ExternalComputeResult) -> bool:
    expected = {
        (metric.name, variant)
        for metric in request.blueprint.metrics
        for variant in ("baseline", "candidate")
    }
    identities = [
        (item.metric_name, item.variant) for item in result.observations
    ]
    if len(identities) != len(set(identities)):
        raise ExternalResultVerificationError(
            "duplicate metric observation identity"
        )
    observed = set(identities)
    if observed != expected:
        return False
    for metric in request.blueprint.metrics:
        for observation in result.observations:
            if observation.metric_name != metric.name:
                continue
            if len(observation.raw_samples) < metric.minimum_samples:
                return False
            if observation.workload_ids != request.blueprint.dataset.workload_ids:
                return False
    return True


def import_external_compute_result(
    request: ExternalComputeRequest,
    result: ExternalComputeResult,
) -> ExperimentRun:
    if request.status != "approved_unexecuted" or request.approval is None:
        raise ExternalResultVerificationError("external result import requires current approval")
    if _parse_time(request.expires_at) <= datetime.now(UTC):
        raise ExternalResultVerificationError("external compute request has expired")
    if result.request_id != request.request_id or result.run_id != request.run_id:
        raise ExternalResultVerificationError("external result request binding mismatch")
    if (
        result.adapter_name != request.adapter_name
        or result.provider != request.provider
    ):
        raise ExternalResultVerificationError("external result adapter/provider mismatch")
    if result.job_bundle_sha256 != request.job_bundle.content_sha256:
        raise ExternalResultVerificationError("external result job bundle hash mismatch")
    if not request.job_bundle.verify_local():
        raise ExternalResultVerificationError("external request job bundle hash mismatch")
    if result.actual_cost_usd > request.maximum_cost_usd:
        raise ExternalResultVerificationError("external result exceeds approved monetary cap")
    if (
        result.baseline_ref != request.blueprint.baseline.artifact
        or result.candidate_ref != request.blueprint.candidate.artifact
    ):
        raise ExternalResultVerificationError(
            "external result baseline/candidate identity does not match blueprint"
        )
    for artifact in result.artifacts:
        if not artifact.verify_local():
            raise ExternalResultVerificationError(
                f"external result artifact hash mismatch: {artifact.location}"
            )
    artifact_hashes = {artifact.content_sha256 for artifact in result.artifacts}
    if any(
        observation.provenance_artifact_sha256 not in artifact_hashes
        for observation in result.observations
    ):
        raise ExternalResultVerificationError(
            "external result observation provenance is not bound to a verified artifact hash"
        )
    if result.baseline_ref not in result.artifacts or result.candidate_ref not in result.artifacts:
        raise ExternalResultVerificationError("external result baseline/candidate refs are unbound")
    expected_provenance = {
        "baseline": request.blueprint.baseline.artifact.content_sha256,
        "candidate": request.blueprint.candidate.artifact.content_sha256,
    }
    if any(
        observation.provenance_artifact_sha256
        != expected_provenance[observation.variant]
        for observation in result.observations
    ):
        raise ExternalResultVerificationError(
            "external result observation provenance does not match executable variants"
        )
    complete = _complete_observations(request, result)
    failure = (
        None
        if complete
        else ExperimentFailure(
            kind="partial_workload",
            message="external result omitted required raw observations or workloads",
        )
    )
    receipt = RunnerReceipt(
        receipt_id=(
            "external-receipt-"
            + hashlib.sha256(result.provider_receipt.encode()).hexdigest()[:24]
        ),
        route="external",
        runner_name="getinfo-external-import-v1",
        physical_execution_id=result.provider_receipt,
        git_commit=request.blueprint.environment.git_commit,
        dependency_lock_sha256=request.blueprint.environment.dependency_lock.content_sha256,
        platform_context=(("provider", result.provider),),
        hardware_context=(("adapter", result.adapter_name),),
        baseline_command=request.blueprint.baseline.command,
        candidate_command=request.blueprint.candidate.command,
        validation_command=request.blueprint.validation_command,
        environment_allowlist=tuple(
            key for key, _ in request.blueprint.environment.environment_variables
        ),
        inherited_secret_names=(),
        enforced_limits=(
            ("approved_cost_usd", str(request.maximum_cost_usd)),
            ("actual_cost_usd", str(result.actual_cost_usd)),
            ("wall_time_seconds", str(request.blueprint.budget.wall_time_seconds)),
        ),
        network_disabled=not request.blueprint.budget.network_allowed,
        adapter_name=result.adapter_name,
        provider=result.provider,
    )
    execution_manifest_sha256 = canonical_sha256(
        {
            "request_id": request.request_id,
            "job_bundle_sha256": request.job_bundle.content_sha256,
            "callback_contract_sha256": request.callback_contract_sha256,
            "provider_receipt": result.provider_receipt,
            "artifact_sha256": [item.content_sha256 for item in result.artifacts],
        }
    )
    return ExperimentRun(
        run_id=result.run_id,
        blueprint=request.blueprint,
        execution_manifest_sha256=execution_manifest_sha256,
        runner_receipt=receipt,
        baseline_ref=result.baseline_ref,
        candidate_ref=result.candidate_ref,
        stdout_summary="",
        stderr_summary="",
        artifacts=(request.job_bundle, *result.artifacts),
        observations=result.observations,
        status="measured" if complete else "partial",
        failure=failure,
        baseline_exit_status=0,
        candidate_exit_status=0,
        started_at=result.started_at,
        finished_at=result.finished_at,
        measurement_complete=complete,
    )
