from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from getinfo.experiments.falsification import (
    compile_falsification_rule,
    evaluate_falsification_rule,
)
from getinfo.experiments.models import (
    ArtifactRef,
    ExperimentDecision,
    ExperimentRun,
    MetricComparison,
)


@dataclass(frozen=True)
class DecisionDerivation:
    comparisons: tuple[MetricComparison, ...]
    falsification_result: str
    regressions: tuple[str, ...]
    uncertainty_notes: tuple[str, ...]
    kind: str
    research_outcome_qualified: bool


def _artifact(path: Path, run_id: str) -> ArtifactRef:
    content = path.read_bytes()
    return ArtifactRef(
        content_sha256=hashlib.sha256(content).hexdigest(),
        location=str(path),
        producer_run_id=run_id,
        media_type="application/json",
        size_bytes=len(content),
    )


def _observation(run: ExperimentRun, metric_name: str, variant: str):
    return next(
        (
            item
            for item in run.observations
            if item.metric_name == metric_name and item.variant == variant
        ),
        None,
    )


def _comparison(spec, baseline, candidate) -> MetricComparison:
    if spec.direction == "higher_is_better":
        improvement = candidate.statistic - baseline.statistic
        passed = improvement >= spec.promotion_threshold
    elif spec.direction == "lower_is_better":
        improvement = baseline.statistic - candidate.statistic
        passed = improvement >= spec.promotion_threshold
    else:
        difference = abs(candidate.statistic - baseline.statistic)
        improvement = -difference
        passed = difference <= spec.tolerance
    if spec.role in {"correctness", "guardrail"} and spec.direction != "equal_to_baseline":
        passed = improvement >= -spec.tolerance
    return MetricComparison(
        metric_name=spec.name,
        baseline_statistic=baseline.statistic,
        candidate_statistic=candidate.statistic,
        improvement=improvement,
        promotion_threshold=spec.promotion_threshold,
        passed=passed,
        role=spec.role,
        baseline_interval=baseline.uncertainty_interval,
        candidate_interval=candidate.uncertainty_interval,
    )


