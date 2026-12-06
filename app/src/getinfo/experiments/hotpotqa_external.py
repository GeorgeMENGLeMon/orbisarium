from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from getinfo.experiments.environment_identity import (
    verify_hotpotqa_production_repository_checkout,
)

from getinfo.experiments.external_compute import (
    approve_external_compute_request,
    compile_external_compute_request,
    import_external_compute_result,
)
from getinfo.experiments.hotpotqa_benchmark import (
    HOTPOTQA_CANONICAL_URL,
    FrozenHotpotQAModelExecutionBenchmark,
    load_hotpotqa_model_execution_benchmark,
)
from getinfo.experiments.hotpotqa_authority import (
    IMPLEMENTATION_ONLY_ISOLATION_POLICY_SHA256,
    HotpotQAAuthority,
    HotpotQAAuthorityBlocked,
)
from getinfo.experiments.hotpotqa_experiment import (
    HotpotQAExperimentRequest,
    hotpotqa_retryable_http_statuses,
    load_hotpotqa_experiment_request,
)
from getinfo.experiments.hotpotqa_isolation import (
    HotpotQAIsolationPolicies,
    HotpotQAIsolationConfig,
    HotpotQAIsolationPaths,
    IsolationPolicyError,
    build_hotpotqa_isolation_policies,
    preflight_hotpotqa_isolation,
)
from getinfo.experiments.hotpotqa_provider_gateway import (
    ExpectedProviderCall,
    GatewayVerificationError,
    HotpotQAProviderGateway,
    load_provider_gateway_event_artifact,
    verify_provider_gateway_events,
)
from getinfo.experiments.hotpotqa_runner import (
    evaluate_hotpotqa_execution,
    load_hotpotqa_execution,
)
from getinfo.experiments.models import (
    ArtifactRef,
    ComputeApproval,
    ComputeBudget,
    DatasetInput,
    DatasetManifest,
    EnvironmentManifest,
    ExperimentBlueprint,
    ExperimentRun,
    ExternalComputeRequest,
    ExternalComputeResult,
    MetricObservation,
    MetricSpec,
    VariantManifest,
    canonical_sha256,
)
from getinfo.experiments.serialization import external_request_to_dict, run_to_dict


_ADAPTER_NAME = "hotpotqa-cpa-responses-v1"
_EGRESS_POLICY = "public_questions_and_context_only_no_gold"
_FALSIFICATION_RULE = "react_answer_f1_delta<=0 or react_exact_match_delta<=0"
_PREDICTION_COMMAND = (
    sys.executable,
    "-m",
    "getinfo.experiments.hotpotqa_worker",
    "predict",
    "--request",
    "{dataset_dir}/experiment/request.json",
    "--output-dir",
    "{bundle_root}",
)
_EVALUATION_COMMAND = (
    sys.executable,
    "-m",
    "getinfo.experiments.hotpotqa_worker",
    "evaluate",
    "--execution-manifest",
    "{bundle_root}/execution/manifest.json",
    "--output-dir",
    "{bundle_root}/evaluation",
)
_VARIANT_IDENTITY_COMMAND = (
    sys.executable,
    "-m",
    "getinfo.experiments.hotpotqa_worker",
    "describe",
    "--request",
    "{dataset_dir}/experiment/request.json",
)
_SECRET_MARKERS = (
    "api_key",
    "password",
    "secret",
    "access_token",
    "refresh_token",
    "private_key",
    "credential",
)
_EVALUATION_ENV_ALLOWLIST = frozenset(
    {
        "HOME",
        "LANG",
        "LC_ALL",
        "PATH",
        "PYTHONHOME",
        "PYTHONPATH",
        "PYTHONUNBUFFERED",
        "TMPDIR",
        "TZ",
        "VIRTUAL_ENV",
    }
)


class HotpotQAExternalIntegrationBlocked(ValueError):
    """The frozen experiment cannot honestly enter the external result gate."""


@dataclass(frozen=True, slots=True)
class HotpotQAExternalPhaseExecution:
    phase: str
    command: tuple[str, ...]
    worker_receipt_path: Path
    authority_receipt_path: Path
    authority_receipt_sha256: str
    provider_event_artifact_path: Path | None = None
    provider_event_artifact_sha256: str | None = None
    isolation_policy_sha256: str = IMPLEMENTATION_ONLY_ISOLATION_POLICY_SHA256


@dataclass(frozen=True, slots=True)
class HotpotQAExternalProductionRuntime:
    isolation_config: HotpotQAIsolationConfig
    isolation_paths: HotpotQAIsolationPaths
    provider_event_artifact_path: Path


def _production_isolation_policies(
    *,
    runtime: HotpotQAExternalProductionRuntime,
    bundle_root: Path,
    phase: str,
) -> tuple[HotpotQAIsolationPolicies, str]:
    try:
        policies = build_hotpotqa_isolation_policies(runtime.isolation_config)
        preflight = preflight_hotpotqa_isolation(
            policies,
            runtime.isolation_paths,
        )
    except (IsolationPolicyError, KeyError, OSError) as exc:
        raise HotpotQAExternalIntegrationBlocked(
            f"HotpotQA production isolation preflight failed: {exc}"
        ) from exc
    if not preflight.ok or preflight.policy_sha256 != policies.identity_sha256():
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA production isolation preflight binding mismatch"
        )
    expected_root = (
        runtime.isolation_paths.prediction_output_dir
        if phase == "prediction"
        else runtime.isolation_paths.evaluation_output_dir
    )
    if Path(expected_root).resolve() != Path(bundle_root).resolve():
        raise HotpotQAExternalIntegrationBlocked(
            f"HotpotQA {phase} bundle root does not match the isolation policy"
        )
    event_path = Path(runtime.provider_event_artifact_path)
    for child_root in (
        runtime.isolation_paths.prediction_output_dir,
        runtime.isolation_paths.evaluation_output_dir,
    ):
        if event_path.resolve(strict=False).is_relative_to(
            Path(child_root).resolve()
        ):
            raise HotpotQAExternalIntegrationBlocked(
                "HotpotQA provider event artifact must remain outside worker roots"
            )
    return policies, preflight.policy_sha256


def _verify_production_worker_checkout(
    *,
    experiment: HotpotQAExperimentRequest,
    runtime: HotpotQAExternalProductionRuntime,
) -> Path:
    pythonpath = tuple(runtime.isolation_config.worker_pythonpath)
    if not pythonpath:
        raise HotpotQAExternalIntegrationBlocked(
            "production HotpotQA worker PYTHONPATH is not frozen"
        )
    source_path = Path(pythonpath[0])
    if source_path.name != "src":
        raise HotpotQAExternalIntegrationBlocked(
            "production HotpotQA worker PYTHONPATH must begin with the frozen src directory"
        )
    repository_root = source_path.parent
    try:
        verified = verify_hotpotqa_production_repository_checkout(
            experiment.payload.get("production_environment"),
            repository_root=repository_root,
        )
    except (OSError, ValueError) as exc:
        raise HotpotQAExternalIntegrationBlocked(
            f"production HotpotQA worker checkout verification failed: {exc}"
        ) from exc
    if source_path.resolve() != (verified / "src").resolve():
        raise HotpotQAExternalIntegrationBlocked(
            "production HotpotQA worker source path does not match the frozen checkout"
        )
    return verified


def _verify_production_worker_executable(command: Sequence[str]) -> Path:
    if not command:
        raise HotpotQAExternalIntegrationBlocked(
            "production HotpotQA worker command is empty"
        )
    executable = Path(command[0])
    if not executable.is_absolute():
        raise HotpotQAExternalIntegrationBlocked(
            "production HotpotQA worker executable must be absolute"
        )
    try:
        metadata = executable.lstat()
    except OSError as exc:
        raise HotpotQAExternalIntegrationBlocked(
            "production HotpotQA worker executable is unavailable"
        ) from exc
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISREG(metadata.st_mode)
        or metadata.st_uid != 0
        or stat.S_IMODE(metadata.st_mode) & 0o022
        or not stat.S_IMODE(metadata.st_mode) & 0o111
    ):
        raise HotpotQAExternalIntegrationBlocked(
            "production HotpotQA worker executable is not immutable root-owned code"
        )
    return executable


def _expected_provider_calls_from_execution(
    execution: Any,
) -> tuple[ExpectedProviderCall, ...]:
    if execution.status != "completed":
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA provider attestation requires a completed execution"
        )
    expected: list[ExpectedProviderCall] = []
    for record in (*execution.direct_records, *execution.react_records):
        if not (
            len(record.prompt_sha256)
            == len(record.provider_request_ids)
            == len(record.response_sha256)
            == record.model_calls
        ):
            raise HotpotQAExternalIntegrationBlocked(
                "HotpotQA execution call evidence is incomplete"
            )
        expected.extend(
            ExpectedProviderCall(
                prompt_sha256=prompt_sha256,
                provider_request_id=provider_request_id,
                structured_output_sha256=response_sha256,
            )
            for prompt_sha256, provider_request_id, response_sha256 in zip(
                record.prompt_sha256,
                record.provider_request_ids,
                record.response_sha256,
                strict=True,
            )
        )
    if not expected:
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA execution has no provider calls to attest"
        )
    return tuple(expected)


