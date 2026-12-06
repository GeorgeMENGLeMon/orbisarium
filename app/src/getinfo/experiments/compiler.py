from __future__ import annotations

from dataclasses import asdict, dataclass

from getinfo.dossiers.models import DossierHypothesis
from getinfo.experiments.falsification import compile_falsification_rule
from getinfo.experiments.models import (
    ComputeBudget,
    DatasetManifest,
    EnvironmentManifest,
    ExperimentBlueprint,
    MetricSpec,
    VariantManifest,
    canonical_sha256,
)


@dataclass(frozen=True)
class TierPolicy:
    minimum_evidence: int
    minimum_samples: int
    maximum_wall_time_seconds: int
    reviewer_requirements: tuple[str, ...]


TIER_POLICIES = {
    "smoke_test": TierPolicy(1, 1, 60, ("experiment_owner_review",)),
    "reproduction": TierPolicy(1, 2, 1_800, ("independent_reproduction_review",)),
    "extension": TierPolicy(1, 2, 3_600, ("domain_review", "experiment_owner_review")),
    "ablation": TierPolicy(1, 2, 1_800, ("ablation_design_review",)),
    "benchmark": TierPolicy(2, 3, 7_200, ("benchmark_methodology_review",)),
    "system_build": TierPolicy(2, 2, 14_400, ("architecture_review", "safety_review")),
}

VALIDATION_COMMAND = ("getinfo-validate-metrics-v1",)


class BlueprintValidationError(ValueError):
    def __init__(self, blockers: tuple[str, ...] | list[str]) -> None:
        self.blockers = tuple(dict.fromkeys(blockers))
        super().__init__("experiment blueprint blocked: " + ", ".join(self.blockers))


def _blueprint_id(
    *,
    hypothesis: DossierHypothesis,
    source_snapshot_id: str,
    source_snapshot_sha256: str,
    tier: str,
    dataset: DatasetManifest,
    baseline: VariantManifest,
    candidate: VariantManifest,
    environment: EnvironmentManifest,
    metrics: tuple[MetricSpec, ...],
    budget: ComputeBudget,
    validation_command: tuple[str, ...],
    safety_approval_class: str,
    reviewer_requirements: tuple[str, ...],
    utility_function: str | None,
) -> str:
    payload = {
        "dossier_id": hypothesis.dossier_id,
        "hypothesis_id": hypothesis.id,
        "hypothesis_statement": hypothesis.statement,
        "source_snapshot_id": source_snapshot_id,
        "source_snapshot_sha256": source_snapshot_sha256,
        "tier": tier,
        "dataset_manifest_sha256": dataset.manifest_sha256,
        "baseline": {
            "variant_id": baseline.variant_id,
            "artifact_sha256": baseline.artifact.content_sha256,
            "command": list(baseline.command),
            "metrics_filename": baseline.metrics_filename,
        },
        "candidate": {
            "variant_id": candidate.variant_id,
            "artifact_sha256": candidate.artifact.content_sha256,
            "command": list(candidate.command),
            "metrics_filename": candidate.metrics_filename,
        },
        "environment_manifest_sha256": environment.manifest_sha256,
        "metrics": [asdict(metric) for metric in metrics],
        "budget": asdict(budget),
        "falsification_rule": hypothesis.falsification_criteria,
        "validation_command": list(validation_command),
        "safety_approval_class": safety_approval_class,
        "evidence_ids": list(hypothesis.evidence_ids),
        "reviewer_requirements": list(reviewer_requirements),
        "utility_function": utility_function,
    }
    return f"experiment-blueprint-{canonical_sha256(payload)[:24]}"


