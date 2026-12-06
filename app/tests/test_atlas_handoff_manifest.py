from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from getinfo.runtime.atlas_handoff import generate_atlas_handoff


def test_generate_atlas_handoff_writes_json_and_markdown(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"

    result = generate_atlas_handoff(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        runtime_bundle="backups/runtime-bundles/getinformation-runtime-test.tar.gz",
        repo_url="https://example.test/getinformation-codex.git",
        timestamp="2026-06-12T07:08:09Z",
    )

    assert result["status"] == "ready"
    assert result["jsonPath"].endswith("artifacts/deployment/atlas-handoff-20260612T070809Z.json")
    assert result["markdownPath"].endswith("artifacts/deployment/atlas-handoff-20260612T070809Z.md")
    json_path = Path(result["jsonPath"])
    markdown_path = Path(result["markdownPath"])
    assert json_path.exists()
    assert markdown_path.exists()

    manifest = json.loads(json_path.read_text(encoding="utf-8"))
    assert manifest["azure"]["region"] == "East US 2"
    assert manifest["azure"]["resourceGroup"] == "rg-getinformation-student-prod"
    assert manifest["azure"]["vm"]["preferredSku"] == "Standard_B2ats_v2"
    assert manifest["hardStops"]["monthlyEstimateUsd"] == 10
    assert "AKS" in manifest["hardStops"]["doNotCreate"]
    assert "5432/tcp" in manifest["network"]["forbiddenPublicPorts"]
    assert "ssh -L 8765:127.0.0.1:8765" in manifest["network"]["webuiAccess"]
    assert any("scripts/deployment_acceptance.py" in command for command in manifest["commands"]["acceptance"])
    assert any("--include-cost-guard" in command for command in manifest["commands"]["acceptance"])
    assert any("scripts/remote_acceptance_suite.py" in command for command in manifest["commands"]["localProofReturn"])
    assert any("scripts/remote_vps_deploy.py" in command for command in manifest["commands"]["localProofReturn"])
    assert any("--validate-only" in command for command in manifest["commands"]["localProofValidation"])
    assert any("--bundle backups/runtime-bundles/getinformation-runtime-test.tar.gz" in command for command in manifest["commands"]["localProofReturn"])
    assert any("--repo-url https://example.test/getinformation-codex.git" in command for command in manifest["commands"]["localProofReturn"])
    assert manifest["proofReturn"]["preferredCommand"] == "remote_acceptance_suite"
    assert manifest["proofReturn"]["validationCommand"] == "remote_acceptance_suite --validate-only"
    assert manifest["proofReturn"]["legacyCommand"] == "remote_vps_deploy"
    assert manifest["proofReturn"]["legacyValidationCommand"] == "remote_vps_deploy --validate-only"
    assert "scripts/verify_deployment_proof.py" in manifest["proofReturn"]["proofVerificationCommand"]
    assert "--profile local_dev" in manifest["proofReturn"]["proofVerificationCommand"]
    assert "scripts/remote_vps_acceptance.py" in manifest["proofReturn"]["acceptanceValidationCommand"]
    assert "--validate-only" in manifest["proofReturn"]["acceptanceValidationCommand"]
    assert "ssh -N -L 8765:127.0.0.1:8765" in manifest["webuiProof"]["tunnelCommand"]
    assert "scripts/webui_remote_acceptance.py" in manifest["webuiProof"]["acceptanceCommand"]
    assert "--allow-loopback" in manifest["webuiProof"]["acceptanceCommand"]
    assert manifest["executionReadiness"]["readyForExecution"] is False
    assert "placeholder_host" in manifest["executionReadiness"]["blockers"]
    assert "remote-acceptance-suite-*.json" in manifest["proofReturn"]["expectedArtifacts"]
    assert "remote-vps-deploy-*.json" in manifest["proofReturn"]["expectedArtifacts"]
    assert "remote-vps-acceptance-*.json" in manifest["proofReturn"]["expectedArtifacts"]
    assert "webui-remote-acceptance-*.json" in manifest["proofReturn"]["expectedArtifacts"]
    suite_contract = manifest["proofReturn"]["remoteAcceptanceSuiteContract"]
    assert suite_contract["artifactPattern"] == "remote-acceptance-suite-*.json"
    assert suite_contract["sameFileRequired"] is True
    assert suite_contract["conditions"] == [
        {"field": "status", "equals": "pass"},
        {"field": "deployment.status", "equals": "pass"},
        {"field": "deployment.proofVerification.status", "equals": "pass"},
        {"field": "deployment.proofVerification.completeProof", "equals": True},
    ]
    remote_receipt_contract = manifest["proofReturn"]["remoteAcceptanceReceiptContract"]
    assert remote_receipt_contract["artifactPattern"] == "remote-vps-acceptance-*.json"
    assert remote_receipt_contract["sameFileRequired"] is True
    assert remote_receipt_contract["conditions"] == [
        {"field": "status", "equals": "pass"},
        {"field": "preflight.status", "equals": "pass"},
        {"field": "remote.status", "equals": "pass"},
        {"field": "import.importedCount", "min": 2},
    ]
    vps_contract = manifest["proofReturn"]["vpsAcceptanceArtifactContract"]
    assert vps_contract == {
        "artifactPattern": "vps-acceptance-*.json",
        "sameFileRequired": True,
        "conditions": [
            {"field": "status", "equals": "pass"},
            {"field": "profile", "equals": "vps_public"},
        ],
    }
    webui_contract = manifest["proofReturn"]["webuiRemoteAcceptanceArtifactContract"]
    assert webui_contract == {
        "artifactPattern": "webui-remote-acceptance-*.json",
        "sameFileRequired": True,
        "conditions": [
            {"field": "status", "equals": "pass"},
            {"field": "profile", "equals": "vps_public"},
        ],
    }
    task_pack = manifest["operatorTaskPack"]
    assert task_pack["executionMode"] == "sequential_proof_return"
    assert task_pack["sharedContext"]["objective"] == "produce_real_remote_vps_and_webui_proof"
    assert task_pack["completionGate"] == {
        "command": manifest["commands"]["localProofReturn"][0],
        "requiresCompleteProof": True,
        "forbiddenSubstitutes": ["validate_only_receipt", "local_acceptance_only", "manual_screenshot_only"],
        "fallbackCommand": manifest["proofReturn"]["proofVerificationCommand"],
    }
    assert task_pack["runnerCommand"].startswith("python3 scripts/run_atlas_task_pack.py --handoff ")
    assert "--dry-run" in task_pack["runnerCommand"]
    steps = task_pack["steps"]
    assert [step["id"] for step in steps] == [
        "validate_local_inputs",
        "create_or_confirm_azure_resources",
        "run_remote_acceptance_suite",
        "run_remote_vps_deploy",
        "verify_deployment_proof",
        "open_webui_tunnel",
        "run_webui_remote_acceptance",
        "refresh_goal_status",
    ]
    assert steps[0]["runOn"] == "local_mac"
    assert steps[0]["command"] == manifest["commands"]["localProofValidation"][0]
    assert steps[2]["id"] == "run_remote_acceptance_suite"
    assert steps[2]["runOn"] == "local_mac"
    assert steps[2]["command"] == manifest["commands"]["localProofReturn"][0]
    assert "remote-acceptance-suite-*.json" in steps[2]["expectedArtifacts"]
    assert steps[3]["id"] == "run_remote_vps_deploy"
    assert steps[3]["command"] == manifest["commands"]["localProofReturn"][1]
    assert steps[4]["command"] == manifest["proofReturn"]["proofVerificationCommand"]
    assert steps[4]["mustProduceCompleteProof"] is True
    assert steps[6]["command"] == manifest["webuiProof"]["acceptanceCommand"]
    assert "webui-remote-acceptance-*.json" in steps[6]["expectedArtifacts"]
    assert "CPA_API_KEY" in manifest["secrets"]["requiredOrOptional"]

    markdown = markdown_path.read_text(encoding="utf-8")
    assert "# Atlas Azure Student Handoff" in markdown
    assert "Monthly cap: USD 10" in markdown
    assert "--validate-only" in markdown
    assert "remote_vps_acceptance.py" in markdown
    assert "readyForExecution: false" in markdown
    assert "placeholder_host" in markdown
    assert "Regenerate Ready Handoff" in markdown
    assert "scripts/generate_atlas_handoff.py" in markdown
    assert "--ssh-host azureuser@<vm-public-ip>" in markdown
    assert "--ssh-key ~/.ssh/getinfo_azure_ed25519" in markdown
    assert "Remote WebUI Proof" in markdown
    assert "scripts/webui_remote_acceptance.py" in markdown
    assert "ssh -N -L 8765:127.0.0.1:8765" in markdown
    regenerate_section = markdown.split("## Regenerate Ready Handoff", 1)[1].split("## Local Deploy And Proof Return", 1)[0]
    assert regenerate_section.count("--repo-url") == 1
    assert "--local-profile" not in regenerate_section
    assert "--repo-root" not in regenerate_section
    assert "scripts/remote_acceptance_suite.py" in markdown
    assert "scripts/remote_vps_deploy.py" in markdown
    assert "scripts/verify_deployment_proof.py" in markdown
    assert "remote-acceptance-suite-*.json" in markdown
    assert "remote-vps-deploy-*.json" in markdown
    assert "Single-file remote acceptance suite contract" in markdown
    assert "`deployment.proofVerification.completeProof == true`" in markdown
    assert "Single-file remote acceptance contract" in markdown
    assert "`import.importedCount >= 2`" in markdown
    assert "Single-file imported acceptance contracts" in markdown
    assert "`vps-acceptance-*.json`: `status == \"pass\"`, `profile == \"vps_public\"`" in markdown
    assert "`webui-remote-acceptance-*.json`: `status == \"pass\"`, `profile == \"vps_public\"`" in markdown
    assert "## Agent Execution Task Pack" in markdown
    assert "validate_local_inputs" in markdown
    assert "run_remote_acceptance_suite" in markdown
    assert "run_remote_vps_deploy" in markdown
    assert "verify_deployment_proof" in markdown
    assert "forbiddenSubstitutes" in markdown
    assert "scripts/run_atlas_task_pack.py" in markdown
    assert "--dry-run" in markdown


def test_atlas_handoff_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/generate_atlas_handoff.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "--monthly-cap-usd" in result.stdout
    assert "--vm-sku" in result.stdout
    assert "--runtime-bundle" in result.stdout
    assert "--repo-url" in result.stdout
    assert "--ssh-key" in result.stdout


def test_generate_atlas_handoff_can_embed_concrete_ssh_host_and_be_execution_ready(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    bundle = tmp_path / "getinformation-runtime-ready.tar.gz"
    ssh_key = tmp_path / "getinfo_azure_ed25519"
    bundle.write_bytes(b"bundle")
    ssh_key.write_text("fake private key for handoff validation\n", encoding="utf-8")

    result = generate_atlas_handoff(
        profile_name="local_dev",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        runtime_bundle=str(bundle),
        repo_url="https://example.test/getinformation-codex.git",
        ssh_host="azureuser@203.0.113.10",
        ssh_key=str(ssh_key),
        timestamp="2026-06-12T07:09:09Z",
    )

    manifest = json.loads(Path(result["jsonPath"]).read_text(encoding="utf-8"))
    assert manifest["executionReadiness"]["readyForExecution"] is True
    assert manifest["executionReadiness"]["blockers"] == []
    assert "azureuser@203.0.113.10" in manifest["commands"]["localProofValidation"][0]
    assert str(ssh_key) in manifest["commands"]["localProofValidation"][0]
    assert "<vm-public-ip>" not in manifest["commands"]["localProofReturn"][0]
    assert "scripts/remote_acceptance_suite.py" in manifest["commands"]["localProofReturn"][0]


def test_generate_atlas_handoff_blocks_execution_when_concrete_ssh_key_is_missing(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    bundle = tmp_path / "getinformation-runtime-ready.tar.gz"
    bundle.write_bytes(b"bundle")

    result = generate_atlas_handoff(
        profile_name="local_dev",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        runtime_bundle=str(bundle),
        repo_url="https://example.test/getinformation-codex.git",
        ssh_host="azureuser@203.0.113.10",
        ssh_key=str(tmp_path / "missing_getinfo_azure_ed25519"),
        timestamp="2026-06-12T07:10:09Z",
    )

    manifest = json.loads(Path(result["jsonPath"]).read_text(encoding="utf-8"))
    assert manifest["executionReadiness"]["readyForExecution"] is False
    assert "missing_ssh_key" in manifest["executionReadiness"]["blockers"]
