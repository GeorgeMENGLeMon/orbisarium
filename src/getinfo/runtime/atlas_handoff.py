from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _acceptance_command(
    *,
    vm_sku: str,
    monthly_cap_usd: float,
    include_managed_postgres: bool,
    include_public_ip: bool,
) -> str:
    parts = [
        "python scripts/deployment_acceptance.py",
        "  --profile vps_public",
        "  --repo-root /opt/getinformation/repo",
        "  --require-rclone",
        "  --require-postgres-client",
        "  --include-secrets-inventory",
        "  --require-ai-secrets",
        "  --require-search-secrets",
        "  --include-cost-guard",
        "  --azure-region eastus2",
        f"  --azure-vm-sku {vm_sku}",
        "  --azure-disk-gib 64",
        "  --azure-blob-gib 20",
        f"  --azure-monthly-cap-usd {monthly_cap_usd:g}",
        "  --include-health",
        "  --webui-url http://127.0.0.1:8765",
        "  --require-webui",
    ]
    if include_managed_postgres:
        parts.insert(9, "  --azure-include-managed-postgres")
    if not include_public_ip:
        parts.insert(10 if include_managed_postgres else 9, "  --azure-no-public-ip")
    return " \\\n".join(parts)


def _remote_deploy_command(
    *,
    runtime_bundle: str,
    repo_url: str,
    ssh_host: str,
    ssh_key: str,
    validate_only: bool = False,
) -> str:
    parts = [
        "python3 scripts/remote_vps_deploy.py",
        f"  --host {ssh_host}",
        f"  --ssh-key {ssh_key}",
        f"  --bundle {runtime_bundle}",
        f"  --repo-url {repo_url}",
        "  --local-profile local_dev",
        "  --repo-root /Users/mengqingliu/Project/GetInformation/getinformation-codex",
    ]
    if validate_only:
        parts.insert(1, "  --validate-only")
    return " \\\n".join(parts)


def _remote_suite_command(
    *,
    runtime_bundle: str,
    repo_url: str,
    ssh_host: str,
    ssh_key: str,
    validate_only: bool = False,
) -> str:
    parts = [
        "python3 scripts/remote_acceptance_suite.py",
        f"  --host {ssh_host}",
        f"  --ssh-key {ssh_key}",
        f"  --bundle {runtime_bundle}",
        f"  --repo-url {repo_url}",
        "  --local-profile local_dev",
        "  --repo-root /Users/mengqingliu/Project/GetInformation/getinformation-codex",
    ]
    if validate_only:
        parts.insert(1, "  --validate-only")
    return " \\\n".join(parts)


def _looks_placeholder(value: str) -> bool:
    stripped = value.strip()
    return not stripped or "<" in stripped or ">" in stripped or stripped in {"<YOUR_REPO_URL>", "<repo-url>"}


def _execution_readiness(
    *,
    repo: Path,
    runtime_bundle: str,
    repo_url: str,
    deploy_command: str,
    ssh_key: str,
) -> dict[str, Any]:
    blockers: list[str] = []
    if "<vm-public-ip>" in deploy_command:
        blockers.append("placeholder_host")
    if _looks_placeholder(repo_url):
        blockers.append("placeholder_repo_url")
    if _looks_placeholder(ssh_key):
        blockers.append("placeholder_ssh_key")
    elif not Path(ssh_key).expanduser().exists():
        blockers.append("missing_ssh_key")
    if _looks_placeholder(runtime_bundle):
        blockers.append("placeholder_bundle")
    else:
        bundle_path = Path(runtime_bundle).expanduser()
        if not bundle_path.is_absolute():
            bundle_path = repo / bundle_path
        if not bundle_path.exists():
            blockers.append("missing_bundle")
    return {
        "readyForExecution": not blockers,
        "blockers": blockers,
    }


def _webui_proof(*, ssh_host: str, ssh_key: str) -> dict[str, str]:
    tunnel_command = f"ssh -N -L 8765:127.0.0.1:8765 -i {ssh_key} {ssh_host}"
    acceptance_command = (
        "python3 scripts/webui_remote_acceptance.py "
        "--profile vps_public "
        "--webui-url http://127.0.0.1:8765 "
        "--allow-loopback"
    )
    return {
        "tunnelCommand": tunnel_command,
        "acceptanceCommand": acceptance_command,
    }


