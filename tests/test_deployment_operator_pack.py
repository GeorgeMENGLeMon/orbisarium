from __future__ import annotations

import json
import subprocess
import sys
import tarfile
from pathlib import Path

from getinfo.runtime.deployment_operator_pack import create_deployment_operator_pack


def _write_next_action(repo: Path) -> Path:
    deployment = repo / "artifacts" / "deployment"
    deployment.mkdir(parents=True)
    ssh_key = repo / "secrets" / "getinfo_azure_ed25519"
    ssh_key.parent.mkdir(parents=True)
    ssh_key.write_text("-----BEGIN OPENSSH PRIVATE KEY-----\nPRIVATE KEY SHOULD NOT APPEAR\n", encoding="utf-8")
    ssh_key.with_suffix(ssh_key.suffix + ".pub").write_text("ssh-ed25519 AAAATEST getinformation-azure\n", encoding="utf-8")
    files = {
        "markdownPath": deployment / "deployment-next-action.md",
        "azureProvisionRunbookPath": deployment / "deployment-next-action.azure-provision.sh",
        "cloudInitPath": deployment / "deployment-next-action.cloud-init.yaml",
        "shellRunbookPath": deployment / "deployment-next-action.sh",
    }
    files["markdownPath"].write_text("# Deployment Next Action\n", encoding="utf-8")
    files["azureProvisionRunbookPath"].write_text(
        "#!/usr/bin/env bash\naz vm create --nsg-rule NONE\naz network nsg rule create --destination-port-ranges 22\n",
        encoding="utf-8",
    )
    files["cloudInitPath"].write_text("#cloud-config\n", encoding="utf-8")
    files["shellRunbookPath"].write_text(
        "#!/usr/bin/env bash\npython3 scripts/remote_vps_deploy.py --ssh-key "
        f"{ssh_key} --host azureuser@${{GETINFO_VM_PUBLIC_IP}}\n",
        encoding="utf-8",
    )
    payload = {
        "schemaVersion": 1,
        "status": "waiting_for_inputs",
        "proofStatus": "not_proof",
        "repo": str(repo),
        "missingEvidenceId": "remote_vps_single_receipt_complete",
        "publicSshKey": "ssh-ed25519 AAAATEST getinformation-azure",
        "publicSshKeyPath": str(ssh_key) + ".pub",
        "azureProvisionInputs": [
            {"name": "GETINFO_AZURE_RESOURCE_GROUP", "required": True, "status": "missing", "value": ""},
            {"name": "GETINFO_AZURE_VM_NAME", "required": True, "status": "missing", "value": ""},
            {"name": "GETINFO_SSH_SOURCE_CIDR", "required": True, "status": "missing", "value": ""},
            {"name": "GETINFO_AZURE_LOCATION", "required": False, "status": "default", "value": "eastus2"},
        ],
        "requiredExternalInputs": [
            {
                "placeholder": "<YOUR_REPO_URL>",
                "label": "Repository URL",
                "envNames": ["GETINFO_REPO_URL"],
                "status": "missing",
                "value": "",
            },
            {
                "placeholder": "<vm-public-ip>",
                "label": "Azure/VPS public IP",
                "envNames": ["GETINFO_VM_PUBLIC_IP"],
                "status": "missing",
                "value": "",
            },
        ],
        "operatorSequence": [
            {"id": "provision_azure_vm", "runOn": "local_operator", "command": str(files["azureProvisionRunbookPath"])},
            {"id": "deploy_runtime_and_import_remote_acceptance", "runOn": "local_operator", "command": str(files["shellRunbookPath"])},
            {
                "id": "open_private_webui_tunnel",
                "runOn": "local_operator",
                "command": f"ssh -i {ssh_key} -N -L 8765:127.0.0.1:8765 azureuser@${{GETINFO_VM_PUBLIC_IP}}",
            },
            {"id": "verify_deployment_proof", "runOn": "local_operator", "command": "python3 scripts/verify_deployment_proof.py artifacts/deployment"},
        ],
        **{key: str(value) for key, value in files.items()},
    }
    path = deployment / "deployment-next-action-20260614T100000Z.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def test_create_deployment_operator_pack_includes_safe_handoff_files_without_private_key(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    next_action = _write_next_action(repo)

    result = create_deployment_operator_pack(
        repo_root=repo,
        next_action_path=next_action,
        timestamp="2026-06-14T10:05:00Z",
    )

    assert result["status"] == "ready_for_operator"
    assert result["proofStatus"] == "not_proof"
    assert result["secretScan"]["status"] == "pass"
    assert result["operatorSequenceCount"] == 4
    pack_dir = Path(result["packDir"])
    assert (pack_dir / "README.md").exists()
    assert (pack_dir / "env.template").exists()
    assert (pack_dir / "operator-sequence.json").exists()
    assert (pack_dir / "public-ssh-key.pub").read_text(encoding="utf-8").startswith("ssh-ed25519")
    assert Path(result["tarPath"]).exists()
    serialized = "\n".join(path.read_text(encoding="utf-8") for path in pack_dir.rglob("*") if path.is_file())
    assert "BEGIN OPENSSH PRIVATE KEY" not in serialized
    assert "PRIVATE KEY SHOULD NOT APPEAR" not in serialized
    assert "GETINFO_SSH_SOURCE_CIDR" in (pack_dir / "env.template").read_text(encoding="utf-8")
    assert "open_private_webui_tunnel" in (pack_dir / "README.md").read_text(encoding="utf-8")
    with tarfile.open(result["tarPath"], "r:gz") as tar:
        names = tar.getnames()
    assert any(name.endswith("manifest.json") for name in names)


def test_deployment_operator_pack_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/deployment_operator_pack.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "--next-action" in result.stdout
