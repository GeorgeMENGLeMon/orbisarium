from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

from getinfo.experiments.compiler import ExperimentCompiler
from getinfo.experiments.evaluator import ExperimentEvaluator
from getinfo.experiments.external_compute import compile_external_compute_request
from getinfo.experiments.lifecycle_models import (
    ExperimentLifecycleRequest,
    ExperimentLifecycleResult,
)
from getinfo.experiments.models import (
    ExperimentBlueprint,
    ExperimentRun,
    ExternalComputeRequest,
)
from getinfo.experiments.persistence import ExperimentLifecycleRepository
from getinfo.experiments.runners import LocalExperimentRunner


class StrictExperimentLifecycleService:
    def __init__(
        self,
        connection,
        *,
        artifact_root: Path,
        repository_root: Path,
        maximum_local_wall_time_seconds: int = 60,
    ) -> None:
        self.repository = ExperimentLifecycleRepository(connection)
        self.artifact_root = Path(artifact_root)
        self.local_runner = LocalExperimentRunner(
            artifact_root=self.artifact_root / "runs",
            repository_root=Path(repository_root),
            maximum_local_wall_time_seconds=maximum_local_wall_time_seconds,
        )
        self.evaluator = ExperimentEvaluator(
            proposal_root=self.artifact_root / "proposals"
        )
        self._external_adapter_name = "unconfigured"
        self._external_provider = "unconfigured"
        self._data_egress_policy = "no data egress approved"

    @staticmethod
    def _run_id(blueprint: ExperimentBlueprint) -> str:
        digest = hashlib.sha256(
            (
                blueprint.blueprint_sha256
                + "\0"
                + blueprint.source_snapshot_sha256
            ).encode("utf-8")
        ).hexdigest()[:24]
        return f"strict-experiment-run-{digest}"

    def _route(
        self,
        blueprint: ExperimentBlueprint,
        run_id: str,
    ) -> ExperimentRun | ExternalComputeRequest:
        missing = self.local_runner.missing_capabilities(blueprint)
        if missing:
            return compile_external_compute_request(
                blueprint=blueprint,
                run_id=run_id,
                missing_capabilities=missing,
                artifact_root=self.artifact_root,
                adapter_name=self._external_adapter_name,
                provider=self._external_provider,
                data_egress_policy=self._data_egress_policy,
            )
        return self.local_runner.run(blueprint, run_id=run_id)

    @staticmethod
    def _validate_outcome(
        blueprint: ExperimentBlueprint,
        outcome: ExperimentRun | ExternalComputeRequest,
    ) -> None:
        if outcome.blueprint.blueprint_sha256 != blueprint.blueprint_sha256:
            raise ValueError("experiment outcome is bound to another blueprint")
        if isinstance(outcome, ExternalComputeRequest):
            return
        declared = {metric.name for metric in blueprint.metrics}
        observed = {item.metric_name for item in outcome.observations}
        undeclared = sorted(observed - declared)
        if undeclared:
            raise ValueError(
                "undeclared metric observation: " + ", ".join(undeclared)
            )
        identities = [
            (item.metric_name, item.variant) for item in outcome.observations
        ]
        if len(identities) != len(set(identities)):
            raise ValueError("duplicate metric observation identity")

    def _cleanup_unpersisted(
        self,
        *,
        run_id: str,
        outcome: ExperimentRun | ExternalComputeRequest | None,
        decision,
    ) -> None:
        run_dir = (self.artifact_root / "runs" / run_id).resolve()
        artifact_root = self.artifact_root.resolve()
        if run_dir.is_relative_to(artifact_root):
            shutil.rmtree(run_dir, ignore_errors=True)
        if isinstance(outcome, ExternalComputeRequest):
            request_dir = Path(outcome.job_bundle.location).resolve().parent
            if request_dir.is_relative_to(artifact_root):
                shutil.rmtree(request_dir, ignore_errors=True)
        if decision is not None and decision.proposal_ref is not None:
            proposal_path = Path(decision.proposal_ref.location).resolve()
            if proposal_path.is_relative_to(artifact_root):
                proposal_path.unlink(missing_ok=True)

    def execute(
        self,
        request: ExperimentLifecycleRequest,
    ) -> ExperimentLifecycleResult:
        _, snapshot_evidence_ids = self.repository.source_snapshot(request)
        blueprint = ExperimentCompiler().compile(
            **request.compiler_arguments(
                snapshot_evidence_ids=snapshot_evidence_ids
            )
        )
        run_id = self._run_id(blueprint)
        replay = self.repository.load_result(
            run_id=run_id,
            expected_blueprint_sha256=blueprint.blueprint_sha256,
        )
        if replay is not None:
            return replay
        self._external_adapter_name = request.external_adapter_name
        self._external_provider = request.external_provider
        self._data_egress_policy = request.data_egress_policy
        outcome: ExperimentRun | ExternalComputeRequest | None = None
        decision = None
        try:
            outcome = self._route(blueprint, run_id)
            self._validate_outcome(blueprint, outcome)
            decision = (
                self.evaluator.evaluate(outcome)
                if isinstance(outcome, ExperimentRun)
                else None
            )
            return self.repository.persist(
                request=request,
                blueprint=blueprint,
                outcome=outcome,
                decision=decision,
            )
        except Exception:
            self._cleanup_unpersisted(
                run_id=run_id,
                outcome=outcome,
                decision=decision,
            )
            raise


__all__ = [
    "ExperimentLifecycleRequest",
    "ExperimentLifecycleResult",
    "StrictExperimentLifecycleService",
]