def _canonical_bytes(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def verify_hotpotqa_external_phase_receipt(
    path: Path,
    *,
    authority: HotpotQAAuthority,
) -> dict[str, Any]:
    try:
        return authority.verify_receipt(Path(path))
    except HotpotQAAuthorityBlocked as exc:
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA external phase authority receipt is unavailable or invalid"
        ) from exc


def _approved_request_sha256(request: ExternalComputeRequest) -> str:
    return canonical_sha256(external_request_to_dict(request))


def _artifact(path: Path, *, run_id: str, media_type: str) -> ArtifactRef:
    content = path.read_bytes()
    return ArtifactRef(
        content_sha256=_sha256_bytes(content),
        location=str(path),
        producer_run_id=run_id,
        media_type=media_type,
        size_bytes=len(content),
    )


def _write_immutable(path: Path, payload: object, *, run_id: str) -> ArtifactRef:
    content = json.dumps(
        payload,
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    ).encode("utf-8") + b"\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != content:
            raise ValueError(f"immutable HotpotQA external artifact differs: {path}")
    else:
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_bytes(content)
        temporary.replace(path)
    return _artifact(
        path,
        run_id=run_id,
        media_type="application/vnd.getinfo.hotpotqa-variant+json",
    )


def _required(value: object, name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{name} is required")
    return normalized


def _reject_secret_fields(value: object, *, path: str = "payload") -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            normalized_key = str(key).lower()
            if any(marker in normalized_key for marker in _SECRET_MARKERS):
                raise ValueError(f"secret-like field is forbidden at {path}.{key}")
            _reject_secret_fields(item, path=f"{path}.{key}")
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for index, item in enumerate(value):
            _reject_secret_fields(item, path=f"{path}[{index}]")


def _frozen_environment_artifacts(
    experiment: HotpotQAExperimentRequest,
    *,
    run_id: str,
) -> tuple[str, ArtifactRef]:
    identity = experiment.payload.get("production_environment")
    if not isinstance(identity, Mapping):
        raise ValueError("HotpotQA frozen production environment identity is missing")
    git = identity.get("git")
    lock = identity.get("python_dependency_lock")
    if not isinstance(git, Mapping) or not isinstance(lock, Mapping):
        raise ValueError("HotpotQA frozen production environment identity is incomplete")

    relative_lock = Path(_required(lock.get("uri"), "dependency lock URI"))
    lock_path = (experiment.request_path.parent / relative_lock).resolve()
    dependency_ref = _artifact(
        lock_path,
        run_id=run_id,
        media_type="application/vnd.pypa.requirements.lock",
    )
    if (
        dependency_ref.content_sha256 != lock.get("sha256")
        or dependency_ref.size_bytes != lock.get("size_bytes")
    ):
        raise ValueError("HotpotQA frozen dependency lock identity mismatch")
    return _required(git.get("commit"), "frozen Git commit"), dependency_ref


def _benchmark_inputs(
    benchmark: FrozenHotpotQAModelExecutionBenchmark,
    experiment: HotpotQAExperimentRequest,
    *,
    run_id: str,
) -> tuple[DatasetInput, ...]:
    return (
        DatasetInput(
            "benchmark/manifest.json",
            _artifact(
                benchmark.manifest_path,
                run_id=run_id,
                media_type="application/json",
            ),
        ),
        DatasetInput(
            "benchmark/tasks.jsonl",
            _artifact(
                benchmark.tasks_path,
                run_id=run_id,
                media_type="application/x-ndjson",
            ),
        ),
        DatasetInput(
            "experiment/request.json",
            _artifact(
                experiment.request_path,
                run_id=run_id,
                media_type="application/vnd.getinfo.hotpotqa-request+json",
            ),
        ),
    )


def _variant_payload(
    experiment: HotpotQAExperimentRequest,
    *,
    variant: str,
) -> dict[str, Any]:
    request_variant = experiment.payload["variants"][variant]
    route = experiment.payload["model_route"]
    payload = {
        "schema_version": 1,
        "experiment_request_id": experiment.request_id,
        "experiment_request_sha256": experiment.request_sha256,
        "topic_id": experiment.payload["topic_id"],
        "hypothesis_id": experiment.payload["hypothesis_id"],
        "variant": variant,
        "provider": route["provider"],
        "model": route["model"],
        "reasoning_effort": route["reasoning_effort"],
        "api_style": route["api_style"],
        "route_sha256": route["sha256"],
        "prompt_template": request_variant["prompt_template"],
        "prompt_template_sha256": request_variant["prompt_template_sha256"],
        "context_policy": request_variant["context_policy"],
        "tool_access": request_variant["tool_access"],
        "data_egress_policy": _EGRESS_POLICY,
        "gold_visible_to_model": False,
    }
    if variant == "react":
        payload.update(
            {
                "max_steps": request_variant["max_steps"],
                "search_top_k": request_variant["search_top_k"],
                "search_algorithm": request_variant["search_algorithm"],
            }
        )
    _reject_secret_fields(payload)
    return payload


def _bind_raw_data_egress(
    request: ExternalComputeRequest,
    *,
    evaluator_only_gold_sha256: str,
) -> ExternalComputeRequest:
    inputs = {
        item.logical_name: item.artifact.content_sha256
        for item in request.blueprint.dataset.inputs
    }
    allowed_names = [
        "benchmark/manifest.json",
        "benchmark/tasks.jsonl",
        "experiment/request.json",
    ]
    forbidden_names = ["benchmark/gold.jsonl"]
    job_path = Path(request.job_bundle.location)
    job_payload = json.loads(job_path.read_text(encoding="utf-8"))
    if not isinstance(job_payload, dict):
        raise ValueError("external job bundle must be an object")
    job_payload["raw_data_egress"] = {
        "policy": _EGRESS_POLICY,
        "allowed_logical_names": allowed_names,
        "allowed_artifact_sha256": [inputs[name] for name in allowed_names],
        "forbidden_logical_names": forbidden_names,
        "forbidden_artifact_sha256": [evaluator_only_gold_sha256],
        "gold_visible_to_model": False,
    }
    job_payload.pop("baseline_command", None)
    job_payload.pop("candidate_command", None)
    job_payload["execution_mode"] = "paired_two_phase_gold_isolated_v1"
    job_payload["prediction_command"] = list(_PREDICTION_COMMAND)
    job_payload["evaluation_command"] = list(_EVALUATION_COMMAND)
    job_payload["phase_order"] = [
        "prediction_without_gold",
        "gold_transfer_after_prediction",
        "evaluation_without_model_provider",
    ]
    job_payload["variant_manifest_role"] = "identity_description_only"
    job_payload["variant_manifests"] = {
        "baseline": {
            "variant_id": request.blueprint.baseline.variant_id,
            "artifact_sha256": request.blueprint.baseline.artifact.content_sha256,
        },
        "candidate": {
            "variant_id": request.blueprint.candidate.variant_id,
            "artifact_sha256": request.blueprint.candidate.artifact.content_sha256,
        },
    }
    _reject_secret_fields(job_payload, path="job_bundle")
    content = json.dumps(
        job_payload,
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    ).encode("utf-8") + b"\n"
    temporary = job_path.with_name(job_path.name + ".tmp")
    temporary.write_bytes(content)
    temporary.replace(job_path)
    job_bundle = _artifact(
        job_path,
        run_id=request.run_id,
        media_type="application/vnd.getinfo.external-job+json",
    )
    callback_contract_sha256 = canonical_sha256(
        {
            "request_id": request.request_id,
            "job_bundle_sha256": job_bundle.content_sha256,
            "required_artifact_hash_verification": True,
            "required_raw_observations": True,
            "required_provider_receipt": True,
            "raw_data_egress_sha256": canonical_sha256(
                job_payload["raw_data_egress"]
            ),
            "prediction_command_sha256": canonical_sha256(
                job_payload["prediction_command"]
            ),
            "evaluation_command_sha256": canonical_sha256(
                job_payload["evaluation_command"]
            ),
        }
    )
    return replace(
        request,
        job_bundle=job_bundle,
        callback_contract_sha256=callback_contract_sha256,
    )


def compile_hotpotqa_external_request(
    *,
    experiment_request_path: Path,
    artifact_root: Path,
    run_id: str,
    dossier_id: str,
    evidence_ids: tuple[str, ...],
    expires_in_seconds: int = 3_600,
) -> ExternalComputeRequest:
    experiment = load_hotpotqa_experiment_request(experiment_request_path)
    if not experiment.external_live_promotion_allowed:
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA request is not eligible for external live promotion"
        )
    if run_id != experiment.payload["contract_run_id"]:
        raise ValueError("HotpotQA external run_id does not match the frozen request")
    if len(experiment.workload_ids) != 50:
        raise ValueError("HotpotQA external experiment requires exactly 50 workloads")
    if experiment.payload.get("data_egress_policy") != _EGRESS_POLICY:
        raise ValueError("HotpotQA external data egress policy is not frozen")
    if experiment.payload.get("falsification_rule") != _FALSIFICATION_RULE:
        raise ValueError("HotpotQA external falsification rule is not frozen")
    route = experiment.payload["model_route"]
    if route.get("provider") != "cpa_chatgpt" or route.get("model") != "gpt-5.6-sol":
        raise ValueError("HotpotQA external route must be cpa_chatgpt/gpt-5.6-sol")
    _reject_secret_fields(experiment.payload)

    benchmark = load_hotpotqa_model_execution_benchmark(
        experiment.benchmark_manifest_path
    )
    source = benchmark.manifest.get("source")
    if not isinstance(source, dict):
        raise ValueError("HotpotQA benchmark source provenance is missing")
    source_url = _required(source.get("canonical_url"), "HotpotQA canonical source URL")
    source_sha256 = _required(source.get("sha256"), "HotpotQA source SHA-256")
    if benchmark.manifest.get("license") != "CC-BY-SA-4.0":
        raise ValueError("HotpotQA benchmark must retain the CC-BY-SA-4.0 license")
    if source_url != HOTPOTQA_CANONICAL_URL:
        raise ValueError("HotpotQA benchmark provenance is not an official public source")
    artifacts = benchmark.manifest.get("artifacts")
    gold_spec = artifacts.get("gold") if isinstance(artifacts, Mapping) else None
    if not isinstance(gold_spec, Mapping):
        raise ValueError("HotpotQA evaluator-only gold metadata is missing")
    gold_sha256 = _required(
        gold_spec.get("sha256"), "HotpotQA evaluator-only gold SHA-256"
    )

    frozen_git_commit, dependency_ref = _frozen_environment_artifacts(
        experiment,
        run_id=run_id,
    )
    frozen_runtime = experiment.payload["production_environment"]["runtime"]
    environment = EnvironmentManifest(
        manifest_id=f"hotpotqa-environment-{experiment.request_sha256[:24]}",
        git_commit=frozen_git_commit,
        dependency_lock=dependency_ref,
        runtime=(
            f"{frozen_runtime['python_implementation']}-"
            f"{frozen_runtime['python_version']}-"
            f"{frozen_runtime['python_cache_tag']}"
        ),
        platform=(
            f"{frozen_runtime['platform_system']}-"
            f"{frozen_runtime['platform_machine']}"
        ),
        environment_variables=(),
    )
    dataset = DatasetManifest(
        manifest_id=f"hotpotqa-dataset-{experiment.benchmark_manifest_sha256[:24]}",
        name="Frozen HotpotQA dev distractor direct-vs-capped-ReAct workload",
        inputs=_benchmark_inputs(benchmark, experiment, run_id=run_id),
        license_id="CC-BY-SA-4.0",
        privacy_class="public",
        split_definition="dev_distractor_v1; evaluator-only gold separated from model tasks",
        sampling_method=str(benchmark.manifest["selection"]["algorithm"]),
        generation_provenance=(
            f"Captured from official HotpotQA source {source_url}; "
            f"source_sha256={source_sha256}; frozen before execution."
        ),
        provenance_kind="captured",
        workload_ids=experiment.workload_ids,
    )

    variants_root = Path(artifact_root) / "hotpotqa-variants" / experiment.request_id
    direct_ref = _write_immutable(
        variants_root / "direct.json",
        _variant_payload(experiment, variant="direct"),
        run_id=run_id,
    )
    candidate_ref = _write_immutable(
        variants_root / "react.json",
        _variant_payload(experiment, variant="react"),
        run_id=run_id,
    )
    baseline = VariantManifest(
        variant_id="hotpotqa-direct",
        artifact=direct_ref,
        command=(*_VARIANT_IDENTITY_COMMAND, "--variant", "direct"),
        dataset_manifest_sha256=dataset.manifest_sha256,
        environment_manifest_sha256=environment.manifest_sha256,
        metrics_filename="evaluation/result.json",
    )
    candidate = VariantManifest(
        variant_id="hotpotqa-capped-react",
        artifact=candidate_ref,
        command=(*_VARIANT_IDENTITY_COMMAND, "--variant", "react"),
        dataset_manifest_sha256=dataset.manifest_sha256,
        environment_manifest_sha256=environment.manifest_sha256,
        metrics_filename="evaluation/result.json",
    )
    metrics = tuple(
        MetricSpec(
            name=name,
            direction="higher_is_better",
            unit="proportion",
            aggregation="mean",
            baseline_value=0.0,
            tolerance=0.0,
            minimum_samples=50,
            uncertainty_method="normal_95",
            confidence_level=0.95,
            promotion_threshold=0.0,
            role="promotion",
        )
        for name in ("answer_exact_match", "answer_f1")
    )
    budget_payload = experiment.payload["budget"]
    blueprint = ExperimentBlueprint(
        blueprint_id=f"hotpotqa-blueprint-{experiment.request_sha256[:24]}",
        dossier_id=_required(dossier_id, "dossier_id"),
        hypothesis_id=str(experiment.payload["hypothesis_id"]),
        hypothesis_statement=str(experiment.payload["hypothesis_statement"]),
        source_snapshot_id=(
            f"{experiment.payload['topic_id']}:{experiment.request_id}"
        ),
        source_snapshot_sha256=experiment.request_sha256,
        tier="benchmark",
        dataset=dataset,
        baseline=baseline,
        candidate=candidate,
        environment=environment,
        metrics=metrics,
        budget=ComputeBudget(
            cpu_cores=1,
            gpu_count=0,
            memory_mb=1024,
            disk_mb=512,
            wall_time_seconds=int(budget_payload["timeout_seconds"]),
            max_processes=4,
            network_allowed=True,
            max_cost_usd=float(budget_payload["max_cost_usd"]),
        ),
        falsification_rule=_FALSIFICATION_RULE,
        validation_command=(
            "getinfo-hotpotqa-validate-v1",
            experiment.request_sha256,
            experiment.evaluator_sha256,
        ),
        safety_approval_class="external_compute_public_data",
        evidence_ids=tuple(evidence_ids),
        reviewer_requirements=(
            "human_external_compute_approval",
            "exact_50_task_pairing",
            "no_gold_model_egress",
            "immutable_execution_and_evaluation_artifacts",
            "production_external_authority",
            "provider_usage_attestation",
        ),
        utility_function="react_answer_f1_delta_and_exact_match_delta",
    )
    request = compile_external_compute_request(
        blueprint=blueprint,
        run_id=run_id,
        missing_capabilities=("network", "external_model_provider"),
        artifact_root=Path(artifact_root),
        adapter_name=_ADAPTER_NAME,
        provider=str(route["provider"]),
        data_egress_policy=_EGRESS_POLICY,
        expires_in_seconds=expires_in_seconds,
    )
    return _bind_raw_data_egress(
        request,
        evaluator_only_gold_sha256=gold_sha256,
    )