def _remote_acceptance_validation_command(*, ssh_host: str, ssh_key: str) -> str:
    return (
        "python3 scripts/remote_vps_acceptance.py "
        "--validate-only "
        f"--host {ssh_host} "
        f"--ssh-key {ssh_key} "
        "--local-profile local_dev"
    )


def _proof_verification_command() -> str:
    return (
        "python3 scripts/verify_deployment_proof.py "
        "artifacts/deployment "
        "--profile local_dev "
        "--repo-root /Users/mengqingliu/Project/GetInformation/getinformation-codex"
    )


def _operator_task_pack(
    *,
    repo: Path,
    home: Path,
    monthly_cap_usd: float,
    handoff_path: Path,
    remote_deploy_validation_command: str,
    remote_suite_validation_command: str,
    remote_deploy_command: str,
    remote_suite_command: str,
    proof_verification_command: str,
    webui_proof: dict[str, str],
) -> dict[str, Any]:
    return {
        "executionMode": "sequential_proof_return",
        "sharedContext": {
            "objective": "produce_real_remote_vps_and_webui_proof",
            "repo": str(repo),
            "runtimeHome": str(home),
            "profile": "vps_public",
            "localProfile": "local_dev",
            "doNotFakeProof": True,
        },
        "runnerCommand": f"python3 scripts/run_atlas_task_pack.py --handoff {handoff_path} --dry-run",
        "steps": [
            {
                "id": "validate_local_inputs",
                "runOn": "local_mac",
                "command": remote_suite_validation_command,
                "successCriteria": ["command_exit_zero", "no_placeholder_host", "bundle_exists", "ssh_key_exists"],
            },
            {
                "id": "create_or_confirm_azure_resources",
                "runOn": "azure_portal_or_atlas",
                "command": "Create or confirm the VM/storage/network described in this handoff; do not open WebUI/Postgres publicly.",
                "successCriteria": [
                    "ssh_22_only_from_user_ip",
                    f"portal_estimate_below_{monthly_cap_usd:g}_usd",
                    "ubuntu_24_04_vm_ready",
                ],
            },
            {
                "id": "run_remote_acceptance_suite",
                "runOn": "local_mac",
                "command": remote_suite_command,
                "expectedArtifacts": [
                    "remote-acceptance-suite-*.json",
                    "remote-vps-deploy-*.json",
                    "remote-vps-acceptance-*.json",
                    "vps-acceptance-*.json",
                    "webui-remote-acceptance-*.json",
                    "deployment-proof-verification-*.json",
                ],
                "successCriteria": ["suite_status_pass", "completeProof_true", "imported_vps_acceptance", "imported_webui_acceptance"],
            },
            {
                "id": "run_remote_vps_deploy",
                "runOn": "local_mac",
                "command": remote_deploy_command,
                "expectedArtifacts": [
                    "remote-vps-deploy-*.json",
                    "remote-vps-acceptance-*.json",
                    "vps-acceptance-*.json",
                    "webui-remote-acceptance-*.json",
                ],
                "successCriteria": ["remote_acceptance_pass", "imported_vps_acceptance", "imported_webui_acceptance"],
            },
            {
                "id": "verify_deployment_proof",
                "runOn": "local_mac",
                "command": proof_verification_command,
                "mustProduceCompleteProof": True,
                "successCriteria": ["status_pass", "completeProof_true"],
            },
            {
                "id": "open_webui_tunnel",
                "runOn": "local_mac",
                "command": webui_proof["tunnelCommand"],
                "successCriteria": ["localhost_8765_forwards_to_vps_webui"],
            },
            {
                "id": "run_webui_remote_acceptance",
                "runOn": "local_mac",
                "command": webui_proof["acceptanceCommand"],
                "expectedArtifacts": ["webui-remote-acceptance-*.json"],
                "successCriteria": ["status_pass", "profile_vps_public", "source_monitor_available"],
            },
            {
                "id": "refresh_goal_status",
                "runOn": "local_mac",
                "command": "python3 scripts/goal_loop_status.py",
                "successCriteria": ["deployment_ops_migration_production_ready", "webui_monitoring_production_ready"],
            },
        ],
        "completionGate": {
            "command": remote_suite_command,
            "requiresCompleteProof": True,
            "forbiddenSubstitutes": ["validate_only_receipt", "local_acceptance_only", "manual_screenshot_only"],
            "fallbackCommand": proof_verification_command,
        },
    }


