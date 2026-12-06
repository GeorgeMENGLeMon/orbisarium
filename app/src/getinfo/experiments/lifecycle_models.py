from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from getinfo.dossiers.models import DossierHypothesis
from getinfo.experiments.models import (
    ComputeBudget,
    DatasetManifest,
    EnvironmentManifest,
    ExperimentBlueprint,
    ExperimentDecision,
    ExperimentRun,
    ExternalComputeRequest,
    MetricSpec,
    VariantManifest,
)
from getinfo.experiments.serialization import (
    dataset_from_dict,
    environment_from_dict,
    metric_spec_from_dict,
    variant_from_dict,
)


def dossier_hypothesis_from_dict(value: dict[str, Any]) -> DossierHypothesis:
    return DossierHypothesis(
        id=str(value["id"]),
        dossier_id=str(value["dossier_id"]),
        question_id=(
            str(value["question_id"])
            if value.get("question_id") is not None
            else None
        ),
        title=str(value["title"]),
        statement=str(value["statement"]),
        status=str(value["status"]),
        confidence=float(value["confidence"]),
        falsification_criteria=str(value["falsification_criteria"]),
        evidence_ids=tuple(str(item) for item in value.get("evidence_ids", ())),
        version=int(value["version"]),
        created_at=str(value["created_at"]),
        updated_at=str(value["updated_at"]),
        raw=dict(value.get("raw") or {}),
    )


@dataclass(frozen=True)
class ExperimentLifecycleRequest:
    contract_run_id: str
    topic_id: str
    source_snapshot_id: str
    source_snapshot_sha256: str
    hypothesis: DossierHypothesis
    tier: str
    dataset: DatasetManifest
    baseline: VariantManifest
    candidate: VariantManifest
    environment: EnvironmentManifest
    metrics: tuple[MetricSpec, ...]
    budget: ComputeBudget
    validation_command: tuple[str, ...]
    safety_approval_class: str
    utility_function: str | None = None
    external_adapter_name: str = "unconfigured"
    external_provider: str = "unconfigured"
    data_egress_policy: str = "no data egress approved"

    def __post_init__(self) -> None:
        for value, name in (
            (self.contract_run_id, "contract_run_id"),
            (self.topic_id, "topic_id"),
            (self.source_snapshot_id, "source_snapshot_id"),
            (self.source_snapshot_sha256, "source_snapshot_sha256"),
            (self.tier, "tier"),
            (self.safety_approval_class, "safety_approval_class"),
        ):
            if not str(value or "").strip():
                raise ValueError(f"{name} is required")
        if not isinstance(self.hypothesis, DossierHypothesis):
            raise TypeError("hypothesis must be a canonical DossierHypothesis")
        if any(not isinstance(item, MetricSpec) for item in self.metrics):
            raise TypeError("metrics must be typed MetricSpec values")
        object.__setattr__(self, "metrics", tuple(self.metrics))
        object.__setattr__(
            self,
            "validation_command",
            tuple(str(item) for item in self.validation_command),
        )

    def compiler_arguments(
        self,
        *,
        snapshot_evidence_ids: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        return {
            "hypothesis": self.hypothesis,
            "tier": self.tier,
            "dataset": self.dataset,
            "baseline": self.baseline,
            "candidate": self.candidate,
            "environment": self.environment,
            "metrics": self.metrics,
            "budget": self.budget,
            "validation_command": self.validation_command,
            "safety_approval_class": self.safety_approval_class,
            "utility_function": self.utility_function,
            "source_snapshot_id": self.source_snapshot_id,
            "source_snapshot_sha256": self.source_snapshot_sha256,
            "snapshot_evidence_ids": (
                tuple(snapshot_evidence_ids)
                if snapshot_evidence_ids is not None
                else tuple(self.hypothesis.evidence_ids)
            ),
        }

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> ExperimentLifecycleRequest:
        return cls(
            contract_run_id=str(value["contract_run_id"]),
            topic_id=str(value["topic_id"]),
            source_snapshot_id=str(value["source_snapshot_id"]),
            source_snapshot_sha256=str(value["source_snapshot_sha256"]),
            hypothesis=dossier_hypothesis_from_dict(dict(value["hypothesis"])),
            tier=str(value["tier"]),
            dataset=dataset_from_dict(dict(value["dataset"])),
            baseline=variant_from_dict(dict(value["baseline"])),
            candidate=variant_from_dict(dict(value["candidate"])),
            environment=environment_from_dict(dict(value["environment"])),
            metrics=tuple(
                metric_spec_from_dict(dict(item)) for item in value["metrics"]
            ),
            budget=ComputeBudget(**dict(value["budget"])),
            validation_command=tuple(
                str(item) for item in value["validation_command"]
            ),
            safety_approval_class=str(value["safety_approval_class"]),
            utility_function=(
                str(value["utility_function"])
                if value.get("utility_function") is not None
                else None
            ),
            external_adapter_name=str(
                value.get("external_adapter_name") or "unconfigured"
            ),
            external_provider=str(value.get("external_provider") or "unconfigured"),
            data_egress_policy=str(
                value.get("data_egress_policy") or "no data egress approved"
            ),
        )


@dataclass(frozen=True)
class ExperimentLifecycleResult:
    blueprint: ExperimentBlueprint
    outcome: ExperimentRun | ExternalComputeRequest
    decision: ExperimentDecision | None
    replayed: bool
    completion_event_id: str | None
    output_snapshot_id: str | None