def approve_hotpotqa_external_request(
    request: ExternalComputeRequest,
    approval_metadata: Mapping[str, object],
) -> ExternalComputeRequest:
    required = {
        "approval_id",
        "adapter_name",
        "approved_by",
        "approved_at",
        "expires_at",
        "maximum_cost_usd",
        "allowed_data_sha256",
    }
    if not isinstance(approval_metadata, Mapping) or set(approval_metadata) != required:
        raise ValueError("approval metadata must supply exactly the human approval fields")
    _reject_secret_fields(approval_metadata, path="approval_metadata")
    raw_allowed = approval_metadata["allowed_data_sha256"]
    if isinstance(raw_allowed, (str, bytes)) or not isinstance(raw_allowed, Sequence):
        raise ValueError("approval metadata allowed_data_sha256 must be a sequence")
    approval = ComputeApproval(
        approval_id=_required(approval_metadata["approval_id"], "approval_id"),
        adapter_name=_required(approval_metadata["adapter_name"], "adapter_name"),
        approved_by=_required(approval_metadata["approved_by"], "approved_by"),
        approved_at=_required(approval_metadata["approved_at"], "approved_at"),
        expires_at=_required(approval_metadata["expires_at"], "expires_at"),
        maximum_cost_usd=float(approval_metadata["maximum_cost_usd"]),
        allowed_data_sha256=tuple(str(item) for item in raw_allowed),
    )
    return approve_external_compute_request(request, approval)


def _approved_two_phase_job(
    approved_request: ExternalComputeRequest,
) -> dict[str, Any]:
    if approved_request.status != "approved_unexecuted" or approved_request.approval is None:
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA external phase execution requires current approval"
        )
    try:
        expires_at = datetime.fromisoformat(
            approved_request.expires_at.replace("Z", "+00:00")
        )
    except ValueError as exc:
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA external approval expiry is invalid"
        ) from exc
    if expires_at.tzinfo is None or expires_at <= datetime.now(UTC):
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA external approval has expired"
        )
    if not approved_request.job_bundle.verify_local():
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA external job bundle hash verification failed"
        )
    try:
        payload = json.loads(
            Path(approved_request.job_bundle.location).read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError) as exc:
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA external job bundle is unavailable or invalid"
        ) from exc
    if not isinstance(payload, dict):
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA external job bundle must be an object"
        )
    required_bindings = {
        "request_id": approved_request.request_id,
        "run_id": approved_request.run_id,
        "blueprint_sha256": approved_request.blueprint.blueprint_sha256,
        "data_egress_policy": _EGRESS_POLICY,
        "execution_mode": "paired_two_phase_gold_isolated_v1",
    }
    for field, expected in required_bindings.items():
        if payload.get(field) != expected:
            raise HotpotQAExternalIntegrationBlocked(
                f"HotpotQA external job {field} binding mismatch"
            )
    if payload.get("phase_order") != [
        "prediction_without_gold",
        "gold_transfer_after_prediction",
        "evaluation_without_model_provider",
    ]:
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA external phase order is not frozen"
        )
    return payload