class ExperimentCompiler:
    def compile(
        self,
        *,
        hypothesis: DossierHypothesis | None,
        tier: str,
        dataset: DatasetManifest | None,
        baseline: VariantManifest | None,
        candidate: VariantManifest | None,
        environment: EnvironmentManifest | None,
        metrics: tuple[MetricSpec, ...] | list[MetricSpec],
        budget: ComputeBudget | None,
        validation_command: tuple[str, ...] | list[str],
        safety_approval_class: str,
        utility_function: str | None = None,
        source_snapshot_id: str | None = None,
        source_snapshot_sha256: str | None = None,
        snapshot_evidence_ids: tuple[str, ...] | list[str] = (),
    ) -> ExperimentBlueprint:
        blockers: list[str] = []
        typed_metrics = tuple(metrics or ())
        policy = TIER_POLICIES.get(str(tier))
        if policy is None:
            blockers.append("unsupported_experiment_tier")
        if hypothesis is None or not isinstance(hypothesis, DossierHypothesis):
            blockers.append("canonical_dossier_hypothesis_required")
        else:
            if not str(hypothesis.dossier_id or "").strip() or not str(
                hypothesis.id or ""
            ).strip():
                blockers.append("canonical_dossier_hypothesis_required")
            if not str(hypothesis.statement or "").strip():
                blockers.append("hypothesis_statement_required")
            if not str(hypothesis.falsification_criteria or "").strip():
                blockers.append("falsification_rule_required")
            elif (
                typed_metrics
                and all(isinstance(item, MetricSpec) for item in typed_metrics)
                and compile_falsification_rule(
                    hypothesis.falsification_criteria,
                    typed_metrics,
                )
                is None
            ):
                blockers.append("falsification_rule_not_executable")
            if str(hypothesis.status or "").strip().lower() != "active":
                blockers.append("hypothesis_status_not_executable")
            if policy is not None and len(set(hypothesis.evidence_ids)) < policy.minimum_evidence:
                blockers.append(f"tier_requires_{policy.minimum_evidence}_evidence_bindings")
        snapshot_id = str(source_snapshot_id or "").strip()
        snapshot_sha256 = str(source_snapshot_sha256 or "").strip().lower()
        if (
            not snapshot_id
            or len(snapshot_sha256) != 64
            or any(character not in "0123456789abcdef" for character in snapshot_sha256)
        ):
            blockers.append("canonical_snapshot_binding_required")
        frozen_evidence_ids = {
            str(item).strip() for item in snapshot_evidence_ids if str(item).strip()
        }
        if (
            hypothesis is not None
            and isinstance(hypothesis, DossierHypothesis)
            and not set(hypothesis.evidence_ids) <= frozen_evidence_ids
        ):
            blockers.append("hypothesis_evidence_outside_snapshot")
        elif (
            hypothesis is not None
            and isinstance(hypothesis, DossierHypothesis)
            and set(hypothesis.evidence_ids) != frozen_evidence_ids
        ):
            blockers.append("hypothesis_evidence_binding_mismatch")
        if dataset is None or not isinstance(dataset, DatasetManifest):
            blockers.append("dataset_manifest_required")
        if baseline is None or not isinstance(baseline, VariantManifest):
            blockers.append("baseline_manifest_required")
        if candidate is None or not isinstance(candidate, VariantManifest):
            blockers.append("candidate_manifest_required")
        if environment is None or not isinstance(environment, EnvironmentManifest):
            blockers.append("environment_manifest_required")
        if not typed_metrics or any(not isinstance(item, MetricSpec) for item in typed_metrics):
            blockers.append("metric_spec_required")
        elif policy is not None and any(
            item.minimum_samples < policy.minimum_samples for item in typed_metrics
        ):
            blockers.append(f"tier_requires_{policy.minimum_samples}_metric_samples")
        if budget is None or not isinstance(budget, ComputeBudget):
            blockers.append("compute_budget_required")
        elif policy is not None and budget.wall_time_seconds > policy.maximum_wall_time_seconds:
            blockers.append("tier_compute_budget_exceeded")
        command = tuple(
            str(item).strip()
            for item in (validation_command or ())
            if str(item).strip()
        )
        if not command:
            blockers.append("deterministic_validation_command_required")
        elif command != VALIDATION_COMMAND:
            blockers.append("unsupported_validation_command")
        if not str(safety_approval_class or "").strip():
            blockers.append("safety_approval_class_required")
        if dataset is not None and baseline is not None:
            if baseline.dataset_manifest_sha256 != dataset.manifest_sha256:
                blockers.append("baseline_dataset_manifest_mismatch")
        if dataset is not None and candidate is not None:
            if candidate.dataset_manifest_sha256 != dataset.manifest_sha256:
                blockers.append("candidate_dataset_manifest_mismatch")
        if environment is not None and baseline is not None:
            if baseline.environment_manifest_sha256 != environment.manifest_sha256:
                blockers.append("baseline_environment_manifest_mismatch")
        if environment is not None and candidate is not None:
            if candidate.environment_manifest_sha256 != environment.manifest_sha256:
                blockers.append("candidate_environment_manifest_mismatch")
        if baseline is not None and candidate is not None:
            if baseline.variant_id == candidate.variant_id:
                blockers.append("baseline_candidate_identity_collision")
            if (
                baseline.artifact.content_sha256
                == candidate.artifact.content_sha256
            ):
                blockers.append("baseline_candidate_artifact_collision")
            if baseline.command != candidate.command:
                blockers.append("baseline_candidate_command_mismatch")
        if blockers:
            raise BlueprintValidationError(blockers)
        assert hypothesis is not None
        assert policy is not None
        assert dataset is not None
        assert baseline is not None
        assert candidate is not None
        assert environment is not None
        assert budget is not None
        return ExperimentBlueprint(
            blueprint_id=_blueprint_id(
                hypothesis=hypothesis,
                source_snapshot_id=snapshot_id,
                source_snapshot_sha256=snapshot_sha256,
                tier=tier,
                dataset=dataset,
                baseline=baseline,
                candidate=candidate,
                environment=environment,
                metrics=typed_metrics,
                budget=budget,
                validation_command=command,
                safety_approval_class=safety_approval_class,
                reviewer_requirements=policy.reviewer_requirements,
                utility_function=utility_function,
            ),
            dossier_id=hypothesis.dossier_id,
            hypothesis_id=hypothesis.id,
            hypothesis_statement=hypothesis.statement,
            source_snapshot_id=snapshot_id,
            source_snapshot_sha256=snapshot_sha256,
            tier=tier,  # type: ignore[arg-type]
            dataset=dataset,
            baseline=baseline,
            candidate=candidate,
            environment=environment,
            metrics=typed_metrics,
            budget=budget,
            falsification_rule=hypothesis.falsification_criteria,
            validation_command=command,
            safety_approval_class=safety_approval_class,
            evidence_ids=tuple(hypothesis.evidence_ids),
            reviewer_requirements=policy.reviewer_requirements,
            utility_function=utility_function,
        )
