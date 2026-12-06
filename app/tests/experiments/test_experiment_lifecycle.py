from __future__ import annotations

import hashlib
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest

from getinfo.experiments import runners as runners_module
from getinfo.dossiers.models import DossierHypothesis
from getinfo.experiments import (
    ArtifactRef,
    BlueprintValidationError,
    ComputeBudget,
    DatasetInput,
    DatasetManifest,
    EnvironmentManifest,
    ExperimentCompiler,
    ExperimentEvaluator,
    ExperimentRun,
    LocalExperimentRunner,
    MetricSpec,
    VariantManifest,
    classify_legacy_experiment,
)
from getinfo.experiments.runners import _resident_memory_kb
from getinfo.intelligence.experiment_decision_loop import (
    evaluate_measured_experiment,
    run_experiment_decision_loop,
)
from getinfo.intelligence.experiment_executor import (
    execute_measured_experiment,
    run_guarded_experiments,
)
from getinfo.storage.sqlite_capsule import init_sqlite


REPOSITORY_ROOT = Path(__file__).parents[2]


def _repository_commit() -> str:
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=REPOSITORY_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    value = (proc.stdout or "").strip()
    if proc.returncode == 0 and value:
        return value
    marker = REPOSITORY_ROOT / "RELEASE_COMMIT"
    if marker.is_file():
        return marker.read_text(encoding="utf-8").strip()
    raise RuntimeError("test release has neither Git metadata nor RELEASE_COMMIT")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _artifact(path: Path, *, producer_run_id: str = "fixture-authoring") -> ArtifactRef:
    return ArtifactRef(
        content_sha256=_sha256(path),
        location=str(path),
        producer_run_id=producer_run_id,
        media_type="text/x-python" if path.suffix == ".py" else "application/json",
        size_bytes=path.stat().st_size,
    )


def _hypothesis(
    *,
    falsifier: str = "Candidate accuracy fails to exceed 0.75.",
) -> DossierHypothesis:
    return DossierHypothesis(
        id="hypothesis-verifier",
        dossier_id="dossier-formal-reasoning",
        question_id="question-verifier",
        title="Verifier improves task accuracy",
        statement="A deterministic verifier improves accuracy on the canonical workload.",
        status="active",
        confidence=0.6,
        falsification_criteria=falsifier,
        evidence_ids=("evidence-primary",),
        version=1,
        created_at="2026-07-26T00:00:00+00:00",
        updated_at="2026-07-26T00:00:00+00:00",
    )


def _write_variant(
    path: Path,
    *,
    samples: list[float] | None = None,
    workload_ids: list[str] | None = None,
    body: str | None = None,
) -> Path:
    if body is None:
        payload = {
            "accuracy": {
                "samples": samples or [0.0, 1.0, 0.0, 1.0],
                "warmup_runs": 0,
                "repeat_count": 1,
                "workload_ids": workload_ids or ["case-1", "case-2", "case-3", "case-4"],
            }
        }
        body = (
            "import json, sys\n"
            f"payload = {payload!r}\n"
            "with open(sys.argv[2], 'w', encoding='utf-8') as stream:\n"
            "    json.dump(payload, stream, sort_keys=True)\n"
        )
    path.write_text(body, encoding="utf-8")
    return path


