from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from getinfo.runtime.ai_provider_handoff import create_ai_provider_handoff
from getinfo.runtime.goal_loop import run_goal_loop_status
from getinfo.utils import utc_now, write_json


MANUAL_TOKENS = {
    "ssh",
    "sudo",
    "systemctl",
    "launchctl",
    "az",
    "gcloud",
    "docker",
    "scp",
    "rsync",
}

MANUAL_PHRASES = (
    "auth login",
    "application-default login",
    "print-access-token",
    "--include-secrets",
    "secrets/",
    ".env",
    "provider activation",
)

SAFE_SCRIPT_ALLOWLIST = {
    "scripts/ai_provider_readiness.py",
    "scripts/goal_loop_status.py",
    "scripts/expert_lens_acceptance.py",
    "scripts/expert_lens_backlog_bridge.py",
    "scripts/expert_lens_backlog_executor.py",
    "scripts/deep_research_acceptance.py",
    "scripts/research_invention_acceptance.py",
    "scripts/document_grounding_acceptance.py",
    "scripts/source_universe_activation.py",
    "scripts/opportunity_intelligence_acceptance.py",
    "scripts/information_neuron_activation_acceptance.py",
    "scripts/run_contract.py",
}

_SAFE_ENV_ASSIGNMENT = re.compile(r"^[A-Z_][A-Z0-9_]*=.*$")


@dataclass(frozen=True)
class AutopilotDecision:
    status: str
    reason: str
    command: str
    can_execute: bool
    gate: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason": self.reason,
            "command": self.command,
            "canExecute": self.can_execute,
            "gate": self.gate,
        }


def _artifact_stamp(timestamp: str) -> str:
    return (
        timestamp.replace("-", "")
        .replace(":", "")
        .replace(".", "")
        .replace("+", "")
        .replace("T", "T")
    )


def _date_part(timestamp: str) -> str:
    return timestamp.split("T", 1)[0]


def _first_missing_gate(goal_status: dict[str, Any]) -> dict[str, Any] | None:
    for dimension in goal_status.get("dimensions", []):
        if dimension.get("is_complete"):
            continue
        next_gap = dimension.get("next_gap") if isinstance(dimension.get("next_gap"), dict) else {}
        missing = next_gap.get("missing_evidence") if isinstance(next_gap.get("missing_evidence"), list) else []
        if not missing:
            continue
        gate = dict(missing[0])
        gate["dimensionId"] = dimension.get("id")
        gate["dimensionLabel"] = dimension.get("label")
        gate["targetStatus"] = next_gap.get("target_status")
        return gate
    return None


def _split_command_chain(command: str) -> list[list[str]]:
    parts: list[list[str]] = []
    for segment in command.split("&&"):
        stripped = segment.strip()
        if not stripped:
            continue
        try:
            parts.append(shlex.split(stripped))
        except ValueError:
            return []
    return parts


def _safe_python_script_command(argv: list[str]) -> bool:
    if not argv:
        return False
    start = 0
    while start < len(argv) and _SAFE_ENV_ASSIGNMENT.match(argv[start]):
        start += 1
    if start >= len(argv):
        return False
    if Path(argv[start]).name not in {"python", "python3"} and not argv[start].endswith("/python"):
        return False
    if len(argv) < start + 2:
        return False
    script = argv[start + 1]
    return script in SAFE_SCRIPT_ALLOWLIST


