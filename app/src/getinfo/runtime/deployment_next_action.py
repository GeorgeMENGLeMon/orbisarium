from __future__ import annotations

import json
import os
import re
import shlex
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.goal_loop import run_goal_loop_status
from getinfo.utils import utc_now


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _placeholder_tokens(command: str) -> list[str]:
    return sorted(set(re.findall(r"<[^>]+>", command)))


def _normalize_placeholder_key(key: str) -> str:
    stripped = key.strip()
    if stripped.startswith("<") and stripped.endswith(">"):
        return stripped
    return f"<{stripped}>"


def _default_placeholder_values(env: Mapping[str, str] | None) -> tuple[dict[str, str], dict[str, str]]:
    values: dict[str, str] = {}
    sources: dict[str, str] = {}
    env_map = env or {}
    for placeholder, _, names in _external_input_specs():
        for name in names:
            value = str(env_map.get(name) or "").strip()
            if value:
                values[placeholder] = value
                sources[placeholder] = f"env:{name}"
                break
    return values, sources


def _merge_placeholder_values(
    explicit: dict[str, str] | None,
    *,
    env: Mapping[str, str] | None,
) -> tuple[dict[str, str], dict[str, str]]:
    values, sources = _default_placeholder_values(env)
    for raw_key, value in (explicit or {}).items():
        key = _normalize_placeholder_key(str(raw_key))
        values[key] = str(value)
        sources[key] = "explicit"
    return values, sources


def _resolve_command(command: str, placeholder_values: dict[str, str] | None) -> tuple[str, dict[str, str], list[str]]:
    resolved = command
    applied: dict[str, str] = {}
    for raw_key, value in (placeholder_values or {}).items():
        key = _normalize_placeholder_key(str(raw_key))
        if key in resolved:
            resolved = resolved.replace(key, str(value))
            applied[key] = str(value)
    return resolved, applied, _placeholder_tokens(resolved)


def _command_args(command: str) -> list[str]:
    cleaned = command.replace("\\\n", " ").replace("\\\r\n", " ")
    try:
        return shlex.split(cleaned)
    except ValueError:
        return []


def _flag_value(args: list[str], flag: str) -> str:
    for index, value in enumerate(args):
        if value == flag and index + 1 < len(args):
            return args[index + 1]
        if value.startswith(f"{flag}="):
            return value.split("=", 1)[1]
    return ""


def _resolve_local_path(raw_path: str, base_dir: Path) -> Path:
    path = Path(raw_path).expanduser()
    if path.is_absolute():
        return path
    return base_dir / path


def _local_prerequisites(command: str, *, base_dir: Path) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    args = _command_args(command)
    checks: list[dict[str, Any]] = []
    missing: list[dict[str, str]] = []
    specs = [
        ("ssh_key", "--ssh-key", "file"),
        ("bundle", "--bundle", "file"),
        ("repo_root", "--repo-root", "dir"),
    ]
    for kind, flag, expected in specs:
        raw_path = _flag_value(args, flag)
        if not raw_path:
            continue
        entry: dict[str, Any] = {
            "kind": kind,
            "flag": flag,
            "path": raw_path,
            "expected": expected,
        }
        if _placeholder_tokens(raw_path):
            entry["status"] = "placeholder"
            missing.append({"kind": kind, "path": raw_path, "reason": "placeholder"})
        else:
            path = _resolve_local_path(raw_path, base_dir)
            entry["resolvedPath"] = str(path)
            exists = path.is_file() if expected == "file" else path.is_dir()
            entry["status"] = "pass" if exists else "missing"
            if not exists:
                missing.append({"kind": kind, "path": raw_path, "reason": "missing"})
        checks.append(entry)
    return checks, missing


def _quote(value: str | Path) -> str:
    return shlex.quote(str(value))


def _external_input_specs() -> list[tuple[str, str, list[str]]]:
    return [
        ("<YOUR_REPO_URL>", "Repository URL", ["GETINFO_REPO_URL", "GETINFO_GIT_REPO_URL"]),
        ("<vm-public-ip>", "Azure/VPS public IP", ["GETINFO_VM_PUBLIC_IP", "AZURE_VM_PUBLIC_IP", "GETINFO_VPS_PUBLIC_IP"]),
    ]


