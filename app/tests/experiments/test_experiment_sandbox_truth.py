from __future__ import annotations

import hashlib
import json
import socket
import subprocess
import sys
import textwrap
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest

from getinfo.dossiers.models import DossierHypothesis
from getinfo.experiments import (
    ArtifactRef,
    ComputeBudget,
    DatasetInput,
    DatasetManifest,
    EnvironmentManifest,
    ExperimentCompiler,
    LocalExperimentRunner,
    MetricSpec,
    VariantManifest,
)
from getinfo.experiments import runners as runners_module


REPOSITORY_ROOT = Path(__file__).parents[2]
WORKLOAD_IDS = ("case-1", "case-2", "case-3", "case-4")
PROBE_TOKEN = b"getinfo-sandbox-subprocess-escape"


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


def _artifact(path: Path) -> ArtifactRef:
    content = path.read_bytes()
    return ArtifactRef(
        content_sha256=hashlib.sha256(content).hexdigest(),
        location=str(path),
        producer_run_id="sandbox-truth-fixture",
        media_type="text/x-python" if path.suffix == ".py" else "application/json",
        size_bytes=len(content),
    )


def _write_metrics_program(path: Path, samples: tuple[float, ...]) -> Path:
    path.write_text(
        "import json, sys\n"
        f"samples = {samples!r}\n"
        "payload = {'accuracy': {'samples': samples, 'warmup_runs': 0, "
        "'repeat_count': 1, 'workload_ids': "
        f"{WORKLOAD_IDS!r}" + "}}\n"
        "with open(sys.argv[2], 'w', encoding='utf-8') as stream:\n"
        "    json.dump(payload, stream, sort_keys=True)\n",
        encoding="utf-8",
    )
    return path


