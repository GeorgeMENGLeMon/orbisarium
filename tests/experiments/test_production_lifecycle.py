from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from threading import Barrier
from typing import Any, Iterator

import pytest

from getinfo.dossiers.golden_benchmark import _merge_verified_component_receipts
from getinfo.dossiers.golden_runtime import _materialize_experiment_receipts
from getinfo.dossiers.models import DossierHypothesis
from getinfo.dossiers.service import DossierService
from getinfo.dossiers.sqlite_repository import SQLiteDossierRepository
from getinfo.experiments import (
    ArtifactRef,
    BlueprintValidationError,
    ComputeBudget,
    DatasetInput,
    DatasetManifest,
    EnvironmentManifest,
    ExperimentCompiler,
    ExternalComputeRequest,
    MetricSpec,
    VariantManifest,
)
from getinfo.experiments.lifecycle import (
    ExperimentLifecycleRequest,
    StrictExperimentLifecycleService,
)
from getinfo.experiments.persistence import ExperimentLifecycleRepository
from getinfo.experiments.production import (
    run_strict_experiment_lifecycles,
    stage_experiment_lifecycle_request,
)
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now


ROOT = Path(__file__).resolve().parents[2]


def test_production_lifecycle_treats_explicit_empty_topic_scope_as_blocked(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "runtime.sqlite")
    with sqlite3.connect(db_path) as conn:
        result = run_strict_experiment_lifecycles(
            conn,
            run_id="empty_scope_run",
            artifact_dir=tmp_path / "artifacts",
            repository_root=ROOT,
            topic_ids=(),
        )

    assert result["status"] == "blocked"
    assert result["lifecycle_count"] == 0
    assert result["selected_topic_ids"] == []
    assert result["blockers"] == [
        {"blueprint_id": None, "reason": "empty_topic_scope"}
    ]


class _PostgresCompatCursor:
    def __init__(self, connection: _PostgresCompatConnection) -> None:
        self.connection = connection
        self.cursor: sqlite3.Cursor | None = None

    @property
    def description(self):
        return self.cursor.description if self.cursor is not None else None

    def __enter__(self) -> _PostgresCompatCursor:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def execute(
        self,
        statement: str,
        params: tuple[object, ...] = (),
    ) -> _PostgresCompatCursor:
        if "pg_advisory_xact_lock" in statement:
            statement = "SELECT 1"
            params = ()
        translated = statement.replace("%s", "?").replace(" FOR UPDATE", "")
        self.cursor = self.connection.sqlite.execute(translated, params)
        return self

    def fetchone(self):
        return self.cursor.fetchone() if self.cursor is not None else None

    def fetchall(self):
        return self.cursor.fetchall() if self.cursor is not None else []

    def close(self) -> None:
        if self.cursor is not None:
            self.cursor.close()