def _verify_external_dataset_capsule(
    approved_request: ExternalComputeRequest,
    *,
    dataset_dir: Path,
    bundle_root: Path,
) -> tuple[Path, Path]:
    dataset_dir = Path(dataset_dir).resolve()
    bundle_root = Path(bundle_root).resolve()
    if dataset_dir != bundle_root:
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA dataset and output must share one isolated bundle root"
        )
    for item in approved_request.blueprint.dataset.inputs:
        relative = Path(item.logical_name)
        if relative.is_absolute() or ".." in relative.parts:
            raise HotpotQAExternalIntegrationBlocked(
                "HotpotQA external dataset input path is unsafe"
            )
        capsule_path = dataset_dir / relative
        current_path = dataset_dir
        for part in relative.parts:
            current_path = current_path / part
            if current_path.is_symlink():
                raise HotpotQAExternalIntegrationBlocked(
                    "HotpotQA external dataset input must not use symlinks: "
                    f"{item.logical_name}"
                )
        content = capsule_path.read_bytes() if capsule_path.is_file() else b""
        if (
            not capsule_path.is_file()
            or len(content) != item.artifact.size_bytes
            or _sha256_bytes(content) != item.artifact.content_sha256
        ):
            raise HotpotQAExternalIntegrationBlocked(
                f"HotpotQA external dataset input hash mismatch: {item.logical_name}"
            )
    return dataset_dir, bundle_root


def _gold_contract(job: Mapping[str, Any], dataset_dir: Path) -> tuple[Path, str]:
    egress = job.get("raw_data_egress")
    if not isinstance(egress, Mapping):
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA external raw-data egress contract is missing"
        )
    names = egress.get("forbidden_logical_names")
    hashes = egress.get("forbidden_artifact_sha256")
    if names != ["benchmark/gold.jsonl"] or not isinstance(hashes, list) or len(hashes) != 1:
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA evaluator-only gold contract is invalid"
        )
    expected_sha256 = _required(hashes[0], "HotpotQA evaluator-only gold SHA-256")
    return dataset_dir / "benchmark" / "gold.jsonl", expected_sha256


def _phase_command(
    job: Mapping[str, Any],
    *,
    field: str,
    dataset_dir: Path,
    bundle_root: Path,
) -> tuple[str, ...]:
    raw = job.get(field)
    if isinstance(raw, (str, bytes)) or not isinstance(raw, Sequence):
        raise HotpotQAExternalIntegrationBlocked(
            f"HotpotQA external {field} is not a command sequence"
        )
    command = tuple(
        str(value)
        .replace("{dataset_dir}", str(dataset_dir))
        .replace("{bundle_root}", str(bundle_root))
        for value in raw
    )
    if not command or any(not value or "{" in value or "}" in value for value in command):
        raise HotpotQAExternalIntegrationBlocked(
            f"HotpotQA external {field} contains unresolved arguments"
        )
    return command


def _claim_phase(bundle_root: Path, *, phase: str, request_id: str) -> Path:
    path = bundle_root / f".{phase}.claimed.json"
    payload = {
        "schema_version": 1,
        "phase": phase,
        "request_id": request_id,
    }
    try:
        with path.open("x", encoding="utf-8") as handle:
            json.dump(payload, handle, sort_keys=True)
            handle.write("\n")
    except FileExistsError as exc:
        raise HotpotQAExternalIntegrationBlocked(
            f"HotpotQA external phase {phase} was already claimed"
        ) from exc
    return path


def _run_phase_command(
    command: tuple[str, ...],
    *,
    bundle_root: Path,
    env: Mapping[str, str],
    timeout_seconds: int,
    command_runner: Callable[..., subprocess.CompletedProcess[str]],
    stdin_payload: str | None = None,
    sensitive_values: Sequence[str] = (),
) -> None:
    completed = command_runner(
        list(command),
        cwd=str(bundle_root),
        env=dict(env),
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        input=stdin_payload,
    )
    if int(completed.returncode) != 0:
        diagnostic = _phase_failure_diagnostic(
            completed,
            env,
            sensitive_values=sensitive_values,
        )
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA external phase command failed with exit code "
            f"{completed.returncode}; diagnostic: {diagnostic}"
        )


def _phase_failure_diagnostic(
    completed: subprocess.CompletedProcess[str],
    env: Mapping[str, str],
    *,
    maximum_characters: int = 4_000,
    sensitive_values: Sequence[str] = (),
) -> str:
    streams = [
        str(value).strip()
        for value in (completed.stderr, completed.stdout)
        if value is not None and str(value).strip()
    ]
    diagnostic = "\n".join(streams) or "worker emitted no diagnostic output"
    diagnostic = diagnostic.replace("\x00", "<nul>")
    for name, value in env.items():
        normalized_name = str(name).lower()
        secret = str(value)
        if secret and any(marker in normalized_name for marker in _SECRET_MARKERS):
            diagnostic = diagnostic.replace(secret, "<redacted>")
    for value in sensitive_values:
        secret = str(value)
        if secret:
            diagnostic = diagnostic.replace(secret, "<redacted>")
    if len(diagnostic) > maximum_characters:
        diagnostic = "<truncated>" + diagnostic[-maximum_characters:]
    return diagnostic


def _worker_receipt(path: Path) -> tuple[dict[str, Any], str]:
    try:
        content = path.read_bytes()
        payload = json.loads(content)
    except (OSError, json.JSONDecodeError) as exc:
        raise HotpotQAExternalIntegrationBlocked(
            f"HotpotQA worker receipt is unavailable or invalid: {path.name}"
        ) from exc
    if not isinstance(payload, dict):
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA worker receipt must be an object"
        )
    return payload, _sha256_bytes(content)


def _evaluation_environment(env: Mapping[str, str] | None) -> dict[str, str]:
    source = dict(os.environ if env is None else env)
    return {
        key: value
        for key, value in source.items()
        if key.upper() in _EVALUATION_ENV_ALLOWLIST
    }