def _extract_json_object(text: str) -> dict[str, Any]:
    stripped = text.strip()
    if not stripped:
        return {}
    try:
        value = json.loads(stripped)
        return value if isinstance(value, dict) else {}
    except json.JSONDecodeError:
        pass
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start >= 0 and end > start:
        try:
            value = json.loads(stripped[start : end + 1])
            return value if isinstance(value, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _compact_remediation(item: dict[str, Any]) -> dict[str, Any]:
    command = str(item.get("ssh_command") or item.get("required_command") or item.get("command") or "")
    verification = str(item.get("verification") or "")
    action = {
        "id": str(item.get("id") or ""),
        "title": str(item.get("title") or ""),
        "command": command,
        "verification": verification,
        "postAuthActivation": str(item.get("post_auth_activation") or ""),
        "requiredEnv": item.get("required_env") if isinstance(item.get("required_env"), list) else [],
        "optionalEnv": item.get("optional_env") if isinstance(item.get("optional_env"), list) else [],
        "notes": str(item.get("notes") or ""),
    }
    decision = classify_goal_autopilot_command(command) if command else None
    action["requiresManual"] = True if decision is None else not decision.can_execute
    action["manualReason"] = "" if decision is None else decision.reason
    return action


def _parsed_command_output(argv: list[str], stdout: str) -> dict[str, Any]:
    start = 0
    while start < len(argv) and _SAFE_ENV_ASSIGNMENT.match(argv[start]):
        start += 1
    if len(argv) < start + 2 or argv[start + 1] not in SAFE_SCRIPT_ALLOWLIST:
        return {}
    payload = _extract_json_object(stdout)
    if not payload:
        return {}
    compact: dict[str, Any] = {
        "status": str(payload.get("status") or ""),
        "profile": str(payload.get("profile") or ""),
        "artifactPath": str(payload.get("artifactPath") or ""),
    }
    remediation = payload.get("remediation")
    if isinstance(remediation, list):
        compact["followupActions"] = [
            _compact_remediation(item)
            for item in remediation
            if isinstance(item, dict)
        ]
    return compact


def _script_from_argv(argv: list[str]) -> str:
    start = 0
    while start < len(argv) and _SAFE_ENV_ASSIGNMENT.match(argv[start]):
        start += 1
    if len(argv) < start + 2:
        return ""
    return str(argv[start + 1])


def _continue_after_failure(*, gate: dict[str, Any], argv: list[str]) -> bool:
    """Keep provider-waiting maintenance moving even when the bridge reports blocked.

    The AI-provider gate is unusual: a failed bridge can mean "provider auth is
    still missing", but the follow-up executor and readiness refresh are still
    useful and safe. This prevents the systemd goal autopilot from getting stuck
    forever on a single provider-waiting bridge result while there is still
    inspectable progress to record.
    """

    gate_id = str(gate.get("id") or "")
    script = _script_from_argv(argv)
    return gate_id == "ai_provider_readiness_passed" and script == "scripts/expert_lens_backlog_bridge.py"


def classify_goal_autopilot_command(command: str, gate: dict[str, Any] | None = None) -> AutopilotDecision:
    normalized = command.strip()
    if not normalized:
        return AutopilotDecision(
            status="manual_required",
            reason="No remediation command is available for the current gate.",
            command="",
            can_execute=False,
            gate=gate or {},
        )
    lowered = normalized.lower()
    if any(phrase in lowered for phrase in MANUAL_PHRASES):
        return AutopilotDecision(
            status="manual_required",
            reason="The remediation touches authentication, secrets, or provider activation and needs operator control.",
            command=normalized,
            can_execute=False,
            gate=gate or {},
        )
    chain = _split_command_chain(normalized)
    if not chain:
        return AutopilotDecision(
            status="manual_required",
            reason="The remediation command could not be parsed safely.",
            command=normalized,
            can_execute=False,
            gate=gate or {},
        )
    for argv in chain:
        if not argv:
            return AutopilotDecision(
                status="manual_required",
                reason="The remediation command contains an empty command segment.",
                command=normalized,
                can_execute=False,
                gate=gate or {},
            )
        if argv[0] in MANUAL_TOKENS:
            return AutopilotDecision(
                status="manual_required",
                reason=f"The remediation command starts with `{argv[0]}`, which is outside safe autopilot scope.",
                command=normalized,
                can_execute=False,
                gate=gate or {},
            )
        if not _safe_python_script_command(argv):
            return AutopilotDecision(
                status="manual_required",
                reason="Only allowlisted repo-local Python validation scripts are executable by goal autopilot v1.",
                command=normalized,
                can_execute=False,
                gate=gate or {},
            )
    return AutopilotDecision(
        status="executable",
            reason="All command segments are allowlisted repo-local Python validation scripts.",
            command=normalized,
            can_execute=True,
            gate=gate or {},
        )


def _run_command_chain(command: str, *, repo: Path, timeout: int, gate: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for argv in _split_command_chain(command):
        env = os.environ.copy()
        run_argv = list(argv)
        while run_argv and _SAFE_ENV_ASSIGNMENT.match(run_argv[0]):
            key, value = run_argv.pop(0).split("=", 1)
            env[key] = value
        started_at = utc_now()
        proc = subprocess.run(
            run_argv,
            cwd=repo,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
            env=env,
        )
        continue_after_failure = proc.returncode != 0 and _continue_after_failure(gate=gate or {}, argv=argv)
        results.append(
            {
                "argv": argv,
                "runArgv": run_argv,
                "startedAt": started_at,
                "finishedAt": utc_now(),
                "returncode": proc.returncode,
                "stdoutTail": proc.stdout[-4000:],
                "stderrTail": proc.stderr[-4000:],
                "parsed": _parsed_command_output(argv, proc.stdout),
                "continuedAfterFailure": continue_after_failure,
            }
        )
        if proc.returncode != 0 and not continue_after_failure:
            break
    return results


def _followup_actions(command_results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = []
    seen: set[str] = set()
    for result in command_results:
        parsed = result.get("parsed") if isinstance(result.get("parsed"), dict) else {}
        for action in parsed.get("followupActions") or []:
            if not isinstance(action, dict):
                continue
            key = str(action.get("id") or action.get("command") or action.get("title"))
            if key in seen:
                continue
            seen.add(key)
            actions.append(action)
    return actions


def _profile_from_command_results(command_results: list[dict[str, Any]]) -> str:
    for result in command_results:
        parsed = result.get("parsed") if isinstance(result.get("parsed"), dict) else {}
        profile = str(parsed.get("profile") or "").strip()
        if profile:
            return profile
    return ""


def _refresh_provider_handoff_if_relevant(
    *,
    repo: Path,
    created_at: str,
    gate: dict[str, Any],
    command_results: list[dict[str, Any]],
    followups: list[dict[str, Any]],
) -> dict[str, Any]:
    gate_id = str(gate.get("id") or "")
    action_ids = {str(action.get("id") or "") for action in followups if isinstance(action, dict)}
    provider_related = gate_id == "ai_provider_readiness_passed" or any(
        action_id.startswith("configure_") or action_id.startswith("vertex_") for action_id in action_ids
    )
    if not provider_related:
        return {"status": "skipped", "reason": "not_provider_related"}
    profile_name = _profile_from_command_results(command_results) or "vps_public"
    try:
        handoff = create_ai_provider_handoff(
            profile_name=profile_name,
            repo_root=repo,
            timestamp=created_at,
            write_artifact=True,
        )
    except Exception as exc:  # pragma: no cover - defensive runtime guard
        return {
            "status": "fail",
            "errorType": exc.__class__.__name__,
            "reason": str(exc),
            "profile": profile_name,
        }
    recommended = handoff.get("recommendedPath") if isinstance(handoff.get("recommendedPath"), dict) else {}
    return {
        "status": "pass",
        "handoffStatus": handoff.get("status"),
        "profile": handoff.get("profile") or profile_name,
        "readinessStatus": handoff.get("readinessStatus"),
        "recommendedProvider": recommended.get("provider") or "",
        "recommendedReason": recommended.get("reason") or "",
        "blockerCount": len(handoff.get("blockers") or []) if isinstance(handoff.get("blockers"), list) else 0,
        "jsonPath": handoff.get("jsonPath", ""),
        "markdownPath": handoff.get("markdownPath", ""),
    }


def _render_markdown(payload: dict[str, Any]) -> str:
    decision = payload.get("decision", {})
    gate = decision.get("gate", {}) if isinstance(decision, dict) else {}
    lines = [
        "# GetInformation Goal Autopilot",
        "",
        f"- Status: `{payload.get('status')}`",
        f"- Created: `{payload.get('createdAt')}`",
        f"- Goal status: `{payload.get('goalStatus')}`",
        f"- Post-run goal status: `{payload.get('postGoalStatus') or payload.get('goalStatus')}`",
        f"- Dimension: `{gate.get('dimensionId', '')}`",
        f"- Missing gate: `{gate.get('id', '')}`",
        f"- Decision: `{decision.get('status', '')}`",
        f"- Reason: {decision.get('reason', '')}",
        "",
        "## Command",
        "",
        "```bash",
        str(decision.get("command") or ""),
        "```",
    ]
    if payload.get("commandResults"):
        lines.extend(["", "## Command Results", ""])
        for item in payload["commandResults"]:
            lines.extend(
                [
                    f"### `{ ' '.join(item.get('argv') or []) }`",
                    f"- Return code: `{item.get('returncode')}`",
                    "",
                    "```text",
                    str(item.get("stdoutTail") or item.get("stderrTail") or ""),
                    "```",
                    "",
                ]
            )
    if payload.get("nextAction"):
        lines.extend(["", "## Next Action", "", str(payload["nextAction"])])
    post_gate = payload.get("postBlockingGate")
    if isinstance(post_gate, dict) and post_gate:
        lines.extend(
            [
                "",
                "## Post-Run Blocking Gate",
                "",
                f"- Dimension: `{post_gate.get('dimensionId', '')}`",
                f"- Gate: `{post_gate.get('id', '')}`",
                f"- Latest evidence: `{post_gate.get('latestPath', '')}`",
            ]
        )
    if payload.get("followupActions"):
        lines.extend(["", "## Follow-Up Actions", ""])
        for action in payload["followupActions"]:
            lines.extend(
                [
                    f"### {action.get('title') or action.get('id')}",
                    "",
                    f"- Requires manual: `{str(bool(action.get('requiresManual'))).lower()}`",
                    f"- Reason: {action.get('manualReason') or ''}",
                    "",
                    "```bash",
                    str(action.get("command") or ""),
                    "```",
                ]
            )
    return "\n".join(lines).rstrip() + "\n"


def run_goal_autopilot(
    *,
    repo_root: str | Path,
    config_path: str | Path = "config/goal-loop.yaml",
    execute: bool = False,
    timestamp: str | None = None,
    timeout: int = 180,
) -> dict[str, Any]:
    repo = Path(repo_root).expanduser().resolve()
    created_at = timestamp or utc_now()
    goal_status = run_goal_loop_status(repo_root=repo, config_path=config_path, timestamp=created_at)
    gate = _first_missing_gate(goal_status)
    if gate is None:
        decision = AutopilotDecision(
            status="nothing_to_do",
            reason="All goal dimensions are complete.",
            command="",
            can_execute=False,
            gate={},
        )
    else:
        decision = classify_goal_autopilot_command(str(gate.get("remediationCommand") or ""), gate)
    command_results: list[dict[str, Any]] = []
    next_action = ""
    status = decision.status
    if execute and decision.can_execute:
        command_results = _run_command_chain(decision.command, repo=repo, timeout=timeout, gate=gate or {})
        status = "executed_pass" if all(item["returncode"] == 0 for item in command_results) else "executed_fail"
        followups = _followup_actions(command_results)
        if status == "executed_fail" and followups:
            first_manual = next((item for item in followups if item.get("requiresManual")), followups[0])
            next_action = f"Complete provider/operator handoff: {first_manual.get('title') or first_manual.get('id')}."
        else:
            next_action = "Rerun goal autopilot or goal-loop status to inspect the next unfinished gate."
    elif execute and not decision.can_execute:
        followups = []
        next_action = "Operator action is required before autopilot can continue this gate."
    else:
        followups = []
        next_action = "Run with --execute to allow safe allowlisted commands, or perform the manual command if required."
    post_goal_status: dict[str, Any] | None = None
    post_gate: dict[str, Any] | None = None
    if execute:
        post_goal_status = run_goal_loop_status(repo_root=repo, config_path=config_path)
        post_gate = _first_missing_gate(post_goal_status)

    first_followup = followups[0] if followups else {}
    provider_handoff = (
        _refresh_provider_handoff_if_relevant(
            repo=repo,
            created_at=created_at,
            gate=gate or {},
            command_results=command_results,
            followups=followups,
        )
        if execute and followups
        else {"status": "skipped", "reason": "no_followup_actions"}
    )

    out_dir = repo / "artifacts" / "goals" / _date_part(created_at)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = _artifact_stamp(created_at)
    json_path = out_dir / f"goal-autopilot-{stamp}.json"
    md_path = out_dir / f"goal-autopilot-{stamp}.md"
    payload = {
        "schemaVersion": 1,
        "createdAt": created_at,
        "repo": str(repo),
        "goalStatus": goal_status.get("status"),
        "goalSummary": goal_status.get("summary"),
        "postGoalStatus": post_goal_status.get("status") if post_goal_status else "",
        "postGoalSummary": post_goal_status.get("summary") if post_goal_status else {},
        "postBlockingGate": post_gate or {},
        "status": status,
        "executeRequested": execute,
        "decision": decision.to_dict(),
        "commandResults": command_results,
        "followupActions": followups,
        "followupActionCount": len(followups),
        "firstFollowupTitle": str(first_followup.get("title") or first_followup.get("id") or ""),
        "firstFollowupCommand": str(first_followup.get("command") or ""),
        "manualActionCount": sum(1 for action in followups if action.get("requiresManual")),
        "safeFollowupCommandCount": sum(1 for action in followups if not action.get("requiresManual")),
        "providerHandoff": provider_handoff,
        "nextAction": next_action,
        "jsonPath": str(json_path),
        "markdownPath": str(md_path),
    }
    write_json(json_path, payload)
    md_path.write_text(_render_markdown(payload), encoding="utf-8")
    latest_dir = repo / "artifacts" / "goals" / "latest"
    latest_dir.mkdir(parents=True, exist_ok=True)
    write_json(latest_dir / "goal-autopilot.json", payload)
    (latest_dir / "goal-autopilot.md").write_text(_render_markdown(payload), encoding="utf-8")
    return payload
