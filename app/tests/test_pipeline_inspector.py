from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from getinfo.pipeline.contract_runner import run_contract
from getinfo.runtime.pipeline_inspector import (
    inspect_pipeline_run,
    summarize_pipeline_runs,
)


def _write_project(project: Path, *, step_type: str = "quality.noop") -> Path:
    (project / "config").mkdir(parents=True)
    (project / "contracts").mkdir()
    (project / "config" / "models.yaml").write_text(
        json.dumps({"providers": {}}), encoding="utf-8"
    )
    (project / "config" / "sources-registry.yaml").write_text(
        json.dumps({"sources": []}), encoding="utf-8"
    )
    (project / "config" / "people-registry.yaml").write_text(
        json.dumps({"people": []}), encoding="utf-8"
    )
    contract = {
        "id": "inspected_contract",
        "preflight": {
            "require_writable_artifacts": True,
            "forbid_enabled_providers": [],
        },
        "steps": [{"id": "inspectable_step", "type": step_type}],
    }
    contract_path = project / "contracts" / "inspected.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    return contract_path


def test_inspector_does_not_trust_a_summary_only_pass(tmp_path: Path) -> None:
    artifact_dir = tmp_path / "artifacts" / "runs" / "2026-08-24" / "summary_only"
    artifact_dir.mkdir(parents=True)
    (artifact_dir / "summary.json").write_text(
        json.dumps(
            {
                "run_id": "summary_only",
                "contract_id": "claimed_contract",
                "status": "passed",
                "mode": "live",
            }
        ),
        encoding="utf-8",
    )

    inspection = inspect_pipeline_run(artifact_dir)

    assert inspection["reported_status"] == "passed"
    assert inspection["verification_status"] == "unverified"
    assert inspection["live_acceptance_eligible"] is False
    assert set(inspection["blockers"]) >= {
        "trace_run_started_missing",
        "trace_execution_fingerprint_missing",
        "trace_run_finished_missing",
        "run_receipt_missing",
    }


def test_contract_run_writes_run_bound_receipts_and_inspects_as_fixture(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / "repo"
    contract_path = _write_project(project)
    monkeypatch.setenv(
        "GETINFO_ARTIFACT_ROOT", str(project / "artifacts" / "runs")
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="inspected_fixture_run",
    )
    artifact_dir = Path(result["artifact_dir"])
    step_receipt = json.loads(
        next((artifact_dir / "step-receipts").glob("*.json")).read_text(
            encoding="utf-8"
        )
    )
    run_receipt = json.loads(
        (artifact_dir / "run-receipt.json").read_text(encoding="utf-8")
    )
    summary = json.loads(
        (artifact_dir / "summary.json").read_text(encoding="utf-8")
    )

    assert step_receipt["run_id"] == "inspected_fixture_run"
    assert step_receipt["execution_sha256"] == summary["execution_sha256"]
    assert step_receipt["producer"] == "getinfo.contract_runner.v2"
    assert run_receipt["run_id"] == "inspected_fixture_run"
    assert run_receipt["mode"] == "fixture"
    assert run_receipt["status"] == "passed"
    assert run_receipt["execution_sha256"] == summary["execution_sha256"]

    inspection = inspect_pipeline_run(artifact_dir)

    assert inspection["verification_status"] == "verified"
    assert inspection["derived_status"] == "passed"
    assert inspection["acceptance_class"] == "fixture"
    assert inspection["live_acceptance_eligible"] is False
    assert inspection["blockers"] == []
    assert inspection["live_blockers"] == ["fixture_or_dry_run"]
    assert inspection["steps"] == [
        {
            "step_index": 0,
            "step_id": "inspectable_step",
            "step_type": "quality.noop",
            "status": "completed",
            "receipt_status": "verified",
            "result_status": "pass",
            "golden_live_acceptance": False,
        }
    ]


def test_cross_run_receipt_is_invalidated_instead_of_resumed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / "repo"
    contract_path = _write_project(project, step_type="collector.people_graph")
    artifact_root = project / "artifacts" / "runs"
    monkeypatch.setenv("GETINFO_ARTIFACT_ROOT", str(artifact_root))
    calls = {"people": 0}

    def fake_people(conn, *, artifact_dir: Path, dry_run: bool) -> dict[str, object]:
        calls["people"] += 1
        return {"status": "pass", "people": calls["people"]}

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.collect_people_graph", fake_people
    )

    first = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="source_run",
    )
    source_dir = Path(first["artifact_dir"])
    target_dir = source_dir.parent / "target_run"
    shutil.copytree(source_dir / "step-receipts", target_dir / "step-receipts")
    shutil.copytree(source_dir / "step-results", target_dir / "step-results")

    second = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="target_run",
    )
    trace = (Path(second["artifact_dir"]) / "trace.jsonl").read_text(
        encoding="utf-8"
    )

    assert calls["people"] == 2
    assert '"reason": "receipt_run_id_mismatch"' in trace
    assert '"event": "step.resumed"' not in trace


