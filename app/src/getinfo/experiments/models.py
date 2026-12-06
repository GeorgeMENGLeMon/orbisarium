from __future__ import annotations

import hashlib
import json
import math
import statistics
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from statistics import NormalDist
from typing import Literal


ExperimentTier = Literal[
    "smoke_test",
    "reproduction",
    "extension",
    "ablation",
    "benchmark",
    "system_build",
]
DecisionKind = Literal["keep_proposal", "revert_recommended", "needs_review"]
LegacyExperimentClass = Literal[
    "measured",
    "planned_only",
    "fixture",
    "synthetic",
    "unverifiable",
]

SYNTHETIC_PROVENANCE_KINDS = {
    "fixture",
    "generated",
    "generated_perturbation",
    "synthetic",
}
REAL_PROVENANCE_KINDS = {
    "captured",
    "curated",
    "observed",
    "recorded",
}
SECRET_NAME_MARKERS = (
    "API_KEY",
    "PASSWORD",
    "SECRET",
    "TOKEN",
    "PRIVATE_KEY",
    "CREDENTIAL",
)


def _required(value: str, name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{name} is required")
    return normalized


def _sha256(value: str, name: str) -> str:
    normalized = _required(value, name).lower()
    if len(normalized) != 64 or any(
        character not in "0123456789abcdef" for character in normalized
    ):
        raise ValueError(f"{name} must be a lowercase SHA-256 digest")
    return normalized


def _git_commit(value: str) -> str:
    normalized = _required(value, "git_commit").lower()
    if len(normalized) not in {40, 64} or any(
        character not in "0123456789abcdef" for character in normalized
    ):
        raise ValueError("git_commit must be an immutable hexadecimal commit")
    return normalized


def _unique(values: object, name: str, *, required: bool = False) -> tuple[str, ...]:
    if values in (None, ""):
        items: tuple[object, ...] = ()
    elif isinstance(values, (str, bytes)):
        items = (values,)
    else:
        try:
            items = tuple(values)  # type: ignore[arg-type]
        except TypeError:
            items = (values,)
    normalized = tuple(dict.fromkeys(str(value).strip() for value in items if str(value).strip()))
    if required and not normalized:
        raise ValueError(f"{name} is required")
    return normalized


def _pairs(
    values: object,
    name: str,
    *,
    reject_secrets: bool = False,
) -> tuple[tuple[str, str], ...]:
    if values in (None, ""):
        return ()
    try:
        raw_pairs = tuple(values)  # type: ignore[arg-type]
    except TypeError as exc:
        raise TypeError(f"{name} must contain key/value pairs") from exc
    normalized: list[tuple[str, str]] = []
    seen: set[str] = set()
    for item in raw_pairs:
        if not isinstance(item, (tuple, list)) or len(item) != 2:
            raise TypeError(f"{name} must contain key/value pairs")
        key = _required(str(item[0]), f"{name} key")
        value = str(item[1])
        if key in seen:
            raise ValueError(f"{name} contains duplicate key {key}")
        if reject_secrets and any(marker in key.upper() for marker in SECRET_NAME_MARKERS):
            raise ValueError(f"{name} cannot contain secret-like key {key}")
        seen.add(key)
        normalized.append((key, value))
    return tuple(sorted(normalized))


def _command(values: object, name: str) -> tuple[str, ...]:
    if values in (None, ""):
        raise ValueError(f"{name} is required")
    if isinstance(values, (str, bytes)):
        raw_values = (values,)
    else:
        try:
            raw_values = tuple(values)  # type: ignore[arg-type]
        except TypeError as exc:
            raise TypeError(f"{name} must be a command sequence") from exc
    normalized = tuple(str(value).strip() for value in raw_values)
    if not normalized or any(not value for value in normalized):
        raise ValueError(f"{name} cannot contain empty arguments")
    return normalized


def _finite(value: float, name: str) -> float:
    normalized = float(value)
    if not math.isfinite(normalized):
        raise ValueError(f"{name} must be finite")
    return normalized


def _canonical_sha256(payload: object) -> str:
    content = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(content).hexdigest()


def _variant_identity_payload(variant: VariantManifest) -> dict[str, object]:
    return {
        "variant_id": variant.variant_id,
        "artifact_sha256": variant.artifact.content_sha256,
        "command": list(variant.command),
        "dataset_manifest_sha256": variant.dataset_manifest_sha256,
        "environment_manifest_sha256": variant.environment_manifest_sha256,
        "metrics_filename": variant.metrics_filename,
    }


@dataclass(frozen=True)
class ArtifactRef:
    content_sha256: str
    location: str
    producer_run_id: str
    media_type: str
    size_bytes: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "content_sha256", _sha256(self.content_sha256, "content_sha256"))
        object.__setattr__(self, "location", _required(self.location, "artifact location"))
        object.__setattr__(
            self,
            "producer_run_id",
            _required(self.producer_run_id, "artifact producer_run_id"),
        )
        object.__setattr__(self, "media_type", _required(self.media_type, "artifact media_type"))
        if int(self.size_bytes) < 0:
            raise ValueError("artifact size_bytes cannot be negative")
        object.__setattr__(self, "size_bytes", int(self.size_bytes))

    def verify_local(self) -> bool:
        path = Path(self.location)
        if not path.is_file() or path.stat().st_size != self.size_bytes:
            return False
        return hashlib.sha256(path.read_bytes()).hexdigest() == self.content_sha256