def _blueprint_inputs(
    tmp_path: Path,
    *,
    candidate_samples: list[float] | None = None,
    candidate_workload_ids: list[str] | None = None,
    baseline_body: str | None = None,
    candidate_body: str | None = None,
    provenance_kind: str = "observed",
    privacy_class: str = "public",
    gpu_count: int = 0,
    network_allowed: bool = False,
    max_cost_usd: float = 0.0,
    wall_time_seconds: int = 10,
    memory_mb: int = 256,
    disk_mb: int = 64,
    git_commit: str | None = None,
) -> dict[str, object]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    dataset_path = tmp_path / "canonical-workload.json"
    dataset_path.write_text(
        json.dumps(
            {
                "cases": [
                    {"id": "case-1", "label": 1},
                    {"id": "case-2", "label": 0},
                    {"id": "case-3", "label": 1},
                    {"id": "case-4", "label": 0},
                ]
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    lock_path = tmp_path / "requirements.lock"
    lock_path.write_text("python==3.12\n", encoding="utf-8")
    baseline_path = _write_variant(tmp_path / "baseline.py", body=baseline_body)
    candidate_path = _write_variant(
        tmp_path / "candidate.py",
        samples=candidate_samples or [1.0, 1.0, 1.0, 1.0],
        workload_ids=candidate_workload_ids,
        body=candidate_body,
    )
    dataset = DatasetManifest(
        manifest_id="dataset-canonical-v1",
        name="Canonical verifier workload",
        inputs=(
            DatasetInput(
                logical_name="canonical-workload.json",
                artifact=_artifact(dataset_path),
            ),
        ),
        license_id="CC0-1.0",
        privacy_class=privacy_class,
        split_definition="all four frozen cases",
        sampling_method="complete enumeration",
        generation_provenance="Human-authored labels frozen before the candidate was selected.",
        provenance_kind=provenance_kind,
        workload_ids=("case-1", "case-2", "case-3", "case-4"),
    )
    environment = EnvironmentManifest(
        manifest_id="environment-python-v1",
        git_commit=git_commit or _repository_commit(),
        dependency_lock=_artifact(lock_path),
        runtime="python3",
        platform="test-local-cpu",
        environment_variables=(("PYTHONHASHSEED", "0"),),
    )
    command = ("python", "{source}", "{dataset_dir}/canonical-workload.json", "{metrics_path}")
    baseline = VariantManifest(
        variant_id="baseline-v1",
        artifact=_artifact(baseline_path),
        command=command,
        dataset_manifest_sha256=dataset.manifest_sha256,
        environment_manifest_sha256=environment.manifest_sha256,
    )
    candidate = VariantManifest(
        variant_id="candidate-v1",
        artifact=_artifact(candidate_path),
        command=command,
        dataset_manifest_sha256=dataset.manifest_sha256,
        environment_manifest_sha256=environment.manifest_sha256,
    )
    metric = MetricSpec(
        name="accuracy",
        direction="higher_is_better",
        unit="proportion",
        aggregation="mean",
        baseline_value=0.5,
        tolerance=0.0,
        minimum_samples=4,
        uncertainty_method="normal_95",
        confidence_level=0.95,
        promotion_threshold=0.25,
        role="promotion",
    )
    budget = ComputeBudget(
        cpu_cores=1,
        gpu_count=gpu_count,
        memory_mb=memory_mb,
        disk_mb=disk_mb,
        wall_time_seconds=wall_time_seconds,
        max_processes=4,
        network_allowed=network_allowed,
        max_cost_usd=max_cost_usd,
    )
    return {
        "hypothesis": _hypothesis(),
        "source_snapshot_id": "snapshot-unit-verifier-v1",
        "source_snapshot_sha256": "a" * 64,
        "snapshot_evidence_ids": ("evidence-primary",),
        "tier": "smoke_test",
        "dataset": dataset,
        "baseline": baseline,
        "candidate": candidate,
        "environment": environment,
        "metrics": (metric,),
        "budget": budget,
        "validation_command": ("getinfo-validate-metrics-v1",),
        "safety_approval_class": "local_bounded",
    }


def _compile(tmp_path: Path, **overrides: object):
    inputs = _blueprint_inputs(tmp_path)
    inputs.update(overrides)
    return ExperimentCompiler().compile(**inputs)


def test_hypothesis_compiles_runs_and_records_measured_decision(tmp_path: Path) -> None:
    blueprint = _compile(tmp_path / "inputs")
    runner = LocalExperimentRunner(
        artifact_root=tmp_path / "runs",
        repository_root=REPOSITORY_ROOT,
    )

    outcome = execute_measured_experiment(blueprint, runner=runner, run_id="experiment-real-1")
    assert isinstance(outcome, ExperimentRun)
    decision = evaluate_measured_experiment(
        outcome,
        evaluator=ExperimentEvaluator(proposal_root=tmp_path / "proposals"),
    )

    assert outcome.status == "measured"
    assert outcome.blueprint.dossier_id == "dossier-formal-reasoning"
    assert outcome.blueprint.hypothesis_id == "hypothesis-verifier"
    assert outcome.baseline_ref.content_sha256
    assert outcome.candidate_ref.content_sha256
    assert {item.variant for item in outcome.observations} == {"baseline", "candidate"}
    candidate = next(item for item in outcome.observations if item.variant == "candidate")
    assert candidate.raw_samples == (1.0, 1.0, 1.0, 1.0)
    assert candidate.repeat_count == 1
    assert candidate.uncertainty_interval is not None
    assert candidate.hardware_context
    assert candidate.software_context
    assert candidate.provenance_artifact_sha256 == outcome.candidate_ref.content_sha256
    assert all(ref.content_sha256 for ref in outcome.artifacts)
    assert decision.kind == "keep_proposal"
    assert decision.research_outcome_qualified is True
    assert decision.production_mutation_allowed is False
    assert decision.proposal_ref is not None
    assert Path(decision.proposal_ref.location).is_file()
    assert _sha256(Path(decision.proposal_ref.location)) == decision.proposal_ref.content_sha256


def test_declared_falsification_rule_overrides_generic_promotion_threshold(
    tmp_path: Path,
) -> None:
    inputs = _blueprint_inputs(tmp_path / "inputs")
    inputs["hypothesis"] = _hypothesis(
        falsifier="Falsified when improvement is below 0.75."
    )
    blueprint = ExperimentCompiler().compile(**inputs)
    run = LocalExperimentRunner(
        artifact_root=tmp_path / "runs",
        repository_root=REPOSITORY_ROOT,
    ).run(blueprint, run_id="experiment-falsification-rule")

    decision = ExperimentEvaluator(
        proposal_root=tmp_path / "proposals"
    ).evaluate(run)

    assert decision.comparisons[0].improvement == 0.5
    assert decision.comparisons[0].passed is True
    assert decision.falsification_result == "falsified"
    assert decision.kind == "revert_recommended"


def test_unexecutable_falsification_rule_cannot_compile(
    tmp_path: Path,
) -> None:
    inputs = _blueprint_inputs(tmp_path / "inputs")
    inputs["hypothesis"] = _hypothesis(
        falsifier="A reviewer will decide whether the result is interesting."
    )

    with pytest.raises(BlueprintValidationError) as exc_info:
        ExperimentCompiler().compile(**inputs)

    assert "falsification_rule_not_executable" in exc_info.value.blockers


@pytest.mark.parametrize(
    ("field", "value", "blocker"),
    [
        ("dataset", None, "dataset_manifest_required"),
        ("baseline", None, "baseline_manifest_required"),
        ("candidate", None, "candidate_manifest_required"),
        ("metrics", (), "metric_spec_required"),
        ("validation_command", (), "deterministic_validation_command_required"),
    ],
)
def test_blueprint_missing_required_gate_is_blocked(
    tmp_path: Path,
    field: str,
    value: object,
    blocker: str,
) -> None:
    inputs = _blueprint_inputs(tmp_path / field)
    inputs[field] = value

    with pytest.raises(BlueprintValidationError) as exc_info:
        ExperimentCompiler().compile(**inputs)

    assert blocker in exc_info.value.blockers


def test_blueprint_without_falsifier_is_blocked(tmp_path: Path) -> None:
    inputs = _blueprint_inputs(tmp_path)
    inputs["hypothesis"] = _hypothesis(falsifier="")

    with pytest.raises(BlueprintValidationError) as exc_info:
        ExperimentCompiler().compile(**inputs)

    assert "falsification_rule_required" in exc_info.value.blockers


def test_baseline_candidate_dataset_or_environment_mismatch_is_rejected(tmp_path: Path) -> None:
    inputs = _blueprint_inputs(tmp_path)
    candidate = inputs["candidate"]
    assert isinstance(candidate, VariantManifest)
    inputs["candidate"] = replace(candidate, dataset_manifest_sha256="f" * 64)

    with pytest.raises(BlueprintValidationError) as exc_info:
        ExperimentCompiler().compile(**inputs)

    assert "candidate_dataset_manifest_mismatch" in exc_info.value.blockers


def test_partial_workload_cannot_yield_keep_proposal(tmp_path: Path) -> None:
    inputs = _blueprint_inputs(
        tmp_path / "inputs",
        candidate_samples=[1.0, 1.0, 1.0],
        candidate_workload_ids=["case-1", "case-2", "case-3"],
    )
    blueprint = ExperimentCompiler().compile(**inputs)
    run = LocalExperimentRunner(
        artifact_root=tmp_path / "runs",
        repository_root=Path(__file__).parents[2],
    ).run(blueprint, run_id="partial-run")
    decision = ExperimentEvaluator(proposal_root=tmp_path / "proposals").evaluate(run)

    assert run.status == "partial"
    assert run.failure is not None
    assert run.failure.kind == "partial_workload"
    assert decision.kind == "needs_review"
    assert decision.research_outcome_qualified is False


def test_altered_dataset_between_conditions_is_a_truthful_failure(tmp_path: Path) -> None:
    body = (
        "import json, os, sys\n"
        "os.chmod(sys.argv[1], 0o644)\n"
        "open(sys.argv[1], 'w', encoding='utf-8').write('{}')\n"
        "payload = {'accuracy': {'samples': [0, 1, 0, 1], 'warmup_runs': 0, "
        "'repeat_count': 1, 'workload_ids': "
        "['case-1', 'case-2', 'case-3', 'case-4']}}\n"
        "json.dump(payload, open(sys.argv[2], 'w', encoding='utf-8'), sort_keys=True)\n"
    )
    run = LocalExperimentRunner(
        artifact_root=tmp_path / "runs",
        repository_root=Path(__file__).parents[2],
    ).run(
        ExperimentCompiler().compile(
            **_blueprint_inputs(tmp_path / "inputs", baseline_body=body)
        ),
        run_id="altered-dataset",
    )

    assert run.status == "failed"
    assert run.failure is not None
    assert run.failure.kind == "sandbox_violation"
    assert run.candidate_exit_status == -1


@pytest.mark.parametrize(
    ("case", "body", "wall_time", "expected_kind"),
    [
        (
            "nonzero",
            "raise SystemExit(7)\n",
            5,
            "nonzero_exit",
        ),
        (
            "missing_metric",
            (
                "import json, sys\n"
                "json.dump({'other': {'samples': [1, 1, 1, 1], 'workload_ids': "
                "['case-1', 'case-2', 'case-3', 'case-4']}}, "
                "open(sys.argv[2], 'w', encoding='utf-8'))\n"
            ),
            5,
            "missing_metric",
        ),
        (
            "timeout",
            "import time\ntime.sleep(5)\n",
            1,
            "timeout",
        ),
        (
            "missing_dependency",
            "import package_that_does_not_exist_for_task_13\n",
            5,
            "missing_dependency",
        ),
    ],
)
def test_runner_records_truthful_failures(
    tmp_path: Path,
    case: str,
    body: str,
    wall_time: int,
    expected_kind: str,
) -> None:
    inputs = _blueprint_inputs(
        tmp_path / case,
        candidate_body=body,
        wall_time_seconds=wall_time,
    )
    run = LocalExperimentRunner(
        artifact_root=tmp_path / "runs",
        repository_root=Path(__file__).parents[2],
    ).run(ExperimentCompiler().compile(**inputs), run_id=f"failure-{case}")

    assert run.status == "failed"
    assert run.failure is not None
    assert run.failure.kind == expected_kind
    assert run.candidate_exit_status is not None
    assert run.measurement_complete is False


def test_runner_classifies_memory_exhaustion_as_oom(tmp_path: Path) -> None:
    body = (
        "chunks = []\n"
        "while True:\n"
        "    chunks.append(bytearray(16 * 1024 * 1024))\n"
    )
    inputs = _blueprint_inputs(
        tmp_path / "oom",
        candidate_body=body,
        memory_mb=192,
        wall_time_seconds=8,
    )
    run = LocalExperimentRunner(
        artifact_root=tmp_path / "runs",
        repository_root=Path(__file__).parents[2],
    ).run(ExperimentCompiler().compile(**inputs), run_id="failure-oom")

    assert run.status == "failed"
    assert run.failure is not None
    assert run.failure.kind == "oom"


def test_resident_memory_probe_tolerates_ps_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], timeout=1)

    monkeypatch.setattr("getinfo.experiments.runners.subprocess.run", timeout)

    assert _resident_memory_kb(999_999_999) == 0


def test_process_tree_memory_probe_includes_descendant_rss() -> None:
    process = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import subprocess, sys, time\n"
                "subprocess.Popen([sys.executable, '-c', "
                "'import time; payload = bytearray(64 * 1024 * 1024); "
                "time.sleep(10)'])\n"
                "time.sleep(10)\n"
            ),
        ],
        start_new_session=True,
    )
    try:
        parent_rss = 0
        tree_rss = 0
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            parent_rss = _resident_memory_kb(process.pid)
            tree_rss = runners_module._resident_process_tree_memory_kb(process.pid)
            if tree_rss >= parent_rss + 32 * 1024:
                break
            time.sleep(0.05)
        assert tree_rss >= parent_rss + 32 * 1024
    finally:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=5)


