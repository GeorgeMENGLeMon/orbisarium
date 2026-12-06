from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from getinfo.dossiers.models import DossierHypothesis
from getinfo.experiments import (
    ArtifactRef,
    ComputeApproval,
    ComputeBudget,
    DatasetInput,
    DatasetManifest,
    EnvironmentManifest,
    ExperimentCompiler,
    ExperimentRun,
    ExternalComputeRequest,
    ExternalComputeResult,
    ExternalResultVerificationError,
    LocalExperimentRunner,
    MetricObservation,
    MetricSpec,
    VariantManifest,
    approve_external_compute_request,
    import_external_compute_result,
)
from getinfo.intelligence.experiment_executor import execute_measured_experiment


def _artifact(path: Path, media_type: str = "application/json") -> ArtifactRef:
    return ArtifactRef(
        content_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        location=str(path),
        producer_run_id="external-fixture",
        media_type=media_type,
        size_bytes=path.stat().st_size,
    )


def _external_blueprint(
    tmp_path: Path,
    *,
    gpu_count: int = 1,
    network_allowed: bool = False,
    max_cost_usd: float = 0.0,
    privacy_class: str = "public",
    wall_time_seconds: int = 120,
    safety_approval_class: str | None = None,
):
    tmp_path.mkdir(parents=True, exist_ok=True)
    dataset_path = tmp_path / "workload.json"
    dataset_path.write_text(
        json.dumps({"cases": [{"id": "case-1"}, {"id": "case-2"}]}, sort_keys=True),
        encoding="utf-8",
    )
    baseline_path = tmp_path / "baseline.py"
    baseline_path.write_text(
        "# immutable baseline release\nraise RuntimeError('external only')\n",
        encoding="utf-8",
    )
    candidate_path = tmp_path / "candidate.py"
    candidate_path.write_text(
        "# immutable candidate release\nraise RuntimeError('external only')\n",
        encoding="utf-8",
    )
    lock_path = tmp_path / "requirements.lock"
    lock_path.write_text("torch==2.8.0\n", encoding="utf-8")
    dataset = DatasetManifest(
        manifest_id="external-dataset-v1",
        name="Frozen external workload",
        inputs=(DatasetInput("workload.json", _artifact(dataset_path)),),
        license_id="internal-approved",
        privacy_class=privacy_class,
        split_definition="frozen evaluation split",
        sampling_method="complete enumeration",
        generation_provenance="Captured observations frozen before experiment design.",
        provenance_kind="observed",
        workload_ids=("case-1", "case-2"),
    )
    environment = EnvironmentManifest(
        manifest_id="external-environment-v1",
        git_commit="b" * 40,
        dependency_lock=_artifact(lock_path, "text/plain"),
        runtime="python3+cuda",
        platform="approved-gpu-adapter",
    )
    command = ("python", "{source}", "{dataset_dir}/workload.json", "{metrics_path}")
    baseline = VariantManifest(
        variant_id="external-baseline",
        artifact=_artifact(baseline_path, "text/x-python"),
        command=command,
        dataset_manifest_sha256=dataset.manifest_sha256,
        environment_manifest_sha256=environment.manifest_sha256,
    )
    candidate = replace(
        baseline,
        variant_id="external-candidate",
        artifact=_artifact(candidate_path, "text/x-python"),
    )
    metric = MetricSpec(
        name="accuracy",
        direction="higher_is_better",
        unit="proportion",
        aggregation="mean",
        baseline_value=0.5,
        tolerance=0.0,
        minimum_samples=2,
        uncertainty_method="normal_95",
        confidence_level=0.95,
        promotion_threshold=0.2,
        role="promotion",
    )
    return ExperimentCompiler().compile(
        hypothesis=DossierHypothesis(
            id="external-hypothesis",
            dossier_id="external-dossier",
            question_id=None,
            title="GPU extension",
            statement="The candidate improves the frozen GPU workload.",
            status="active",
            confidence=0.5,
            falsification_criteria="Candidate accuracy remains below 0.7.",
            evidence_ids=("external-evidence",),
            version=1,
            created_at="2026-07-26T00:00:00+00:00",
            updated_at="2026-07-26T00:00:00+00:00",
        ),
        source_snapshot_id="snapshot-external-compute-v1",
        source_snapshot_sha256="a" * 64,
        snapshot_evidence_ids=("external-evidence",),
        tier="extension",
        dataset=dataset,
        baseline=baseline,
        candidate=candidate,
        environment=environment,
        metrics=(metric,),
        budget=ComputeBudget(
            cpu_cores=2,
            gpu_count=gpu_count,
            memory_mb=4096,
            disk_mb=512,
            wall_time_seconds=wall_time_seconds,
            max_processes=8,
            network_allowed=network_allowed,
            max_cost_usd=max_cost_usd,
        ),
        validation_command=("getinfo-validate-metrics-v1",),
        safety_approval_class=safety_approval_class
        or ("private_data_egress" if privacy_class == "private" else "external_compute"),
    )