@dataclass(frozen=True)
class DatasetInput:
    logical_name: str
    artifact: ArtifactRef

    def __post_init__(self) -> None:
        logical_name = _required(self.logical_name, "dataset input logical_name")
        path = Path(logical_name)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("dataset input logical_name must be a safe relative path")
        if not isinstance(self.artifact, ArtifactRef):
            raise TypeError("dataset input artifact must be an ArtifactRef")
        object.__setattr__(self, "logical_name", logical_name)


@dataclass(frozen=True)
class DatasetManifest:
    manifest_id: str
    name: str
    inputs: tuple[DatasetInput, ...]
    license_id: str
    privacy_class: str
    split_definition: str
    sampling_method: str
    generation_provenance: str
    provenance_kind: str
    workload_ids: tuple[str, ...]
    manifest_sha256: str = field(init=False)

    def __post_init__(self) -> None:
        _required(self.manifest_id, "dataset manifest_id")
        _required(self.name, "dataset name")
        inputs = tuple(self.inputs)
        if not inputs or any(not isinstance(item, DatasetInput) for item in inputs):
            raise ValueError("dataset manifest requires typed exact inputs")
        logical_names = [item.logical_name for item in inputs]
        if len(logical_names) != len(set(logical_names)):
            raise ValueError("dataset input logical names must be unique")
        license_id = _required(self.license_id, "dataset license_id")
        privacy_class = _required(self.privacy_class, "dataset privacy_class").lower()
        if privacy_class not in {"public", "internal", "private", "restricted"}:
            raise ValueError("dataset privacy_class is invalid")
        split_definition = _required(self.split_definition, "dataset split_definition")
        sampling_method = _required(self.sampling_method, "dataset sampling_method")
        generation_provenance = _required(
            self.generation_provenance,
            "dataset generation_provenance",
        )
        provenance_kind = _required(self.provenance_kind, "dataset provenance_kind").lower()
        if provenance_kind not in REAL_PROVENANCE_KINDS | SYNTHETIC_PROVENANCE_KINDS:
            raise ValueError("dataset provenance_kind is invalid")
        workload_ids = _unique(self.workload_ids, "dataset workload_ids", required=True)
        payload = {
            "manifest_id": self.manifest_id,
            "name": self.name,
            "inputs": [
                {
                    "logical_name": item.logical_name,
                    "content_sha256": item.artifact.content_sha256,
                    "size_bytes": item.artifact.size_bytes,
                }
                for item in inputs
            ],
            "license_id": license_id,
            "privacy_class": privacy_class,
            "split_definition": split_definition,
            "sampling_method": sampling_method,
            "generation_provenance": generation_provenance,
            "provenance_kind": provenance_kind,
            "workload_ids": list(workload_ids),
        }
        object.__setattr__(self, "inputs", inputs)
        object.__setattr__(self, "license_id", license_id)
        object.__setattr__(self, "privacy_class", privacy_class)
        object.__setattr__(self, "split_definition", split_definition)
        object.__setattr__(self, "sampling_method", sampling_method)
        object.__setattr__(self, "generation_provenance", generation_provenance)
        object.__setattr__(self, "provenance_kind", provenance_kind)
        object.__setattr__(self, "workload_ids", workload_ids)
        object.__setattr__(self, "manifest_sha256", _canonical_sha256(payload))

    @property
    def is_synthetic(self) -> bool:
        return self.provenance_kind in SYNTHETIC_PROVENANCE_KINDS


@dataclass(frozen=True)
class EnvironmentManifest:
    manifest_id: str
    git_commit: str
    dependency_lock: ArtifactRef
    runtime: str
    platform: str
    environment_variables: tuple[tuple[str, str], ...] = ()
    manifest_sha256: str = field(init=False)

    def __post_init__(self) -> None:
        _required(self.manifest_id, "environment manifest_id")
        git_commit = _git_commit(self.git_commit)
        if not isinstance(self.dependency_lock, ArtifactRef):
            raise TypeError("environment dependency_lock must be an ArtifactRef")
        runtime = _required(self.runtime, "environment runtime")
        platform_name = _required(self.platform, "environment platform")
        variables = _pairs(
            self.environment_variables,
            "environment_variables",
            reject_secrets=True,
        )
        payload = {
            "manifest_id": self.manifest_id,
            "git_commit": git_commit,
            "dependency_lock_sha256": self.dependency_lock.content_sha256,
            "runtime": runtime,
            "platform": platform_name,
            "environment_variables": [list(item) for item in variables],
        }
        object.__setattr__(self, "git_commit", git_commit)
        object.__setattr__(self, "runtime", runtime)
        object.__setattr__(self, "platform", platform_name)
        object.__setattr__(self, "environment_variables", variables)
        object.__setattr__(self, "manifest_sha256", _canonical_sha256(payload))