def test_runner_stops_aggregate_disk_growth_while_the_variant_is_running(
    tmp_path: Path,
) -> None:
    writer = (
        "import time\n"
        "from pathlib import Path\n"
        "chunk = b'x' * (256 * 1024)\n"
        "for index in range(128):\n"
        "    Path(f'chunk-{index:03d}.bin').write_bytes(chunk)\n"
        "    time.sleep(0.005)\n"
    )
    blueprint = ExperimentCompiler().compile(
        **_blueprint_inputs(
            tmp_path / "inputs",
            baseline_body=writer,
            disk_mb=1,
        )
    )
    run_root = tmp_path / "runs"

    run = LocalExperimentRunner(
        artifact_root=run_root,
        repository_root=REPOSITORY_ROOT,
    ).run(blueprint, run_id="aggregate-disk-limit")

    written_bytes = sum(
        path.stat().st_size
        for path in (run_root / "aggregate-disk-limit").rglob("*")
        if path.is_file()
    )
    assert run.status == "failed"
    assert run.failure is not None
    assert run.failure.kind == "disk_limit"
    assert written_bytes < 8 * 1024 * 1024


def test_default_local_sandbox_drops_secrets_and_records_network_isolation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-this-must-not-enter-the-runner")
    body = (
        "import json, os, sys\n"
        "secret_absent = int('OPENAI_API_KEY' not in os.environ)\n"
        "payload = {\n"
        "    'accuracy': {\n"
        "        'samples': [float(secret_absent)] * 4,\n"
        "        'warmup_runs': 0,\n"
        "        'repeat_count': 1,\n"
        "        'workload_ids': ['case-1', 'case-2', 'case-3', 'case-4'],\n"
        "    }\n"
        "}\n"
        "json.dump(payload, open(sys.argv[2], 'w', encoding='utf-8'), sort_keys=True)\n"
    )
    inputs = _blueprint_inputs(tmp_path / "isolation", candidate_body=body)
    run = LocalExperimentRunner(
        artifact_root=tmp_path / "runs",
        repository_root=Path(__file__).parents[2],
    ).run(ExperimentCompiler().compile(**inputs), run_id="isolation-run")

    candidate = next(item for item in run.observations if item.variant == "candidate")
    assert candidate.raw_samples == (1.0, 1.0, 1.0, 1.0)
    assert run.runner_receipt.network_disabled is True
    assert run.runner_receipt.inherited_secret_names == ()