@pytest.mark.parametrize(
    ("kwargs", "missing_capability"),
    [
        ({"gpu_count": 1}, "gpu"),
        ({"gpu_count": 0, "max_cost_usd": 5.0}, "paid_compute"),
        ({"gpu_count": 0, "network_allowed": True}, "network"),
        ({"gpu_count": 0, "privacy_class": "private"}, "private_data_egress"),
        ({"gpu_count": 0, "wall_time_seconds": 120}, "long_running"),
        (
            {
                "gpu_count": 0,
                "wall_time_seconds": 30,
                "safety_approval_class": "browser_login_required",
            },
            "browser_login",
        ),
    ],
)
def test_nonlocal_run_compiles_unexecuted_external_request_without_approval(
    tmp_path: Path,
    kwargs: dict[str, object],
    missing_capability: str,
) -> None:
    blueprint = _external_blueprint(tmp_path / missing_capability, **kwargs)
    runner = LocalExperimentRunner(
        artifact_root=tmp_path / "runs",
        repository_root=Path(__file__).parents[2],
    )

    outcome = execute_measured_experiment(
        blueprint,
        runner=runner,
        run_id=f"external-{missing_capability}",
        external_adapter_name="approved-batch-adapter",
        external_provider="fixture-cloud",
        data_egress_policy="no egress unless separately approved",
    )

    assert isinstance(outcome, ExternalComputeRequest)
    assert outcome.status == "blocked_pending_approval"
    assert missing_capability in outcome.missing_capabilities
    assert outcome.approval is None
    assert outcome.job_bundle.content_sha256
    assert Path(outcome.job_bundle.location).is_file()
    assert not (tmp_path / "runs" / f"external-{missing_capability}" / "attempt-1").exists()


def _observation(
    *,
    observation_id: str,
    variant: str,
    samples: tuple[float, ...],
    artifact_sha256: str,
) -> MetricObservation:
    return MetricObservation.from_samples(
        observation_id=observation_id,
        metric_name="accuracy",
        variant=variant,
        raw_samples=samples,
        workload_ids=("case-1", "case-2"),
        warmup_runs=0,
        repeat_count=1,
        aggregation="mean",
        uncertainty_method="normal_95",
        confidence_level=0.95,
        hardware_context=(("accelerator", "fixture-gpu"),),
        software_context=(("runtime", "fixture"),),
        provenance_artifact_sha256=artifact_sha256,
    )