@dataclass(frozen=True)
class VariantManifest:
    variant_id: str
    artifact: ArtifactRef
    command: tuple[str, ...]
    dataset_manifest_sha256: str
    environment_manifest_sha256: str
    metrics_filename: str = "metrics.json"

    def __post_init__(self) -> None:
        object.__setattr__(self, "variant_id", _required(self.variant_id, "variant_id"))
        if not isinstance(self.artifact, ArtifactRef):
            raise TypeError("variant artifact must be an ArtifactRef")
        command = _command(self.command, "variant command")
        metrics_filename = _required(self.metrics_filename, "metrics_filename")
        metrics_path = Path(metrics_filename)
        if metrics_path.is_absolute() or ".." in metrics_path.parts:
            raise ValueError("metrics_filename must be a safe relative path")
        object.__setattr__(self, "command", command)
        object.__setattr__(
            self,
            "dataset_manifest_sha256",
            _sha256(self.dataset_manifest_sha256, "variant dataset_manifest_sha256"),
        )
        object.__setattr__(
            self,
            "environment_manifest_sha256",
            _sha256(self.environment_manifest_sha256, "variant environment_manifest_sha256"),
        )
        object.__setattr__(self, "metrics_filename", metrics_filename)


@dataclass(frozen=True)
class ComputeBudget:
    cpu_cores: int
    gpu_count: int
    memory_mb: int
    disk_mb: int
    wall_time_seconds: int
    max_processes: int
    network_allowed: bool
    max_cost_usd: float

    def __post_init__(self) -> None:
        for value, name in (
            (self.cpu_cores, "cpu_cores"),
            (self.memory_mb, "memory_mb"),
            (self.disk_mb, "disk_mb"),
            (self.wall_time_seconds, "wall_time_seconds"),
            (self.max_processes, "max_processes"),
        ):
            if int(value) <= 0:
                raise ValueError(f"{name} must be positive")
            object.__setattr__(self, name, int(value))
        if int(self.gpu_count) < 0:
            raise ValueError("gpu_count cannot be negative")
        if float(self.max_cost_usd) < 0 or not math.isfinite(float(self.max_cost_usd)):
            raise ValueError("max_cost_usd must be a finite non-negative amount")
        object.__setattr__(self, "gpu_count", int(self.gpu_count))
        object.__setattr__(self, "network_allowed", bool(self.network_allowed))
        object.__setattr__(self, "max_cost_usd", float(self.max_cost_usd))


@dataclass(frozen=True)
class MetricSpec:
    name: str
    direction: str
    unit: str
    aggregation: str
    baseline_value: float
    tolerance: float
    minimum_samples: int
    uncertainty_method: str
    confidence_level: float
    promotion_threshold: float
    role: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _required(self.name, "metric name"))
        direction = _required(self.direction, "metric direction").lower()
        if direction not in {"higher_is_better", "lower_is_better", "equal_to_baseline"}:
            raise ValueError("metric direction is invalid")
        aggregation = _required(self.aggregation, "metric aggregation").lower()
        if aggregation not in {"mean", "median", "min", "max"}:
            raise ValueError("metric aggregation is invalid")
        uncertainty_method = _required(
            self.uncertainty_method,
            "metric uncertainty_method",
        ).lower()
        if uncertainty_method not in {"normal_95", "normal", "range", "none"}:
            raise ValueError("metric uncertainty_method is invalid")
        role = _required(self.role, "metric role").lower()
        if role not in {"promotion", "correctness", "guardrail"}:
            raise ValueError("metric role is invalid")
        if int(self.minimum_samples) <= 0:
            raise ValueError("metric minimum_samples must be positive")
        confidence = _finite(self.confidence_level, "metric confidence_level")
        if not 0 < confidence < 1:
            raise ValueError("metric confidence_level must be between 0 and 1")
        tolerance = _finite(self.tolerance, "metric tolerance")
        threshold = _finite(self.promotion_threshold, "metric promotion_threshold")
        if tolerance < 0 or threshold < 0:
            raise ValueError("metric tolerance and promotion_threshold cannot be negative")
        object.__setattr__(self, "direction", direction)
        object.__setattr__(self, "unit", _required(self.unit, "metric unit"))
        object.__setattr__(self, "aggregation", aggregation)
        object.__setattr__(
            self,
            "baseline_value",
            _finite(self.baseline_value, "metric baseline_value"),
        )
        object.__setattr__(self, "tolerance", tolerance)
        object.__setattr__(self, "minimum_samples", int(self.minimum_samples))
        object.__setattr__(self, "uncertainty_method", uncertainty_method)
        object.__setattr__(self, "confidence_level", confidence)
        object.__setattr__(self, "promotion_threshold", threshold)
        object.__setattr__(self, "role", role)