def test_synthetic_dataset_can_only_produce_implementation_validation(tmp_path: Path) -> None:
    inputs = _blueprint_inputs(tmp_path / "synthetic", provenance_kind="generated_perturbation")
    run = LocalExperimentRunner(
        artifact_root=tmp_path / "runs",
        repository_root=Path(__file__).parents[2],
    ).run(ExperimentCompiler().compile(**inputs), run_id="synthetic-run")
    decision = ExperimentEvaluator(proposal_root=tmp_path / "proposals").evaluate(run)

    assert run.measurement_class == "implementation_validation"
    assert run.legacy_classification == "synthetic"
    assert decision.kind == "keep_proposal"
    assert decision.research_outcome_qualified is False


def test_post_run_artifact_tampering_forces_review(tmp_path: Path) -> None:
    run = LocalExperimentRunner(
        artifact_root=tmp_path / "runs",
        repository_root=Path(__file__).parents[2],
    ).run(_compile(tmp_path / "inputs"), run_id="tamper-run")
    candidate_metrics = next(
        ref
        for ref in run.artifacts
        if "/candidate/" in ref.location and ref.media_type == "application/json"
    )
    Path(candidate_metrics.location).write_text('{"accuracy": {"samples": [0]}}', encoding="utf-8")

    decision = ExperimentEvaluator(proposal_root=tmp_path / "proposals").evaluate(run)

    assert decision.kind == "needs_review"
    assert decision.research_outcome_qualified is False
    assert "artifact_integrity_failed" in decision.uncertainty_notes
    assert decision.proposal_ref is not None
    proposal = json.loads(Path(decision.proposal_ref.location).read_text(encoding="utf-8"))
    assert proposal["research_outcome_qualified"] is False
    assert proposal["measurement_class"] == "implementation_validation"


