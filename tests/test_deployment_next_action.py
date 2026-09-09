from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path


def _module():
    try:
        return importlib.import_module("getinfo.runtime.deployment_next_action")
    except ModuleNotFoundError as exc:
        raise AssertionError("getinfo.runtime.deployment_next_action module is required") from exc


def _write_repo(repo: Path) -> Path:
    repo.mkdir()
    (repo / "README.md").write_text("ok", encoding="utf-8")
    deployment_dir = repo / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "atlas-handoff-20260614T010000Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "ready",
                "commands": {
                    "localProofReturn": [
                        "python3 scripts/remote_vps_deploy.py --host azureuser@<vm-public-ip> --repo-url <YOUR_REPO_URL>"
                    ]
                },
                "proofReturn": {
                    "proofVerificationCommand": "python3 scripts/verify_deployment_proof.py artifacts/deployment --profile local_dev"
                },
                "webuiProof": {
                    "tunnelCommand": "ssh -N -L 8765:127.0.0.1:8765 azureuser@<vm-public-ip>",
                    "acceptanceCommand": "python3 scripts/webui_remote_acceptance.py --profile vps_public --webui-url http://127.0.0.1:8765 --allow-loopback",
                },
                "operatorTaskPack": {
                    "runnerCommand": "python3 scripts/run_atlas_task_pack.py --handoff artifacts/deployment/atlas-handoff-20260614T010000Z.json --dry-run",
                    "steps": [
                        {
                            "id": "run_remote_vps_deploy",
                            "command": "python3 scripts/remote_vps_deploy.py --host azureuser@<vm-public-ip> --repo-url <YOUR_REPO_URL>",
                        }
                    ],
                    "completionGate": {
                        "command": "python3 scripts/verify_deployment_proof.py artifacts/deployment --profile local_dev"
                    },
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    config = {
        "goal_id": "private_research_os",
        "dimensions": [
            {
                "id": "deployment_ops_migration",
                "label": "Deployment",
                "target_status": "production_ready",
                "phase_gates": {
                    "scaffolded": [{"id": "doc", "kind": "path_exists", "path": "README.md"}],
                    "implemented": [{"id": "module", "kind": "path_exists", "path": "README.md"}],
                    "tested": [{"id": "test", "kind": "path_exists", "path": "README.md"}],
                    "exercised_end_to_end": [{"id": "e2e", "kind": "path_exists", "path": "README.md"}],
                    "production_ready": [
                        {
                            "id": "deployment_proof_verification_complete",
                            "kind": "json_fields_match",
                            "path": "artifacts/deployment/deployment-proof-verification-*.json",
                            "conditions": [
                                {"field": "status", "equals": "pass"},
                                {"field": "completeProof", "equals": True},
                            ],
                        },
                        {
                            "id": "remote_vps_single_receipt_complete",
                            "kind": "json_fields_match",
                            "path": "artifacts/deployment/remote-vps-acceptance-*.json",
                            "conditions": [
                                {"field": "status", "equals": "pass"},
                                {"field": "preflight.status", "equals": "pass"},
                                {"field": "remote.status", "equals": "pass"},
                                {"field": "import.importedCount", "min": 2},
                            ],
                        },
                    ],
                },
            }
        ],
    }
    config_path = repo / "config" / "goal-loop.yaml"
    config_path.parent.mkdir()
    config_path.write_text(json.dumps(config), encoding="utf-8")
    return config_path


def test_deployment_next_action_prefers_upstream_remote_deploy_before_verification(tmp_path: Path) -> None:
    module = _module()
    repo = tmp_path / "repo"
    config_path = _write_repo(repo)

    result = module.generate_deployment_next_action(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-14T01:20:30Z",
    )

    assert result["status"] == "waiting_for_inputs"
    assert result["proofStatus"] == "not_proof"
    assert result["dimensionId"] == "deployment_ops_migration"
    assert result["missingEvidenceId"] == "remote_vps_single_receipt_complete"
    assert "scripts/remote_vps_deploy.py" in result["command"]
    assert result["blockedByPlaceholders"] is True
    assert result["placeholders"] == ["<YOUR_REPO_URL>", "<vm-public-ip>"]
    assert result["requiredExternalInputs"] == [
        {
            "placeholder": "<YOUR_REPO_URL>",
            "label": "Repository URL",
            "envNames": ["GETINFO_REPO_URL", "GETINFO_GIT_REPO_URL"],
            "status": "missing",
            "value": "",
            "source": "",
        },
        {
            "placeholder": "<vm-public-ip>",
            "label": "Azure/VPS public IP",
            "envNames": ["GETINFO_VM_PUBLIC_IP", "AZURE_VM_PUBLIC_IP", "GETINFO_VPS_PUBLIC_IP"],
            "status": "missing",
            "value": "",
            "source": "",
        },
    ]
    assert "export GETINFO_REPO_URL=" in result["envExportTemplate"]
    assert "export GETINFO_VM_PUBLIC_IP=" in result["envExportTemplate"]
    assert result["azureProvisionInputs"] == [
        {
            "name": "GETINFO_AZURE_RESOURCE_GROUP",
            "label": "Azure resource group",
            "required": True,
            "status": "missing",
            "value": "",
        },
        {
            "name": "GETINFO_AZURE_VM_NAME",
            "label": "Azure VM name",
            "required": True,
            "status": "missing",
            "value": "",
        },
        {
            "name": "GETINFO_SSH_SOURCE_CIDR",
            "label": "Allowed SSH source CIDR",
            "required": True,
            "status": "missing",
            "value": "",
        },
        {
            "name": "GETINFO_AZURE_LOCATION",
            "label": "Azure region",
            "required": False,
            "status": "default",
            "value": "eastus2",
        },
        {
            "name": "GETINFO_AZURE_VM_SIZE",
            "label": "Azure VM size",
            "required": False,
            "status": "default",
            "value": "Standard_B2s",
        },
    ]
    assert Path(result["shellRunbookPath"]).exists()
    assert Path(result["azureProvisionRunbookPath"]).exists()
    assert [step["id"] for step in result["operatorSequence"]] == [
        "provision_azure_vm",
        "deploy_runtime_and_import_remote_acceptance",
        "open_private_webui_tunnel",
        "verify_deployment_proof",
    ]
    assert result["operatorSequence"][0]["command"] == result["azureProvisionRunbookPath"]
    assert result["operatorSequence"][0]["requiredEnv"] == [
        "GETINFO_AZURE_RESOURCE_GROUP",
        "GETINFO_AZURE_VM_NAME",
        "GETINFO_SSH_SOURCE_CIDR",
    ]
    assert result["operatorSequence"][1]["command"] == result["shellRunbookPath"]
    assert "artifacts/deployment/webui-remote-acceptance-*.json" in result["operatorSequence"][1]["expectedArtifacts"]
    assert result["operatorSequence"][2]["command"] == (
        "ssh -N -L 8765:127.0.0.1:8765 azureuser@${GETINFO_VM_PUBLIC_IP}"
    )
    assert result["operatorSequence"][3]["proofStatus"] == "complete_proof_only_if_status_pass_and_completeProof_true"
    shell = Path(result["shellRunbookPath"]).read_text(encoding="utf-8")
    assert ": \"${GETINFO_REPO_URL:?Set GETINFO_REPO_URL" in shell
    assert ": \"${GETINFO_VM_PUBLIC_IP:?Set GETINFO_VM_PUBLIC_IP" in shell
    assert "--host azureuser@${GETINFO_VM_PUBLIC_IP}" in shell
    assert "--repo-url ${GETINFO_REPO_URL}" in shell
    assert "python3 scripts/goal_loop_status.py" in shell
    assert "<YOUR_REPO_URL>" not in shell
    assert "<vm-public-ip>" not in shell
    azure_shell = Path(result["azureProvisionRunbookPath"]).read_text(encoding="utf-8")
    assert ": \"${GETINFO_AZURE_RESOURCE_GROUP:?Set GETINFO_AZURE_RESOURCE_GROUP" in azure_shell
    assert ": \"${GETINFO_AZURE_VM_NAME:?Set GETINFO_AZURE_VM_NAME" in azure_shell
    assert ": \"${GETINFO_SSH_SOURCE_CIDR:?Set GETINFO_SSH_SOURCE_CIDR" in azure_shell
    assert "GETINFO_AZURE_LOCATION=${GETINFO_AZURE_LOCATION:-eastus2}" in azure_shell
    assert "GETINFO_AZURE_VM_SIZE=${GETINFO_AZURE_VM_SIZE:-Standard_B2s}" in azure_shell
    assert "GETINFO_AZURE_NSG_NAME=${GETINFO_AZURE_NSG_NAME:-${GETINFO_AZURE_VM_NAME}NSG}" in azure_shell
    assert "az vm create" in azure_shell
    assert "--admin-username azureuser" in azure_shell
    assert "--nsg-rule NONE" in azure_shell
    assert "--custom-data" in azure_shell
    assert "deployment-next-action-20260614T012030Z.cloud-init.yaml" in azure_shell
    assert "az network nsg rule create" in azure_shell
    assert "--source-address-prefixes \"${GETINFO_SSH_SOURCE_CIDR}\"" in azure_shell
    assert "--destination-port-ranges 22" in azure_shell
    assert "az vm open-port" not in azure_shell
    assert result["selectionReason"] == "upstream_remote_proof_required_before_verification"
    assert result["nextAfterFailure"] == "Run the remediation command, then rerun scripts/goal_loop_status.py."
    assert Path(result["jsonPath"]).exists()
    assert Path(result["markdownPath"]).exists()
    markdown = Path(result["markdownPath"]).read_text(encoding="utf-8")
    assert "# Deployment Next Action" in markdown
    assert "## Operator Sequence" in markdown
    assert "open_private_webui_tunnel" in markdown
    assert "remote_vps_single_receipt_complete" in markdown
    assert "not_proof" in markdown


def test_deployment_next_action_can_explicitly_select_proof_verification(tmp_path: Path) -> None:
    module = _module()
    repo = tmp_path / "repo"
    config_path = _write_repo(repo)

    result = module.generate_deployment_next_action(
        repo_root=repo,
        config_path=config_path,
        evidence_id="deployment_proof_verification_complete",
        timestamp="2026-06-14T01:20:45Z",
    )

    assert result["status"] == "waiting_for_external_proof"
    assert result["missingEvidenceId"] == "deployment_proof_verification_complete"
    assert result["command"] == "python3 scripts/verify_deployment_proof.py artifacts/deployment --profile local_dev"
    assert result["blockedByPlaceholders"] is False


def test_deployment_next_action_can_select_remote_deploy_and_report_placeholders(tmp_path: Path) -> None:
    module = _module()
    repo = tmp_path / "repo"
    config_path = _write_repo(repo)

    result = module.generate_deployment_next_action(
        repo_root=repo,
        config_path=config_path,
        evidence_id="remote_vps_single_receipt_complete",
        timestamp="2026-06-14T01:21:30Z",
    )

    assert result["missingEvidenceId"] == "remote_vps_single_receipt_complete"
    assert "scripts/remote_vps_deploy.py" in result["command"]
    assert result["blockedByPlaceholders"] is True
    assert result["placeholders"] == ["<YOUR_REPO_URL>", "<vm-public-ip>"]
    assert result["status"] == "waiting_for_inputs"


def test_deployment_next_action_selects_live_probe_without_bundle_or_repo_inputs(tmp_path: Path) -> None:
    module = _module()
    repo = tmp_path / "repo"
    config_path = _write_repo(repo)
    config = json.loads(config_path.read_text(encoding="utf-8"))
    production = config["dimensions"][0]["phase_gates"]["production_ready"]
    production.insert(
        0,
        {
            "id": "remote_vps_probe_passed",
            "kind": "json_fields_match",
            "path": "artifacts/deployment/remote-vps-probe-*.json",
            "conditions": [
                {"field": "status", "equals": "pass"},
                {"field": "returncode", "equals": 0},
            ],
        },
    )
    config_path.write_text(json.dumps(config), encoding="utf-8")

    result = module.generate_deployment_next_action(
        repo_root=repo,
        config_path=config_path,
        evidence_id="remote_vps_probe_passed",
        timestamp="2026-06-14T01:21:00Z",
    )

    assert result["status"] == "waiting_for_external_proof"
    assert result["missingEvidenceId"] == "remote_vps_probe_passed"
    assert result["command"] == "python3 scripts/remote_vps_probe.py --host info --profile local_dev"
    assert result["blockedByPlaceholders"] is False
    assert result["requiredExternalInputs"][0]["status"] == "missing"
    assert result["localPrerequisites"] == []
    assert result["operatorSequence"][0]["id"] == "probe_live_ssh"
    assert result["operatorSequence"][0]["expectedArtifact"] == "artifacts/deployment/remote-vps-probe-*.json"
    assert result["operatorSequence"][1]["id"] == "inspect_azure_network_if_probe_fails"
    assert "scripts/azure_ssh_diagnostics.py" in result["operatorSequence"][1]["command"]
    assert result["operatorSequence"][1]["expectedArtifact"] == "artifacts/deployment/azure-ssh-diagnostics-*.json"
    assert result["operatorSequence"][1]["requiredEnv"] == [
        "GETINFO_AZURE_RESOURCE_GROUP",
        "GETINFO_AZURE_VM_NAME",
        "GETINFO_VM_PUBLIC_IP",
        "GETINFO_SSH_SOURCE_CIDR",
    ]
    shell = Path(result["shellRunbookPath"]).read_text(encoding="utf-8")
    assert "GETINFO_REPO_URL:?" not in shell
    assert "GETINFO_VM_PUBLIC_IP:?" not in shell
    assert "scripts/remote_vps_probe.py --host info --profile local_dev" in shell


def test_deployment_next_action_resolves_placeholder_values_without_mutating_original_command(tmp_path: Path) -> None:
    module = _module()
    repo = tmp_path / "repo"
    config_path = _write_repo(repo)

    result = module.generate_deployment_next_action(
        repo_root=repo,
        config_path=config_path,
        evidence_id="remote_vps_single_receipt_complete",
        placeholder_values={
            "vm-public-ip": "203.0.113.10",
            "YOUR_REPO_URL": "https://example.test/getinformation-codex.git",
        },
        timestamp="2026-06-14T01:22:30Z",
    )

    assert result["command"] == "python3 scripts/remote_vps_deploy.py --host azureuser@<vm-public-ip> --repo-url <YOUR_REPO_URL>"
    assert result["resolvedCommand"] == (
        "python3 scripts/remote_vps_deploy.py --host azureuser@203.0.113.10 "
        "--repo-url https://example.test/getinformation-codex.git"
    )
    assert result["blockedByPlaceholders"] is False
    assert result["placeholders"] == []
    assert result["unresolvedPlaceholders"] == []
    assert result["appliedPlaceholderValues"] == {
        "<YOUR_REPO_URL>": "https://example.test/getinformation-codex.git",
        "<vm-public-ip>": "203.0.113.10",
    }
    assert result["status"] == "waiting_for_external_proof"
    markdown = Path(result["markdownPath"]).read_text(encoding="utf-8")
    assert "203.0.113.10" in markdown
    assert "https://example.test/getinformation-codex.git" in markdown


def test_deployment_next_action_blocks_on_missing_local_prerequisites_after_placeholders_resolve(tmp_path: Path) -> None:
    module = _module()
    repo = tmp_path / "repo"
    config_path = _write_repo(repo)
    handoff_path = repo / "artifacts" / "deployment" / "atlas-handoff-20260614T010000Z.json"
    handoff = json.loads(handoff_path.read_text(encoding="utf-8"))
    bundle = repo / "backups" / "runtime-bundles" / "bundle.tar.gz"
    ssh_key = repo / "secrets" / "missing_ed25519"
    handoff["operatorTaskPack"]["steps"][0]["command"] = (
        "python3 scripts/remote_vps_deploy.py "
        "--host azureuser@<vm-public-ip> "
        f"--ssh-key {ssh_key} "
        f"--bundle {bundle} "
        "--repo-url <YOUR_REPO_URL> "
        f"--repo-root {repo}"
    )
    handoff_path.write_text(json.dumps(handoff), encoding="utf-8")

    result = module.generate_deployment_next_action(
        repo_root=repo,
        config_path=config_path,
        evidence_id="remote_vps_single_receipt_complete",
        placeholder_values={
            "vm-public-ip": "203.0.113.10",
            "YOUR_REPO_URL": "https://example.test/getinformation-codex.git",
        },
        timestamp="2026-06-14T01:23:30Z",
    )

    assert result["blockedByPlaceholders"] is False
    assert result["status"] == "waiting_for_local_prerequisites"
    assert result["localPrerequisitesPassed"] is False
    assert result["missingLocalPrerequisites"] == [
        {"kind": "ssh_key", "path": str(ssh_key), "reason": "missing"},
        {"kind": "bundle", "path": str(bundle), "reason": "missing"},
    ]
    remediations = {item["kind"]: item for item in result["localPrerequisiteRemediations"]}
    assert remediations["ssh_key"]["command"] == (
        f"mkdir -p {ssh_key.parent} && "
        f"ssh-keygen -t ed25519 -C getinformation-azure -f {ssh_key} && "
        f"chmod 600 {ssh_key}"
    )
    assert remediations["bundle"]["command"] == (
        f"python3 scripts/export_runtime_bundle.py --output {bundle} --profile local_dev --repo-root {repo}"
    )
    markdown = Path(result["markdownPath"]).read_text(encoding="utf-8")
    assert "waiting_for_local_prerequisites" in markdown
    assert str(ssh_key) in markdown
    assert str(bundle) in markdown
    assert "ssh-keygen -t ed25519" in markdown
    assert "scripts/export_runtime_bundle.py" in markdown


def test_deployment_next_action_checks_relative_local_prerequisites_from_repo_root(
    tmp_path: Path, monkeypatch
) -> None:
    module = _module()
    repo = tmp_path / "repo"
    config_path = _write_repo(repo)
    handoff_path = repo / "artifacts" / "deployment" / "atlas-handoff-20260614T010000Z.json"
    bundle = repo / "backups" / "runtime-bundles" / "bundle.tar.gz"
    bundle.parent.mkdir(parents=True)
    bundle.write_bytes(b"bundle")
    ssh_key = repo / "secrets" / "missing_ed25519"
    handoff = json.loads(handoff_path.read_text(encoding="utf-8"))
    handoff["operatorTaskPack"]["steps"][0]["command"] = (
        "python3 scripts/remote_vps_deploy.py "
        "--host azureuser@<vm-public-ip> "
        f"--ssh-key {ssh_key} "
        "--bundle backups/runtime-bundles/bundle.tar.gz "
        "--repo-url <YOUR_REPO_URL> "
        "--repo-root ."
    )
    handoff_path.write_text(json.dumps(handoff), encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    result = module.generate_deployment_next_action(
        repo_root=repo,
        config_path=config_path,
        evidence_id="remote_vps_single_receipt_complete",
        placeholder_values={
            "vm-public-ip": "203.0.113.10",
            "YOUR_REPO_URL": "https://example.test/getinformation-codex.git",
        },
        timestamp="2026-06-14T01:24:30Z",
    )

    by_kind = {item["kind"]: item for item in result["localPrerequisites"]}
    assert by_kind["bundle"]["status"] == "pass"
    assert by_kind["bundle"]["resolvedPath"] == str(bundle)
    assert by_kind["repo_root"]["status"] == "pass"
    assert by_kind["repo_root"]["resolvedPath"] == str(repo)
    assert result["missingLocalPrerequisites"] == [
        {"kind": "ssh_key", "path": str(ssh_key), "reason": "missing"}
    ]
    assert result["localPrerequisiteRemediations"] == [
        {
            "kind": "ssh_key",
            "path": str(ssh_key),
            "resolvedPath": str(ssh_key),
            "reason": "missing",
            "command": (
                f"mkdir -p {ssh_key.parent} && "
                f"ssh-keygen -t ed25519 -C getinformation-azure -f {ssh_key} && "
                f"chmod 600 {ssh_key}"
            ),
        }
    ]


def test_deployment_next_action_reads_environment_placeholders_and_public_key(tmp_path: Path) -> None:
    module = _module()
    repo = tmp_path / "repo"
    config_path = _write_repo(repo)
    ssh_key = repo / "secrets" / "getinfo_azure_ed25519"
    ssh_key.parent.mkdir(parents=True)
    ssh_key.write_text("PRIVATE KEY SHOULD NOT APPEAR", encoding="utf-8")
    public_key = "ssh-ed25519 AAAATEST getinformation-azure"
    ssh_key.with_suffix(ssh_key.suffix + ".pub").write_text(public_key + "\n", encoding="utf-8")
    bundle = repo / "backups" / "runtime-bundles" / "bundle.tar.gz"
    bundle.parent.mkdir(parents=True)
    bundle.write_bytes(b"bundle")
    handoff_path = repo / "artifacts" / "deployment" / "atlas-handoff-20260614T010000Z.json"
    handoff = json.loads(handoff_path.read_text(encoding="utf-8"))
    handoff["operatorTaskPack"]["steps"][0]["command"] = (
        "python3 scripts/remote_vps_deploy.py "
        "--host azureuser@<vm-public-ip> "
        f"--ssh-key {ssh_key} "
        f"--bundle {bundle} "
        "--repo-url <YOUR_REPO_URL> "
        f"--repo-root {repo}"
    )
    handoff_path.write_text(json.dumps(handoff), encoding="utf-8")

    result = module.generate_deployment_next_action(
        repo_root=repo,
        config_path=config_path,
        evidence_id="remote_vps_single_receipt_complete",
        env={
            **os.environ,
            "GETINFO_REPO_URL": "https://example.test/getinformation-codex.git",
            "GETINFO_VM_PUBLIC_IP": "203.0.113.10",
        },
        timestamp="2026-06-14T01:25:30Z",
    )

    assert result["status"] == "waiting_for_external_proof"
    assert result["blockedByPlaceholders"] is False
    assert result["localPrerequisitesPassed"] is True
    assert result["resolvedCommand"] == (
        "python3 scripts/remote_vps_deploy.py --host azureuser@203.0.113.10 "
        f"--ssh-key {ssh_key} --bundle {bundle} "
        "--repo-url https://example.test/getinformation-codex.git "
        f"--repo-root {repo}"
    )
    assert result["appliedPlaceholderValues"] == {
        "<YOUR_REPO_URL>": "https://example.test/getinformation-codex.git",
        "<vm-public-ip>": "203.0.113.10",
    }
    assert result["placeholderValueSources"] == {
        "<YOUR_REPO_URL>": "env:GETINFO_REPO_URL",
        "<vm-public-ip>": "env:GETINFO_VM_PUBLIC_IP",
    }
    assert result["requiredExternalInputs"] == [
        {
            "placeholder": "<YOUR_REPO_URL>",
            "label": "Repository URL",
            "envNames": ["GETINFO_REPO_URL", "GETINFO_GIT_REPO_URL"],
            "status": "provided",
            "value": "https://example.test/getinformation-codex.git",
            "source": "env:GETINFO_REPO_URL",
        },
        {
            "placeholder": "<vm-public-ip>",
            "label": "Azure/VPS public IP",
            "envNames": ["GETINFO_VM_PUBLIC_IP", "AZURE_VM_PUBLIC_IP", "GETINFO_VPS_PUBLIC_IP"],
            "status": "provided",
            "value": "203.0.113.10",
            "source": "env:GETINFO_VM_PUBLIC_IP",
        },
    ]
    assert result["envExportCommand"] == (
        "export GETINFO_REPO_URL=https://example.test/getinformation-codex.git\n"
        "export GETINFO_VM_PUBLIC_IP=203.0.113.10"
    )
    assert result["publicSshKey"] == public_key
    assert result["publicSshKeyPath"] == str(ssh_key) + ".pub"
    assert result["operatorSequence"][2]["command"] == (
        f"ssh -i {ssh_key} -N -L 8765:127.0.0.1:8765 azureuser@${{GETINFO_VM_PUBLIC_IP}}"
    )
    assert Path(result["cloudInitPath"]).exists()
    cloud_init = Path(result["cloudInitPath"]).read_text(encoding="utf-8")
    assert cloud_init.startswith("#cloud-config")
    assert "name: azureuser" in cloud_init
    assert public_key in cloud_init
    assert "python3-venv" in cloud_init
    assert "git" in cloud_init
    assert "PRIVATE KEY SHOULD NOT APPEAR" not in cloud_init
    assert Path(result["azureProvisionRunbookPath"]).exists()
    azure_shell = Path(result["azureProvisionRunbookPath"]).read_text(encoding="utf-8")
    assert public_key in azure_shell
    assert "az vm create" in azure_shell
    assert "--nsg-rule NONE" in azure_shell
    assert "az network nsg rule create" in azure_shell
    assert "--source-address-prefixes \"${GETINFO_SSH_SOURCE_CIDR}\"" in azure_shell
    assert "--ssh-key-values" in azure_shell
    assert str(ssh_key) not in azure_shell
    assert "PRIVATE KEY SHOULD NOT APPEAR" not in azure_shell
    shell = Path(result["shellRunbookPath"]).read_text(encoding="utf-8")
    assert public_key in shell
    assert "PRIVATE KEY SHOULD NOT APPEAR" not in shell
    assert "--host azureuser@${GETINFO_VM_PUBLIC_IP}" in shell
    assert "--repo-url ${GETINFO_REPO_URL}" in shell
    serialized = json.dumps(result)
    assert "PRIVATE KEY SHOULD NOT APPEAR" not in serialized


def test_deployment_next_action_cli_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/deployment_next_action.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "--evidence-id" in result.stdout
    assert "--config" in result.stdout
    assert "--placeholder" in result.stdout