@dataclass(frozen=True)
class ExperimentBlueprint:
    blueprint_id: str
    dossier_id: str
    hypothesis_id: str
    hypothesis_statement: str
    source_snapshot_id: str
    source_snapshot_sha256: str
    tier: ExperimentTier
    dataset: DatasetManifest
    baseline: VariantManifest
    candidate: VariantManifest
    environment: EnvironmentManifest
    metrics: tuple[MetricSpec, ...]
    budget: ComputeBudget
    falsification_rule: str
    validation_command: tuple[str, ...]
    safety_approval_class: str
    evidence_ids: tuple[str, ...]
    reviewer_requirements: tuple[str, ...]
    utility_function: str | None = None
    blueprint_sha256: str = field(init=False)

    def __post_init__(self) -> None:
        _required(self.blueprint_id, "blueprint_id")
        _required(self.dossier_id, "blueprint dossier_id")
        _required(self.hypothesis_id, "blueprint hypothesis_id")
        _required(self.hypothesis_statement, "blueprint hypothesis_statement")
        _required(self.source_snapshot_id, "blueprint source_snapshot_id")
        object.__setattr__(
            self,
            "source_snapshot_sha256",
            _sha256(self.source_snapshot_sha256, "blueprint source_snapshot_sha256"),
        )
        if self.tier not in {
            "smoke_test",
            "reproduction",
            "extension",
            "ablation",
            "benchmark",
            "system_build",
        }:
            raise ValueError("blueprint tier is invalid")
        if not isinstance(self.dataset, DatasetManifest):
            raise TypeError("blueprint dataset must be a DatasetManifest")
        if not isinstance(self.baseline, VariantManifest) or not isinstance(
            self.candidate,
            VariantManifest,
        ):
            raise TypeError("blueprint variants must be typed manifests")
        if not isinstance(self.environment, EnvironmentManifest):
            raise TypeError("blueprint environment must be an EnvironmentManifest")
        metrics = tuple(self.metrics)
        if not metrics or any(not isinstance(item, MetricSpec) for item in metrics):
            raise ValueError("blueprint requires typed metrics")
        names = [item.name for item in metrics]
        if len(names) != len(set(names)):
            raise ValueError("blueprint metric names must be unique")
        if not any(item.role == "promotion" for item in metrics):
            raise ValueError("blueprint requires at least one promotion metric")
        if not isinstance(self.budget, ComputeBudget):
            raise TypeError("blueprint budget must be a ComputeBudget")
        validation_command = _unique(
            self.validation_command,
            "validation_command",
            required=True,
        )
        evidence_ids = _unique(self.evidence_ids, "blueprint evidence_ids", required=True)
        reviewer_requirements = _unique(
            self.reviewer_requirements,
            "reviewer_requirements",
            required=True,
        )
        if self.baseline.dataset_manifest_sha256 != self.dataset.manifest_sha256:
            raise ValueError("baseline dataset manifest does not match blueprint dataset")
        if self.candidate.dataset_manifest_sha256 != self.dataset.manifest_sha256:
            raise ValueError("candidate dataset manifest does not match blueprint dataset")
        if self.baseline.environment_manifest_sha256 != self.environment.manifest_sha256:
            raise ValueError("baseline environment manifest does not match blueprint environment")
        if self.candidate.environment_manifest_sha256 != self.environment.manifest_sha256:
            raise ValueError("candidate environment manifest does not match blueprint environment")
        if (
            self.baseline.artifact.content_sha256
            == self.candidate.artifact.content_sha256
        ):
            raise ValueError(
                "baseline and candidate require distinct immutable artifacts"
            )
        payload = {
            "blueprint_id": self.blueprint_id,
            "dossier_id": self.dossier_id,
            "hypothesis_id": self.hypothesis_id,
            "hypothesis_statement": self.hypothesis_statement,
            "source_snapshot_id": self.source_snapshot_id,
            "source_snapshot_sha256": self.source_snapshot_sha256,
            "tier": self.tier,
            "dataset_manifest_sha256": self.dataset.manifest_sha256,
            "baseline": _variant_identity_payload(self.baseline),
            "candidate": _variant_identity_payload(self.candidate),
            "environment_manifest_sha256": self.environment.manifest_sha256,
            "metrics": [
                {
                    "name": metric.name,
                    "direction": metric.direction,
                    "unit": metric.unit,
                    "aggregation": metric.aggregation,
                    "baseline_value": metric.baseline_value,
                    "tolerance": metric.tolerance,
                    "minimum_samples": metric.minimum_samples,
                    "uncertainty_method": metric.uncertainty_method,
                    "confidence_level": metric.confidence_level,
                    "promotion_threshold": metric.promotion_threshold,
                    "role": metric.role,
                }
                for metric in metrics
            ],
            "budget": {
                "cpu_cores": self.budget.cpu_cores,
                "gpu_count": self.budget.gpu_count,
                "memory_mb": self.budget.memory_mb,
                "disk_mb": self.budget.disk_mb,
                "wall_time_seconds": self.budget.wall_time_seconds,
                "max_processes": self.budget.max_processes,
                "network_allowed": self.budget.network_allowed,
                "max_cost_usd": self.budget.max_cost_usd,
            },
            "falsification_rule": _required(
                self.falsification_rule,
                "blueprint falsification_rule",
            ),
            "validation_command": list(validation_command),
            "safety_approval_class": _required(
                self.safety_approval_class,
                "safety_approval_class",
            ),
            "evidence_ids": list(evidence_ids),
            "reviewer_requirements": list(reviewer_requirements),
            "utility_function": self.utility_function,
        }
        object.__setattr__(self, "metrics", metrics)
        object.__setattr__(self, "validation_command", validation_command)
        object.__setattr__(self, "evidence_ids", evidence_ids)
        object.__setattr__(self, "reviewer_requirements", reviewer_requirements)
        object.__setattr__(self, "blueprint_sha256", _canonical_sha256(payload))


