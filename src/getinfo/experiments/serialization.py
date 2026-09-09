from __future__ import annotations

from dataclasses import asdict
from typing import Any

from getinfo.experiments.models import (
    ArtifactRef,
    ComputeApproval,
    ComputeBudget,
    DatasetInput,
    DatasetManifest,
    EnvironmentManifest,
    ExperimentBlueprint,
    ExperimentDecision,
    ExperimentFailure,
    ExperimentRun,
    ExternalComputeRequest,
    MetricComparison,
    MetricObservation,
    MetricSpec,
    RunnerReceipt,
    VariantManifest,
)


def artifact_from_dict(value: dict[str, Any]) -> ArtifactRef:
    return ArtifactRef(**value)


def dataset_from_dict(value: dict[str, Any]) -> DatasetManifest:
    return DatasetManifest(
        manifest_id=str(value["manifest_id"]),
        name=str(value["name"]),
        inputs=tuple(
            DatasetInput(
                logical_name=str(item["logical_name"]),
                artifact=artifact_from_dict(dict(item["artifact"])),
            )
            for item in value["inputs"]
        ),
        license_id=str(value["license_id"]),
        privacy_class=str(value["privacy_class"]),
        split_definition=str(value["split_definition"]),
        sampling_method=str(value["sampling_method"]),
        generation_provenance=str(value["generation_provenance"]),
        provenance_kind=str(value["provenance_kind"]),
        workload_ids=tuple(str(item) for item in value["workload_ids"]),
    )


def environment_from_dict(value: dict[str, Any]) -> EnvironmentManifest:
    return EnvironmentManifest(
        manifest_id=str(value["manifest_id"]),
        git_commit=str(value["git_commit"]),
        dependency_lock=artifact_from_dict(dict(value["dependency_lock"])),
        runtime=str(value["runtime"]),
        platform=str(value["platform"]),
        environment_variables=tuple(
            (str(item[0]), str(item[1]))
            for item in value.get("environment_variables", ())
        ),
    )


def variant_from_dict(value: dict[str, Any]) -> VariantManifest:
    return VariantManifest(
        variant_id=str(value["variant_id"]),
        artifact=artifact_from_dict(dict(value["artifact"])),
        command=tuple(str(item) for item in value["command"]),
        dataset_manifest_sha256=str(value["dataset_manifest_sha256"]),
        environment_manifest_sha256=str(value["environment_manifest_sha256"]),
        metrics_filename=str(value.get("metrics_filename") or "metrics.json"),
    )


def metric_spec_from_dict(value: dict[str, Any]) -> MetricSpec:
    return MetricSpec(
        name=str(value["name"]),
        direction=str(value["direction"]),
        unit=str(value["unit"]),
        aggregation=str(value["aggregation"]),
        baseline_value=float(value["baseline_value"]),
        tolerance=float(value["tolerance"]),
        minimum_samples=int(value["minimum_samples"]),
        uncertainty_method=str(value["uncertainty_method"]),
        confidence_level=float(value["confidence_level"]),
        promotion_threshold=float(value["promotion_threshold"]),
        role=str(value["role"]),
    )


def blueprint_to_dict(value: ExperimentBlueprint) -> dict[str, Any]:
    return asdict(value)


def blueprint_from_dict(value: dict[str, Any]) -> ExperimentBlueprint:
    return ExperimentBlueprint(
        blueprint_id=str(value["blueprint_id"]),
        dossier_id=str(value["dossier_id"]),
        hypothesis_id=str(value["hypothesis_id"]),
        hypothesis_statement=str(value["hypothesis_statement"]),
        source_snapshot_id=str(value["source_snapshot_id"]),
        source_snapshot_sha256=str(value["source_snapshot_sha256"]),
        tier=str(value["tier"]),  # type: ignore[arg-type]
        dataset=dataset_from_dict(dict(value["dataset"])),
        baseline=variant_from_dict(dict(value["baseline"])),
        candidate=variant_from_dict(dict(value["candidate"])),
        environment=environment_from_dict(dict(value["environment"])),
        metrics=tuple(metric_spec_from_dict(dict(item)) for item in value["metrics"]),
        budget=ComputeBudget(**dict(value["budget"])),
        falsification_rule=str(value["falsification_rule"]),
        validation_command=tuple(str(item) for item in value["validation_command"]),
        safety_approval_class=str(value["safety_approval_class"]),
        evidence_ids=tuple(str(item) for item in value["evidence_ids"]),
        reviewer_requirements=tuple(
            str(item) for item in value["reviewer_requirements"]
        ),
        utility_function=(
            str(value["utility_function"])
            if value.get("utility_function") is not None
            else None
        ),
    )


def runner_receipt_from_dict(value: dict[str, Any]) -> RunnerReceipt:
    return RunnerReceipt(
        receipt_id=str(value["receipt_id"]),
        route=str(value["route"]),
        runner_name=str(value["runner_name"]),
        physical_execution_id=str(value["physical_execution_id"]),
        git_commit=str(value["git_commit"]),
        dependency_lock_sha256=str(value["dependency_lock_sha256"]),
        platform_context=tuple(
            (str(item[0]), str(item[1])) for item in value["platform_context"]
        ),
        hardware_context=tuple(
            (str(item[0]), str(item[1])) for item in value["hardware_context"]
        ),
        baseline_command=tuple(str(item) for item in value["baseline_command"]),
        candidate_command=tuple(str(item) for item in value["candidate_command"]),
        validation_command=tuple(str(item) for item in value["validation_command"]),
        environment_allowlist=tuple(
            str(item) for item in value["environment_allowlist"]
        ),
        inherited_secret_names=tuple(
            str(item) for item in value["inherited_secret_names"]
        ),
        enforced_limits=tuple(
            (str(item[0]), str(item[1])) for item in value["enforced_limits"]
        ),
        network_disabled=bool(value["network_disabled"]),
        adapter_name=(
            str(value["adapter_name"]) if value.get("adapter_name") is not None else None
        ),
        provider=str(value["provider"]) if value.get("provider") is not None else None,
    )