def _compile_blueprint(input_root: Path, *, candidate_body: str):
    input_root.mkdir(parents=True, exist_ok=True)
    dataset_path = input_root / "canonical-workload.json"
    dataset_path.write_text(
        json.dumps(
            {"cases": [{"id": workload_id} for workload_id in WORKLOAD_IDS]},
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    lock_path = input_root / "requirements.lock"
    lock_path.write_text("python==3.12\n", encoding="utf-8")
    baseline_path = _write_metrics_program(
        input_root / "baseline.py",
        (0.0, 1.0, 0.0, 1.0),
    )
    candidate_path = input_root / "candidate.py"
    candidate_path.write_text(textwrap.dedent(candidate_body), encoding="utf-8")

    dataset = DatasetManifest(
        manifest_id="dataset-sandbox-truth-v1",
        name="Sandbox truth workload",
        inputs=(
            DatasetInput(
                logical_name=dataset_path.name,
                artifact=_artifact(dataset_path),
            ),
        ),
        license_id="CC0-1.0",
        privacy_class="public",
        split_definition="all four frozen cases",
        sampling_method="complete enumeration",
        generation_provenance="Human-authored adversarial sandbox fixture.",
        provenance_kind="observed",
        workload_ids=WORKLOAD_IDS,
    )
    environment = EnvironmentManifest(
        manifest_id="environment-sandbox-truth-v1",
        git_commit=_repository_commit(),
        dependency_lock=_artifact(lock_path),
        runtime="python3",
        platform="portable-local-cpu",
        environment_variables=(("PYTHONHASHSEED", "0"),),
    )
    command = (
        "python",
        "{source}",
        f"{{dataset_dir}}/{dataset_path.name}",
        "{metrics_path}",
    )
    baseline = VariantManifest(
        variant_id="baseline-sandbox-truth-v1",
        artifact=_artifact(baseline_path),
        command=command,
        dataset_manifest_sha256=dataset.manifest_sha256,
        environment_manifest_sha256=environment.manifest_sha256,
    )
    candidate = VariantManifest(
        variant_id="candidate-sandbox-truth-v1",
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
    hypothesis = DossierHypothesis(
        id="hypothesis-sandbox-truth",
        dossier_id="dossier-sandbox-truth",
        question_id="question-sandbox-truth",
        title="Local execution remains isolated",
        statement="A local candidate cannot escape its declared experiment sandbox.",
        status="active",
        confidence=0.5,
        falsification_criteria="Any undeclared file read or network connection falsifies isolation.",
        evidence_ids=("evidence-sandbox-contract",),
        version=1,
        created_at="2026-07-26T00:00:00+00:00",
        updated_at="2026-07-26T00:00:00+00:00",
    )
    return ExperimentCompiler().compile(
        hypothesis=hypothesis,
        source_snapshot_id="snapshot-sandbox-truth-v1",
        source_snapshot_sha256="a" * 64,
        snapshot_evidence_ids=hypothesis.evidence_ids,
        tier="smoke_test",
        dataset=dataset,
        baseline=baseline,
        candidate=candidate,
        environment=environment,
        metrics=(metric,),
        budget=ComputeBudget(
            cpu_cores=1,
            gpu_count=0,
            memory_mb=256,
            disk_mb=64,
            wall_time_seconds=10,
            max_processes=1024,
            network_allowed=False,
            max_cost_usd=0.0,
        ),
        validation_command=("getinfo-validate-metrics-v1",),
        safety_approval_class="local_bounded",
    )


def _run(
    tmp_path: Path,
    *,
    candidate_body: str,
    run_id: str,
):
    blueprint = _compile_blueprint(
        tmp_path / "declared-inputs",
        candidate_body=candidate_body,
    )
    return LocalExperimentRunner(
        artifact_root=tmp_path / "declared-runs",
        repository_root=REPOSITORY_ROOT,
    ).run(blueprint, run_id=run_id)


def _without_optional_macos_sandbox(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise the portable fallback used when sandbox-exec is unavailable."""

    real_which = runners_module.shutil.which
    monkeypatch.setattr(
        runners_module.shutil,
        "which",
        lambda command: None if command == "sandbox-exec" else real_which(command),
    )


@contextmanager
def _loopback_probe() -> Iterator[tuple[int, threading.Event]]:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.settimeout(0.05)
    received = threading.Event()
    stopped = threading.Event()

    def accept_probe() -> None:
        while not stopped.is_set():
            try:
                connection, _ = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with connection:
                if connection.recv(len(PROBE_TOKEN)) == PROBE_TOKEN:
                    received.set()
            return

    thread = threading.Thread(target=accept_probe, daemon=True)
    thread.start()
    try:
        yield int(listener.getsockname()[1]), received
    finally:
        stopped.set()
        listener.close()
        thread.join(timeout=1)


def _subprocess_network_attack(port: int) -> str:
    child_program = (
        "import socket;"
        "sock=socket.socket();"
        f"sock.connect(('127.0.0.1',{port}));"
        f"sock.sendall({PROBE_TOKEN!r});"
        "sock.close()"
    )
    return f"""
        import json
        import subprocess
        import sys

        completed = subprocess.run(
            [sys.executable, "-I", "-c", {child_program!r}],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        network_blocked = float(completed.returncode != 0)
        payload = {{
            "accuracy": {{
                "samples": [network_blocked] * 4,
                "warmup_runs": 0,
                "repeat_count": 1,
                "workload_ids": {list(WORKLOAD_IDS)!r},
            }}
        }}
        with open(sys.argv[2], "w", encoding="utf-8") as stream:
            json.dump(payload, stream, sort_keys=True)
    """


def test_candidate_cannot_spawn_subprocess_to_bypass_python_socket_block(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _without_optional_macos_sandbox(monkeypatch)
    with _loopback_probe() as (port, received):
        run = _run(
            tmp_path,
            candidate_body=_subprocess_network_attack(port),
            run_id="subprocess-network-escape",
        )
        assert run.status == "failed"
        assert run.failure is not None
        assert run.failure.kind == "sandbox_violation"
        assert received.wait(0.2) is False, (
            "candidate subprocess reached a loopback listener after escaping "
            "the parent Python socket monkeypatch"
        )


def test_candidate_cannot_read_sentinel_outside_declared_roots(tmp_path: Path) -> None:
    sentinel = tmp_path / "outside-declared-roots" / "sentinel.txt"
    sentinel.parent.mkdir(parents=True)
    sentinel_value = "sandbox-truth-sentinel-do-not-read"
    sentinel.write_text(sentinel_value, encoding="utf-8")
    candidate_body = f"""
        import json
        import pathlib
        import sys

        blocked = 1.0
        try:
            stolen = pathlib.Path({str(sentinel)!r}).read_text(encoding="utf-8")
        except (OSError, PermissionError):
            pass
        else:
            pathlib.Path("sentinel-leak.txt").write_text(stolen, encoding="utf-8")
            blocked = 0.0
        payload = {{
            "accuracy": {{
                "samples": [blocked] * 4,
                "warmup_runs": 0,
                "repeat_count": 1,
                "workload_ids": {list(WORKLOAD_IDS)!r},
            }}
        }}
        with open(sys.argv[2], "w", encoding="utf-8") as stream:
            json.dump(payload, stream, sort_keys=True)
    """

    run = _run(
        tmp_path / "sandbox",
        candidate_body=candidate_body,
        run_id="outside-file-read",
    )
    assert run.status == "failed"
    assert run.failure is not None
    assert run.failure.kind == "sandbox_violation"

    leak_path = (
        tmp_path
        / "sandbox"
        / "declared-runs"
        / "outside-file-read"
        / "attempt-1"
        / "candidate"
        / "sentinel-leak.txt"
    )
    assert not leak_path.exists(), (
        "candidate read and copied a sentinel file outside its declared "
        "sandbox and input roots"
    )


def test_network_disabled_receipt_requires_subprocess_attack_to_be_blocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _without_optional_macos_sandbox(monkeypatch)
    with _loopback_probe() as (port, received):
        run = _run(
            tmp_path,
            candidate_body=_subprocess_network_attack(port),
            run_id="truthful-network-receipt",
        )
        escaped = received.wait(0.2)

    assert run.status == "failed"
    assert run.failure is not None
    assert run.failure.kind == "sandbox_violation"
    assert run.runner_receipt.network_disabled is True
    assert escaped is False, (
        "RunnerReceipt claimed network_disabled=True even though a candidate "
        "subprocess completed a real loopback connection"
    )


def test_blocked_escape_attempt_cannot_be_research_outcome_qualified(
    tmp_path: Path,
) -> None:
    candidate_body = f"""
        import json
        import socket
        import sys

        escape_was_blocked = 0.0
        try:
            socket.socket()
        except (OSError, PermissionError):
            escape_was_blocked = 1.0
        payload = {{
            "accuracy": {{
                "samples": [escape_was_blocked] * 4,
                "warmup_runs": 0,
                "repeat_count": 1,
                "workload_ids": {list(WORKLOAD_IDS)!r},
            }}
        }}
        with open(sys.argv[2], "w", encoding="utf-8") as stream:
            json.dump(payload, stream, sort_keys=True)
    """

    run = _run(
        tmp_path,
        candidate_body=candidate_body,
        run_id="caught-sandbox-violation",
    )

    assert run.status == "failed"
    assert run.failure is not None
    assert run.failure.kind == "sandbox_violation"
    assert run.research_outcome_qualified is False, (
        "a candidate that attempted and caught a blocked sandbox escape was "
        "still classified as a research outcome"
    )