def execute_hotpotqa_external_prediction_phase(
    *,
    approved_request: ExternalComputeRequest,
    dataset_dir: Path,
    bundle_root: Path,
    authority: HotpotQAAuthority,
    production_runtime: HotpotQAExternalProductionRuntime | None = None,
    env: Mapping[str, str] | None = None,
    command_runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> HotpotQAExternalPhaseExecution:
    job = _approved_two_phase_job(approved_request)
    if authority.trust_class == "production_root" and production_runtime is None:
        raise HotpotQAExternalIntegrationBlocked(
            "production HotpotQA prediction requires an explicit production isolation runtime"
        )
    dataset_dir, bundle_root = _verify_external_dataset_capsule(
        approved_request,
        dataset_dir=dataset_dir,
        bundle_root=bundle_root,
    )
    gold_path, _ = _gold_contract(job, dataset_dir)
    if gold_path.exists() or gold_path.is_symlink():
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA prediction bundle contains evaluator-only gold"
        )
    for path in (
        bundle_root / "execution",
        bundle_root / "prediction-receipt.json",
    ):
        if path.exists() or path.is_symlink():
            raise HotpotQAExternalIntegrationBlocked(
                "HotpotQA prediction bundle already contains result artifacts"
            )
    command = _phase_command(
        job,
        field="prediction_command",
        dataset_dir=dataset_dir,
        bundle_root=bundle_root,
    )
    production = authority.trust_class == "production_root"
    source_environment = dict(os.environ if env is None else env)
    isolation_policy_sha256 = IMPLEMENTATION_ONLY_ISOLATION_POLICY_SHA256
    provider_event_artifact_path: Path | None = None
    provider_event_artifact_sha256: str | None = None
    gateway: HotpotQAProviderGateway | None = None
    policies: HotpotQAIsolationPolicies | None = None
    experiment = load_hotpotqa_experiment_request(
        dataset_dir / "experiment" / "request.json"
    )
    if production:
        if os.geteuid() != 0:
            raise HotpotQAExternalIntegrationBlocked(
                "production HotpotQA prediction must run under the root authority"
            )
        assert production_runtime is not None
        policies, isolation_policy_sha256 = _production_isolation_policies(
            runtime=production_runtime,
            bundle_root=bundle_root,
            phase="prediction",
        )
        _verify_production_worker_checkout(
            experiment=experiment,
            runtime=production_runtime,
        )
        _verify_production_worker_executable(command)
        gateway_url = urlsplit(str(policies.prediction.provider_gateway_url or ""))
        if gateway_url.scheme != "http" or gateway_url.port is None:
            raise HotpotQAExternalIntegrationBlocked(
                "production HotpotQA gateway must use a fixed local HTTP port"
            )
        upstream_api_key = (
            source_environment.get("GETINFO_CPA_API_KEY")
            or source_environment.get("CPA_API_KEY")
            or ""
        ).strip()
        upstream_base_url = (
            source_environment.get("GETINFO_CPA_BASE_URL")
            or source_environment.get("CPA_BASE_URL")
            or ""
        ).strip()
        if not upstream_api_key or not upstream_base_url:
            raise HotpotQAExternalIntegrationBlocked(
                "production HotpotQA gateway lacks upstream CPA configuration"
            )
        event_path = Path(production_runtime.provider_event_artifact_path)
        if event_path.exists() or event_path.is_symlink():
            raise HotpotQAExternalIntegrationBlocked(
                "production HotpotQA provider event artifact already exists"
            )
        provider_event_artifact_path = event_path
        gateway = HotpotQAProviderGateway(
            upstream_base_url=upstream_base_url,
            upstream_api_key=upstream_api_key,
            expected_model=str(experiment.payload["model_route"]["model"]),
            max_call_count=int(experiment.payload["budget"]["max_model_calls"]),
            experiment_request_id=experiment.request_id,
            experiment_request_sha256=experiment.request_sha256,
            authority_id=authority.authority_id,
            artifact_owner_uid=0,
            listen_port=gateway_url.port,
        )
    try:
        claim = authority.claim_phase(
            request_id=approved_request.request_id,
            request_sha256=_approved_request_sha256(approved_request),
            job_bundle_sha256=approved_request.job_bundle.content_sha256,
            phase="prediction_without_gold",
            bundle_root=bundle_root,
        )
    except HotpotQAAuthorityBlocked as exc:
        raise HotpotQAExternalIntegrationBlocked(str(exc)) from exc
    try:
        executed_command = command
        executed_environment = source_environment
        executed_stdin_payload: str | None = None
        executed_sensitive_values: tuple[str, ...] = ()
        gateway_started = False
        try:
            if production:
                assert gateway is not None and policies is not None
                gateway.__enter__()
                gateway_started = True
                configured_gateway = str(policies.prediction.provider_gateway_url).rstrip(
                    "/"
                )
                if gateway.base_url.rstrip("/") + "/v1" != configured_gateway:
                    raise HotpotQAExternalIntegrationBlocked(
                        "production HotpotQA gateway endpoint does not match isolation policy"
                    )
                invocation = policies.prediction.build_invocation(
                    command,
                    source_environment=source_environment,
                    gateway_capability_token=gateway.capability_token,
                )
                executed_command = invocation.argv
                executed_environment = invocation.environment
                executed_stdin_payload = invocation.stdin_payload
                executed_sensitive_values = invocation.sensitive_values
            _run_phase_command(
                executed_command,
                bundle_root=bundle_root,
                env=executed_environment,
                timeout_seconds=approved_request.blueprint.budget.wall_time_seconds,
                command_runner=command_runner,
                stdin_payload=executed_stdin_payload,
                sensitive_values=executed_sensitive_values,
            )
        finally:
            if gateway_started and gateway is not None:
                gateway.__exit__(None, None, None)
        if gold_path.exists() or gold_path.is_symlink():
            raise HotpotQAExternalIntegrationBlocked(
                "HotpotQA evaluator-only gold appeared during prediction"
            )
        worker_path = bundle_root / "prediction-receipt.json"
        worker, worker_sha256 = _worker_receipt(worker_path)
        execution_path = bundle_root / "execution" / "manifest.json"
        execution_content = (
            execution_path.read_bytes() if execution_path.is_file() else b""
        )
        execution_sha256 = _sha256_bytes(execution_content)
        expected = {
            "phase": "prediction_only",
            "status": "completed",
            "request_id": experiment.request_id,
            "request_sha256": experiment.request_sha256,
            "execution_sha256": execution_sha256,
            "evaluator_invoked": False,
            "gold_artifact_present_before_execution": False,
            "exit_code": 0,
        }
        if not execution_path.is_file() or any(
            worker.get(name) != value for name, value in expected.items()
        ):
            raise HotpotQAExternalIntegrationBlocked(
                "HotpotQA prediction worker receipt binding mismatch"
            )
        if production:
            assert gateway is not None and provider_event_artifact_path is not None
            try:
                execution = load_hotpotqa_execution(execution_path)
                provider_attestation = gateway.verify(
                    _expected_provider_calls_from_execution(execution),
                    comparison_mode="set",
                    expected_provider_attempts=int(
                        execution.payload["usage"]["provider_attempts"]
                    ),
                    retryable_http_statuses=hotpotqa_retryable_http_statuses(),
                    max_provider_attempts_per_logical_call=int(
                        experiment.payload["retry_policy"][
                            "max_provider_attempts_per_logical_call"
                        ]
                    ),
                )
                provider_event_artifact_sha256 = gateway.export_events(
                    provider_event_artifact_path
                )
            except (GatewayVerificationError, OSError, ValueError) as exc:
                raise HotpotQAExternalIntegrationBlocked(
                    f"HotpotQA provider transport attestation failed: {exc}"
                ) from exc
            provider_attestation_sha256 = provider_attestation.attestation_sha256
        else:
            provider_attestation_sha256 = canonical_sha256(
                {
                    "attestation_class": "implementation_only",
                    "worker_receipt_sha256": worker_sha256,
                    "execution_sha256": execution_sha256,
                }
            )
        authority_receipt = authority.complete_phase(
            claim,
            worker_receipt_sha256=worker_sha256,
            result_artifact_sha256=execution_sha256,
            provider_attestation_sha256=provider_attestation_sha256,
            isolation_policy_sha256=isolation_policy_sha256,
        )
    except Exception as exc:
        if authority.phase_state(claim.request_id, claim.phase) == "claimed":
            authority.fail_phase(
                claim,
                error_type=type(exc).__name__,
                detail_sha256=_sha256_bytes(
                    f"{type(exc).__name__}:{exc}".encode("utf-8", errors="replace")
                ),
            )
        raise
    return HotpotQAExternalPhaseExecution(
        phase="prediction_without_gold",
        command=executed_command,
        worker_receipt_path=worker_path,
        authority_receipt_path=authority_receipt.receipt_path,
        authority_receipt_sha256=authority_receipt.receipt_sha256,
        provider_event_artifact_path=provider_event_artifact_path,
        provider_event_artifact_sha256=provider_event_artifact_sha256,
        isolation_policy_sha256=isolation_policy_sha256,
    )


