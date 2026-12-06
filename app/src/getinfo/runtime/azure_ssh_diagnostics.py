from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now, write_json


class ProcessLike(Protocol):
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[list[str]], ProcessLike]


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _default_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, capture_output=True, check=False)


def _run_json(runner: Runner, cmd: list[str]) -> dict[str, Any]:
    try:
        proc = runner(cmd)
    except FileNotFoundError as exc:
        return {
            "status": "fail",
            "returncode": 127,
            "errorType": exc.__class__.__name__,
            "stderrTail": str(exc),
            "cmd": cmd,
            "json": None,
        }
    payload: Any = None
    if proc.stdout.strip():
        try:
            payload = json.loads(proc.stdout)
        except Exception as exc:
            return {
                "status": "fail",
                "returncode": proc.returncode,
                "errorType": exc.__class__.__name__,
                "stdoutTail": proc.stdout[-1000:],
                "stderrTail": proc.stderr[-1000:],
                "cmd": cmd,
                "json": None,
            }
    return {
        "status": "pass" if proc.returncode == 0 else "fail",
        "returncode": proc.returncode,
        "stdoutTail": proc.stdout[-1000:],
        "stderrTail": proc.stderr[-1000:],
        "cmd": cmd,
        "json": payload,
    }


def _vm_power_state(vm_view: Any) -> str:
    if not isinstance(vm_view, dict):
        return ""
    instance_view = vm_view.get("instanceView") if isinstance(vm_view.get("instanceView"), dict) else {}
    statuses = instance_view.get("statuses") if isinstance(instance_view.get("statuses"), list) else []
    for status in statuses:
        if not isinstance(status, dict):
            continue
        code = str(status.get("code") or "")
        if code.startswith("PowerState/"):
            return str(status.get("displayStatus") or code.removeprefix("PowerState/"))
    return ""


def _public_ips(payload: Any) -> list[str]:
    ips: list[str] = []
    rows = payload if isinstance(payload, list) else []
    for row in rows:
        if not isinstance(row, dict):
            continue
        vm = row.get("virtualMachine") if isinstance(row.get("virtualMachine"), dict) else {}
        network = vm.get("network") if isinstance(vm.get("network"), dict) else {}
        public_ip_rows = network.get("publicIpAddresses") if isinstance(network.get("publicIpAddresses"), list) else []
        for item in public_ip_rows:
            if isinstance(item, dict) and item.get("ipAddress"):
                ips.append(str(item["ipAddress"]))
    return sorted(set(ips))


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value]
    return [str(value)]


def _rule_allows_ssh(rule: Mapping[str, Any], *, source_cidr: str | None) -> bool:
    if str(rule.get("access") or "").lower() != "allow":
        return False
    if str(rule.get("direction") or "").lower() != "inbound":
        return False
    protocol = str(rule.get("protocol") or "").lower()
    if protocol not in {"tcp", "*"}:
        return False
    ports = _as_list(rule.get("destinationPortRange")) + _as_list(rule.get("destinationPortRanges"))
    if not any(port in {"22", "*"} for port in ports):
        return False
    if not source_cidr:
        return True
    prefixes = _as_list(rule.get("sourceAddressPrefix")) + _as_list(rule.get("sourceAddressPrefixes"))
    return any(prefix in {source_cidr, "*", "Internet"} for prefix in prefixes)


def _ssh_rule_summary(payload: Any, *, source_cidr: str | None) -> dict[str, Any]:
    nsgs = payload if isinstance(payload, list) else []
    matches: list[dict[str, str]] = []
    for nsg in nsgs:
        if not isinstance(nsg, dict):
            continue
        rules = nsg.get("securityRules") if isinstance(nsg.get("securityRules"), list) else []
        for rule in rules:
            if isinstance(rule, dict) and _rule_allows_ssh(rule, source_cidr=source_cidr):
                matches.append(
                    {
                        "nsg": str(nsg.get("name") or ""),
                        "rule": str(rule.get("name") or ""),
                        "source": ",".join(_as_list(rule.get("sourceAddressPrefix")) + _as_list(rule.get("sourceAddressPrefixes"))),
                        "ports": ",".join(_as_list(rule.get("destinationPortRange")) + _as_list(rule.get("destinationPortRanges"))),
                    }
                )
    return {
        "matchCount": len(matches),
        "matches": matches[:10],
        "sourceCidr": source_cidr or "",
    }