@dataclass(frozen=True)
class RunnerReceipt:
    receipt_id: str
    route: str
    runner_name: str
    physical_execution_id: str
    git_commit: str
    dependency_lock_sha256: str
    platform_context: tuple[tuple[str, str], ...]
    hardware_context: tuple[tuple[str, str], ...]
    baseline_command: tuple[str, ...]
    candidate_command: tuple[str, ...]
    validation_command: tuple[str, ...]
    environment_allowlist: tuple[str, ...]
    inherited_secret_names: tuple[str, ...]
    enforced_limits: tuple[tuple[str, str], ...]
    network_disabled: bool
    adapter_name: str | None = None
    provider: str | None = None

    def __post_init__(self) -> None:
        _required(self.receipt_id, "runner receipt_id")
        route = _required(self.route, "runner route")
        if route not in {"local", "external"}:
            raise ValueError("runner route is invalid")
        object.__setattr__(self, "route", route)
        _required(self.runner_name, "runner_name")
        _required(self.physical_execution_id, "physical_execution_id")
        object.__setattr__(self, "git_commit", _git_commit(self.git_commit))
        object.__setattr__(
            self,
            "dependency_lock_sha256",
            _sha256(self.dependency_lock_sha256, "dependency_lock_sha256"),
        )
        object.__setattr__(
            self,
            "platform_context",
            _pairs(self.platform_context, "platform_context"),
        )
        object.__setattr__(
            self,
            "hardware_context",
            _pairs(self.hardware_context, "hardware_context"),
        )
        object.__setattr__(
            self,
            "baseline_command",
            _command(self.baseline_command, "baseline_command"),
        )
        object.__setattr__(
            self,
            "candidate_command",
            _command(self.candidate_command, "candidate_command"),
        )
        object.__setattr__(
            self,
            "validation_command",
            _command(self.validation_command, "validation_command"),
        )
        object.__setattr__(
            self,
            "environment_allowlist",
            _unique(self.environment_allowlist, "environment_allowlist"),
        )
        object.__setattr__(
            self,
            "inherited_secret_names",
            _unique(self.inherited_secret_names, "inherited_secret_names"),
        )
        object.__setattr__(
            self,
            "enforced_limits",
            _pairs(self.enforced_limits, "enforced_limits"),
        )
        object.__setattr__(self, "network_disabled", bool(self.network_disabled))


@dataclass(frozen=True)
class ExperimentFailure:
    kind: str
    message: str
    variant: str | None = None
    exit_status: int | None = None
    details: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", _required(self.kind, "failure kind"))
        object.__setattr__(self, "message", _required(self.message, "failure message"))
        if self.variant is not None and self.variant not in {"baseline", "candidate", "validation"}:
            raise ValueError("failure variant is invalid")
        object.__setattr__(self, "details", _pairs(self.details, "failure details"))


def _aggregate(samples: tuple[float, ...], method: str) -> float:
    if method == "mean":
        return statistics.fmean(samples)
    if method == "median":
        return float(statistics.median(samples))
    if method == "min":
        return min(samples)
    if method == "max":
        return max(samples)
    raise ValueError(f"unsupported aggregation: {method}")


@dataclass(frozen=True)
class MetricObservation:
    observation_id: str
    metric_name: str
    variant: str
    raw_samples: tuple[float, ...]
    workload_ids: tuple[str, ...]
    warmup_runs: int
    repeat_count: int
    aggregation: str
    statistic: float
    variance: float
    uncertainty_method: str
    confidence_level: float
    uncertainty_interval: tuple[float, float] | None
    hardware_context: tuple[tuple[str, str], ...]
    software_context: tuple[tuple[str, str], ...]
    provenance_artifact_sha256: str

    def __post_init__(self) -> None:
        _required(self.observation_id, "observation_id")
        _required(self.metric_name, "observation metric_name")
        if self.variant not in {"baseline", "candidate"}:
            raise ValueError("observation variant must be baseline or candidate")
        samples = tuple(_finite(value, "raw metric sample") for value in self.raw_samples)
        if not samples:
            raise ValueError("observation raw_samples are required")
        workload_ids = _unique(self.workload_ids, "observation workload_ids", required=True)
        if len(samples) != len(workload_ids):
            raise ValueError("observation samples and workload ids must have equal length")
        if int(self.warmup_runs) < 0 or int(self.repeat_count) <= 0:
            raise ValueError("observation warmup/repeat metadata is invalid")
        interval = self.uncertainty_interval
        if interval is not None:
            low, high = (
                _finite(interval[0], "interval low"),
                _finite(interval[1], "interval high"),
            )
            if low > high:
                raise ValueError("uncertainty interval low cannot exceed high")
            interval = (low, high)
        object.__setattr__(self, "raw_samples", samples)
        object.__setattr__(self, "workload_ids", workload_ids)
        object.__setattr__(self, "warmup_runs", int(self.warmup_runs))
        object.__setattr__(self, "repeat_count", int(self.repeat_count))
        object.__setattr__(self, "statistic", _finite(self.statistic, "observation statistic"))
        object.__setattr__(self, "variance", _finite(self.variance, "observation variance"))
        expected_statistic = _aggregate(samples, self.aggregation)
        expected_variance = statistics.variance(samples) if len(samples) > 1 else 0.0
        if not math.isclose(self.statistic, expected_statistic, rel_tol=1e-12, abs_tol=1e-12):
            raise ValueError("observation statistic does not match raw samples")
        if not math.isclose(self.variance, expected_variance, rel_tol=1e-12, abs_tol=1e-12):
            raise ValueError("observation variance does not match raw samples")
        object.__setattr__(
            self,
            "confidence_level",
            _finite(self.confidence_level, "observation confidence_level"),
        )
        object.__setattr__(self, "uncertainty_interval", interval)
        object.__setattr__(
            self,
            "hardware_context",
            _pairs(self.hardware_context, "observation hardware_context"),
        )
        object.__setattr__(
            self,
            "software_context",
            _pairs(self.software_context, "observation software_context"),
        )
        object.__setattr__(
            self,
            "provenance_artifact_sha256",
            _sha256(
                self.provenance_artifact_sha256,
                "observation provenance_artifact_sha256",
            ),
        )

    @classmethod
    def from_samples(
        cls,
        *,
        observation_id: str,
        metric_name: str,
        variant: str,
        raw_samples: tuple[float, ...] | list[float],
        workload_ids: tuple[str, ...] | list[str],
        warmup_runs: int,
        repeat_count: int,
        aggregation: str,
        uncertainty_method: str,
        confidence_level: float,
        hardware_context: tuple[tuple[str, str], ...],
        software_context: tuple[tuple[str, str], ...],
        provenance_artifact_sha256: str,
    ) -> MetricObservation:
        samples = tuple(float(value) for value in raw_samples)
        if not samples:
            raise ValueError("raw_samples are required")
        statistic = _aggregate(samples, aggregation)
        variance = statistics.variance(samples) if len(samples) > 1 else 0.0
        method = uncertainty_method.lower()
        interval: tuple[float, float] | None
        if method == "none":
            interval = None
        elif method == "range":
            interval = (min(samples), max(samples))
        else:
            z_score = NormalDist().inv_cdf(0.5 + float(confidence_level) / 2)
            margin = z_score * math.sqrt(variance / len(samples))
            interval = (statistic - margin, statistic + margin)
        return cls(
            observation_id=observation_id,
            metric_name=metric_name,
            variant=variant,
            raw_samples=samples,
            workload_ids=tuple(workload_ids),
            warmup_runs=warmup_runs,
            repeat_count=repeat_count,
            aggregation=aggregation,
            statistic=statistic,
            variance=variance,
            uncertainty_method=uncertainty_method,
            confidence_level=confidence_level,
            uncertainty_interval=interval,
            hardware_context=hardware_context,
            software_context=software_context,
            provenance_artifact_sha256=provenance_artifact_sha256,
        )