def execute_hotpotqa_external_evaluation_phase(
    *,
    approved_request: ExternalComputeRequest,
    dataset_dir: Path,
    bundle_root: Path,
    evaluator_gold_path: Path,
    authority: HotpotQAAuthority,
    production_runtime: HotpotQAExternalProductionRuntime | None = None,
    env: Mapping[str, str] | None = None,
    command_runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> HotpotQAExternalPhaseExecution:
    job = _approved_two_phase_job(approved_request)
    if authority.trust_class == "production_root" and production_runtime is None:
        raise HotpotQAExternalIntegrationBlocked(
            "production HotpotQA evaluation requires an explicit production isolation runtime"
        )
    dataset_dir, bundle_root = _verify_external_dataset_capsule(
        approved_request,
        dataset_dir=dataset_dir,
        bundle_root=bundle_root,
    )
    experiment = load_hotpotqa_experiment_request(
        dataset_dir / "experiment" / "request.json"
    )
    try:
        prediction_authority_receipt = authority.completed_phase_receipt(
            request_id=approved_request.request_id,
            phase="prediction_without_gold",
        )
        prediction_authority = verify_hotpotqa_external_phase_receipt(
            prediction_authority_receipt.receipt_path,
            authority=authority,
        )
    except HotpotQAAuthorityBlocked as exc:
        raise HotpotQAExternalIntegrationBlocked(str(exc)) from exc
    if (
        prediction_authority.get("phase") != "prediction_without_gold"
        or prediction_authority.get("request_id") != approved_request.request_id
        or prediction_authority.get("request_sha256")
        != _approved_request_sha256(approved_request)
        or prediction_authority.get("job_bundle_sha256")
        != approved_request.job_bundle.content_sha256
    ):
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA prediction authority receipt binding mismatch"
        )
    prediction_authority_sha256 = prediction_authority_receipt.receipt_sha256
    gold_path, expected_gold_sha256 = _gold_contract(job, dataset_dir)
    if gold_path.exists() or gold_path.is_symlink():
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA evaluator-only gold was transferred before evaluation claim"
        )
    supplied_gold_path = Path(evaluator_gold_path)
    supplied_gold_is_symlink = supplied_gold_path.is_symlink()
    evaluator_gold_path = supplied_gold_path.resolve()
    if (
        not evaluator_gold_path.is_file()
        or supplied_gold_is_symlink
        or evaluator_gold_path.is_relative_to(bundle_root)
        or _sha256_bytes(evaluator_gold_path.read_bytes()) != expected_gold_sha256
    ):
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA evaluator-only gold source hash or isolation is invalid"
        )
    for path in (
        bundle_root / "evaluation",
        bundle_root / "evaluation-receipt.json",
    ):
        if path.exists() or path.is_symlink():
            raise HotpotQAExternalIntegrationBlocked(
                "HotpotQA evaluation bundle already contains result artifacts"
            )
    command = _phase_command(
        job,
        field="evaluation_command",
        dataset_dir=dataset_dir,
        bundle_root=bundle_root,
    )
    production = authority.trust_class == "production_root"
    source_environment = dict(os.environ if env is None else env)
    isolation_policy_sha256 = IMPLEMENTATION_ONLY_ISOLATION_POLICY_SHA256
    policies: HotpotQAIsolationPolicies | None = None
    if production:
        if os.geteuid() != 0:
            raise HotpotQAExternalIntegrationBlocked(
                "production HotpotQA evaluation must run under the root authority"
            )
        assert production_runtime is not None
        if Path(production_runtime.isolation_paths.evaluator_gold_path).resolve() != (
            evaluator_gold_path
        ):
            raise HotpotQAExternalIntegrationBlocked(
                "HotpotQA evaluator gold does not match the production isolation policy"
            )
        policies, isolation_policy_sha256 = _production_isolation_policies(
            runtime=production_runtime,
            bundle_root=bundle_root,
            phase="evaluation",
        )
        _verify_production_worker_checkout(
            experiment=experiment,
            runtime=production_runtime,
        )
        _verify_production_worker_executable(command)
        if (
            prediction_authority.get("isolation_policy_sha256")
            != isolation_policy_sha256
        ):
            raise HotpotQAExternalIntegrationBlocked(
                "HotpotQA prediction and evaluation isolation policies differ"
            )
    temporary_gold = gold_path.with_name(gold_path.name + ".tmp")
    if temporary_gold.exists() or temporary_gold.is_symlink():
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA temporary gold target already exists or is unsafe"
        )
    try:
        claim = authority.claim_phase(
            request_id=approved_request.request_id,
            request_sha256=_approved_request_sha256(approved_request),
            job_bundle_sha256=approved_request.job_bundle.content_sha256,
            phase="evaluation_without_model_provider",
            bundle_root=bundle_root,
        )
    except HotpotQAAuthorityBlocked as exc:
        raise HotpotQAExternalIntegrationBlocked(str(exc)) from exc
    try:
        with temporary_gold.open("xb") as handle:
            handle.write(evaluator_gold_path.read_bytes())
            handle.flush()
            os.fsync(handle.fileno())
        temporary_gold.replace(gold_path)
        if production:
            assert policies is not None
            os.chown(
                gold_path,
                policies.evaluation.uid,
                policies.evaluation.gid,
                follow_symlinks=False,
            )
            os.chmod(gold_path, 0o400, follow_symlinks=False)
        executed_command = command
        executed_environment = _evaluation_environment(env)
        executed_stdin_payload: str | None = None
        executed_sensitive_values: tuple[str, ...] = ()
        if production:
            assert policies is not None
            invocation = policies.evaluation.build_invocation(
                command,
                source_environment=source_environment,
            )
            executed_command = invocation.argv
            executed_environment = invocation.environment
            executed_stdin_payload = invocation.stdin_payload
            executed_sensitive_values = invocation.sensitive_values
        _run_phase_command(
            executed_command,
            bundle_root=bundle_root,
            env=executed_environment,
            timeout_seconds=approved_request.blueprint.budget.wall_time_seconds,
            command_runner=command_runner,
            stdin_payload=executed_stdin_payload,
            sensitive_values=executed_sensitive_values,
        )
        worker_path = bundle_root / "evaluation-receipt.json"
        worker, worker_sha256 = _worker_receipt(worker_path)
        execution_path = bundle_root / "execution" / "manifest.json"
        evaluation_path = bundle_root / "evaluation" / "result.json"
        execution_sha256 = (
            _sha256_bytes(execution_path.read_bytes())
            if execution_path.is_file()
            else ""
        )
        evaluation_sha256 = (
            _sha256_bytes(evaluation_path.read_bytes())
            if evaluation_path.is_file()
            else ""
        )
        expected = {
            "phase": "evaluation_only",
            "status": "measured",
            "execution_sha256": execution_sha256,
            "evaluation_sha256": evaluation_sha256,
            "model_provider_invoked": False,
            "exit_code": 0,
        }
        if (
            not execution_path.is_file()
            or not evaluation_path.is_file()
            or any(worker.get(name) != value for name, value in expected.items())
        ):
            raise HotpotQAExternalIntegrationBlocked(
                "HotpotQA evaluation worker receipt binding mismatch"
            )
        authority_receipt = authority.complete_phase(
            claim,
            worker_receipt_sha256=worker_sha256,
            result_artifact_sha256=evaluation_sha256,
            provider_attestation_sha256=None,
            isolation_policy_sha256=isolation_policy_sha256,
        )
    except Exception as exc:
        if authority.phase_state(claim.request_id, claim.phase) == "claimed":
            authority.fail_phase(
                claim,
                error_type=type(exc).__name__,
                detail_sha256=_sha256_bytes(
                    f"{type(exc).__name__}:{exc}".encode("utf-8", errors="replace")
                ),
            )
        raise
    return HotpotQAExternalPhaseExecution(
        phase="evaluation_without_model_provider",
        command=executed_command,
        worker_receipt_path=worker_path,
        authority_receipt_path=authority_receipt.receipt_path,
        authority_receipt_sha256=authority_receipt.receipt_sha256,
        isolation_policy_sha256=isolation_policy_sha256,
    )


def _load_evaluation(path: Path) -> tuple[dict[str, Any], ArtifactRef]:
    content = path.read_bytes()
    try:
        payload = json.loads(content)
    except json.JSONDecodeError as exc:
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA evaluation result is invalid JSON"
        ) from exc
    if not isinstance(payload, dict):
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA evaluation result must be an object"
        )
    return payload, ArtifactRef(
        content_sha256=_sha256_bytes(content),
        location=str(path),
        producer_run_id="hotpotqa-external-provider",
        media_type="application/vnd.getinfo.hotpotqa-evaluation+json",
        size_bytes=len(content),
    )


def _verified_evaluation(
    *,
    execution_manifest_path: Path,
    supplied_evaluation_path: Path,
) -> tuple[dict[str, Any], ArtifactRef]:
    supplied_evaluation_path = Path(supplied_evaluation_path)
    if not supplied_evaluation_path.is_file():
        raise HotpotQAExternalIntegrationBlocked(
            "supplied immutable HotpotQA evaluation artifact is missing"
        )
    try:
        with tempfile.TemporaryDirectory(prefix="getinfo-hotpotqa-evaluator-") as raw:
            recomputed_path = Path(raw) / "result.json"
            evaluate_hotpotqa_execution(
                execution_manifest_path=execution_manifest_path,
                output_path=recomputed_path,
            )
            supplied_content = supplied_evaluation_path.read_bytes()
            recomputed_content = recomputed_path.read_bytes()
    except (OSError, ValueError) as exc:
        raise HotpotQAExternalIntegrationBlocked(
            "deterministic evaluator could not reproduce the supplied evaluation"
        ) from exc
    if supplied_content != recomputed_content:
        raise HotpotQAExternalIntegrationBlocked(
            "supplied evaluation does not match deterministic evaluator output"
        )
    return _load_evaluation(supplied_evaluation_path)


def _execution_artifacts(
    manifest_path: Path,
    execution_payload: Mapping[str, Any],
    *,
    run_id: str,
) -> tuple[ArtifactRef, ...]:
    refs = [
        _artifact(
            manifest_path,
            run_id=run_id,
            media_type="application/vnd.getinfo.hotpotqa-execution+json",
        )
    ]
    artifacts = execution_payload.get("artifacts")
    if not isinstance(artifacts, Mapping):
        raise HotpotQAExternalIntegrationBlocked("execution artifacts are missing")
    for name in ("direct", "react"):
        spec = artifacts.get(name)
        if not isinstance(spec, Mapping):
            raise HotpotQAExternalIntegrationBlocked(f"{name} execution artifact is missing")
        relative = Path(_required(spec.get("file"), f"{name} artifact file"))
        if relative.is_absolute() or ".." in relative.parts:
            raise HotpotQAExternalIntegrationBlocked(
                f"{name} execution artifact path is unsafe"
            )
        refs.append(
            _artifact(
                manifest_path.parent / relative,
                run_id=run_id,
                media_type="application/x-ndjson",
            )
        )
    return tuple(refs)


def _time(value: str, name: str) -> str:
    normalized = _required(value, name)
    parsed = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError(f"{name} must be timezone-aware")
    return normalized


def _metric_values(
    per_task: Sequence[Mapping[str, Any]],
    *,
    field: str,
) -> tuple[float, ...]:
    values = tuple(float(item[field]) for item in per_task)
    if len(values) != 50 or any(value < 0.0 or value > 1.0 for value in values):
        raise HotpotQAExternalIntegrationBlocked(
            f"evaluation field {field} is not a complete 50-task proportion"
        )
    return values