def test_completed_run_is_reused_without_a_second_physical_execution(tmp_path: Path) -> None:
    blueprint = _compile(tmp_path / "inputs")
    first_runner = LocalExperimentRunner(
        artifact_root=tmp_path / "runs",
        repository_root=Path(__file__).parents[2],
    )
    first = first_runner.run(blueprint, run_id="idempotent-run")
    second = LocalExperimentRunner(
        artifact_root=tmp_path / "runs",
        repository_root=Path(__file__).parents[2],
    ).run(blueprint, run_id="idempotent-run")

    assert second == first
    assert second.runner_receipt.physical_execution_id == first.runner_receipt.physical_execution_id
    assert second.started_at == first.started_at
    assert list((tmp_path / "runs" / "idempotent-run").glob("attempt-*")) == [
        tmp_path / "runs" / "idempotent-run" / "attempt-1"
    ]


def test_release_commit_marker_prevents_fallback_from_claiming_an_unverified_commit(
    tmp_path: Path,
) -> None:
    release_root = tmp_path / "release"
    release_root.mkdir()
    actual_commit = _repository_commit()
    (release_root / "RELEASE_COMMIT").write_text(actual_commit + "\n", encoding="utf-8")
    inputs = _blueprint_inputs(tmp_path / "inputs", git_commit="f" * 40)
    run = LocalExperimentRunner(
        artifact_root=tmp_path / "runs",
        repository_root=release_root,
    ).run(
        ExperimentCompiler().compile(**inputs),
        run_id="release-marker-mismatch",
    )

    assert run.runner_receipt.git_commit == actual_commit
    assert run.research_outcome_qualified is False