def _required_external_inputs(
    applied_values: dict[str, str],
    placeholder_sources: dict[str, str],
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for placeholder, label, env_names in _external_input_specs():
        value = applied_values.get(placeholder, "")
        source = placeholder_sources.get(placeholder, "")
        items.append(
            {
                "placeholder": placeholder,
                "label": label,
                "envNames": env_names,
                "status": "provided" if value else "missing",
                "value": value,
                "source": source if value else "",
            }
        )
    return items


def _env_exports(inputs: list[dict[str, Any]]) -> tuple[str, str]:
    template_lines: list[str] = []
    command_lines: list[str] = []
    for item in inputs:
        env_names = item.get("envNames") if isinstance(item.get("envNames"), list) else []
        if not env_names:
            continue
        primary = str(env_names[0])
        placeholder = str(item.get("placeholder") or "")
        value = str(item.get("value") or "")
        template_lines.append(f"export {primary}={placeholder}")
        if value:
            command_lines.append(f"export {primary}={_quote(value)}")
    return "\n".join(template_lines), "\n".join(command_lines)


def _azure_provision_inputs(env: Mapping[str, str] | None) -> list[dict[str, Any]]:
    env_map = env or {}
    specs = [
        ("GETINFO_AZURE_RESOURCE_GROUP", "Azure resource group", True, ""),
        ("GETINFO_AZURE_VM_NAME", "Azure VM name", True, ""),
        ("GETINFO_SSH_SOURCE_CIDR", "Allowed SSH source CIDR", True, ""),
        ("GETINFO_AZURE_LOCATION", "Azure region", False, "eastus2"),
        ("GETINFO_AZURE_VM_SIZE", "Azure VM size", False, "Standard_B2s"),
    ]
    inputs: list[dict[str, Any]] = []
    for name, label, required, default in specs:
        value = str(env_map.get(name) or "").strip()
        status = "provided" if value else ("missing" if required else "default")
        inputs.append(
            {
                "name": name,
                "label": label,
                "required": required,
                "status": status,
                "value": value or default,
            }
        )
    return inputs


def _shell_command_template(command: str) -> str:
    return (
        command.replace("<YOUR_REPO_URL>", "${GETINFO_REPO_URL}")
        .replace("<vm-public-ip>", "${GETINFO_VM_PUBLIC_IP}")
    )


def _local_prerequisite_remediations(
    checks: list[dict[str, Any]],
    missing: list[dict[str, str]],
    *,
    repo: Path,
) -> list[dict[str, str]]:
    missing_keys = {(item.get("kind", ""), item.get("path", "")): item for item in missing}
    remediations: list[dict[str, str]] = []
    for check in checks:
        key = (str(check.get("kind") or ""), str(check.get("path") or ""))
        missing_item = missing_keys.get(key)
        if not missing_item or missing_item.get("reason") != "missing":
            continue
        kind = str(check.get("kind") or "")
        raw_path = str(check.get("path") or "")
        resolved_path = str(check.get("resolvedPath") or raw_path)
        command = ""
        if kind == "ssh_key":
            parent = str(Path(resolved_path).parent)
            command = (
                f"mkdir -p {_quote(parent)} && "
                f"ssh-keygen -t ed25519 -C getinformation-azure -f {_quote(resolved_path)} && "
                f"chmod 600 {_quote(resolved_path)}"
            )
        elif kind == "bundle":
            command = (
                "python3 scripts/export_runtime_bundle.py "
                f"--output {_quote(resolved_path)} --profile local_dev --repo-root {_quote(repo)}"
            )
        if command:
            remediations.append(
                {
                    "kind": kind,
                    "path": raw_path,
                    "resolvedPath": resolved_path,
                    "reason": "missing",
                    "command": command,
                }
            )
    return remediations


def _public_ssh_key(command: str, *, base_dir: Path) -> tuple[str, str]:
    args = _command_args(command)
    raw_path = _flag_value(args, "--ssh-key")
    if not raw_path or _placeholder_tokens(raw_path):
        return "", ""
    public_path = _resolve_local_path(raw_path, base_dir).with_name(_resolve_local_path(raw_path, base_dir).name + ".pub")
    if not public_path.is_file():
        return "", str(public_path)
    return public_path.read_text(encoding="utf-8").strip(), str(public_path)


def _ssh_tunnel_command(command: str) -> str:
    args = _command_args(_shell_command_template(command))
    raw_key = _flag_value(args, "--ssh-key")
    key_part = f" -i {shlex.quote(raw_key)}" if raw_key and not _placeholder_tokens(raw_key) else ""
    return f"ssh{key_part} -N -L 8765:127.0.0.1:8765 azureuser@${{GETINFO_VM_PUBLIC_IP}}"


def _operator_sequence(payload: dict[str, Any], *, repo: Path) -> list[dict[str, Any]]:
    if payload.get("missingEvidenceId") == "remote_vps_probe_passed":
        return [
            {
                "id": "probe_live_ssh",
                "title": "Probe current SSH reachability for the production VPS",
                "runOn": "local_operator",
                "command": str(payload.get("resolvedCommand") or payload.get("command") or ""),
                "requiredEnv": [],
                "expectedArtifact": "artifacts/deployment/remote-vps-probe-*.json",
                "proofStatus": "candidate_proof_after_success",
            },
            {
                "id": "inspect_azure_network_if_probe_fails",
                "title": "If SSH still times out, inspect Azure public IP, NSG source CIDR, VM power state, and port 22",
                "runOn": "local_operator",
                "command": (
                    "python3 scripts/azure_ssh_diagnostics.py "
                    "--resource-group ${GETINFO_AZURE_RESOURCE_GROUP} "
                    "--vm-name ${GETINFO_AZURE_VM_NAME} "
                    "--expected-public-ip ${GETINFO_VM_PUBLIC_IP} "
                    "--source-cidr ${GETINFO_SSH_SOURCE_CIDR} "
                    "--profile local_dev"
                ),
                "requiredEnv": [
                    "GETINFO_AZURE_RESOURCE_GROUP",
                    "GETINFO_AZURE_VM_NAME",
                    "GETINFO_VM_PUBLIC_IP",
                    "GETINFO_SSH_SOURCE_CIDR",
                ],
                "expectedArtifact": "artifacts/deployment/azure-ssh-diagnostics-*.json",
                "proofStatus": "diagnostic_only",
            },
            {
                "id": "rerun_goal_loop",
                "title": "Recompute production gates after probe",
                "runOn": "local_operator",
                "command": "python3 scripts/goal_loop_status.py",
                "proofStatus": "complete_proof_only_if_remote_vps_probe_passed",
            },
        ]
    azure_inputs = [
        str(item.get("name"))
        for item in payload.get("azureProvisionInputs", [])
        if isinstance(item, dict) and item.get("required")
    ]
    external_envs: list[str] = []
    for item in payload.get("requiredExternalInputs", []):
        if not isinstance(item, dict):
            continue
        env_names = item.get("envNames") if isinstance(item.get("envNames"), list) else []
        if env_names:
            external_envs.append(str(env_names[0]))
    return [
        {
            "id": "provision_azure_vm",
            "title": "Provision Azure VM with locked-down SSH",
            "runOn": "local_operator",
            "command": str(payload.get("azureProvisionRunbookPath") or ""),
            "requiredEnv": azure_inputs,
            "expectedOutput": "Azure VM public IP printed to stdout",
            "proofStatus": "not_proof",
        },
        {
            "id": "deploy_runtime_and_import_remote_acceptance",
            "title": "Deploy runtime bundle and import real VPS/WebUI acceptance artifacts",
            "runOn": "local_operator",
            "command": str(payload.get("shellRunbookPath") or ""),
            "requiredEnv": external_envs,
            "expectedArtifacts": [
                "artifacts/deployment/remote-vps-acceptance-*.json",
                "artifacts/deployment/vps-acceptance-*.json",
                "artifacts/deployment/webui-remote-acceptance-*.json",
            ],
            "proofStatus": "candidate_proof_after_success",
        },
        {
            "id": "open_private_webui_tunnel",
            "title": "Open a private SSH tunnel for the remote dashboard",
            "runOn": "local_operator",
            "command": _ssh_tunnel_command(str(payload.get("command") or "")),
            "requiredEnv": ["GETINFO_VM_PUBLIC_IP"],
            "expectedUrl": "http://127.0.0.1:8765",
            "proofStatus": "not_proof",
        },
        {
            "id": "verify_deployment_proof",
            "title": "Verify imported remote proof against the goal gate",
            "runOn": "local_operator",
            "command": (
                "python3 scripts/verify_deployment_proof.py artifacts/deployment "
                f"--profile local_dev --repo-root {_quote(repo)} && "
                "python3 scripts/goal_loop_status.py"
            ),
            "requiredArtifacts": [
                "artifacts/deployment/remote-vps-acceptance-*.json",
                "artifacts/deployment/vps-acceptance-*.json",
                "artifacts/deployment/webui-remote-acceptance-*.json",
            ],
            "proofStatus": "complete_proof_only_if_status_pass_and_completeProof_true",
        },
    ]


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_shell_runbook(path: Path, payload: dict[str, Any]) -> None:
    public_key = str(payload.get("publicSshKey") or "")
    public_key_path = str(payload.get("publicSshKeyPath") or "")
    command_template = _shell_command_template(str(payload.get("command") or ""))
    env_guards: list[str] = []
    if "${GETINFO_REPO_URL}" in command_template:
        env_guards.append(': "${GETINFO_REPO_URL:?Set GETINFO_REPO_URL to the Git repository URL reachable from the VPS}"')
    if "${GETINFO_VM_PUBLIC_IP}" in command_template:
        env_guards.append(': "${GETINFO_VM_PUBLIC_IP:?Set GETINFO_VM_PUBLIC_IP to the Azure/VPS public IP}"')
    env_guard_text = "\n".join(env_guards)
    public_key_text = ""
    if public_key or public_key_path:
        public_key_text = f"""
cat <<'GETINFO_PUBLIC_KEY'
Public SSH key path: {public_key_path}
Public SSH key to install on the Azure/VPS user:
{public_key}
GETINFO_PUBLIC_KEY
"""
    content = f"""#!/usr/bin/env bash
set -euo pipefail

# Generated by GetInformation deployment_next_action.
# This script is a local operator runbook, not production proof.
# It will produce proof only after remote_vps_deploy imports real VPS/WebUI artifacts.

{env_guard_text}
{public_key_text}

{command_template}

python3 scripts/goal_loop_status.py
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(0o700)


def _write_cloud_init(path: Path, payload: dict[str, Any]) -> None:
    public_key = str(payload.get("publicSshKey") or "").strip()
    ssh_key_line = f"      - {public_key}" if public_key else "      # Add the GetInformation public SSH key here before provisioning."
    content = f"""#cloud-config
users:
  - default
  - name: azureuser
    groups: sudo
    shell: /bin/bash
    sudo: ["ALL=(ALL) NOPASSWD:ALL"]
    ssh_authorized_keys:
{ssh_key_line}

package_update: true
packages:
  - git
  - python3
  - python3-venv
  - python3-pip
  - sqlite3
  - curl
  - rsync

runcmd:
  - mkdir -p /opt/getinformation/incoming /opt/getinformation/repo /opt/getinformation/artifacts /opt/getinformation/backups/runtime-bundles
  - chown -R azureuser:azureuser /opt/getinformation
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _write_azure_provision_runbook(path: Path, payload: dict[str, Any]) -> None:
    public_key = str(payload.get("publicSshKey") or "").strip()
    cloud_init_path = str(payload.get("cloudInitPath") or "")
    content = f"""#!/usr/bin/env bash
set -euo pipefail

# Generated by GetInformation deployment_next_action.
# This provisions an Azure VM input target only; it is not deployment proof.
# WebUI and Postgres must remain private. Do not open 8000/5432 to the internet.

: "${{GETINFO_AZURE_RESOURCE_GROUP:?Set GETINFO_AZURE_RESOURCE_GROUP, e.g. rg-getinformation-prod}}"
: "${{GETINFO_AZURE_VM_NAME:?Set GETINFO_AZURE_VM_NAME, e.g. vm-getinformation-prod}}"
: "${{GETINFO_SSH_SOURCE_CIDR:?Set GETINFO_SSH_SOURCE_CIDR to your current IP/CIDR, e.g. 203.0.113.10/32}}"
GETINFO_AZURE_LOCATION=${{GETINFO_AZURE_LOCATION:-eastus2}}
GETINFO_AZURE_VM_SIZE=${{GETINFO_AZURE_VM_SIZE:-Standard_B2s}}
GETINFO_AZURE_IMAGE=${{GETINFO_AZURE_IMAGE:-Ubuntu2404}}
GETINFO_AZURE_NSG_NAME=${{GETINFO_AZURE_NSG_NAME:-${{GETINFO_AZURE_VM_NAME}}NSG}}

PUBLIC_KEY=$(cat <<'GETINFO_PUBLIC_KEY'
{public_key}
GETINFO_PUBLIC_KEY
)

az group create \\
  --name "${{GETINFO_AZURE_RESOURCE_GROUP}}" \\
  --location "${{GETINFO_AZURE_LOCATION}}"

az vm create \\
  --resource-group "${{GETINFO_AZURE_RESOURCE_GROUP}}" \\
  --name "${{GETINFO_AZURE_VM_NAME}}" \\
  --image "${{GETINFO_AZURE_IMAGE}}" \\
  --size "${{GETINFO_AZURE_VM_SIZE}}" \\
  --admin-username azureuser \\
  --authentication-type ssh \\
  --ssh-key-values "${{PUBLIC_KEY}}" \\
  --public-ip-sku Standard \\
  --nsg-rule NONE \\
  --custom-data {_quote(cloud_init_path)}

az network nsg rule create \\
  --resource-group "${{GETINFO_AZURE_RESOURCE_GROUP}}" \\
  --nsg-name "${{GETINFO_AZURE_NSG_NAME}}" \\
  --name AllowSshFromGetInformationOperator \\
  --priority 1001 \\
  --access Allow \\
  --protocol Tcp \\
  --direction Inbound \\
  --source-address-prefixes "${{GETINFO_SSH_SOURCE_CIDR}}" \\
  --source-port-ranges '*' \\
  --destination-address-prefixes '*' \\
  --destination-port-ranges 22

az vm show \\
  --resource-group "${{GETINFO_AZURE_RESOURCE_GROUP}}" \\
  --name "${{GETINFO_AZURE_VM_NAME}}" \\
  --show-details \\
  --query publicIps \\
  --output tsv
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(0o700)


def _render_markdown(payload: dict[str, Any]) -> str:
    placeholders = payload.get("placeholders") or []
    placeholder_lines = "\n".join(f"- `{item}`" for item in placeholders) or "- none"
    missing_local = payload.get("missingLocalPrerequisites") or []
    missing_local_lines = "\n".join(
        f"- `{item.get('kind')}` `{item.get('path')}` ({item.get('reason')})"
        for item in missing_local
        if isinstance(item, dict)
    ) or "- none"
    remediations = payload.get("localPrerequisiteRemediations") or []
    remediation_lines = "\n".join(
        f"- `{item.get('kind')}`\n\n```bash\n{item.get('command')}\n```"
        for item in remediations
        if isinstance(item, dict)
    ) or "- none"
    required_inputs = payload.get("requiredExternalInputs") or []
    required_input_lines = "\n".join(
        f"- `{item.get('label')}` `{item.get('placeholder')}`: `{item.get('status')}` via `{', '.join(item.get('envNames') or [])}`"
        for item in required_inputs
        if isinstance(item, dict)
    ) or "- none"
    operator_sequence = payload.get("operatorSequence") if isinstance(payload.get("operatorSequence"), list) else []
    operator_lines = "\n".join(
        f"{index}. `{item.get('id')}` ({item.get('runOn')}): `{item.get('command')}`"
        for index, item in enumerate(operator_sequence, start=1)
        if isinstance(item, dict)
    ) or "- none"
    resolved_command = str(payload.get("resolvedCommand") or payload["command"])
    return f"""# Deployment Next Action

Created: {payload['createdAt']}

- Status: `{payload['status']}`
- Proof status: `{payload['proofStatus']}`
- Dimension: `{payload['dimensionId']}`
- Missing evidence: `{payload['missingEvidenceId']}`
- Blocked by placeholders: `{str(bool(payload['blockedByPlaceholders'])).lower()}`
- Local prerequisites passed: `{str(bool(payload.get('localPrerequisitesPassed', True))).lower()}`
- Shell runbook: `{payload.get('shellRunbookPath') or ''}`
- Cloud-init handoff: `{payload.get('cloudInitPath') or ''}`
- Azure provisioning runbook: `{payload.get('azureProvisionRunbookPath') or ''}`

## Command

```bash
{resolved_command}
```

## Shell Runbook

```bash
{payload.get('shellRunbookPath') or ''}
```

## Cloud-init Handoff

```text
{payload.get('cloudInitPath') or ''}
```

## Azure Provisioning Runbook

```bash
{payload.get('azureProvisionRunbookPath') or ''}
```

## Placeholders

{placeholder_lines}

## Required External Inputs

{required_input_lines}

## Operator Sequence

{operator_lines}

## Environment Template

```bash
{payload.get('envExportTemplate') or ''}
```

## Missing Local Prerequisites

{missing_local_lines}

## Local Prerequisite Remediation

{remediation_lines}

## Next

{payload['nextAfterFailure']}
"""


def _iter_missing_evidence(progress: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    items: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for dimension in progress.get("dimensions", []):
        if not isinstance(dimension, dict) or dimension.get("is_complete"):
            continue
        missing = (dimension.get("next_gap") or {}).get("missing_evidence")
        if not isinstance(missing, list):
            continue
        for evidence in missing:
            if isinstance(evidence, dict):
                items.append((dimension, evidence))
    return items


def _select_missing(
    progress: dict[str, Any],
    *,
    evidence_id: str | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    missing = _iter_missing_evidence(progress)
    if evidence_id:
        for dimension, evidence in missing:
            if evidence.get("id") == evidence_id:
                return dimension, evidence
        return {}, {"id": evidence_id, "status": "missing", "reason": "requested evidence id not found"}
    priority_ids = [
        "remote_vps_probe_passed",
        "remote_vps_single_receipt_complete",
        "remote_vps_acceptance_receipt_passed",
        "vps_acceptance_single_artifact",
        "webui_remote_acceptance_single_artifact",
        "deployment_proof_verification_complete",
    ]
    for wanted in priority_ids:
        for dimension, evidence in missing:
            if evidence.get("id") == wanted and evidence.get("remediationCommand"):
                if wanted != "deployment_proof_verification_complete":
                    evidence = {
                        **evidence,
                        "selectionReason": "upstream_remote_proof_required_before_verification",
                    }
                return dimension, evidence
    for dimension, evidence in missing:
        if evidence.get("remediationCommand"):
            return dimension, evidence
    return missing[0] if missing else ({}, {"id": "", "status": "pass"})


def generate_deployment_next_action(
    *,
    repo_root: str | Path,
    config_path: str | Path | None = None,
    evidence_id: str | None = None,
    placeholder_values: dict[str, str] | None = None,
    env: Mapping[str, str] | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    repo = Path(repo_root).expanduser().resolve()
    created_at = timestamp or utc_now()
    progress = run_goal_loop_status(repo_root=repo, config_path=config_path, timestamp=created_at)
    dimension, evidence = _select_missing(progress, evidence_id=evidence_id)
    command = str(evidence.get("remediationCommand") or "")
    merged_placeholder_values, placeholder_sources = _merge_placeholder_values(
        placeholder_values,
        env=os.environ if env is None else env,
    )
    resolved_command, applied_values, unresolved_placeholders = _resolve_command(command, merged_placeholder_values)
    local_prerequisites, missing_local_prerequisites = _local_prerequisites(resolved_command, base_dir=repo)
    local_prerequisite_remediations = _local_prerequisite_remediations(
        local_prerequisites,
        missing_local_prerequisites,
        repo=repo,
    )
    public_ssh_key, public_ssh_key_path = _public_ssh_key(resolved_command, base_dir=repo)
    required_external_inputs = _required_external_inputs(applied_values, placeholder_sources)
    env_export_template, env_export_command = _env_exports(required_external_inputs)
    azure_provision_inputs = _azure_provision_inputs(os.environ if env is None else env)
    placeholders = unresolved_placeholders
    blocked = bool(unresolved_placeholders)
    local_ready = not missing_local_prerequisites
    status = "waiting_for_inputs" if blocked else "waiting_for_external_proof"
    if not blocked and not local_ready:
        status = "waiting_for_local_prerequisites"
    if not command:
        status = "no_action_available"
    payload: dict[str, Any] = {
        "schemaVersion": 1,
        "status": status,
        "proofStatus": "not_proof",
        "createdAt": created_at,
        "repo": str(repo),
        "dimensionId": str(dimension.get("id") or ""),
        "dimensionStatus": str(dimension.get("current_status") or ""),
        "missingEvidenceId": str(evidence.get("id") or ""),
        "missingEvidenceStatus": str(evidence.get("status") or ""),
        "command": command,
        "resolvedCommand": resolved_command,
        "remediationSource": str(evidence.get("remediationSource") or ""),
        "selectionReason": str(evidence.get("selectionReason") or "first_actionable_missing_evidence"),
        "blockedByPlaceholders": blocked,
        "placeholders": placeholders,
        "unresolvedPlaceholders": unresolved_placeholders,
        "appliedPlaceholderValues": applied_values,
        "placeholderValueSources": {
            key: placeholder_sources.get(key, "unknown")
            for key in applied_values
        },
        "requiredExternalInputs": required_external_inputs,
        "azureProvisionInputs": azure_provision_inputs,
        "envExportTemplate": env_export_template,
        "envExportCommand": env_export_command,
        "localPrerequisites": local_prerequisites,
        "localPrerequisitesPassed": local_ready,
        "missingLocalPrerequisites": missing_local_prerequisites,
        "localPrerequisiteRemediations": local_prerequisite_remediations,
        "publicSshKey": public_ssh_key,
        "publicSshKeyPath": public_ssh_key_path,
        "nextAfterFailure": "Run the remediation command, then rerun scripts/goal_loop_status.py.",
        "goalProgressPath": str((progress.get("artifact_paths") or {}).get("progress") or ""),
    }
    stamp = _artifact_stamp(created_at)
    artifact_dir = repo / "artifacts" / "deployment"
    json_path = artifact_dir / f"deployment-next-action-{stamp}.json"
    markdown_path = artifact_dir / f"deployment-next-action-{stamp}.md"
    shell_path = artifact_dir / f"deployment-next-action-{stamp}.sh"
    cloud_init_path = artifact_dir / f"deployment-next-action-{stamp}.cloud-init.yaml"
    azure_provision_path = artifact_dir / f"deployment-next-action-{stamp}.azure-provision.sh"
    payload["shellRunbookPath"] = str(shell_path)
    payload["cloudInitPath"] = str(cloud_init_path)
    payload["azureProvisionRunbookPath"] = str(azure_provision_path)
    payload["jsonPath"] = str(json_path)
    payload["markdownPath"] = str(markdown_path)
    payload["operatorSequence"] = _operator_sequence(payload, repo=repo)
    _write_json(json_path, payload)
    _write_shell_runbook(shell_path, payload)
    _write_cloud_init(cloud_init_path, payload)
    _write_azure_provision_runbook(azure_provision_path, payload)
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.write_text(_render_markdown(payload), encoding="utf-8")
    return payload