def observation_from_dict(value: dict[str, Any]) -> MetricObservation:
    interval = value.get("uncertainty_interval")
    return MetricObservation(
        observation_id=str(value["observation_id"]),
        metric_name=str(value["metric_name"]),
        variant=str(value["variant"]),
        raw_samples=tuple(float(item) for item in value["raw_samples"]),
        workload_ids=tuple(str(item) for item in value["workload_ids"]),
        warmup_runs=int(value["warmup_runs"]),
        repeat_count=int(value["repeat_count"]),
        aggregation=str(value["aggregation"]),
        statistic=float(value["statistic"]),
        variance=float(value["variance"]),
        uncertainty_method=str(value["uncertainty_method"]),
        confidence_level=float(value["confidence_level"]),
        uncertainty_interval=(
            (float(interval[0]), float(interval[1])) if interval is not None else None
        ),
        hardware_context=tuple(
            (str(item[0]), str(item[1])) for item in value["hardware_context"]
        ),
        software_context=tuple(
            (str(item[0]), str(item[1])) for item in value["software_context"]
        ),
        provenance_artifact_sha256=str(value["provenance_artifact_sha256"]),
    )


def run_to_dict(value: ExperimentRun) -> dict[str, Any]:
    return asdict(value)


def run_from_dict(value: dict[str, Any]) -> ExperimentRun:
    failure = value.get("failure")
    return ExperimentRun(
        run_id=str(value["run_id"]),
        blueprint=blueprint_from_dict(dict(value["blueprint"])),
        execution_manifest_sha256=str(value["execution_manifest_sha256"]),
        runner_receipt=runner_receipt_from_dict(dict(value["runner_receipt"])),
        baseline_ref=artifact_from_dict(dict(value["baseline_ref"])),
        candidate_ref=artifact_from_dict(dict(value["candidate_ref"])),
        stdout_summary=str(value["stdout_summary"]),
        stderr_summary=str(value["stderr_summary"]),
        artifacts=tuple(artifact_from_dict(dict(item)) for item in value["artifacts"]),
        observations=tuple(
            observation_from_dict(dict(item)) for item in value["observations"]
        ),
        status=str(value["status"]),
        failure=ExperimentFailure(**dict(failure)) if failure is not None else None,
        baseline_exit_status=(
            int(value["baseline_exit_status"])
            if value.get("baseline_exit_status") is not None
            else None
        ),
        candidate_exit_status=(
            int(value["candidate_exit_status"])
            if value.get("candidate_exit_status") is not None
            else None
        ),
        started_at=str(value["started_at"]),
        finished_at=str(value["finished_at"]),
        measurement_complete=bool(value["measurement_complete"]),
    )


def decision_to_dict(value: ExperimentDecision) -> dict[str, Any]:
    return asdict(value)


def decision_from_dict(value: dict[str, Any]) -> ExperimentDecision:
    comparisons = []
    for item in value["comparisons"]:
        payload = dict(item)
        for field_name in ("baseline_interval", "candidate_interval"):
            interval = payload.get(field_name)
            if interval is not None:
                payload[field_name] = (float(interval[0]), float(interval[1]))
        comparisons.append(MetricComparison(**payload))
    return ExperimentDecision(
        decision_id=str(value["decision_id"]),
        run_id=str(value["run_id"]),
        blueprint_id=str(value["blueprint_id"]),
        comparisons=tuple(comparisons),
        falsification_result=str(value["falsification_result"]),
        metric_regressions=tuple(str(item) for item in value["metric_regressions"]),
        uncertainty_notes=tuple(str(item) for item in value["uncertainty_notes"]),
        kind=str(value["kind"]),  # type: ignore[arg-type]
        proposal_ref=(
            artifact_from_dict(dict(value["proposal_ref"]))
            if value.get("proposal_ref") is not None
            else None
        ),
        patch_ref=(
            artifact_from_dict(dict(value["patch_ref"]))
            if value.get("patch_ref") is not None
            else None
        ),
        reviewer_requirements=tuple(
            str(item) for item in value["reviewer_requirements"]
        ),
        research_outcome_qualified=bool(value["research_outcome_qualified"]),
        production_mutation_allowed=False,
    )


def external_request_to_dict(value: ExternalComputeRequest) -> dict[str, Any]:
    return asdict(value)


def external_request_from_dict(value: dict[str, Any]) -> ExternalComputeRequest:
    approval = value.get("approval")
    return ExternalComputeRequest(
        request_id=str(value["request_id"]),
        run_id=str(value["run_id"]),
        blueprint=blueprint_from_dict(dict(value["blueprint"])),
        missing_capabilities=tuple(
            str(item) for item in value["missing_capabilities"]
        ),
        job_bundle=artifact_from_dict(dict(value["job_bundle"])),
        adapter_name=str(value["adapter_name"]),
        provider=str(value["provider"]),
        maximum_cost_usd=float(value["maximum_cost_usd"]),
        data_egress_policy=str(value["data_egress_policy"]),
        callback_contract_sha256=str(value["callback_contract_sha256"]),
        expires_at=str(value["expires_at"]),
        status=str(value["status"]),
        approval=ComputeApproval(**dict(approval)) if approval is not None else None,
    )