def _manifest(
    *,
    created_at: str,
    repo: Path,
    home: Path,
    vm_sku: str,
    monthly_cap_usd: float,
    include_managed_postgres: bool,
    include_public_ip: bool,
    runtime_bundle: str,
    repo_url: str,
    ssh_host: str,
    ssh_key: str,
) -> dict[str, Any]:
    acceptance_command = _acceptance_command(
        vm_sku=vm_sku,
        monthly_cap_usd=monthly_cap_usd,
        include_managed_postgres=include_managed_postgres,
        include_public_ip=include_public_ip,
    )
    remote_deploy_validation_command = _remote_deploy_command(
        runtime_bundle=runtime_bundle,
        repo_url=repo_url,
        ssh_host=ssh_host,
        ssh_key=ssh_key,
        validate_only=True,
    )
    remote_suite_validation_command = _remote_suite_command(
        runtime_bundle=runtime_bundle,
        repo_url=repo_url,
        ssh_host=ssh_host,
        ssh_key=ssh_key,
        validate_only=True,
    )
    remote_deploy_command = _remote_deploy_command(
        runtime_bundle=runtime_bundle,
        repo_url=repo_url,
        ssh_host=ssh_host,
        ssh_key=ssh_key,
    )
    remote_suite_command = _remote_suite_command(
        runtime_bundle=runtime_bundle,
        repo_url=repo_url,
        ssh_host=ssh_host,
        ssh_key=ssh_key,
    )
    execution_readiness = _execution_readiness(
        repo=repo,
        runtime_bundle=runtime_bundle,
        repo_url=repo_url,
        deploy_command=remote_deploy_command,
        ssh_key=ssh_key,
    )
    webui_proof = _webui_proof(ssh_host=ssh_host, ssh_key=ssh_key)
    proof_verification_command = _proof_verification_command()
    handoff_path = home / "artifacts" / "deployment" / f"atlas-handoff-{_artifact_stamp(created_at)}.json"
    return {
        "schemaVersion": 1,
        "status": "ready",
        "createdAt": created_at,
        "targetExecutor": "Atlas / ChatGPT Agent Mode",
        "subscription": "Azure for Students",
        "repo": str(repo),
        "runtimeHome": str(home),
        "handoffInputs": {
            "runtimeBundle": runtime_bundle,
            "repoUrl": repo_url,
            "sshHost": ssh_host,
            "sshKey": ssh_key,
        },
        "azure": {
            "region": "East US 2",
            "resourceGroup": "rg-getinformation-student-prod",
            "tags": {
                "project": "getinformation",
                "owner": "mengqingliu",
                "env": "student-prod",
                "cost_profile": "student-low-cost",
                "runtime": "vps_public",
            },
            "vm": {
                "name": "vm-getinfo-student-01",
                "image": "Ubuntu Server 24.04 LTS",
                "preferredSku": vm_sku,
                "fallbackSku": "Standard_B2pts_v2",
                "username": "azureuser",
                "osDisk": "64 GiB Standard SSD LRS",
            },
            "database": {
                "preferred": "PostgreSQL Flexible Server B1MS only if free-service eligible or under cap",
                "fallback": "local PostgreSQL or SQLite-first runtime on VM",
                "publicAccess": False,
                "includeManagedPostgresInCostGuard": include_managed_postgres,
            },
            "storage": {
                "type": "Azure Blob Storage LRS Hot",
                "containers": ["backups", "artifacts", "reports", "media"],
                "publicAccess": False,
            },
        },
        "hardStops": {
            "monthlyEstimateUsd": monthly_cap_usd,
            "stopIfPortalEstimateAboveUsd": monthly_cap_usd,
            "doNotCreate": [
                "AKS",
                "Azure Bastion",
                "NAT Gateway",
                "Load Balancer",
                "Application Gateway",
                "GPU VM",
                "Windows VM",
                "Premium disks",
                "General Purpose PostgreSQL",
                "Memory Optimized PostgreSQL",
                "public WebUI",
                "public PostgreSQL",
            ],
        },
        "executionReadiness": execution_readiness,
        "webuiProof": webui_proof,
        "network": {
            "sshInbound": "Allow 22/tcp only from the user's current public IP",
            "forbiddenPublicPorts": ["5432/tcp", "8000/tcp", "8765/tcp"],
            "webuiBind": "127.0.0.1:8765",
            "webuiAccess": "ssh -L 8765:127.0.0.1:8765 azureuser@<vm-public-ip>",
            "includePublicIpInCostGuard": include_public_ip,
        },
        "budgets": {
            "monthlyAlertsUsd": [4, 6, 8, 10],
            "monthlyCapUsd": monthly_cap_usd,
            "note": "Alerts do not auto-stop resources; Atlas must confirm the Portal estimate before creation.",
        },
        "secrets": {
            "envFile": "/opt/getinformation/secrets/env/getinformation.env",
            "requiredOrOptional": [
                "CPA_API_KEY",
                "CPA_BASE_URL",
                "BRAVE_SEARCH_API_KEY",
                "FEISHU_WEBHOOK_URL",
                "GETINFO_DATABASE_URL",
                "GETINFO_RCLONE_REMOTE",
            ],
            "forbiddenInRepoOrArtifacts": ["API keys", "Codex auth", "browser cookies", "Zhihu login profiles"],
        },
        "commands": {
            "bootstrap": [
                "cd /opt/getinformation/repo",
                "python3 -m venv .venv",
                "source .venv/bin/activate",
                "pip install -U pip",
                "pip install -e . pytest",
                "python scripts/bootstrap_runtime.py --profile vps_public",
            ],
            "preflight": [
                "python scripts/runtime_readiness.py --profile vps_public --repo-root /opt/getinformation/repo --require-rclone --require-postgres-client",
                "python scripts/azure_student_cost_guard.py --profile vps_public --repo-root /opt/getinformation/repo --region eastus2 --vm-sku "
                + vm_sku
                + f" --disk-gib 64 --blob-gib 20 --monthly-cap-usd {monthly_cap_usd:g}",
                "python scripts/runtime_doctor.py --profile vps_public --repo-root /opt/getinformation/repo",
            ],
            "systemd": [
                "python scripts/install_systemd_units.py --profile vps_public",
                "sudo systemctl daemon-reload",
                "sudo systemctl enable --now getinfo-webui.service",
                "sudo systemctl enable --now getinfo-daily-heavy.timer getinfo-opportunity-watch.timer getinfo-exploration.timer getinfo-experiments.timer getinfo-backup.timer getinfo-report-push.timer getinfo-health.timer",
            ],
            "acceptance": [acceptance_command],
            "localProofValidation": [remote_suite_validation_command, remote_deploy_validation_command],
            "localProofReturn": [
                remote_suite_command,
                remote_deploy_command,
                "python3 scripts/goal_loop_status.py",
            ],
        },
        "proofReturn": {
            "preferredCommand": "remote_acceptance_suite",
            "validationCommand": "remote_acceptance_suite --validate-only",
            "legacyCommand": "remote_vps_deploy",
            "legacyValidationCommand": "remote_vps_deploy --validate-only",
            "proofVerificationCommand": proof_verification_command,
            "acceptanceValidationCommand": _remote_acceptance_validation_command(
                ssh_host=ssh_host,
                ssh_key=ssh_key,
            ),
            "expectedArtifacts": [
                "remote-acceptance-suite-*.json",
                "remote-vps-deploy-*.json",
                "remote-vps-acceptance-*.json",
                "vps-acceptance-*.json",
                "webui-remote-acceptance-*.json",
                "deployment-proof-verification-*.json",
            ],
            "remoteAcceptanceSuiteContract": {
                "artifactPattern": "remote-acceptance-suite-*.json",
                "sameFileRequired": True,
                "conditions": [
                    {"field": "status", "equals": "pass"},
                    {"field": "deployment.status", "equals": "pass"},
                    {"field": "deployment.proofVerification.status", "equals": "pass"},
                    {"field": "deployment.proofVerification.completeProof", "equals": True},
                ],
            },
            "remoteAcceptanceReceiptContract": {
                "artifactPattern": "remote-vps-acceptance-*.json",
                "sameFileRequired": True,
                "conditions": [
                    {"field": "status", "equals": "pass"},
                    {"field": "preflight.status", "equals": "pass"},
                    {"field": "remote.status", "equals": "pass"},
                    {"field": "import.importedCount", "min": 2},
                ],
            },
            "vpsAcceptanceArtifactContract": {
                "artifactPattern": "vps-acceptance-*.json",
                "sameFileRequired": True,
                "conditions": [
                    {"field": "status", "equals": "pass"},
                    {"field": "profile", "equals": "vps_public"},
                ],
            },
            "webuiRemoteAcceptanceArtifactContract": {
                "artifactPattern": "webui-remote-acceptance-*.json",
                "sameFileRequired": True,
                "conditions": [
                    {"field": "status", "equals": "pass"},
                    {"field": "profile", "equals": "vps_public"},
                ],
            },
            "productionProofRule": (
                "remote_acceptance_suite is the preferred top-level proof receipt. "
                "remote-vps-deploy is kept as a legacy operator run record; production proof still "
                "requires nested remote acceptance status=pass and imported vps_public "
                "VPS/WebUI acceptance artifacts."
            ),
        },
        "operatorTaskPack": _operator_task_pack(
            repo=repo,
            home=home,
            monthly_cap_usd=monthly_cap_usd,
            handoff_path=handoff_path,
            remote_deploy_validation_command=remote_deploy_validation_command,
            remote_suite_validation_command=remote_suite_validation_command,
            remote_deploy_command=remote_deploy_command,
            remote_suite_command=remote_suite_command,
            proof_verification_command=proof_verification_command,
            webui_proof=webui_proof,
        ),
        "sourceDocuments": [
            "docs/operations/azure-student-atlas-deployment-report-2026-06-12.md",
            "docs/operations/portable-runtime-runbook.md",
        ],
    }