class _PostgresCompatConnection:
    """Exercise the psycopg-style boundary against a real SQLite schema."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.sqlite = connection

    def cursor(self) -> _PostgresCompatCursor:
        return _PostgresCompatCursor(self)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        started = not self.sqlite.in_transaction
        if started:
            self.sqlite.execute("BEGIN IMMEDIATE")
        try:
            yield
            if started:
                self.sqlite.commit()
        except Exception:
            if started and self.sqlite.in_transaction:
                self.sqlite.rollback()
            raise


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _repository_commit() -> str:
    process = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    value = process.stdout.strip()
    if process.returncode == 0 and value:
        return value
    raise RuntimeError("production lifecycle test requires an immutable git commit")


def _artifact(path: Path, *, media_type: str) -> ArtifactRef:
    return ArtifactRef(
        content_sha256=_sha256(path),
        location=str(path),
        producer_run_id="task-13-production-test",
        media_type=media_type,
        size_bytes=path.stat().st_size,
    )


def _database(tmp_path: Path) -> sqlite3.Connection:
    path = tmp_path / "runtime.sqlite"
    init_sqlite(path)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection


def _seed_snapshot(
    connection: sqlite3.Connection,
) -> tuple[DossierHypothesis, object]:
    repository = SQLiteDossierRepository(connection)
    service = DossierService(repository)
    dossier = service.create(
        slug="task-13-production",
        title="Production experiment lifecycle",
        thesis="A snapshot-bound verifier can reduce false completion.",
        primary_topic_id="topic-task-13",
    )
    service.attach_evidence(
        dossier.id,
        evidence_id="evidence-task-13",
        evidence_type="document_chunk",
        ref_type="source_document",
        ref_id="document-task-13",
        relation_type="supports",
        claim_type="fact",
        confidence=0.9,
        privacy_scope="public",
    )
    now = utc_now()
    hypothesis = DossierHypothesis(
        id="hypothesis-task-13",
        dossier_id=dossier.id,
        question_id=None,
        title="Verifier lifecycle hypothesis",
        statement="The candidate verifier improves a frozen observed workload.",
        status="active",
        confidence=0.6,
        falsification_criteria="Candidate accuracy improvement is below 0.25.",
        evidence_ids=("evidence-task-13",),
        version=1,
        created_at=now,
        updated_at=now,
    )
    repository.add_hypothesis(hypothesis)
    snapshot = service.snapshot(dossier.id)
    return hypothesis, snapshot


def _write_program(path: Path, samples: tuple[float, ...]) -> Path:
    path.write_text(
        "import json, sys\n"
        f"samples = {samples!r}\n"
        "json.dump({'accuracy': {'samples': samples, 'warmup_runs': 0, "
        "'repeat_count': 1, 'workload_ids': ['case-1', 'case-2', 'case-3', "
        "'case-4']}}, open(sys.argv[2], 'w', encoding='utf-8'), sort_keys=True)\n",
        encoding="utf-8",
    )
    return path


def _request(
    tmp_path: Path,
    hypothesis: DossierHypothesis,
    snapshot: object,
    *,
    candidate_samples: tuple[float, ...] = (1.0, 1.0, 1.0, 1.0),
    gpu_count: int = 0,
    external_adapter_name: str = "unconfigured",
    external_provider: str = "unconfigured",
) -> ExperimentLifecycleRequest:
    input_dir = tmp_path / (
        "inputs-" + hashlib.sha256(repr(candidate_samples).encode("utf-8")).hexdigest()[:8]
    )
    input_dir.mkdir(parents=True, exist_ok=True)
    dataset_path = input_dir / "dataset.json"
    dataset_path.write_text(
        json.dumps({"cases": [{"id": f"case-{index}"} for index in range(1, 5)]}),
        encoding="utf-8",
    )
    lock_path = input_dir / "requirements.lock"
    lock_path.write_text("python==3.12\n", encoding="utf-8")
    baseline_path = _write_program(input_dir / "baseline.py", (0.0, 1.0, 0.0, 1.0))
    candidate_path = _write_program(input_dir / "candidate.py", candidate_samples)
    dataset = DatasetManifest(
        manifest_id="dataset-task-13",
        name="Observed frozen verifier workload",
        inputs=(
            DatasetInput(
                logical_name="dataset.json",
                artifact=_artifact(dataset_path, media_type="application/json"),
            ),
        ),
        license_id="private-research-authorized",
        privacy_class="public",
        split_definition="all four frozen cases",
        sampling_method="complete enumeration",
        generation_provenance="Observed cases frozen before candidate selection.",
        provenance_kind="observed",
        workload_ids=("case-1", "case-2", "case-3", "case-4"),
    )
    environment = EnvironmentManifest(
        manifest_id="environment-task-13",
        git_commit=_repository_commit(),
        dependency_lock=_artifact(lock_path, media_type="text/plain"),
        runtime="python3",
        platform="portable-local-cpu",
        environment_variables=(("PYTHONHASHSEED", "0"),),
    )
    command = ("python", "{source}", "{dataset_dir}/dataset.json", "{metrics_path}")
    baseline = VariantManifest(
        variant_id="baseline-task-13",
        artifact=_artifact(baseline_path, media_type="text/x-python"),
        command=command,
        dataset_manifest_sha256=dataset.manifest_sha256,
        environment_manifest_sha256=environment.manifest_sha256,
    )
    candidate = VariantManifest(
        variant_id="candidate-task-13",
        artifact=_artifact(candidate_path, media_type="text/x-python"),
        command=command,
        dataset_manifest_sha256=dataset.manifest_sha256,
        environment_manifest_sha256=environment.manifest_sha256,
    )
    return ExperimentLifecycleRequest(
        contract_run_id="contract-task-13",
        topic_id="topic-task-13",
        source_snapshot_id=str(getattr(snapshot, "id")),
        source_snapshot_sha256=str(getattr(snapshot, "content_sha256")),
        hypothesis=hypothesis,
        tier="smoke_test",
        dataset=dataset,
        baseline=baseline,
        candidate=candidate,
        environment=environment,
        metrics=(
            MetricSpec(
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
            ),
        ),
        budget=ComputeBudget(
            cpu_cores=1,
            gpu_count=gpu_count,
            memory_mb=256,
            disk_mb=64,
            wall_time_seconds=10,
            max_processes=4,
            network_allowed=False,
            max_cost_usd=0.0,
        ),
        validation_command=("getinfo-validate-metrics-v1",),
        safety_approval_class="local_bounded",
        external_adapter_name=external_adapter_name,
        external_provider=external_provider,
    )


def _counts(connection: sqlite3.Connection) -> dict[str, int]:
    return {
        table: int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        for table in (
            "experiment_blueprints",
            "experiment_runs",
            "result_evaluations",
            "experiment_decisions",
            "dossier_events",
            "dossier_snapshots",
        )
    }


def test_compiler_rejects_missing_snapshot_and_out_of_snapshot_evidence(
    tmp_path: Path,
) -> None:
    connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(connection)
    request = _request(tmp_path, hypothesis, snapshot)
    arguments = request.compiler_arguments()

    with pytest.raises(BlueprintValidationError) as missing:
        ExperimentCompiler().compile(
            **{**arguments, "source_snapshot_id": "", "source_snapshot_sha256": ""}
        )
    assert "canonical_snapshot_binding_required" in missing.value.blockers

    with pytest.raises(BlueprintValidationError) as unbound:
        ExperimentCompiler().compile(
            **{
                **arguments,
                "snapshot_evidence_ids": ("another-evidence",),
            }
        )
    assert "hypothesis_evidence_outside_snapshot" in unbound.value.blockers


def test_strict_lifecycle_persists_and_replays_one_complete_atomic_result(
    tmp_path: Path,
) -> None:
    connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(connection)
    request = _request(tmp_path, hypothesis, snapshot)
    service = StrictExperimentLifecycleService(
        connection,
        artifact_root=tmp_path / "artifacts",
        repository_root=ROOT,
    )

    first = service.execute(request)
    after_first = _counts(connection)
    replay = service.execute(request)

    assert first.replayed is False
    assert replay.replayed is True
    assert replay.blueprint.blueprint_id == first.blueprint.blueprint_id
    assert replay.outcome.run_id == first.outcome.run_id
    assert replay.decision == first.decision
    assert _counts(connection) == after_first
    assert first.decision is not None
    assert first.decision.kind == "keep_proposal"
    assert first.decision.research_outcome_qualified is True

    output = connection.execute(
        "SELECT snapshot_json, content_sha256 FROM dossier_snapshots WHERE id=?",
        (first.output_snapshot_id,),
    ).fetchone()
    payload = json.loads(str(output["snapshot_json"]))
    experiment = payload["experiments"]
    assert experiment["blueprints"][0]["blueprint_id"] == first.blueprint.blueprint_id
    assert experiment["blueprints"][0]["source_snapshot_id"] == getattr(snapshot, "id")
    assert experiment["runs"][0]["run_id"] == first.outcome.run_id
    assert {
        item["metric_name"] for item in experiment["metric_observations"]
    } == {"accuracy"}
    assert experiment["decisions"][0]["decision_id"] == first.decision.decision_id
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    assert hashlib.sha256(canonical.encode("utf-8")).hexdigest() == output["content_sha256"]


def test_changed_candidate_identity_cannot_reuse_prior_result(tmp_path: Path) -> None:
    connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(connection)
    service = StrictExperimentLifecycleService(
        connection,
        artifact_root=tmp_path / "artifacts",
        repository_root=ROOT,
    )

    first = service.execute(_request(tmp_path, hypothesis, snapshot))
    second = service.execute(
        _request(
            tmp_path,
            hypothesis,
            snapshot,
            candidate_samples=(0.0, 0.0, 0.0, 0.0),
        )
    )

    assert first.blueprint.blueprint_id != second.blueprint.blueprint_id
    assert first.outcome.run_id != second.outcome.run_id
    assert second.replayed is False
    assert second.decision is not None
    assert second.decision.kind == "revert_recommended"
    assert connection.execute("SELECT COUNT(*) FROM experiment_runs").fetchone()[0] == 2


def test_blueprint_identity_binds_executable_variants_budget_and_distinct_artifacts(
    tmp_path: Path,
) -> None:
    connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(connection)
    request = _request(tmp_path, hypothesis, snapshot)
    compiler = ExperimentCompiler()
    original = compiler.compile(**request.compiler_arguments())

    command = ("python3", "{source}", "{dataset_dir}/dataset.json", "{metrics_path}")
    changed_command = compiler.compile(
        **replace(
            request,
            baseline=replace(request.baseline, command=command),
            candidate=replace(request.candidate, command=command),
        ).compiler_arguments()
    )
    changed_variant = compiler.compile(
        **replace(
            request,
            baseline=replace(request.baseline, variant_id="baseline-release-v2"),
            candidate=replace(request.candidate, variant_id="candidate-release-v2"),
        ).compiler_arguments()
    )
    changed_metrics_path = compiler.compile(
        **replace(
            request,
            baseline=replace(request.baseline, metrics_filename="baseline-metrics.json"),
            candidate=replace(request.candidate, metrics_filename="candidate-metrics.json"),
        ).compiler_arguments()
    )
    changed_budget = compiler.compile(
        **replace(
            request,
            budget=replace(request.budget, memory_mb=request.budget.memory_mb + 64),
        ).compiler_arguments()
    )

    assert len(
        {
            original.blueprint_id,
            changed_command.blueprint_id,
            changed_variant.blueprint_id,
            changed_metrics_path.blueprint_id,
            changed_budget.blueprint_id,
        }
    ) == 5
    assert len(
        {
            original.blueprint_sha256,
            changed_command.blueprint_sha256,
            changed_variant.blueprint_sha256,
            changed_metrics_path.blueprint_sha256,
            changed_budget.blueprint_sha256,
        }
    ) == 5

    with pytest.raises(BlueprintValidationError) as collision:
        compiler.compile(
            **replace(
                request,
                candidate=replace(
                    request.candidate,
                    artifact=request.baseline.artifact,
                ),
            ).compiler_arguments()
        )
    assert "baseline_candidate_artifact_collision" in collision.value.blockers


def test_changed_baseline_dataset_environment_or_snapshot_invalidates_reuse(
    tmp_path: Path,
) -> None:
    connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(connection)
    service = StrictExperimentLifecycleService(
        connection,
        artifact_root=tmp_path / "artifacts",
        repository_root=ROOT,
    )
    base_request = _request(tmp_path, hypothesis, snapshot)
    first = service.execute(base_request)

    alternate_baseline_path = _write_program(
        tmp_path / "alternate-baseline.py",
        (0.0, 0.0, 0.0, 1.0),
    )
    baseline_request = replace(
        base_request,
        baseline=replace(
            base_request.baseline,
            artifact=_artifact(alternate_baseline_path, media_type="text/x-python"),
        ),
    )

    alternate_dataset_path = tmp_path / "alternate-dataset.json"
    alternate_dataset_path.write_text(
        json.dumps(
            {
                "cases": [{"id": f"case-{index}"} for index in range(1, 5)],
                "revision": 2,
            }
        ),
        encoding="utf-8",
    )
    alternate_dataset = replace(
        base_request.dataset,
        inputs=(
            DatasetInput(
                logical_name="dataset.json",
                artifact=_artifact(
                    alternate_dataset_path,
                    media_type="application/json",
                ),
            ),
        ),
    )
    dataset_request = replace(
        base_request,
        dataset=alternate_dataset,
        baseline=replace(
            base_request.baseline,
            dataset_manifest_sha256=alternate_dataset.manifest_sha256,
        ),
        candidate=replace(
            base_request.candidate,
            dataset_manifest_sha256=alternate_dataset.manifest_sha256,
        ),
    )

    alternate_lock_path = tmp_path / "alternate-requirements.lock"
    alternate_lock_path.write_text("python==3.12.1\n", encoding="utf-8")
    alternate_environment = replace(
        base_request.environment,
        dependency_lock=_artifact(alternate_lock_path, media_type="text/plain"),
    )
    environment_request = replace(
        base_request,
        environment=alternate_environment,
        baseline=replace(
            base_request.baseline,
            environment_manifest_sha256=alternate_environment.manifest_sha256,
        ),
        candidate=replace(
            base_request.candidate,
            environment_manifest_sha256=alternate_environment.manifest_sha256,
        ),
    )

    changed_results = [
        service.execute(baseline_request),
        service.execute(dataset_request),
        service.execute(environment_request),
    ]
    output_snapshot = connection.execute(
        "SELECT content_sha256 FROM dossier_snapshots WHERE id=?",
        (first.output_snapshot_id,),
    ).fetchone()
    snapshot_request = replace(
        base_request,
        source_snapshot_id=str(first.output_snapshot_id),
        source_snapshot_sha256=str(output_snapshot["content_sha256"]),
    )
    changed_results.append(service.execute(snapshot_request))

    identities = {
        first.blueprint.blueprint_id,
        *(result.blueprint.blueprint_id for result in changed_results),
    }
    run_ids = {
        first.outcome.run_id,
        *(result.outcome.run_id for result in changed_results),
    }
    assert len(identities) == 5
    assert len(run_ids) == 5
    assert all(result.replayed is False for result in changed_results)


def test_snapshot_authorizes_the_complete_current_hypothesis_and_its_evidence(
    tmp_path: Path,
) -> None:
    connection = _database(tmp_path)
    hypothesis, _ = _seed_snapshot(connection)
    service = DossierService(SQLiteDossierRepository(connection))
    service.attach_evidence(
        hypothesis.dossier_id,
        evidence_id="evidence-unrelated",
        evidence_type="document_chunk",
        ref_type="source_document",
        ref_id="document-unrelated",
        relation_type="context",
        claim_type="fact",
        confidence=0.8,
        privacy_scope="public",
    )
    snapshot = service.snapshot(hypothesis.dossier_id)
    forged = replace(
        hypothesis,
        title="Forged executable title",
        status="active",
        confidence=0.99,
        evidence_ids=("evidence-unrelated",),
        version=99,
    )

    with pytest.raises(ValueError, match="hypothesis does not match source snapshot"):
        StrictExperimentLifecycleService(
            connection,
            artifact_root=tmp_path / "artifacts",
            repository_root=ROOT,
        ).execute(_request(tmp_path, forged, snapshot))


def test_snapshot_is_stale_after_the_canonical_hypothesis_changes(
    tmp_path: Path,
) -> None:
    connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(connection)
    connection.execute(
        """
        UPDATE dossier_hypotheses
        SET status='rejected', version=version + 1, updated_at='2026-07-26T12:00:00+00:00'
        WHERE id=?
        """,
        (hypothesis.id,),
    )
    connection.commit()

    with pytest.raises(ValueError, match="source snapshot hypothesis is stale"):
        StrictExperimentLifecycleService(
            connection,
            artifact_root=tmp_path / "artifacts",
            repository_root=ROOT,
        ).execute(_request(tmp_path, hypothesis, snapshot))


def test_replay_rejects_tampered_embedded_blueprint_and_decision(
    tmp_path: Path,
) -> None:
    connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(connection)
    request = _request(tmp_path, hypothesis, snapshot)
    service = StrictExperimentLifecycleService(
        connection,
        artifact_root=tmp_path / "artifacts",
        repository_root=ROOT,
    )
    first = service.execute(request)
    run_row = connection.execute(
        "SELECT raw_json FROM experiment_runs WHERE id=?",
        (first.outcome.run_id,),
    ).fetchone()
    run_payload = json.loads(str(run_row["raw_json"]))
    run_payload["run"]["blueprint"]["baseline"]["command"][0] = "python3"
    connection.execute(
        "UPDATE experiment_runs SET raw_json=? WHERE id=?",
        (json.dumps(run_payload, sort_keys=True), first.outcome.run_id),
    )
    connection.commit()

    with pytest.raises(ValueError, match="persisted outcome blueprint"):
        service.execute(request)

    run_payload["run"]["blueprint"]["baseline"]["command"][0] = "python"
    connection.execute(
        "UPDATE experiment_runs SET raw_json=? WHERE id=?",
        (json.dumps(run_payload, sort_keys=True), first.outcome.run_id),
    )
    decision_row = connection.execute(
        "SELECT raw_json FROM experiment_decisions WHERE experiment_run_id=?",
        (first.outcome.run_id,),
    ).fetchone()
    decision_payload = json.loads(str(decision_row["raw_json"]))
    decision_payload["decision"]["kind"] = "revert_recommended"
    connection.execute(
        "UPDATE experiment_decisions SET raw_json=? WHERE experiment_run_id=?",
        (json.dumps(decision_payload, sort_keys=True), first.outcome.run_id),
    )
    connection.commit()

    with pytest.raises(ValueError, match="persisted experiment decision"):
        service.execute(request)


def test_replay_rejects_tampered_golden_evaluation_projection(
    tmp_path: Path,
) -> None:
    connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(connection)
    request = _request(tmp_path, hypothesis, snapshot)
    service = StrictExperimentLifecycleService(
        connection,
        artifact_root=tmp_path / "artifacts",
        repository_root=ROOT,
    )
    first = service.execute(request)
    row = connection.execute(
        """
        SELECT metric_json
        FROM result_evaluations
        WHERE experiment_run_id=?
        """,
        (first.outcome.run_id,),
    ).fetchone()
    metric_payload = json.loads(str(row["metric_json"]))
    metric_payload["candidate_score"] = 0.0
    connection.execute(
        """
        UPDATE result_evaluations
        SET metric_json=?
        WHERE experiment_run_id=?
        """,
        (json.dumps(metric_payload, sort_keys=True), first.outcome.run_id),
    )
    connection.commit()

    with pytest.raises(ValueError, match="persisted result evaluation"):
        service.execute(request)


def test_replay_rejects_tampered_lifecycle_status_columns(
    tmp_path: Path,
) -> None:
    connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(connection)
    request = _request(tmp_path, hypothesis, snapshot)
    service = StrictExperimentLifecycleService(
        connection,
        artifact_root=tmp_path / "artifacts",
        repository_root=ROOT,
    )
    first = service.execute(request)
    connection.execute(
        """
        UPDATE experiment_runs
        SET status='measured', experiment_type='legacy'
        WHERE id=?
        """,
        (first.outcome.run_id,),
    )
    connection.commit()

    with pytest.raises(ValueError, match="persisted lifecycle columns"):
        service.execute(request)


def test_gpu_request_is_persisted_unexecuted_without_a_decision(tmp_path: Path) -> None:
    connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(connection)
    result = StrictExperimentLifecycleService(
        connection,
        artifact_root=tmp_path / "artifacts",
        repository_root=ROOT,
    ).execute(
        _request(
            tmp_path,
            hypothesis,
            snapshot,
            gpu_count=1,
            external_adapter_name="azure-batch",
            external_provider="azure",
        )
    )

    assert isinstance(result.outcome, ExternalComputeRequest)
    assert result.outcome.status == "blocked_pending_approval"
    assert "gpu" in result.outcome.missing_capabilities
    assert result.outcome.adapter_name == "azure-batch"
    assert result.outcome.provider == "azure"
    assert result.decision is None
    bundle = json.loads(Path(result.outcome.job_bundle.location).read_text(encoding="utf-8"))
    assert bundle["source_snapshot_id"] == str(getattr(snapshot, "id"))
    assert bundle["source_snapshot_sha256"] == str(getattr(snapshot, "content_sha256"))
    assert bundle["evidence_ids"] == list(hypothesis.evidence_ids)
    row = connection.execute(
        "SELECT status, raw_json FROM experiment_runs WHERE id=?",
        (result.outcome.run_id,),
    ).fetchone()
    assert row["status"] == "external_compute_requested"
    assert json.loads(str(row["raw_json"]))["external_request"]["request_id"]
    assert connection.execute("SELECT COUNT(*) FROM experiment_decisions").fetchone()[0] == 0


def test_late_event_failure_rolls_back_all_lifecycle_records(tmp_path: Path) -> None:
    connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(connection)
    before = _counts(connection)
    connection.execute(
        """
        CREATE TRIGGER fail_experiment_completion_event
        BEFORE INSERT ON dossier_events
        WHEN NEW.event_type = 'dossier.experiment_completed'
        BEGIN
          SELECT RAISE(ABORT, 'forced completion event failure');
        END
        """
    )
    connection.commit()

    with pytest.raises(sqlite3.IntegrityError, match="forced completion event failure"):
        StrictExperimentLifecycleService(
            connection,
            artifact_root=tmp_path / "artifacts",
            repository_root=ROOT,
        ).execute(_request(tmp_path, hypothesis, snapshot))

    assert _counts(connection) == before
    assert not list((tmp_path / "artifacts").rglob("run.json"))
    assert not list((tmp_path / "artifacts").rglob("experiment-decision-*.json"))


def test_undeclared_observation_is_rejected_before_persistence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(connection)
    request = _request(tmp_path, hypothesis, snapshot)
    service = StrictExperimentLifecycleService(
        connection,
        artifact_root=tmp_path / "artifacts",
        repository_root=ROOT,
    )
    real_route = service._route

    def inject_undeclared(blueprint, run_id):
        run = real_route(blueprint, run_id)
        assert not isinstance(run, ExternalComputeRequest)
        observation = replace(
            run.observations[0],
            observation_id="undeclared-observation",
            metric_name="undeclared_metric",
        )
        return replace(run, observations=(*run.observations, observation))

    monkeypatch.setattr(service, "_route", inject_undeclared)
    before = _counts(connection)

    with pytest.raises(ValueError, match="undeclared metric observation"):
        service.execute(request)

    assert _counts(connection) == before


def test_staged_request_runs_once_through_the_production_entrypoint(
    tmp_path: Path,
) -> None:
    connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(connection)
    request = _request(tmp_path, hypothesis, snapshot)
    request_id = stage_experiment_lifecycle_request(connection, request)

    first = run_strict_experiment_lifecycles(
        connection,
        run_id=request.contract_run_id,
        artifact_dir=tmp_path / "artifacts",
        repository_root=ROOT,
        limit=4,
    )
    replay = run_strict_experiment_lifecycles(
        connection,
        run_id=request.contract_run_id,
        artifact_dir=tmp_path / "artifacts",
        repository_root=ROOT,
        limit=4,
    )

    assert first["status"] == "pass"
    assert first["lifecycle_count"] == 1
    assert first["executed_count"] == 1
    assert first["decision_count"] == 1
    assert replay["executed_count"] == 1
    assert replay["decision_count"] == 1
    assert replay["new_lifecycle_count"] == 0
    status = connection.execute(
        "SELECT status FROM experiment_blueprints WHERE id=?",
        (request_id,),
    ).fetchone()[0]
    assert status == "strict_consumed"


def test_production_compiles_an_embedded_strict_request_without_manual_staging(
    tmp_path: Path,
) -> None:
    connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(connection)
    request = _request(tmp_path, hypothesis, snapshot)
    now = utc_now()
    connection.execute(
        """
        INSERT INTO research_ideas
          (id, topic_id, run_id, title, status, innovation_score, evidence_ids_json,
           idea_json, created_at, updated_at)
        VALUES ('idea-task-13-executable', ?, ?, 'Executable Task 13 request',
                'candidate', 0.8, ?, '{}', ?, ?)
        """,
        (
            request.topic_id,
            request.contract_run_id,
            json.dumps(list(hypothesis.evidence_ids)),
            now,
            now,
        ),
    )
    connection.execute(
        """
        INSERT INTO experiment_blueprints
          (id, topic_id, research_idea_id, tier, experiment_type, title, status,
           dataset, code_plan, compute_estimate, evaluation_metric,
           falsification_criteria, blueprint_json, created_at, updated_at)
        VALUES ('source-blueprint-task-13', ?, 'idea-task-13-executable',
                'smoke_test', 'research_experiment', 'Executable Task 13 request',
                'candidate', 'typed manifest', 'typed variants', 'bounded CPU',
                'accuracy', ?, ?, ?, ?)
        """,
        (
            request.topic_id,
            hypothesis.falsification_criteria,
            json.dumps(
                {"execution_request": request.to_dict()},
                ensure_ascii=False,
                sort_keys=True,
            ),
            now,
            now,
        ),
    )
    connection.commit()

    result = run_strict_experiment_lifecycles(
        connection,
        run_id=request.contract_run_id,
        artifact_dir=tmp_path / "artifacts",
        repository_root=ROOT,
        limit=4,
    )

    assert result["status"] == "pass"
    assert result["compiled_request_count"] == 1
    assert result["new_lifecycle_count"] == 1
    assert result["executed_count"] == 1
    source_status = connection.execute(
        "SELECT status FROM experiment_blueprints WHERE id='source-blueprint-task-13'"
    ).fetchone()[0]
    assert source_status == "strict_compiled"


def test_production_fails_explicitly_for_non_executable_blueprint(
    tmp_path: Path,
) -> None:
    connection = _database(tmp_path)
    hypothesis, _ = _seed_snapshot(connection)
    now = utc_now()
    connection.execute(
        """
        INSERT INTO research_ideas
          (id, topic_id, run_id, title, status, innovation_score, evidence_ids_json,
           idea_json, created_at, updated_at)
        VALUES ('idea-task-13-planned', 'topic-task-13', 'contract-task-13',
                'Planned-only experiment', 'candidate', 0.8, ?, '{}', ?, ?)
        """,
        (json.dumps(list(hypothesis.evidence_ids)), now, now),
    )
    connection.execute(
        """
        INSERT INTO experiment_blueprints
          (id, topic_id, research_idea_id, tier, experiment_type, title, status,
           dataset, code_plan, compute_estimate, evaluation_metric,
           falsification_criteria, blueprint_json, created_at, updated_at)
        VALUES ('source-blueprint-task-13-planned', 'topic-task-13',
                'idea-task-13-planned', 'smoke_test', 'research_experiment',
                'Planned-only experiment', 'candidate', 'conceptual dataset',
                'conceptual code', '1 CPU', 'accuracy', 'No improvement',
                '{"tier":"smoke_test"}', ?, ?)
        """,
        (now, now),
    )
    connection.commit()

    result = run_strict_experiment_lifecycles(
        connection,
        run_id="contract-task-13",
        artifact_dir=tmp_path / "artifacts",
        repository_root=ROOT,
        limit=4,
    )

    assert result["status"] == "blocked"
    assert result["compile_blocked_count"] == 1
    assert result["lifecycle_count"] == 0
    assert result["blockers"] == [
        {
            "blueprint_id": "source-blueprint-task-13-planned",
            "reason": "strict_execution_request_missing",
        }
    ]
    status = connection.execute(
        """
        SELECT status FROM experiment_blueprints
        WHERE id='source-blueprint-task-13-planned'
        """
    ).fetchone()[0]
    assert status == "strict_compile_blocked"


def test_production_fails_explicitly_when_no_experiment_request_exists(
    tmp_path: Path,
) -> None:
    connection = _database(tmp_path)

    result = run_strict_experiment_lifecycles(
        connection,
        run_id="contract-without-experiments",
        artifact_dir=tmp_path / "artifacts",
        repository_root=ROOT,
        limit=4,
    )

    assert result["status"] == "blocked"
    assert result["blockers"] == [
        {
            "blueprint_id": None,
            "reason": "no_executable_experiment_request",
        }
    ]


def test_production_limit_applies_after_contract_run_filter(tmp_path: Path) -> None:
    connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(connection)
    request = _request(tmp_path, hypothesis, snapshot)
    other_request = replace(request, contract_run_id="another-contract-run")
    other_id = stage_experiment_lifecycle_request(connection, other_request)
    target_id = stage_experiment_lifecycle_request(connection, request)

    result = run_strict_experiment_lifecycles(
        connection,
        run_id=request.contract_run_id,
        artifact_dir=tmp_path / "artifacts",
        repository_root=ROOT,
        limit=1,
    )

    assert result["new_lifecycle_count"] == 1
    statuses = {
        row["id"]: row["status"]
        for row in connection.execute(
            "SELECT id, status FROM experiment_blueprints WHERE id IN (?, ?)",
            (other_id, target_id),
        )
    }
    assert statuses[other_id] == "strict_queued"
    assert statuses[target_id] == "strict_consumed"


def test_production_budget_points_defer_requests_before_execution(
    tmp_path: Path,
) -> None:
    connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(connection)
    first = _request(tmp_path, hypothesis, snapshot)
    second = _request(
        tmp_path,
        hypothesis,
        snapshot,
        candidate_samples=(0.0, 0.0, 0.0, 0.0),
    )
    first_id = stage_experiment_lifecycle_request(connection, first)
    second_id = stage_experiment_lifecycle_request(connection, second)

    result = run_strict_experiment_lifecycles(
        connection,
        run_id=first.contract_run_id,
        artifact_dir=tmp_path / "artifacts",
        repository_root=ROOT,
        limit=16,
        budget_points=1,
    )

    assert result["budget_points"] == 1
    assert result["budget_used"] == 1
    assert result["budget_deferred_count"] == 1
    assert result["new_lifecycle_count"] == 1
    assert result["status"] == "partial"
    statuses = {
        row["id"]: row["status"]
        for row in connection.execute(
            "SELECT id, status FROM experiment_blueprints WHERE id IN (?, ?)",
            (first_id, second_id),
        )
    }
    assert sorted(statuses.values()) == ["strict_consumed", "strict_queued"]


def test_cross_contract_replay_is_attributed_to_the_current_contract(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "GETINFO_HARNESS_INTEGRITY_KEY",
        "task-13-cross-contract-integrity-key",
    )
    connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(connection)
    first_request = _request(tmp_path, hypothesis, snapshot)
    stage_experiment_lifecycle_request(connection, first_request)
    first = run_strict_experiment_lifecycles(
        connection,
        run_id=first_request.contract_run_id,
        artifact_dir=tmp_path / "artifacts",
        repository_root=ROOT,
    )
    second_request = replace(first_request, contract_run_id="contract-task-13-replay")
    stage_experiment_lifecycle_request(connection, second_request)

    replay = run_strict_experiment_lifecycles(
        connection,
        run_id=second_request.contract_run_id,
        artifact_dir=tmp_path / "artifacts",
        repository_root=ROOT,
    )

    assert first["new_lifecycle_count"] == 1
    assert replay["replayed_lifecycle_count"] == 1
    assert replay["lifecycle_count"] == 1
    assert replay["executed_count"] == 1
    assert replay["decision_count"] == 1
    materialized = _materialize_experiment_receipts(
        connection,
        receipt_dir=tmp_path / "golden-replay-receipts",
        run_id=second_request.contract_run_id,
        case_id="task-13-replay-case",
        dossier_id=hypothesis.dossier_id,
        snapshot_sha256=str(getattr(snapshot, "content_sha256")),
        allowed_evidence_ids=set(hypothesis.evidence_ids),
    )
    assert materialized == {
        "eligible": 1,
        "receipts_written": 1,
        "blocked": [],
    }
    manifest = {"evidence": [{"id": hypothesis.evidence_ids[0]}]}
    blockers = _merge_verified_component_receipts(
        connection,
        manifest,
        dossier_id=hypothesis.dossier_id,
        case_id="task-13-replay-case",
        snapshot_sha256=str(getattr(snapshot, "content_sha256")),
        golden_run_id=second_request.contract_run_id,
        private_evidence_ids=set(),
    )
    assert blockers == []
    assert len(manifest["experiments"]) == 1


def test_concurrent_execution_returns_one_persisted_lifecycle_to_both_callers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    primary = _database(tmp_path)
    database_path = Path(
        primary.execute("PRAGMA database_list").fetchone()[2]
    )
    hypothesis, snapshot = _seed_snapshot(primary)
    request = _request(tmp_path, hypothesis, snapshot)
    primary.close()
    barrier = Barrier(2)
    original_load = ExperimentLifecycleRepository.load_result

    def gated_load(self, **kwargs):
        result = original_load(self, **kwargs)
        if result is None:
            barrier.wait(timeout=10)
        return result

    monkeypatch.setattr(ExperimentLifecycleRepository, "load_result", gated_load)

    def execute_once():
        connection = sqlite3.connect(database_path, timeout=20)
        connection.row_factory = sqlite3.Row
        try:
            return StrictExperimentLifecycleService(
                connection,
                artifact_root=tmp_path / "artifacts",
                repository_root=ROOT,
            ).execute(request)
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: execute_once(), range(2)))

    assert sorted(result.replayed for result in results) == [False, True]
    assert len({result.outcome.run_id for result in results}) == 1
    with sqlite3.connect(database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM experiment_runs").fetchone()[0] == 1
        assert (
            connection.execute("SELECT COUNT(*) FROM experiment_decisions").fetchone()[0]
            == 1
        )


def test_strict_measurement_materializes_as_a_golden_experiment_receipt(
    tmp_path: Path,
) -> None:
    connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(connection)
    request = _request(tmp_path, hypothesis, snapshot)
    result = StrictExperimentLifecycleService(
        connection,
        artifact_root=tmp_path / "artifacts",
        repository_root=ROOT,
    ).execute(request)
    row = connection.execute(
        """
        SELECT er.status AS run_status, re.status AS evaluation_status,
               re.metric_json, re.raw_json
        FROM experiment_runs er
        JOIN result_evaluations re ON re.experiment_run_id=er.id
        WHERE er.id=?
        """,
        (result.outcome.run_id,),
    ).fetchone()
    metrics = json.loads(str(row["metric_json"]))

    assert row["run_status"] == "executed_passed"
    assert row["evaluation_status"] == "passed"
    assert metrics["measurement_class"] == "research_outcome"
    assert metrics["metric_name"] == "accuracy"
    assert metrics["baseline_score"] == 0.5
    assert metrics["candidate_score"] == 1.0
    materialized = _materialize_experiment_receipts(
        connection,
        receipt_dir=tmp_path / "golden-receipts",
        run_id=request.contract_run_id,
        case_id="task-13-case",
        dossier_id=hypothesis.dossier_id,
        snapshot_sha256=str(getattr(snapshot, "content_sha256")),
        allowed_evidence_ids=set(hypothesis.evidence_ids),
    )
    connection.commit()

    assert materialized == {"eligible": 1, "receipts_written": 1, "blocked": []}


def test_production_entrypoint_accepts_a_postgres_style_connection(
    tmp_path: Path,
) -> None:
    sqlite_connection = _database(tmp_path)
    hypothesis, snapshot = _seed_snapshot(sqlite_connection)
    request = _request(tmp_path, hypothesis, snapshot)
    connection: Any = _PostgresCompatConnection(sqlite_connection)

    stage_experiment_lifecycle_request(connection, request)
    result = run_strict_experiment_lifecycles(
        connection,
        run_id=request.contract_run_id,
        artifact_dir=tmp_path / "artifacts",
        repository_root=ROOT,
        limit=1,
        budget_points=1,
    )

    assert result["status"] == "pass"
    assert result["executed_count"] == 1
    assert result["decision_count"] == 1
