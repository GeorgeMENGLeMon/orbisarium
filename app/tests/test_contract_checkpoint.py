from __future__ import annotations

import json
from pathlib import Path

from getinfo.runtime.contract_checkpoint import ContractCheckpointStore


def test_contract_checkpoint_reuses_incomplete_run_and_rotates_after_pass(tmp_path: Path) -> None:
    generated = iter(("run-a", "run-b"))
    store = ContractCheckpointStore(
        tmp_path / "daily-heavy.json",
        contract_id="daily-heavy",
        resume_key="daily-heavy",
        max_attempts=4,
        run_id_factory=lambda: next(generated),
    )

    first = store.begin()
    failed = store.finish({"run_id": first["run_id"], "status": "failed"})
    resumed = store.begin()
    passed = store.finish({"run_id": resumed["run_id"], "status": "passed"})
    next_cycle = store.begin()

    assert first["run_id"] == "run-a"
    assert failed["status"] == "failed"
    assert resumed["run_id"] == "run-a"
    assert resumed["attempt"] == 2
    assert passed["status"] == "passed"
    assert next_cycle["run_id"] == "run-b"
    assert next_cycle["attempt"] == 1


def test_contract_checkpoint_treats_running_state_as_interrupted_and_resumable(tmp_path: Path) -> None:
    store = ContractCheckpointStore(
        tmp_path / "research.json",
        contract_id="research",
        resume_key="research",
        max_attempts=3,
        run_id_factory=lambda: "stable-run",
    )

    first = store.begin()
    resumed = store.begin()

    assert resumed["run_id"] == first["run_id"] == "stable-run"
    assert resumed["attempt"] == 2
    assert resumed["resumed_from_status"] == "running"


def test_contract_checkpoint_resumes_quality_gate_block_on_same_run(tmp_path: Path) -> None:
    generated = iter(("golden-run", "unexpected-new-run"))
    store = ContractCheckpointStore(
        tmp_path / "quality-gate.json",
        contract_id="golden",
        resume_key="golden",
        max_attempts=3,
        run_id_factory=lambda: next(generated),
    )

    first = store.begin()
    blocked = store.finish(
        {"run_id": first["run_id"], "status": "blocked_quality_gate"}
    )
    resumed = store.begin()

    assert blocked["status"] == "blocked_quality_gate"
    assert resumed["run_id"] == first["run_id"] == "golden-run"
    assert resumed["attempt"] == 2
    assert resumed["resumed_from_status"] == "blocked_quality_gate"


def test_contract_checkpoint_stops_retrying_after_attempt_budget(tmp_path: Path) -> None:
    store = ContractCheckpointStore(
        tmp_path / "golden.json",
        contract_id="golden",
        resume_key="golden",
        max_attempts=2,
        run_id_factory=lambda: "golden-run",
    )

    first = store.begin()
    store.finish({"run_id": first["run_id"], "status": "failed"})
    second = store.begin()
    exhausted = store.finish({"run_id": second["run_id"], "status": "failed_preflight"})

    assert exhausted["status"] == "resume_exhausted"
    assert exhausted["last_result_status"] == "failed_preflight"
    assert exhausted["attempt"] == 2
    assert ContractCheckpointStore.exit_code(exhausted) == 75


def test_contract_checkpoint_is_atomic_and_private(tmp_path: Path) -> None:
    path = tmp_path / "checkpoints" / "daily.json"
    store = ContractCheckpointStore(
        path,
        contract_id="daily",
        resume_key="daily",
        max_attempts=2,
        run_id_factory=lambda: "daily-run",
    )

    store.begin()

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["run_id"] == "daily-run"
    assert path.stat().st_mode & 0o777 == 0o600
    assert not list(path.parent.glob("*.tmp"))