def _render_markdown(manifest: dict[str, Any]) -> str:
    command = manifest["commands"]["acceptance"][0]
    local_validation = manifest["commands"]["localProofValidation"][0]
    local_proof = manifest["commands"]["localProofReturn"][0]
    blocked = "\n".join(f"- {item}" for item in manifest["hardStops"]["doNotCreate"])
    artifacts = "\n".join(f"- `{item}`" for item in manifest["proofReturn"]["expectedArtifacts"])
    readiness = manifest.get("executionReadiness", {})
    blockers = readiness.get("blockers") if isinstance(readiness.get("blockers"), list) else []
    blocker_lines = "\n".join(f"- `{item}`" for item in blockers) or "- none"
    handoff_inputs = manifest.get("handoffInputs", {}) if isinstance(manifest.get("handoffInputs"), dict) else {}
    runtime_bundle = str(handoff_inputs.get("runtimeBundle") or "backups/runtime-bundles/getinformation-runtime-<timestamp>.tar.gz")
    repo_url = str(handoff_inputs.get("repoUrl") or "<YOUR_REPO_URL>")
    ssh_host = str(handoff_inputs.get("sshHost") or "azureuser@<vm-public-ip>")
    ssh_key = str(handoff_inputs.get("sshKey") or "~/.ssh/getinfo_azure_ed25519")
    webui_proof = manifest.get("webuiProof", {}) if isinstance(manifest.get("webuiProof"), dict) else {}
    tunnel_command = str(webui_proof.get("tunnelCommand") or f"ssh -N -L 8765:127.0.0.1:8765 -i {ssh_key} {ssh_host}")
    webui_acceptance_command = str(
        webui_proof.get("acceptanceCommand")
        or "python3 scripts/webui_remote_acceptance.py --profile vps_public --webui-url http://127.0.0.1:8765 --allow-loopback"
    )
    proof_return = manifest.get("proofReturn", {}) if isinstance(manifest.get("proofReturn"), dict) else {}
    remote_contract = (
        proof_return.get("remoteAcceptanceReceiptContract")
        if isinstance(proof_return.get("remoteAcceptanceReceiptContract"), dict)
        else {}
    )
    suite_contract = (
        proof_return.get("remoteAcceptanceSuiteContract")
        if isinstance(proof_return.get("remoteAcceptanceSuiteContract"), dict)
        else {}
    )
    def render_conditions(contract: dict[str, Any]) -> list[str]:
        rendered: list[str] = []
        conditions = contract.get("conditions", []) if isinstance(contract.get("conditions"), list) else []
        for condition in conditions:
            if not isinstance(condition, dict):
                continue
            field = str(condition.get("field") or "")
            if "equals" in condition:
                rendered.append(f"`{field} == {json.dumps(condition.get('equals'))}`")
            elif "min" in condition:
                rendered.append(f"`{field} >= {condition.get('min')}`")
        return rendered

    remote_contract_lines = "\n".join(f"- {item}" for item in render_conditions(remote_contract)) or "- no structured conditions"
    suite_contract_lines = "\n".join(f"- {item}" for item in render_conditions(suite_contract)) or "- no structured suite conditions"

    imported_contract_lines: list[str] = []
    for key in ["vpsAcceptanceArtifactContract", "webuiRemoteAcceptanceArtifactContract"]:
        contract = proof_return.get(key)
        if not isinstance(contract, dict):
            continue
        artifact_pattern = str(contract.get("artifactPattern") or "")
        conditions = render_conditions(contract)
        if artifact_pattern and conditions:
            imported_contract_lines.append(f"- `{artifact_pattern}`: {', '.join(conditions)}")
    imported_contracts = "\n".join(imported_contract_lines) or "- no structured imported acceptance contracts"
    acceptance_validation_command = str(
        proof_return.get("acceptanceValidationCommand")
        if isinstance(proof_return, dict)
        else ""
    )
    proof_verification_command = str(proof_return.get("proofVerificationCommand") or _proof_verification_command())
    task_pack = manifest.get("operatorTaskPack", {}) if isinstance(manifest.get("operatorTaskPack"), dict) else {}
    task_steps = task_pack.get("steps") if isinstance(task_pack.get("steps"), list) else []
    runner_command = str(task_pack.get("runnerCommand") or "")
    task_lines: list[str] = []
    for step in task_steps:
        if not isinstance(step, dict):
            continue
        expected_artifacts = step.get("expectedArtifacts")
        artifact_suffix = ""
        if isinstance(expected_artifacts, list) and expected_artifacts:
            artifact_suffix = " -> " + ", ".join(f"`{item}`" for item in expected_artifacts)
        task_lines.append(
            f"- `{step.get('id')}` on `{step.get('runOn')}`: `{step.get('command')}`{artifact_suffix}"
        )
    rendered_task_pack = "\n".join(task_lines) or "- no structured task pack"
    completion_gate = task_pack.get("completionGate", {}) if isinstance(task_pack.get("completionGate"), dict) else {}
    forbidden_substitutes = completion_gate.get("forbiddenSubstitutes")
    forbidden_line = json.dumps(forbidden_substitutes if isinstance(forbidden_substitutes, list) else [], ensure_ascii=False)
    return f"""# Atlas Azure Student Handoff

Created: {manifest['createdAt']}

## Target

- Subscription: {manifest['subscription']}
- Region: {manifest['azure']['region']}
- Resource group: {manifest['azure']['resourceGroup']}
- VM: {manifest['azure']['vm']['preferredSku']} / Ubuntu 24.04 LTS
- Monthly cap: USD {manifest['hardStops']['monthlyEstimateUsd']:g}

## Hard Stops

Do not create these resources:

{blocked}

Stop and ask if the Azure Portal monthly estimate is above USD {manifest['hardStops']['monthlyEstimateUsd']:g}.

## Network

- SSH: {manifest['network']['sshInbound']}
- Forbidden public ports: {', '.join(manifest['network']['forbiddenPublicPorts'])}
- WebUI access: `{manifest['network']['webuiAccess']}`

## Final Acceptance Command

```bash
{command}
```

The command writes `artifacts/deployment/acceptance-*.json` and fails if any
required stage fails.

## Local Deploy Validation

- readyForExecution: {str(bool(readiness.get('readyForExecution'))).lower()}
- blockers:
{blocker_lines}

Before running the real SSH deploy, validate local inputs:

```bash
{local_validation}
```

If this fails, fix the host, SSH key, runtime bundle, or repo URL before
attempting the deploy.

Validate the standalone remote acceptance inputs as a non-production receipt:

```bash
{acceptance_validation_command}
```

## Regenerate Ready Handoff

After the Azure VM exists and the SSH key has been created locally, regenerate
this handoff with concrete values:

```bash
python3 scripts/generate_atlas_handoff.py \
  --profile local_dev \
  --runtime-bundle {runtime_bundle} \
  --repo-url {repo_url} \
  --ssh-host {ssh_host} \
  --ssh-key {ssh_key}
```

## Local Deploy And Proof Return

After Atlas creates the VM and SSH works from the local Mac, run:

```bash
{local_proof}
{proof_verification_command}
python3 scripts/goal_loop_status.py
```

Expected proof artifacts:

{artifacts}

`remote-acceptance-suite-*.json` is the preferred top-level proof receipt.
It counts as production evidence only when the nested remote acceptance passes,
the imported `vps-acceptance-*.json` and `webui-remote-acceptance-*.json`
artifacts exist with `profile=vps_public`, and deployment proof verification
reports `completeProof=true`.

Single-file remote acceptance suite contract:

{suite_contract_lines}

Single-file remote acceptance contract:

The local goal loop requires one `remote-vps-acceptance-*.json` file to satisfy
all of these conditions in the same artifact:

{remote_contract_lines}

Single-file imported acceptance contracts:

{imported_contracts}

## Remote WebUI Proof

Open an SSH tunnel from the local Mac:

```bash
{tunnel_command}
```

In a second terminal, run the WebUI acceptance check through the tunnel:

```bash
{webui_acceptance_command}
```

## Agent Execution Task Pack

executionMode: `{task_pack.get('executionMode', '')}`

Preview the selected task-pack step:

```bash
{runner_command}
```

{rendered_task_pack}

completionGate: `{completion_gate.get('command', proof_verification_command)}`

forbiddenSubstitutes: `{forbidden_line}`
"""