@dataclass(frozen=True)
class ExperimentRun:
    run_id: str
    blueprint: ExperimentBlueprint
    execution_manifest_sha256: str
    runner_receipt: RunnerReceipt
    baseline_ref: ArtifactRef
    candidate_ref: ArtifactRef
    stdout_summary: str
    stderr_summary: str
    artifacts: tuple[ArtifactRef, ...]
    observations: tuple[MetricObservation, ...]
    status: str
    failure: ExperimentFailure | None
    baseline_exit_status: int | None
    candidate_exit_status: int | None
    started_at: str
    finished_at: str
    measurement_complete: bool

    def __post_init__(self) -> None:
        _required(self.run_id, "experiment run_id")
        if not isinstance(self.blueprint, ExperimentBlueprint):
            raise TypeError("experiment run blueprint must be typed")
        object.__setattr__(
            self,
            "execution_manifest_sha256",
            _sha256(self.execution_manifest_sha256, "execution_manifest_sha256"),
        )
        if not isinstance(self.runner_receipt, RunnerReceipt):
            raise TypeError("experiment run runner_receipt must be typed")
        if not isinstance(self.baseline_ref, ArtifactRef) or not isinstance(
            self.candidate_ref,
            ArtifactRef,
        ):
            raise TypeError("experiment run baseline/candidate refs must be typed")
        artifacts = tuple(self.artifacts)
        observations = tuple(self.observations)
        if any(not isinstance(item, ArtifactRef) for item in artifacts):
            raise TypeError("experiment run artifacts must be typed")
        if any(not isinstance(item, MetricObservation) for item in observations):
            raise TypeError("experiment run observations must be typed")
        if self.baseline_ref != self.blueprint.baseline.artifact:
            raise ValueError("experiment run baseline ref does not match blueprint")
        if self.candidate_ref != self.blueprint.candidate.artifact:
            raise ValueError("experiment run candidate ref does not match blueprint")
        declared_metrics = {item.name for item in self.blueprint.metrics}
        identities = [(item.metric_name, item.variant) for item in observations]
        if len(identities) != len(set(identities)):
            raise ValueError("duplicate metric observation identity")
        undeclared_metrics = sorted(
            {item.metric_name for item in observations} - declared_metrics
        )
        if undeclared_metrics:
            raise ValueError(
                "undeclared metric observation: " + ", ".join(undeclared_metrics)
            )
        variant_hashes = {
            "baseline": self.blueprint.baseline.artifact.content_sha256,
            "candidate": self.blueprint.candidate.artifact.content_sha256,
        }
        if any(
            item.provenance_artifact_sha256 != variant_hashes[item.variant]
            for item in observations
        ):
            raise ValueError(
                "metric observation provenance does not match its executable variant"
            )
        if self.status not in {"measured", "partial", "failed", "blocked"}:
            raise ValueError("experiment run status is invalid")
        if self.status == "measured" and (
            self.failure is not None or not self.measurement_complete
        ):
            raise ValueError("measured run cannot carry a failure or incomplete measurement")
        if self.status != "measured" and self.failure is None:
            raise ValueError("non-measured run requires a truthful failure")
        _required(self.started_at, "experiment started_at")
        _required(self.finished_at, "experiment finished_at")
        object.__setattr__(self, "artifacts", artifacts)
        object.__setattr__(self, "observations", observations)
        object.__setattr__(self, "measurement_complete", bool(self.measurement_complete))

    @property
    def research_outcome_qualified(self) -> bool:
        expected = {
            (metric.name, variant)
            for metric in self.blueprint.metrics
            for variant in ("baseline", "candidate")
        }
        observed = {(item.metric_name, item.variant) for item in self.observations}
        receipt_bound = bool(
            self.runner_receipt.git_commit == self.blueprint.environment.git_commit
            and self.runner_receipt.dependency_lock_sha256
            == self.blueprint.environment.dependency_lock.content_sha256
            and not self.runner_receipt.inherited_secret_names
            and (
                self.runner_receipt.route == "external"
                or self.runner_receipt.network_disabled
            )
        )
        reviewer_requirements = set(self.blueprint.reviewer_requirements)
        strict_external_receipt_bound = True
        if reviewer_requirements & {
            "production_external_authority",
            "provider_usage_attestation",
        }:
            try:
                external_receipt = json.loads(
                    self.runner_receipt.physical_execution_id
                )
            except (TypeError, json.JSONDecodeError):
                external_receipt = None
            if not isinstance(external_receipt, dict):
                strict_external_receipt_bound = False
            else:
                if "production_external_authority" in reviewer_requirements:
                    strict_external_receipt_bound = bool(
                        strict_external_receipt_bound
                        and external_receipt.get("authority_trust_class")
                        == "production_root"
                        and str(external_receipt.get("authority_id") or "").startswith(
                            "hotpotqa-authority-production_root-"
                        )
                    )
                if "provider_usage_attestation" in reviewer_requirements:
                    attestation = str(
                        external_receipt.get("provider_attestation_sha256") or ""
                    ).lower()
                    strict_external_receipt_bound = bool(
                        strict_external_receipt_bound
                        and len(attestation) == 64
                        and all(character in "0123456789abcdef" for character in attestation)
                    )
        return bool(
            self.status == "measured"
            and self.measurement_complete
            and not self.blueprint.dataset.is_synthetic
            and self.blueprint.dataset.provenance_kind in REAL_PROVENANCE_KINDS
            and self.blueprint.dossier_id
            and self.blueprint.hypothesis_id
            and self.blueprint.falsification_rule
            and expected <= observed
            and receipt_bound
            and strict_external_receipt_bound
            and self.baseline_ref.content_sha256
            and self.candidate_ref.content_sha256
            and all(ref.content_sha256 for ref in self.artifacts)
        )

    @property
    def measurement_class(self) -> str:
        return (
            "research_outcome"
            if self.research_outcome_qualified
            else "implementation_validation"
        )

    @property
    def legacy_classification(self) -> LegacyExperimentClass:
        if self.blueprint.dataset.provenance_kind == "fixture":
            return "fixture"
        if self.blueprint.dataset.is_synthetic:
            return "synthetic"
        if self.research_outcome_qualified:
            return "measured"
        return "unverifiable"