def _check_statuses(
    *,
    account: dict[str, Any],
    vm: dict[str, Any],
    ips: list[str],
    ssh_rules: dict[str, Any],
    expected_public_ip: str | None,
    require_ssh_rule: bool,
) -> list[dict[str, Any]]:
    power_state = _vm_power_state(vm.get("json"))
    checks = [
        {
            "id": "azure_cli_account",
            "status": "pass" if account.get("status") == "pass" else "fail",
            "reason": account.get("stderrTail") or account.get("errorType") or "",
        },
        {
            "id": "azure_vm_query",
            "status": "pass" if vm.get("status") == "pass" else "fail",
            "reason": vm.get("stderrTail") or vm.get("errorType") or "",
        },
        {
            "id": "azure_vm_running",
            "status": "pass" if power_state.lower() == "vm running" else "fail",
            "observed": power_state,
            "reason": "" if power_state.lower() == "vm running" else "VM is not reporting 'VM running'",
        },
        {
            "id": "azure_public_ip_present",
            "status": "pass" if ips else "fail",
            "observed": ips,
            "reason": "" if ips else "No public IP found for this VM",
        },
    ]
    if expected_public_ip:
        checks.append(
            {
                "id": "azure_public_ip_matches_ssh_alias",
                "status": "pass" if expected_public_ip in ips else "fail",
                "expected": expected_public_ip,
                "observed": ips,
                "reason": "" if expected_public_ip in ips else "SSH alias points at an IP not returned by Azure for this VM",
            }
        )
    checks.append(
        {
            "id": "azure_nsg_ssh_rule",
            "status": "pass" if int(ssh_rules.get("matchCount") or 0) > 0 or not require_ssh_rule else "fail",
            "matchCount": int(ssh_rules.get("matchCount") or 0),
            "reason": "" if int(ssh_rules.get("matchCount") or 0) > 0 else "No matching inbound allow TCP/22 NSG rule found",
        }
    )
    return checks


def run_azure_ssh_diagnostics(
    *,
    resource_group: str,
    vm_name: str,
    expected_public_ip: str | None = None,
    source_cidr: str | None = None,
    require_ssh_rule: bool = True,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    runner: Runner | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    created_at = timestamp or utc_now()
    execute = runner or _default_runner
    account = _run_json(execute, ["az", "account", "show", "-o", "json"])
    vm = _run_json(
        execute,
        ["az", "vm", "get-instance-view", "--resource-group", resource_group, "--name", vm_name, "-o", "json"],
    )
    ip_result = _run_json(
        execute,
        ["az", "vm", "list-ip-addresses", "--resource-group", resource_group, "--name", vm_name, "-o", "json"],
    )
    nsg_result = _run_json(execute, ["az", "network", "nsg", "list", "--resource-group", resource_group, "-o", "json"])
    ips = _public_ips(ip_result.get("json"))
    ssh_rules = _ssh_rule_summary(nsg_result.get("json"), source_cidr=source_cidr)
    checks = _check_statuses(
        account=account,
        vm=vm,
        ips=ips,
        ssh_rules=ssh_rules,
        expected_public_ip=expected_public_ip,
        require_ssh_rule=require_ssh_rule,
    )
    status = "pass" if all(check.get("status") == "pass" for check in checks) else "fail"
    artifact_path = profile.paths["home"] / "artifacts" / "deployment" / f"azure-ssh-diagnostics-{_artifact_stamp(created_at)}.json"
    result = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "resourceGroup": resource_group,
        "vmName": vm_name,
        "expectedPublicIp": expected_public_ip or "",
        "sourceCidr": source_cidr or "",
        "publicIps": ips,
        "powerState": _vm_power_state(vm.get("json")),
        "sshRuleSummary": ssh_rules,
        "checks": checks,
        "commands": {
            "account": account,
            "vm": vm,
            "ipAddresses": ip_result,
            "nsgList": nsg_result,
        },
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result