def generate_atlas_handoff(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    vm_sku: str = "Standard_B2ats_v2",
    monthly_cap_usd: float = 10.0,
    include_managed_postgres: bool = False,
    include_public_ip: bool = True,
    runtime_bundle: str = "backups/runtime-bundles/getinformation-runtime-<timestamp>.tar.gz",
    repo_url: str = "<YOUR_REPO_URL>",
    ssh_host: str = "azureuser@<vm-public-ip>",
    ssh_key: str = "~/.ssh/getinfo_azure_ed25519",
    timestamp: str | None = None,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    created_at = timestamp or utc_now()
    manifest = _manifest(
        created_at=created_at,
        repo=repo,
        home=profile.paths["home"],
        vm_sku=vm_sku,
        monthly_cap_usd=monthly_cap_usd,
        include_managed_postgres=include_managed_postgres,
        include_public_ip=include_public_ip,
        runtime_bundle=runtime_bundle,
        repo_url=repo_url,
        ssh_host=ssh_host,
        ssh_key=ssh_key,
    )
    artifact_dir = profile.paths["home"] / "artifacts" / "deployment"
    stamp = _artifact_stamp(created_at)
    json_path = artifact_dir / f"atlas-handoff-{stamp}.json"
    markdown_path = artifact_dir / f"atlas-handoff-{stamp}.md"
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    markdown_path.write_text(_render_markdown(manifest), encoding="utf-8")
    return {
        "status": "ready",
        "profile": profile.name,
        "jsonPath": str(json_path),
        "markdownPath": str(markdown_path),
    }