@dataclass(frozen=True)
class MetricComparison:
    metric_name: str
    baseline_statistic: float
    candidate_statistic: float
    improvement: float
    promotion_threshold: float
    passed: bool
    role: str
    baseline_interval: tuple[float, float] | None
    candidate_interval: tuple[float, float] | None


@dataclass(frozen=True)
class ExperimentDecision:
    decision_id: str
    run_id: str
    blueprint_id: str
    comparisons: tuple[MetricComparison, ...]
    falsification_result: str
    metric_regressions: tuple[str, ...]
    uncertainty_notes: tuple[str, ...]
    kind: DecisionKind
    proposal_ref: ArtifactRef | None
    patch_ref: ArtifactRef | None
    reviewer_requirements: tuple[str, ...]
    research_outcome_qualified: bool
    production_mutation_allowed: bool = False

    def __post_init__(self) -> None:
        _required(self.decision_id, "decision_id")
        _required(self.run_id, "decision run_id")
        _required(self.blueprint_id, "decision blueprint_id")
        if self.kind not in {
            "keep_proposal",
            "revert_recommended",
            "needs_review",
            "blocked",
        }:
            raise ValueError("decision kind is invalid")
        if self.kind == "keep_proposal" and self.proposal_ref is None:
            raise ValueError("keep_proposal requires a proposal artifact")
        if self.production_mutation_allowed:
            raise ValueError("experiment decisions cannot mutate production directly")
        object.__setattr__(self, "comparisons", tuple(self.comparisons))
        object.__setattr__(
            self,
            "metric_regressions",
            _unique(self.metric_regressions, "metric_regressions"),
        )
        object.__setattr__(
            self,
            "uncertainty_notes",
            _unique(self.uncertainty_notes, "uncertainty_notes"),
        )
        object.__setattr__(
            self,
            "reviewer_requirements",
            _unique(self.reviewer_requirements, "reviewer_requirements", required=True),
        )
        object.__setattr__(
            self,
            "research_outcome_qualified",
            bool(self.research_outcome_qualified),
        )
        object.__setattr__(self, "production_mutation_allowed", False)