def test_approved_external_result_import_verifies_job_and_artifact_hashes(
    tmp_path: Path,
) -> None:
    blueprint = _external_blueprint(tmp_path / "inputs", max_cost_usd=5.0)
    request = execute_measured_experiment(
        blueprint,
        runner=LocalExperimentRunner(
            artifact_root=tmp_path / "runs",
            repository_root=Path(__file__).parents[2],
        ),
        run_id="external-approved",
        external_adapter_name="approved-batch-adapter",
        external_provider="fixture-cloud",
        data_egress_policy="public immutable inputs only",
    )
    assert isinstance(request, ExternalComputeRequest)
    approval = ComputeApproval(
        approval_id="approval-1",
        adapter_name="approved-batch-adapter",
        approved_by="reviewer-1",
        approved_at="2026-07-26T01:00:00+00:00",
        expires_at="2027-07-26T01:00:00+00:00",
        maximum_cost_usd=10.0,
        allowed_data_sha256=(blueprint.dataset.manifest_sha256,),
    )
    approved = approve_external_compute_request(request, approval)
    baseline_path = tmp_path / "external-baseline-result.json"
    baseline_path.write_text('{"accuracy": [0.5, 0.5]}', encoding="utf-8")
    candidate_path = tmp_path / "external-candidate-result.json"
    candidate_path.write_text('{"accuracy": [1.0, 1.0]}', encoding="utf-8")
    baseline_metric_ref = _artifact(baseline_path)
    candidate_metric_ref = _artifact(candidate_path)
    result = ExternalComputeResult(
        request_id=approved.request_id,
        run_id="external-approved",
        adapter_name="approved-batch-adapter",
        provider="fixture-cloud",
        job_bundle_sha256=approved.job_bundle.content_sha256,
        baseline_ref=blueprint.baseline.artifact,
        candidate_ref=blueprint.candidate.artifact,
        artifacts=(
            blueprint.baseline.artifact,
            blueprint.candidate.artifact,
            baseline_metric_ref,
            candidate_metric_ref,
        ),
        observations=(
            _observation(
                observation_id="external-baseline-observation",
                variant="baseline",
                samples=(0.5, 0.5),
                artifact_sha256=blueprint.baseline.artifact.content_sha256,
            ),
            _observation(
                observation_id="external-candidate-observation",
                variant="candidate",
                samples=(1.0, 1.0),
                artifact_sha256=blueprint.candidate.artifact.content_sha256,
            ),
        ),
        started_at="2026-07-26T01:05:00+00:00",
        finished_at="2026-07-26T01:06:00+00:00",
        provider_receipt="provider-receipt-1",
        actual_cost_usd=2.5,
    )

    imported = import_external_compute_result(approved, result)

    assert isinstance(imported, ExperimentRun)
    assert imported.status == "measured"
    assert imported.runner_receipt.route == "external"
    assert imported.runner_receipt.adapter_name == "approved-batch-adapter"
    assert imported.measurement_complete is True

    with pytest.raises(ExternalResultVerificationError, match="job bundle hash"):
        import_external_compute_result(
            approved,
            replace(result, job_bundle_sha256="0" * 64),
        )

    unbound_observation = replace(
        result.observations[1],
        provenance_artifact_sha256="f" * 64,
    )
    with pytest.raises(ExternalResultVerificationError, match="observation provenance"):
        import_external_compute_result(
            approved,
            replace(
                result,
                observations=(result.observations[0], unbound_observation),
            ),
        )

    candidate_path.write_text('{"accuracy": [0.0, 0.0]}', encoding="utf-8")
    with pytest.raises(ExternalResultVerificationError, match="artifact hash"):
        import_external_compute_result(approved, result)


def test_external_approval_cannot_expand_the_requested_cost_cap(
    tmp_path: Path,
) -> None:
    blueprint = _external_blueprint(tmp_path / "inputs", max_cost_usd=0.0)
    request = execute_measured_experiment(
        blueprint,
        runner=LocalExperimentRunner(
            artifact_root=tmp_path / "runs",
            repository_root=Path(__file__).parents[2],
        ),
        run_id="external-zero-cost",
        external_adapter_name="approved-batch-adapter",
        external_provider="fixture-cloud",
        data_egress_policy="public immutable inputs only",
    )
    assert isinstance(request, ExternalComputeRequest)
    approval = ComputeApproval(
        approval_id="approval-zero-cost",
        adapter_name=request.adapter_name,
        approved_by="reviewer-1",
        approved_at="2026-07-26T01:00:00+00:00",
        expires_at="2027-07-26T01:00:00+00:00",
        maximum_cost_usd=123.0,
        allowed_data_sha256=(blueprint.dataset.manifest_sha256,),
    )

    approved = approve_external_compute_request(request, approval)

    assert approved.maximum_cost_usd == 0.0