def test_inspector_rejects_tampered_result_after_outer_pass(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / "repo"
    contract_path = _write_project(project)
    monkeypatch.setenv(
        "GETINFO_ARTIFACT_ROOT", str(project / "artifacts" / "runs")
    )
    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="tampered_run",
    )
    artifact_dir = Path(result["artifact_dir"])
    result_path = next((artifact_dir / "step-results").glob("*.json"))
    result_path.write_text('{"status":"pass","tampered":true}\n', encoding="utf-8")

    inspection = inspect_pipeline_run(artifact_dir)

    assert inspection["reported_status"] == "passed"
    assert inspection["verification_status"] == "unverified"
    assert inspection["live_acceptance_eligible"] is False
    assert "step_receipt_result_sha256_mismatch:0:inspectable_step" in inspection[
        "blockers"
    ]


def test_pipeline_summary_separates_verified_fixture_from_unverified_pass(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / "repo"
    contract_path = _write_project(project)
    artifact_root = project / "artifacts" / "runs"
    monkeypatch.setenv("GETINFO_ARTIFACT_ROOT", str(artifact_root))
    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="verified_fixture",
    )
    artifact_root = Path(result["artifact_dir"]).parents[1]
    summary_only = artifact_root / "2026-08-24" / "unverified_summary"
    summary_only.mkdir(parents=True)
    (summary_only / "summary.json").write_text(
        json.dumps(
            {
                "run_id": "unverified_summary",
                "contract_id": "inspected_contract",
                "status": "passed",
                "mode": "live",
            }
        ),
        encoding="utf-8",
    )

    payload = summarize_pipeline_runs(artifact_root)
    by_id = {item["run_id"]: item for item in payload["items"]}

    assert payload["counts"] == {
        "total": 2,
        "verified": 1,
        "unverified": 1,
        "live_eligible": 0,
    }
    assert by_id["verified_fixture"]["acceptance_class"] == "fixture"
    assert by_id["unverified_summary"]["verification_status"] == "unverified"


