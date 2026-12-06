from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path


def _runner_module():
    try:
        return importlib.import_module("getinfo.runtime.atlas_task_runner")
    except ModuleNotFoundError as exc:
        raise AssertionError("getinfo.runtime.atlas_task_runner module is required") from exc


def _write_handoff(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "ready",
                "createdAt": "2026-06-14T01:00:00Z",
                "executionReadiness": {"readyForExecution": False, "blockers": ["missing_ssh_key"]},
                "operatorTaskPack": {
                    "executionMode": "sequential_proof_return",
                    "sharedContext": {
                        "objective": "produce_real_remote_vps_and_webui_proof",
                        "profile": "vps_public",
                        "doNotFakeProof": True,
                    },
                    "steps": [
                        {
                            "id": "validate_local_inputs",
                            "runOn": "local_mac",
                            "command": "python3 scripts/remote_vps_deploy.py --validate-only --host azureuser@203.0.113.10",
                            "successCriteria": ["command_exit_zero"],
                        },
                        {
                            "id": "create_or_confirm_azure_resources",
                            "runOn": "azure_portal_or_atlas",
                            "command": "Create or confirm Azure resources.",
                            "successCriteria": ["portal_estimate_below_10_usd"],
                        },
                        {
                            "id": "run_remote_vps_deploy",
                            "runOn": "local_mac",
                            "command": "python3 scripts/remote_vps_deploy.py --host azureuser@203.0.113.10",
                            "expectedArtifacts": ["remote-vps-acceptance-*.json", "webui-remote-acceptance-*.json"],
                            "successCriteria": ["remote_acceptance_pass"],
                        },
                    ],
                    "completionGate": {
                        "command": "python3 scripts/verify_deployment_proof.py artifacts/deployment --profile local_dev",
                        "requiresCompleteProof": True,
                        "forbiddenSubstitutes": ["validate_only_receipt", "local_acceptance_only"],
                    },
                },
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def test_atlas_task_runner_dry_run_writes_non_proof_receipt(tmp_path: Path) -> None:
    runner = _runner_module()
    handoff_path = tmp_path / "atlas-handoff.json"
    runtime_home = tmp_path / "runtime"
    _write_handoff(handoff_path)

    receipt = runner.run_atlas_task_pack(
        handoff_path=handoff_path,
        runtime_home=runtime_home,
        step_id="validate_local_inputs",
        dry_run=True,
        timestamp="2026-06-14T01:02:03Z",
    )

    assert receipt["status"] == "dry_run"
    assert receipt["proofStatus"] == "not_proof"
    assert receipt["selectedStep"]["id"] == "validate_local_inputs"
    assert receipt["selectedStep"]["runOn"] == "local_mac"
    assert receipt["selectedStep"]["command"].startswith("python3 scripts/remote_vps_deploy.py --validate-only")
    assert receipt["completionGate"]["requiresCompleteProof"] is True
    assert receipt["completionGate"]["forbiddenSubstitutes"] == ["validate_only_receipt", "local_acceptance_only"]
    assert receipt["executionReadiness"]["blockers"] == ["missing_ssh_key"]
    artifact_path = Path(receipt["artifactPath"])
    assert artifact_path.exists()
    saved = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert saved["proofStatus"] == "not_proof"
    assert saved["selectedStep"]["id"] == "validate_local_inputs"


def test_atlas_task_runner_refuses_to_execute_non_local_step(tmp_path: Path) -> None:
    runner = _runner_module()
    handoff_path = tmp_path / "atlas-handoff.json"
    _write_handoff(handoff_path)

    receipt = runner.run_atlas_task_pack(
        handoff_path=handoff_path,
        runtime_home=tmp_path / "runtime",
        step_id="create_or_confirm_azure_resources",
        dry_run=False,
        timestamp="2026-06-14T01:03:03Z",
    )

    assert receipt["status"] == "refused"
    assert receipt["proofStatus"] == "not_proof"
    assert receipt["selectedStep"]["id"] == "create_or_confirm_azure_resources"
    assert receipt["reason"] == "non_local_step_requires_external_operator"


def test_atlas_task_runner_cli_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/run_atlas_task_pack.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "--handoff" in result.stdout
    assert "--step-id" in result.stdout
    assert "--dry-run" in result.stdout