def test_external_result_cannot_substitute_variants_or_duplicate_observations(
    tmp_path: Path,
) -> None:
    blueprint = _external_blueprint(tmp_path / "inputs", max_cost_usd=5.0)
    request = execute_measured_experiment(
        blueprint,
        runner=LocalExperimentRunner(
            artifact_root=tmp_path / "runs",
            repository_root=Path(__file__).parents[2],
        ),
        run_id="external-substitution",
        external_adapter_name="approved-batch-adapter",
        external_provider="fixture-cloud",
        data_egress_policy="public immutable inputs only",
    )
    assert isinstance(request, ExternalComputeRequest)
    approved = approve_external_compute_request(
        request,
        ComputeApproval(
            approval_id="approval-substitution",
            adapter_name=request.adapter_name,
            approved_by="reviewer-1",
            approved_at="2026-07-26T01:00:00+00:00",
            expires_at="2027-07-26T01:00:00+00:00",
            maximum_cost_usd=5.0,
            allowed_data_sha256=(blueprint.dataset.manifest_sha256,),
        ),
    )
    replacement_baseline_path = tmp_path / "replacement-baseline.py"
    replacement_baseline_path.write_text("# substituted baseline\n", encoding="utf-8")
    replacement_candidate_path = tmp_path / "replacement-candidate.py"
    replacement_candidate_path.write_text("# substituted candidate\n", encoding="utf-8")
    replacement_baseline = _artifact(replacement_baseline_path, "text/x-python")
    replacement_candidate = _artifact(replacement_candidate_path, "text/x-python")
    observations = (
        _observation(
            observation_id="external-substitute-baseline",
            variant="baseline",
            samples=(0.5, 0.5),
            artifact_sha256=replacement_baseline.content_sha256,
        ),
        _observation(
            observation_id="external-substitute-candidate",
            variant="candidate",
            samples=(1.0, 1.0),
            artifact_sha256=replacement_candidate.content_sha256,
        ),
    )
    result = ExternalComputeResult(
        request_id=approved.request_id,
        run_id=approved.run_id,
        adapter_name=approved.adapter_name,
        provider=approved.provider,
        job_bundle_sha256=approved.job_bundle.content_sha256,
        baseline_ref=replacement_baseline,
        candidate_ref=replacement_candidate,
        artifacts=(replacement_baseline, replacement_candidate),
        observations=observations,
        started_at="2026-07-26T01:05:00+00:00",
        finished_at="2026-07-26T01:06:00+00:00",
        provider_receipt="provider-receipt-substitution",
        actual_cost_usd=1.0,
    )

    with pytest.raises(
        ExternalResultVerificationError,
        match="baseline/candidate identity",
    ):
        import_external_compute_result(approved, result)

    valid = replace(
        result,
        baseline_ref=blueprint.baseline.artifact,
        candidate_ref=blueprint.candidate.artifact,
        artifacts=(blueprint.baseline.artifact, blueprint.candidate.artifact),
        observations=(
            replace(
                observations[0],
                provenance_artifact_sha256=blueprint.baseline.artifact.content_sha256,
            ),
            replace(
                observations[1],
                provenance_artifact_sha256=blueprint.candidate.artifact.content_sha256,
            ),
        ),
    )
    duplicate = replace(
        valid.observations[1],
        observation_id="external-substitute-candidate-duplicate",
    )
    with pytest.raises(
        ExternalResultVerificationError,
        match="duplicate metric observation identity",
    ):
        import_external_compute_result(
            approved,
            replace(valid, observations=(*valid.observations, duplicate)),
        )