class ExperimentEvaluator:
    def __init__(self, *, proposal_root: Path) -> None:
        self.proposal_root = Path(proposal_root)

    def _decision_kind(
        self,
        run: ExperimentRun,
        comparisons: tuple[MetricComparison, ...],
        *,
        baseline_altered: bool,
        artifact_integrity: bool,
        falsification_result: str,
    ) -> str:
        if run.status == "blocked":
            return "needs_review"
        if run.status == "partial" or baseline_altered or not artifact_integrity:
            return "needs_review"
        if run.status == "failed":
            return "revert_recommended"
        if falsification_result == "falsified":
            return "revert_recommended"
        if falsification_result == "inconclusive":
            return "needs_review"
        if not comparisons:
            return "needs_review"
        if all(item.passed for item in comparisons):
            return "keep_proposal"
        return "revert_recommended"

    def _write_proposal(
        self,
        *,
        run: ExperimentRun,
        decision_id: str,
        kind: str,
        comparisons: tuple[MetricComparison, ...],
        falsification_result: str,
        regressions: tuple[str, ...],
        uncertainty_notes: tuple[str, ...],
        research_outcome_qualified: bool,
    ) -> ArtifactRef:
        self.proposal_root.mkdir(parents=True, exist_ok=True)
        path = self.proposal_root / f"{decision_id}.json"
        payload: dict[str, Any] = {
            "schema_version": 1,
            "decision_id": decision_id,
            "kind": kind,
            "run_id": run.run_id,
            "blueprint_id": run.blueprint.blueprint_id,
            "blueprint_sha256": run.blueprint.blueprint_sha256,
            "dossier_id": run.blueprint.dossier_id,
            "hypothesis_id": run.blueprint.hypothesis_id,
            "dataset_manifest_sha256": run.blueprint.dataset.manifest_sha256,
            "baseline_artifact_sha256": run.baseline_ref.content_sha256,
            "candidate_artifact_sha256": run.candidate_ref.content_sha256,
            "execution_manifest_sha256": run.execution_manifest_sha256,
            "measurement_class": (
                "research_outcome"
                if research_outcome_qualified
                else "implementation_validation"
            ),
            "research_outcome_qualified": research_outcome_qualified,
            "falsification_rule": run.blueprint.falsification_rule,
            "falsification_result": falsification_result,
            "comparisons": [
                {
                    "metric_name": item.metric_name,
                    "baseline_statistic": item.baseline_statistic,
                    "candidate_statistic": item.candidate_statistic,
                    "improvement": item.improvement,
                    "promotion_threshold": item.promotion_threshold,
                    "passed": item.passed,
                    "role": item.role,
                    "baseline_interval": item.baseline_interval,
                    "candidate_interval": item.candidate_interval,
                }
                for item in comparisons
            ],
            "raw_observations": [
                {
                    "observation_id": item.observation_id,
                    "metric_name": item.metric_name,
                    "variant": item.variant,
                    "raw_samples": list(item.raw_samples),
                    "workload_ids": list(item.workload_ids),
                    "repeat_count": item.repeat_count,
                    "warmup_runs": item.warmup_runs,
                    "provenance_artifact_sha256": item.provenance_artifact_sha256,
                }
                for item in run.observations
            ],
            "metric_regressions": list(regressions),
            "uncertainty_notes": list(uncertainty_notes),
            "reviewer_requirements": list(run.blueprint.reviewer_requirements),
            "production_mutation_allowed": False,
            "automatic_deployment_allowed": False,
        }
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        return _artifact(path, run.run_id)

    @staticmethod
    def _decision_id(run: ExperimentRun, kind: str) -> str:
        return (
            "experiment-decision-"
            + hashlib.sha256(
                f"{run.run_id}\0{run.execution_manifest_sha256}\0{kind}".encode("utf-8")
            ).hexdigest()[:24]
        )

    def derive(self, run: ExperimentRun) -> DecisionDerivation:
        comparisons: list[MetricComparison] = []
        uncertainty_notes: list[str] = []
        baseline_altered = False
        artifact_integrity = all(
            ref.verify_local()
            for ref in (run.baseline_ref, run.candidate_ref, *run.artifacts)
        )
        if not artifact_integrity:
            uncertainty_notes.append("artifact_integrity_failed")
        for spec in run.blueprint.metrics:
            baseline = _observation(run, spec.name, "baseline")
            candidate = _observation(run, spec.name, "candidate")
            if baseline is None or candidate is None:
                uncertainty_notes.append(f"{spec.name}:missing_complete_pair")
                continue
            if abs(baseline.statistic - spec.baseline_value) > spec.tolerance:
                baseline_altered = True
                uncertainty_notes.append(f"{spec.name}:declared_baseline_mismatch")
            if (
                baseline.uncertainty_interval is None
                or candidate.uncertainty_interval is None
            ) and spec.uncertainty_method != "none":
                uncertainty_notes.append(f"{spec.name}:uncertainty_missing")
            comparisons.append(_comparison(spec, baseline, candidate))
        comparison_tuple = tuple(comparisons)
        regressions = tuple(
            item.metric_name
            for item in comparison_tuple
            if item.improvement < 0
        )
        falsification_result = evaluate_falsification_rule(
            compile_falsification_rule(
                run.blueprint.falsification_rule,
                run.blueprint.metrics,
            ),
            run,
            comparison_tuple,
        )
        kind = self._decision_kind(
            run,
            comparison_tuple,
            baseline_altered=baseline_altered,
            artifact_integrity=artifact_integrity,
            falsification_result=falsification_result,
        )
        return DecisionDerivation(
            comparisons=comparison_tuple,
            falsification_result=falsification_result,
            regressions=regressions,
            uncertainty_notes=tuple(uncertainty_notes),
            kind=kind,
            research_outcome_qualified=(
                run.research_outcome_qualified and artifact_integrity
            ),
        )

    def validate_persisted(
        self,
        run: ExperimentRun,
        decision: ExperimentDecision,
    ) -> None:
        expected = self.derive(run)
        expected_patch = (
            run.blueprint.candidate.artifact
            if run.blueprint.candidate.artifact.media_type
            in {"text/x-diff", "application/vnd.getinfo.patch"}
            else None
        )
        actual = (
            decision.decision_id,
            decision.run_id,
            decision.blueprint_id,
            decision.comparisons,
            decision.falsification_result,
            decision.metric_regressions,
            decision.uncertainty_notes,
            decision.kind,
            decision.patch_ref,
            decision.reviewer_requirements,
            decision.research_outcome_qualified,
        )
        derived = (
            self._decision_id(run, expected.kind),
            run.run_id,
            run.blueprint.blueprint_id,
            expected.comparisons,
            expected.falsification_result,
            expected.regressions,
            expected.uncertainty_notes,
            expected.kind,
            expected_patch,
            run.blueprint.reviewer_requirements,
            expected.research_outcome_qualified,
        )
        if actual != derived:
            raise ValueError("persisted experiment decision failed mechanical re-evaluation")
        if decision.proposal_ref is None or not decision.proposal_ref.verify_local():
            raise ValueError("persisted experiment decision proposal is invalid")
        try:
            proposal = json.loads(
                Path(decision.proposal_ref.location).read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError("persisted experiment decision proposal is invalid") from exc
        if (
            str(proposal.get("decision_id") or "") != decision.decision_id
            or str(proposal.get("run_id") or "") != run.run_id
            or str(proposal.get("blueprint_sha256") or "")
            != run.blueprint.blueprint_sha256
            or str(proposal.get("kind") or "") != decision.kind
            or str(proposal.get("falsification_result") or "")
            != decision.falsification_result
        ):
            raise ValueError("persisted experiment decision proposal is unbound")

    def evaluate(self, run: ExperimentRun) -> ExperimentDecision:
        derived = self.derive(run)
        decision_id = self._decision_id(run, derived.kind)
        proposal_ref = self._write_proposal(
            run=run,
            decision_id=decision_id,
            kind=derived.kind,
            comparisons=derived.comparisons,
            falsification_result=derived.falsification_result,
            regressions=derived.regressions,
            uncertainty_notes=derived.uncertainty_notes,
            research_outcome_qualified=derived.research_outcome_qualified,
        )
        return ExperimentDecision(
            decision_id=decision_id,
            run_id=run.run_id,
            blueprint_id=run.blueprint.blueprint_id,
            comparisons=derived.comparisons,
            falsification_result=derived.falsification_result,
            metric_regressions=derived.regressions,
            uncertainty_notes=derived.uncertainty_notes,
            kind=derived.kind,  # type: ignore[arg-type]
            proposal_ref=proposal_ref,
            patch_ref=(
                run.blueprint.candidate.artifact
                if run.blueprint.candidate.artifact.media_type
                in {"text/x-diff", "application/vnd.getinfo.patch"}
                else None
            ),
            reviewer_requirements=run.blueprint.reviewer_requirements,
            research_outcome_qualified=derived.research_outcome_qualified,
            production_mutation_allowed=False,
        )