def _provider_receipt(
    *,
    request_id: str,
    provider_request_ids: Sequence[tuple[str, str, tuple[str, ...]]],
    execution_sha256: str,
    evaluation_sha256: str,
    prediction_authority_sha256: str,
    evaluation_authority_sha256: str,
    provider_attestation_sha256: str,
    isolation_policy_sha256: str,
    authority: HotpotQAAuthority,
) -> str:
    provider_ids_payload = [
        {
            "variant": variant,
            "task_id": task_id,
            "request_ids": list(request_ids),
        }
        for variant, task_id, request_ids in provider_request_ids
    ]
    body = {
        "schema_version": 4,
        "authority_id": authority.authority_id,
        "authority_trust_class": authority.trust_class,
        "request_id": request_id,
        "provider_request_ids_sha256": canonical_sha256(provider_ids_payload),
        "provider_attestation_sha256": provider_attestation_sha256,
        "isolation_policy_sha256": isolation_policy_sha256,
        "execution_sha256": execution_sha256,
        "evaluation_sha256": evaluation_sha256,
        "prediction_authority_sha256": prediction_authority_sha256,
        "evaluation_authority_sha256": evaluation_authority_sha256,
    }
    return _canonical_bytes(body).decode("utf-8")


def _verified_external_phase_chain(
    *,
    approved_request: ExternalComputeRequest,
    bundle_root: Path,
    execution: Any,
    execution_sha256: str,
    evaluation_sha256: str,
    provider_event_artifact_path: Path | None,
    authority: HotpotQAAuthority,
) -> tuple[tuple[ArtifactRef, ...], str, str, str, str]:
    _approved_two_phase_job(approved_request)
    try:
        prediction_receipt = authority.completed_phase_receipt(
            request_id=approved_request.request_id,
            phase="prediction_without_gold",
        )
        evaluation_receipt = authority.completed_phase_receipt(
            request_id=approved_request.request_id,
            phase="evaluation_without_model_provider",
        )
    except HotpotQAAuthorityBlocked as exc:
        raise HotpotQAExternalIntegrationBlocked(str(exc)) from exc
    prediction_authority_path = prediction_receipt.receipt_path
    evaluation_authority_path = evaluation_receipt.receipt_path
    prediction_authority = verify_hotpotqa_external_phase_receipt(
        prediction_authority_path,
        authority=authority,
    )
    evaluation_authority = verify_hotpotqa_external_phase_receipt(
        evaluation_authority_path,
        authority=authority,
    )
    prediction_authority_sha256 = prediction_receipt.receipt_sha256
    evaluation_authority_sha256 = evaluation_receipt.receipt_sha256
    request_sha256 = _approved_request_sha256(approved_request)
    prediction_expected = {
        "receipt_type": "hotpotqa_phase_authority",
        "phase": "prediction_without_gold",
        "request_id": approved_request.request_id,
        "request_sha256": request_sha256,
        "job_bundle_sha256": approved_request.job_bundle.content_sha256,
        "result_artifact_sha256": execution_sha256,
        "state": "completed",
    }
    evaluation_expected = {
        "receipt_type": "hotpotqa_phase_authority",
        "phase": "evaluation_without_model_provider",
        "request_id": approved_request.request_id,
        "request_sha256": request_sha256,
        "job_bundle_sha256": approved_request.job_bundle.content_sha256,
        "result_artifact_sha256": evaluation_sha256,
        "provider_attestation_sha256": None,
        "state": "completed",
    }
    if any(
        prediction_authority.get(name) != value
        for name, value in prediction_expected.items()
    ):
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA prediction authority receipt binding mismatch"
        )
    if any(
        evaluation_authority.get(name) != value
        for name, value in evaluation_expected.items()
    ):
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA evaluation authority receipt binding mismatch"
        )
    prediction_isolation_sha256 = str(
        prediction_authority.get("isolation_policy_sha256") or ""
    )
    evaluation_isolation_sha256 = str(
        evaluation_authority.get("isolation_policy_sha256") or ""
    )
    if (
        len(prediction_isolation_sha256) != 64
        or prediction_isolation_sha256 != evaluation_isolation_sha256
    ):
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA phase isolation policy binding mismatch"
        )
    if (
        authority.trust_class == "production_root"
        and prediction_isolation_sha256
        == IMPLEMENTATION_ONLY_ISOLATION_POLICY_SHA256
    ):
        raise HotpotQAExternalIntegrationBlocked(
            "production HotpotQA phases used implementation-only isolation"
        )
    prediction_worker_path = bundle_root / "prediction-receipt.json"
    evaluation_worker_path = bundle_root / "evaluation-receipt.json"
    prediction_worker, prediction_worker_sha256 = _worker_receipt(
        prediction_worker_path
    )
    evaluation_worker, evaluation_worker_sha256 = _worker_receipt(
        evaluation_worker_path
    )
    if prediction_authority.get("worker_receipt_sha256") != prediction_worker_sha256:
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA prediction worker receipt hash binding mismatch"
        )
    if evaluation_authority.get("worker_receipt_sha256") != evaluation_worker_sha256:
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA evaluation worker receipt hash binding mismatch"
        )
    if (
        prediction_worker.get("phase") != "prediction_only"
        or prediction_worker.get("status") != "completed"
        or prediction_worker.get("execution_sha256") != execution_sha256
        or prediction_worker.get("evaluator_invoked") is not False
        or prediction_worker.get("gold_artifact_present_before_execution") is not False
        or prediction_worker.get("exit_code") != 0
    ):
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA prediction worker receipt content mismatch"
        )
    if (
        evaluation_worker.get("phase") != "evaluation_only"
        or evaluation_worker.get("status") != "measured"
        or evaluation_worker.get("execution_sha256") != execution_sha256
        or evaluation_worker.get("evaluation_sha256") != evaluation_sha256
        or evaluation_worker.get("model_provider_invoked") is not False
        or evaluation_worker.get("exit_code") != 0
    ):
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA evaluation worker receipt content mismatch"
        )
    refs = list(
        _artifact(
            path,
            run_id=approved_request.run_id,
            media_type="application/vnd.getinfo.hotpotqa-phase-receipt+json",
        )
        for path in (
            prediction_worker_path,
            prediction_authority_path,
            evaluation_worker_path,
            evaluation_authority_path,
        )
    )
    provider_attestation_sha256 = str(
        prediction_authority.get("provider_attestation_sha256") or ""
    )
    if len(provider_attestation_sha256) != 64:
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA prediction authority lacks provider attestation"
        )
    if authority.trust_class == "production_root":
        if provider_event_artifact_path is None:
            raise HotpotQAExternalIntegrationBlocked(
                "production HotpotQA import requires provider gateway events"
            )
        try:
            event_artifact = load_provider_gateway_event_artifact(
                Path(provider_event_artifact_path),
                expected_owner_uid=0,
            )
            experiment_path = (
                execution.manifest_path.parent
                / Path(execution.payload["request_path"])
            ).resolve()
            experiment = load_hotpotqa_experiment_request(experiment_path)
            recomputed_attestation = verify_provider_gateway_events(
                events=event_artifact.events,
                expected_calls=_expected_provider_calls_from_execution(execution),
                expected_model=str(experiment.payload["model_route"]["model"]),
                experiment_request_id=experiment.request_id,
                experiment_request_sha256=experiment.request_sha256,
                authority_id=authority.authority_id,
                comparison_mode="set",
                expected_provider_attempts=int(
                    execution.payload["usage"]["provider_attempts"]
                ),
                retryable_http_statuses=hotpotqa_retryable_http_statuses(),
                max_provider_attempts_per_logical_call=int(
                    experiment.payload["retry_policy"][
                        "max_provider_attempts_per_logical_call"
                    ]
                ),
            )
        except (GatewayVerificationError, OSError, ValueError) as exc:
            raise HotpotQAExternalIntegrationBlocked(
                f"HotpotQA provider gateway event verification failed: {exc}"
            ) from exc
        if recomputed_attestation.attestation_sha256 != provider_attestation_sha256:
            raise HotpotQAExternalIntegrationBlocked(
                "HotpotQA provider gateway events do not match authority attestation"
            )
        refs.append(
            _artifact(
                Path(provider_event_artifact_path),
                run_id=approved_request.run_id,
                media_type=(
                    "application/vnd.getinfo.hotpotqa-provider-events+json"
                ),
            )
        )
    elif provider_event_artifact_path is not None:
        raise HotpotQAExternalIntegrationBlocked(
            "implementation-only HotpotQA import must not claim production gateway events"
        )
    return (
        tuple(refs),
        prediction_authority_sha256,
        evaluation_authority_sha256,
        provider_attestation_sha256,
        prediction_isolation_sha256,
    )