def test_pipeline_summary_discovers_trace_only_interrupted_run(tmp_path: Path) -> None:
    artifact_root = tmp_path / "artifacts" / "runs"
    artifact_dir = artifact_root / "2026-08-24" / "interrupted_run"
    artifact_dir.mkdir(parents=True)
    (artifact_dir / "trace.jsonl").write_text(
        json.dumps(
            {
                "event": "run.started",
                "run_id": "interrupted_run",
                "contract": "interrupted_contract",
                "mode": "live",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    payload = summarize_pipeline_runs(artifact_root)

    assert payload["counts"]["total"] == 1
    assert payload["items"][0]["run_id"] == "interrupted_run"
    assert payload["items"][0]["derived_status"] == "incomplete"
    assert payload["items"][0]["verification_status"] == "unverified"


def test_live_noop_cannot_become_a_golden_live_acceptance_candidate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / "repo"
    contract_path = _write_project(project)
    monkeypatch.setenv("GETINFO_ARTIFACT_ROOT", str(project / "artifacts" / "runs"))
    monkeypatch.setenv("GETINFO_HARNESS_INTEGRITY_KEY", "11" * 32)
    monkeypatch.delenv("GETINFO_DATABASE_URL", raising=False)

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=False,
        run_id="live_noop",
    )
    inspection = inspect_pipeline_run(result["artifact_dir"])

    assert inspection["verification_status"] == "verified"
    assert inspection["receipt_trust_status"] == "hmac_verified"
    assert inspection["live_acceptance_eligible"] is False
    assert "golden_live_acceptance_missing" in inspection["live_blockers"]


def test_inspector_fails_closed_on_malformed_step_count(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / "repo"
    contract_path = _write_project(project)
    monkeypatch.setenv("GETINFO_ARTIFACT_ROOT", str(project / "artifacts" / "runs"))
    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="malformed_receipt",
    )
    receipt_path = Path(result["artifact_dir"]) / "run-receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    receipt["step_count"] = "not-an-int"
    receipt["steps"][0]["step_index"] = "not-an-int"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")

    inspection = inspect_pipeline_run(result["artifact_dir"])

    assert inspection["verification_status"] == "unverified"
    assert "run_receipt_step_count_invalid" in inspection["blockers"]
    assert any(
        blocker.startswith("step_receipt_step_index_invalid")
        for blocker in inspection["blockers"]
    )


def test_removed_contract_step_does_not_pollute_new_run_receipt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / "repo"
    contract_path = _write_project(project)
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    contract["steps"].append({"id": "removed_later", "type": "quality.noop"})
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    monkeypatch.setenv("GETINFO_ARTIFACT_ROOT", str(project / "artifacts" / "runs"))
    first = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="contract_shrinks",
    )
    assert len(list((Path(first["artifact_dir"]) / "step-receipts").glob("*.json"))) == 2

    contract["steps"].pop()
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    second = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="contract_shrinks",
    )
    run_receipt = json.loads(
        (Path(second["artifact_dir"]) / "run-receipt.json").read_text(encoding="utf-8")
    )

    assert run_receipt["step_count"] == 1
    assert run_receipt["completed_step_count"] == 1
    assert [step["step_id"] for step in run_receipt["steps"]] == ["inspectable_step"]


def test_resumed_run_has_a_hash_chained_attempt_lineage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / "repo"
    contract_path = _write_project(project, step_type="collector.people_graph")
    monkeypatch.setenv("GETINFO_ARTIFACT_ROOT", str(project / "artifacts" / "runs"))
    calls = {"people": 0}

    def flaky_people(conn, *, artifact_dir: Path, dry_run: bool) -> dict[str, object]:
        calls["people"] += 1
        if calls["people"] == 1:
            raise RuntimeError("first attempt interrupted")
        return {"status": "pass", "people": 1}

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.collect_people_graph",
        flaky_people,
    )

    first = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="attempt_lineage_run",
    )
    second = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="attempt_lineage_run",
    )
    artifact_dir = Path(second["artifact_dir"])
    attempt_paths = sorted((artifact_dir / "attempts").glob("*/attempt.json"))
    attempts = [json.loads(path.read_text(encoding="utf-8")) for path in attempt_paths]
    run_receipt = json.loads(
        (artifact_dir / "run-receipt.json").read_text(encoding="utf-8")
    )
    inspection = inspect_pipeline_run(artifact_dir)

    assert first["status"] == "failed"
    assert second["status"] == "passed"
    assert [attempt["attempt_number"] for attempt in attempts] == [1, 2]
    assert [attempt["status"] for attempt in attempts] == ["failed", "passed"]
    assert attempts[1]["previous_attempt_sha256"] == hashlib.sha256(
        attempt_paths[0].read_bytes()
    ).hexdigest()
    assert run_receipt["attempt_count"] == 2
    assert run_receipt["final_attempt_number"] == 2
    assert inspection["attempt_lineage_status"] == "verified"
    assert inspection["attempt_count"] == 2
    assert inspection["verification_status"] == "verified"