@dataclass(frozen=True)
class ComputeApproval:
    approval_id: str
    adapter_name: str
    approved_by: str
    approved_at: str
    expires_at: str
    maximum_cost_usd: float
    allowed_data_sha256: tuple[str, ...]

    def __post_init__(self) -> None:
        _required(self.approval_id, "approval_id")
        _required(self.adapter_name, "approval adapter_name")
        _required(self.approved_by, "approved_by")
        _required(self.approved_at, "approved_at")
        _required(self.expires_at, "approval expires_at")
        if float(self.maximum_cost_usd) < 0:
            raise ValueError("approval maximum_cost_usd cannot be negative")
        object.__setattr__(self, "maximum_cost_usd", float(self.maximum_cost_usd))
        object.__setattr__(
            self,
            "allowed_data_sha256",
            tuple(
                _sha256(value, "allowed_data_sha256")
                for value in _unique(
                    self.allowed_data_sha256,
                    "allowed_data_sha256",
                    required=True,
                )
            ),
        )


@dataclass(frozen=True)
class ExternalComputeRequest:
    request_id: str
    run_id: str
    blueprint: ExperimentBlueprint
    missing_capabilities: tuple[str, ...]
    job_bundle: ArtifactRef
    adapter_name: str
    provider: str
    maximum_cost_usd: float
    data_egress_policy: str
    callback_contract_sha256: str
    expires_at: str
    status: str
    approval: ComputeApproval | None = None

    def __post_init__(self) -> None:
        _required(self.request_id, "external request_id")
        _required(self.run_id, "external request run_id")
        if not isinstance(self.blueprint, ExperimentBlueprint):
            raise TypeError("external request blueprint must be typed")
        object.__setattr__(
            self,
            "missing_capabilities",
            _unique(
                self.missing_capabilities,
                "external missing_capabilities",
                required=True,
            ),
        )
        if not isinstance(self.job_bundle, ArtifactRef):
            raise TypeError("external request job_bundle must be an ArtifactRef")
        _required(self.adapter_name, "external adapter_name")
        _required(self.provider, "external provider")
        if float(self.maximum_cost_usd) < 0:
            raise ValueError("external maximum_cost_usd cannot be negative")
        object.__setattr__(self, "maximum_cost_usd", float(self.maximum_cost_usd))
        _required(self.data_egress_policy, "external data_egress_policy")
        object.__setattr__(
            self,
            "callback_contract_sha256",
            _sha256(self.callback_contract_sha256, "callback_contract_sha256"),
        )
        _required(self.expires_at, "external request expires_at")
        if self.status not in {"blocked_pending_approval", "approved_unexecuted"}:
            raise ValueError("external request status is invalid")
        if self.status == "approved_unexecuted" and self.approval is None:
            raise ValueError("approved external request requires approval")


@dataclass(frozen=True)
class ExternalComputeResult:
    request_id: str
    run_id: str
    adapter_name: str
    provider: str
    job_bundle_sha256: str
    baseline_ref: ArtifactRef
    candidate_ref: ArtifactRef
    artifacts: tuple[ArtifactRef, ...]
    observations: tuple[MetricObservation, ...]
    started_at: str
    finished_at: str
    provider_receipt: str
    actual_cost_usd: float

    def __post_init__(self) -> None:
        _required(self.request_id, "external result request_id")
        _required(self.run_id, "external result run_id")
        _required(self.adapter_name, "external result adapter_name")
        _required(self.provider, "external result provider")
        object.__setattr__(
            self,
            "job_bundle_sha256",
            _sha256(self.job_bundle_sha256, "external result job_bundle_sha256"),
        )
        if any(not isinstance(item, ArtifactRef) for item in self.artifacts):
            raise TypeError("external result artifacts must be typed")
        if any(not isinstance(item, MetricObservation) for item in self.observations):
            raise TypeError("external result observations must be typed")
        _required(self.started_at, "external result started_at")
        _required(self.finished_at, "external result finished_at")
        _required(self.provider_receipt, "external result provider_receipt")
        if float(self.actual_cost_usd) < 0:
            raise ValueError("external result actual_cost_usd cannot be negative")
        object.__setattr__(self, "actual_cost_usd", float(self.actual_cost_usd))


def canonical_sha256(payload: object) -> str:
    return _canonical_sha256(payload)


def classify_legacy_experiment(value: object) -> LegacyExperimentClass:
    """Classify preserved legacy payloads without trusting self-declared success."""

    if isinstance(value, ExperimentRun):
        return value.legacy_classification
    if not isinstance(value, Mapping):
        return "unverifiable"
    execution = value.get("execution")
    execution_payload = execution if isinstance(execution, Mapping) else {}
    provenance_kind = str(
        execution_payload.get("dataset_provenance_kind")
        or value.get("dataset_provenance_kind")
        or ""
    ).strip().lower()
    if provenance_kind == "fixture" or bool(value.get("fixture")):
        return "fixture"
    if (
        provenance_kind in SYNTHETIC_PROVENANCE_KINDS - {"fixture"}
        or bool(execution_payload.get("benchmark_generated_from_live_evidence"))
        or bool(value.get("benchmark_generated_from_live_evidence"))
        or bool(value.get("synthetic"))
    ):
        return "synthetic"
    if str(value.get("status") or "").strip().lower() in {
        "candidate",
        "planned",
        "planned_only",
        "queued",
        "ready",
    }:
        return "planned_only"
    return "unverifiable"