def external_result_from_hotpotqa_artifacts(
    *,
    approved_request: ExternalComputeRequest,
    execution_manifest_path: Path,
    evaluation_result_path: Path,
    started_at: str,
    finished_at: str,
    authority: HotpotQAAuthority,
    provider_event_artifact_path: Path | None = None,
) -> ExternalComputeResult:
    if approved_request.status != "approved_unexecuted" or approved_request.approval is None:
        raise HotpotQAExternalIntegrationBlocked(
            "current explicit human approval is required before result conversion"
        )
    if approved_request.adapter_name != _ADAPTER_NAME:
        raise HotpotQAExternalIntegrationBlocked("HotpotQA external adapter mismatch")
    if approved_request.data_egress_policy != _EGRESS_POLICY:
        raise HotpotQAExternalIntegrationBlocked("HotpotQA data egress policy mismatch")
    if any(
        not dataset_input.artifact.verify_local()
        for dataset_input in approved_request.blueprint.dataset.inputs
    ):
        raise HotpotQAExternalIntegrationBlocked("frozen dataset artifact hash mismatch")
    if not approved_request.blueprint.environment.dependency_lock.verify_local():
        raise HotpotQAExternalIntegrationBlocked("dependency manifest hash mismatch")

    execution_manifest_path = Path(execution_manifest_path)
    try:
        preflight_payload = json.loads(
            execution_manifest_path.read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError) as exc:
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA execution manifest is unavailable or invalid"
        ) from exc
    if not isinstance(preflight_payload, dict):
        raise HotpotQAExternalIntegrationBlocked(
            "HotpotQA execution manifest must be an object"
        )
    preflight_status = str(preflight_payload.get("status") or "unknown")
    if preflight_status != "completed":
        raise HotpotQAExternalIntegrationBlocked(
            f"HotpotQA execution status {preflight_status} cannot be promoted"
        )

    execution = load_hotpotqa_execution(execution_manifest_path)
    if execution.status != "completed":
        raise HotpotQAExternalIntegrationBlocked(
            f"HotpotQA execution status {execution.status or 'unknown'} cannot be promoted"
        )
    experiment_path = (
        execution.manifest_path.parent / Path(execution.payload["request_path"])
    ).resolve()
    experiment = load_hotpotqa_experiment_request(experiment_path)
    if experiment.request_sha256 != approved_request.blueprint.source_snapshot_sha256:
        raise HotpotQAExternalIntegrationBlocked("experiment request binding mismatch")
    if execution.payload.get("model_route") != experiment.payload.get("model_route"):
        raise HotpotQAExternalIntegrationBlocked("execution model route binding mismatch")
    if execution.payload.get("gold_read_during_execution") is not False:
        raise HotpotQAExternalIntegrationBlocked("execution did not prove no-gold egress")
    workload_ids = approved_request.blueprint.dataset.workload_ids
    if tuple(execution.payload.get("workload_ids") or ()) != workload_ids:
        raise HotpotQAExternalIntegrationBlocked("execution workload IDs mismatch")

    evaluation_path = Path(evaluation_result_path)
    evaluation, evaluation_ref = _verified_evaluation(
        execution_manifest_path=execution.manifest_path,
        supplied_evaluation_path=evaluation_path,
    )
    required_bindings = {
        "status": "measured",
        "request_id": experiment.request_id,
        "request_sha256": experiment.request_sha256,
        "execution_sha256": execution.manifest_sha256,
        "benchmark_sha256": experiment.benchmark_manifest_sha256,
        "evaluator_sha256": experiment.evaluator_sha256,
        "topic_id": experiment.payload["topic_id"],
        "hypothesis_id": experiment.payload["hypothesis_id"],
        "falsification_rule": _FALSIFICATION_RULE,
    }
    for key, expected in required_bindings.items():
        if evaluation.get(key) != expected:
            raise HotpotQAExternalIntegrationBlocked(
                f"evaluation {key} binding mismatch"
            )
    if tuple(evaluation.get("workload_ids") or ()) != workload_ids:
        raise HotpotQAExternalIntegrationBlocked("evaluation workload IDs mismatch")
    per_task_raw = evaluation.get("per_task")
    if not isinstance(per_task_raw, list) or any(
        not isinstance(item, Mapping) for item in per_task_raw
    ):
        raise HotpotQAExternalIntegrationBlocked("evaluation per-task observations are missing")
    per_task = list(per_task_raw)
    if tuple(str(item.get("task_id") or "") for item in per_task) != workload_ids:
        raise HotpotQAExternalIntegrationBlocked("evaluation per-task ID alignment mismatch")

    variant_refs = {
        "baseline": approved_request.blueprint.baseline.artifact,
        "candidate": approved_request.blueprint.candidate.artifact,
    }
    observation_fields = {
        ("answer_exact_match", "baseline"): "direct_em",
        ("answer_exact_match", "candidate"): "react_em",
        ("answer_f1", "baseline"): "direct_f1",
        ("answer_f1", "candidate"): "react_f1",
    }
    observations = tuple(
        MetricObservation.from_samples(
            observation_id=(
                f"hotpotqa-{metric_name}-{variant}-{experiment.request_sha256[:16]}"
            ),
            metric_name=metric_name,
            variant=variant,
            raw_samples=_metric_values(per_task, field=field),
            workload_ids=workload_ids,
            warmup_runs=0,
            repeat_count=1,
            aggregation="mean",
            uncertainty_method="normal_95",
            confidence_level=0.95,
            hardware_context=(("route", "external-model-api"),),
            software_context=(
                ("provider", approved_request.provider),
                ("model", str(experiment.payload["model_route"]["model"])),
                (
                    "reasoning_effort",
                    str(experiment.payload["model_route"]["reasoning_effort"]),
                ),
                ("evaluator_sha256", experiment.evaluator_sha256),
            ),
            provenance_artifact_sha256=variant_refs[variant].content_sha256,
        )
        for (metric_name, variant), field in observation_fields.items()
    )

    provider_request_ids = tuple(
        (variant, record.task_id, record.provider_request_ids)
        for variant, records in (
            ("baseline", execution.direct_records),
            ("candidate", execution.react_records),
        )
        for record in records
    )
    if len(provider_request_ids) != 100 or any(
        not request_ids for _, _, request_ids in provider_request_ids
    ):
        raise HotpotQAExternalIntegrationBlocked(
            "provider request IDs are incomplete and cannot be receipt-bound"
        )
    execution_refs = _execution_artifacts(
        execution.manifest_path,
        execution.payload,
        run_id=approved_request.run_id,
    )
    bundle_root = execution.manifest_path.parent.parent
    (
        phase_refs,
        prediction_authority_sha256,
        evaluation_authority_sha256,
        provider_attestation_sha256,
        isolation_policy_sha256,
    ) = (
        _verified_external_phase_chain(
            approved_request=approved_request,
            bundle_root=bundle_root,
            execution=execution,
            execution_sha256=execution.manifest_sha256,
            evaluation_sha256=evaluation_ref.content_sha256,
            provider_event_artifact_path=provider_event_artifact_path,
            authority=authority,
        )
    )
    artifacts = (
        approved_request.blueprint.baseline.artifact,
        approved_request.blueprint.candidate.artifact,
        *execution_refs,
        evaluation_ref,
        *phase_refs,
    )
    return ExternalComputeResult(
        request_id=approved_request.request_id,
        run_id=approved_request.run_id,
        adapter_name=approved_request.adapter_name,
        provider=approved_request.provider,
        job_bundle_sha256=approved_request.job_bundle.content_sha256,
        baseline_ref=approved_request.blueprint.baseline.artifact,
        candidate_ref=approved_request.blueprint.candidate.artifact,
        artifacts=artifacts,
        observations=observations,
        started_at=_time(started_at, "started_at"),
        finished_at=_time(finished_at, "finished_at"),
        provider_receipt=_provider_receipt(
            request_id=approved_request.request_id,
            provider_request_ids=provider_request_ids,
            execution_sha256=execution.manifest_sha256,
            evaluation_sha256=evaluation_ref.content_sha256,
            prediction_authority_sha256=prediction_authority_sha256,
            evaluation_authority_sha256=evaluation_authority_sha256,
            provider_attestation_sha256=provider_attestation_sha256,
            isolation_policy_sha256=isolation_policy_sha256,
            authority=authority,
        ),
        actual_cost_usd=float(execution.payload["usage"]["estimated_cost_usd"]),
    )


def import_hotpotqa_external_execution(
    *,
    approved_request: ExternalComputeRequest,
    execution_manifest_path: Path,
    evaluation_result_path: Path,
    started_at: str,
    finished_at: str,
    authority: HotpotQAAuthority,
    provider_event_artifact_path: Path | None = None,
) -> ExperimentRun:
    try:
        authority.require_production_trust()
    except HotpotQAAuthorityBlocked as exc:
        raise HotpotQAExternalIntegrationBlocked(str(exc)) from exc
    result = external_result_from_hotpotqa_artifacts(
        approved_request=approved_request,
        execution_manifest_path=execution_manifest_path,
        evaluation_result_path=evaluation_result_path,
        started_at=started_at,
        finished_at=finished_at,
        authority=authority,
        provider_event_artifact_path=provider_event_artifact_path,
    )
    run = import_external_compute_result(approved_request, result)
    imported_run_sha256 = canonical_sha256(run_to_dict(run))
    try:
        prediction_receipt = authority.completed_phase_receipt(
            request_id=approved_request.request_id,
            phase="prediction_without_gold",
        )
        evaluation_receipt = authority.completed_phase_receipt(
            request_id=approved_request.request_id,
            phase="evaluation_without_model_provider",
        )
        authority.consume_import(
            request_id=approved_request.request_id,
            request_sha256=_approved_request_sha256(approved_request),
            prediction_receipt_sha256=prediction_receipt.receipt_sha256,
            evaluation_receipt_sha256=evaluation_receipt.receipt_sha256,
            imported_run_sha256=imported_run_sha256,
        )
    except HotpotQAAuthorityBlocked as exc:
        raise HotpotQAExternalIntegrationBlocked(str(exc)) from exc
    if not run.research_outcome_qualified:
        raise HotpotQAExternalIntegrationBlocked(
            "completed HotpotQA external import did not qualify as a research outcome"
        )
    return run