def test_legacy_classification_never_trusts_self_declared_measurement() -> None:
    assert classify_legacy_experiment({"status": "planned"}) == "planned_only"
    assert classify_legacy_experiment({"dataset_provenance_kind": "fixture"}) == "fixture"
    assert (
        classify_legacy_experiment(
            {
                "status": "passed",
                "measurement_class": "research_outcome",
                "benchmark_generated_from_live_evidence": True,
            }
        )
        == "synthetic"
    )
    assert (
        classify_legacy_experiment(
            {
                "status": "passed",
                "measurement_class": "research_outcome",
                "raw_samples": [1.0],
            }
        )
        == "unverifiable"
    )


def test_generated_perturbation_benchmark_cannot_become_golden_measured_result(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "legacy.sqlite"
    init_sqlite(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            INSERT INTO research_topics
              (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic-generated', 'Generated benchmark', 'active', 'p0', '{}', 'now', 'now')
            """
        )
        plan = {
            "title": "Controlled provenance perturbations",
            "dataset": "Generated intact/corrupted pairs",
            "evaluation_metric": "balanced_accuracy",
            "falsification_criteria": "Candidate delta is below 0.2.",
            "evidence_ids": ["evidence-primary"],
            "execution": {
                "mode": "python_script_smoke_test",
                "measurement_class": "research_outcome",
                "benchmark_generated_from_live_evidence": True,
                "metric_name": "balanced_accuracy",
                "entrypoint": "run_experiment.py",
                "files": [
                    {
                        "path": "run_experiment.py",
                        "content": (
                            "import json\n"
                            "json.dump({'baseline_score': 0.5, 'candidate_score': 1.0, "
                            "'delta': 0.5}, open('metrics.json', 'w', encoding='utf-8'))\n"
                        ),
                    }
                ],
                "expected_metrics_file": "metrics.json",
                "pass_condition": {"metric": "delta", "op": ">=", "value": 0.2},
            },
        }
        conn.execute(
            """
            INSERT INTO experiment_runs
              (id, run_id, analysis_artifact_id, topic_id, status, experiment_type,
               title, plan_json, started_at, finished_at, raw_json)
            VALUES ('legacy-generated', 'golden-run', NULL, 'topic-generated', 'planned',
                    'controlled_benchmark', 'Generated benchmark', ?, 'now', NULL, '{}')
            """,
            (json.dumps(plan, sort_keys=True),),
        )
        conn.execute(
            """
            INSERT INTO result_evaluations
              (id, experiment_run_id, status, metric_json, finding, raw_json, created_at)
            VALUES ('eval-generated', 'legacy-generated', 'ready', '{}', 'ready', '{}', 'now')
            """
        )
        conn.commit()

        executor_result = run_guarded_experiments(
            conn,
            run_id="golden-run",
            artifact_dir=tmp_path / "legacy-artifacts",
        )
        decision_result = run_experiment_decision_loop(
            conn,
            run_id="golden-run",
            artifact_dir=tmp_path / "legacy-artifacts",
        )
        status = conn.execute(
            "SELECT status FROM experiment_runs WHERE id='legacy-generated'"
        ).fetchone()[0]
        decision = conn.execute(
            "SELECT decision_type FROM experiment_decisions "
            "WHERE experiment_run_id='legacy-generated'"
        ).fetchone()

    assert status == "planned"
    assert decision is None
    assert executor_result["legacy_classifications"]["synthetic"] == 1
    assert decision_result["legacy_classifications"]["synthetic"] == 1
