from __future__ import annotations

import re
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import json

from getinfo.utils import load_data, utc_now, write_json


DEFAULT_STATUS_LEVELS = [
    "planned",
    "scaffolded",
    "implemented",
    "tested",
    "exercised_end_to_end",
    "production_ready",
]


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _date_part(timestamp: str) -> str:
    return timestamp.split("T", 1)[0] if "T" in timestamp else timestamp[:10]


def _resolve_repo_path(repo: Path, rel_path: str) -> Path:
    path = Path(rel_path)
    return path if path.is_absolute() else repo / path


def _evidence_roots(repo: Path) -> list[Path]:
    roots: list[Path] = []
    for raw in (repo, Path(os.environ["GETINFO_HOME"]).expanduser() if os.environ.get("GETINFO_HOME") else None, repo.parent if repo.name == "repo" else None):
        if raw is None:
            continue
        path = raw.resolve()
        if path not in roots:
            roots.append(path)
    return roots


def _goal_artifacts_root(repo: Path) -> Path:
    explicit = os.environ.get("GETINFO_GOAL_ARTIFACT_ROOT")
    if explicit:
        return Path(explicit).expanduser().resolve()
    runtime_home = os.environ.get("GETINFO_HOME")
    if runtime_home:
        home = Path(runtime_home).expanduser().resolve()
        if home != repo:
            return home / "artifacts" / "goals"
    return repo / "artifacts" / "goals"


def _resolve_existing_path(repo: Path, rel_path: str) -> tuple[Path, list[str]]:
    path = Path(rel_path)
    if path.is_absolute():
        return path, [str(path.parent)]
    roots = _evidence_roots(repo)
    for root in roots:
        candidate = root / rel_path
        if candidate.exists():
            return candidate, [str(item) for item in roots]
    return repo / rel_path, [str(item) for item in roots]


def _glob_files(repo: Path, rel_glob: str) -> tuple[list[Path], list[str]]:
    pattern = Path(rel_glob)
    if pattern.is_absolute():
        files = [match for match in sorted(pattern.parent.glob(pattern.name)) if match.is_file()]
        return files, [str(pattern.parent)]
    roots = _evidence_roots(repo)
    seen: set[Path] = set()
    files: list[Path] = []
    for root in roots:
        for match in sorted(root.glob(rel_glob)):
            if not match.is_file():
                continue
            resolved = match.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            files.append(match)
    return files, [str(item) for item in roots]


def _json_file_sort_key(path: Path) -> tuple[str, float, str]:
    created_at = ""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            created_at = str(payload.get("createdAt") or payload.get("created_at") or "")
    except Exception:
        pass
    try:
        mtime = path.stat().st_mtime
    except OSError:
        mtime = 0.0
    return (created_at, mtime, str(path))


def _apply_latest_filter(files: list[Path], evidence: dict[str, Any]) -> tuple[list[Path], int, str | None]:
    total = len(files)
    if not evidence.get("latest"):
        return files, total, None
    if not files:
        return files, total, None
    latest = max(files, key=_json_file_sort_key)
    return [latest], total, str(latest)


def _json_field_value(payload: dict[str, Any], field: str) -> Any:
    value: Any = payload
    for part in field.split("."):
        if not part:
            continue
        if not isinstance(value, dict) or part not in value:
            raise KeyError(part)
        value = value[part]
    return value


def _evaluate_json_condition(payload: dict[str, Any], condition: dict[str, Any]) -> dict[str, Any]:
    field = str(condition.get("field") or "")
    try:
        value = _json_field_value(payload, field)
    except Exception as exc:
        return {
            "field": field,
            "status": "missing",
            "reason": str(exc),
        }
    if "equals" in condition:
        expected = condition.get("equals")
        passed = value == expected
        return {
            "field": field,
            "operator": "equals",
            "expected": expected,
            "observed": value,
            "status": "pass" if passed else "fail",
        }
    if "min" in condition:
        minimum = float(condition.get("min", 0))
        try:
            numeric = float(value)
        except Exception as exc:
            return {
                "field": field,
                "operator": "min",
                "expected": minimum,
                "observed": value,
                "status": "fail",
                "reason": str(exc),
            }
        passed = numeric >= minimum
        return {
            "field": field,
            "operator": "min",
            "expected": minimum,
            "observed": numeric,
            "status": "pass" if passed else "fail",
        }
    return {
        "field": field,
        "status": "unsupported",
        "reason": "condition must define equals or min",
    }


def _normalize_json_conditions(conditions: list[Any]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for condition in conditions:
        if not isinstance(condition, dict):
            continue
        field = str(condition.get("field") or "")
        if not field:
            continue
        item: dict[str, Any] = {"field": field}
        if "equals" in condition:
            item["equals"] = condition.get("equals")
        elif "min" in condition:
            item["min"] = condition.get("min")
        else:
            item["unsupported"] = True
        normalized.append(item)
    return normalized


def _check_evidence(repo: Path, evidence: dict[str, Any]) -> dict[str, Any]:
    kind = evidence.get("kind")
    rel_path = str(evidence.get("path", ""))
    path, search_roots = _resolve_existing_path(repo, rel_path)
    if kind == "path_exists":
        passed = path.exists()
        return {
            "id": evidence.get("id", rel_path),
            "kind": kind,
            "status": "pass" if passed else "missing",
            "path": str(path),
            "search_roots": search_roots,
        }
    if kind == "glob_exists":
        files, search_roots = _glob_files(repo, rel_path)
        return {
            "id": evidence.get("id", rel_path),
            "kind": kind,
            "status": "pass" if files else "missing",
            "path": rel_path,
            "matches": [str(path) for path in files[:10]],
            "match_count": len(files),
            "search_roots": search_roots,
        }
    if kind == "json_field_min":
        field = str(evidence.get("field") or "")
        minimum = float(evidence.get("min", 0))
        files, search_roots = _glob_files(repo, rel_path)
        files, total_match_count, latest_path = _apply_latest_filter(files, evidence)
        if not files:
            return {
                "id": evidence.get("id", rel_path),
                "kind": kind,
                "status": "missing",
                "path": rel_path,
                "field": field,
                "min": minimum,
                "match_count": 0,
                "total_match_count": total_match_count,
                "latestOnly": bool(evidence.get("latest")),
                "latestPath": latest_path,
                "search_roots": search_roots,
            }
        best_value: float | None = None
        best_path: str | None = None
        errors: list[str] = []
        for candidate in files:
            try:
                payload = json.loads(candidate.read_text(encoding="utf-8"))
                value: Any = payload
                for part in field.split("."):
                    if not part:
                        continue
                    if not isinstance(value, dict) or part not in value:
                        raise KeyError(part)
                    value = value[part]
                numeric = float(value)
            except Exception as exc:
                errors.append(f"{candidate}: {exc}")
                continue
            if best_value is None or numeric > best_value:
                best_value = numeric
                best_path = str(candidate)
        passed = best_value is not None and best_value >= minimum
        return {
            "id": evidence.get("id", rel_path),
            "kind": kind,
            "status": "pass" if passed else "below_min",
            "path": rel_path,
            "field": field,
            "min": minimum,
            "best_value": best_value,
            "best_path": best_path,
            "match_count": len(files),
            "total_match_count": total_match_count,
            "latestOnly": bool(evidence.get("latest")),
            "latestPath": latest_path,
            "errors": errors[:5],
            "search_roots": search_roots,
        }
    if kind == "json_field_equals":
        field = str(evidence.get("field") or "")
        expected = evidence.get("equals")
        files, search_roots = _glob_files(repo, rel_path)
        files, total_match_count, latest_path = _apply_latest_filter(files, evidence)
        if not files:
            return {
                "id": evidence.get("id", rel_path),
                "kind": kind,
                "status": "missing",
                "path": rel_path,
                "field": field,
                "equals": expected,
                "match_count": 0,
                "total_match_count": total_match_count,
                "latestOnly": bool(evidence.get("latest")),
                "latestPath": latest_path,
                "search_roots": search_roots,
            }
        observed_values: list[Any] = []
        non_matching_values: dict[str, int] = {}
        errors: list[str] = []
        passing_path: str | None = None
        for candidate in files:
            try:
                payload = json.loads(candidate.read_text(encoding="utf-8"))
                value: Any = payload
                for part in field.split("."):
                    if not part:
                        continue
                    if not isinstance(value, dict) or part not in value:
                        raise KeyError(part)
                    value = value[part]
                observed_values.append(value)
            except Exception as exc:
                errors.append(f"{candidate}: {exc}")
                continue
            if value == expected:
                if passing_path is None:
                    passing_path = str(candidate)
                continue
            value_key = str(value)
            non_matching_values[value_key] = non_matching_values.get(value_key, 0) + 1
        return {
            "id": evidence.get("id", rel_path),
            "kind": kind,
            "status": "pass" if passing_path else "value_mismatch",
            "path": rel_path,
            "field": field,
            "equals": expected,
            "observed_values": observed_values[:10],
            "non_matching_values": non_matching_values,
            "best_path": passing_path,
            "match_count": len(files),
            "total_match_count": total_match_count,
            "latestOnly": bool(evidence.get("latest")),
            "latestPath": latest_path,
            "errors": errors[:5],
            "search_roots": search_roots,
        }
    if kind == "json_fields_match":
        conditions = evidence.get("conditions")
        if not isinstance(conditions, list) or not conditions:
            return {
                "id": evidence.get("id", rel_path),
                "kind": kind,
                "status": "invalid_evidence",
                "path": rel_path,
                "reason": "json_fields_match requires a non-empty conditions list",
            }
        normalized_conditions = _normalize_json_conditions(conditions)
        files, search_roots = _glob_files(repo, rel_path)
        files, total_match_count, latest_path = _apply_latest_filter(files, evidence)
        if not files:
            return {
                "id": evidence.get("id", rel_path),
                "kind": kind,
                "status": "missing",
                "path": rel_path,
                "condition_count": len(normalized_conditions),
                "conditions": normalized_conditions,
                "sameFileRequired": True,
                "match_count": 0,
                "total_match_count": total_match_count,
                "latestOnly": bool(evidence.get("latest")),
                "latestPath": latest_path,
                "search_roots": search_roots,
            }
        errors: list[str] = []
        candidate_results: list[dict[str, Any]] = []
        passing_path: str | None = None
        for candidate in files:
            try:
                payload = json.loads(candidate.read_text(encoding="utf-8"))
                if not isinstance(payload, dict):
                    raise TypeError("top-level JSON must be an object")
            except Exception as exc:
                errors.append(f"{candidate}: {exc}")
                continue
            checks = [
                _evaluate_json_condition(payload, condition)
                for condition in conditions
                if isinstance(condition, dict)
            ]
            passed = len(checks) == len(conditions) and all(check["status"] == "pass" for check in checks)
            if passed and passing_path is None:
                passing_path = str(candidate)
            candidate_results.append(
                {
                    "path": str(candidate),
                    "status": "pass" if passed else "fail",
                    "failed_conditions": [check for check in checks if check["status"] != "pass"],
                }
            )
        return {
            "id": evidence.get("id", rel_path),
            "kind": kind,
            "status": "pass" if passing_path else "no_single_match",
            "path": rel_path,
            "condition_count": len(normalized_conditions),
            "conditions": normalized_conditions,
            "sameFileRequired": True,
            "best_path": passing_path,
            "match_count": len(files),
            "total_match_count": total_match_count,
            "latestOnly": bool(evidence.get("latest")),
            "latestPath": latest_path,
            "candidates": candidate_results[:10],
            "errors": errors[:5],
            "search_roots": search_roots,
        }
    return {
        "id": evidence.get("id", rel_path or "unknown"),
        "kind": kind or "unknown",
        "status": "unsupported",
        "path": str(path) if rel_path else "",
        "reason": f"unsupported evidence kind: {kind}",
    }


def _stage_checks(repo: Path, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [_check_evidence(repo, item) for item in items]


def _stage_passed(checks: list[dict[str, Any]]) -> bool:
    return bool(checks) and all(check.get("status") == "pass" for check in checks)


def _latest_json(repo: Path, rel_glob: str) -> dict[str, Any]:
    files = [path for path in sorted(repo.glob(rel_glob)) if path.is_file()]
    if not files:
        return {}
    try:
        payload = json.loads(files[-1].read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _latest_artifact_payload(repo: Path, rel_glob: str) -> tuple[Path | None, dict[str, Any]]:
    files, _search_roots = _glob_files(repo, rel_glob)
    if not files:
        return None, {}
    latest = max(files, key=_json_file_sort_key)
    try:
        payload = json.loads(latest.read_text(encoding="utf-8"))
    except Exception:
        return latest, {}
    return latest, payload if isinstance(payload, dict) else {}


def _known_blockers(repo: Path) -> list[dict[str, Any]]:
    blockers: list[dict[str, Any]] = []
    handoff_path, handoff = _latest_artifact_payload(repo, "artifacts/deployment/ai-provider-handoff-*.json")
    if handoff.get("status") == "blocked":
        recommended = handoff.get("recommendedPath") if isinstance(handoff.get("recommendedPath"), dict) else {}
        progress = handoff.get("providerWaitingProgress") if isinstance(handoff.get("providerWaitingProgress"), dict) else {}
        blockers.append(
            {
                "id": "ai_provider_readiness",
                "status": "blocked",
                "artifactPath": str(handoff_path or ""),
                "recommendedProvider": str(recommended.get("provider") or ""),
                "recommendedReason": str(recommended.get("reason") or ""),
                "blockers": [str(item) for item in handoff.get("blockers", []) if item]
                if isinstance(handoff.get("blockers"), list)
                else [],
                "providerWaitingProgress": progress,
            }
        )
    return blockers


def _task_step_command(task_pack: dict[str, Any], step_id: str) -> str:
    steps = task_pack.get("steps") if isinstance(task_pack.get("steps"), list) else []
    for step in steps:
        if isinstance(step, dict) and step.get("id") == step_id:
            return str(step.get("command") or "")
    return ""


def _deployment_remediation_context(repo: Path) -> dict[str, str]:
    handoff = _latest_json(repo, "artifacts/deployment/atlas-handoff-*.json")
    if not handoff:
        return {}
    task_pack = handoff.get("operatorTaskPack") if isinstance(handoff.get("operatorTaskPack"), dict) else {}
    proof_return = handoff.get("proofReturn") if isinstance(handoff.get("proofReturn"), dict) else {}
    commands = handoff.get("commands") if isinstance(handoff.get("commands"), dict) else {}
    local_proof = commands.get("localProofReturn") if isinstance(commands.get("localProofReturn"), list) else []
    webui_proof = handoff.get("webuiProof") if isinstance(handoff.get("webuiProof"), dict) else {}
    completion_gate = task_pack.get("completionGate") if isinstance(task_pack.get("completionGate"), dict) else {}
    proof_command = str(completion_gate.get("command") or proof_return.get("proofVerificationCommand") or "")
    remote_deploy_command = _task_step_command(task_pack, "run_remote_vps_deploy") or (
        str(local_proof[0]) if local_proof else ""
    )
    remote_suite_command = _task_step_command(task_pack, "run_remote_acceptance_suite")
    if not remote_suite_command and remote_deploy_command:
        remote_suite_command = remote_deploy_command.replace("scripts/remote_vps_deploy.py", "scripts/remote_acceptance_suite.py")
    webui_acceptance_command = _task_step_command(task_pack, "run_webui_remote_acceptance") or str(
        webui_proof.get("acceptanceCommand") or ""
    )
    tunnel_command = str(webui_proof.get("tunnelCommand") or "")
    if tunnel_command and webui_acceptance_command:
        webui_command = f"{tunnel_command} && {webui_acceptance_command}"
    else:
        webui_command = webui_acceptance_command or tunnel_command
    return {
        "proof": proof_command,
        "remote_deploy": remote_deploy_command,
        "remote_suite": remote_suite_command,
        "webui": webui_command,
    }


def _add_remediation(repo: Path, check: dict[str, Any]) -> dict[str, Any]:
    check_id = str(check.get("id") or "")
    context = _deployment_remediation_context(repo)
    command = ""
    description = ""
    if check_id == "deployment_proof_verification_complete":
        command = context.get("proof", "")
        description = "Verify imported remote VPS/WebUI artifacts; completeProof must be true."
    elif check_id == "remote_acceptance_suite_complete":
        command = context.get("remote_suite", "") or context.get("remote_deploy", "")
        description = "Run the full remote deployment/WebUI proof suite; suite status must pass with completeProof=true."
    elif check_id == "ai_provider_readiness_passed":
        command = (
            "python3 scripts/expert_lens_backlog_bridge.py --repo-root /opt/getinformation/repo --profile vps_public && "
            "python3 scripts/expert_lens_backlog_executor.py --repo-root /opt/getinformation/repo --profile vps_public --ai-mode off && "
            "python3 scripts/ai_provider_readiness.py --profile vps_public"
        )
        description = "Continue provider-waiting expert corpus/backlog progress, then verify at least one high-reasoning AI provider for dynamic research agents."
    elif check_id == "postgres_primary_profile_ready":
        command = (
            "sudo install -d -m 700 /opt/getinformation/secrets/env && "
            "sudo sh -c 'touch /opt/getinformation/secrets/env/getinformation.env && chmod 600 /opt/getinformation/secrets/env/getinformation.env' && "
            "sudoedit /opt/getinformation/secrets/env/getinformation.env && "
            "GETINFO_HOME=/opt/getinformation python3 scripts/runtime_readiness.py --profile vps_public --require-database-url && "
            "GETINFO_HOME=/opt/getinformation python3 scripts/init_runtime_db.py --profile vps_public"
        )
        description = "Add GETINFO_DATABASE_URL to the protected VPS env file, verify the profile can see Postgres without leaking the URL, then initialize the schema."
    elif check_id == "postgres_primary_acceptance_passed":
        command = (
            "GETINFO_HOME=/opt/getinformation python3 scripts/bootstrap_local_postgres.py --profile vps_public --install-missing --execute && "
            "GETINFO_HOME=/opt/getinformation python3 scripts/runtime_readiness.py --profile vps_public --require-database-url && "
            "GETINFO_HOME=/opt/getinformation python3 scripts/init_runtime_db.py --profile vps_public && "
            "GETINFO_HOME=/opt/getinformation python3 scripts/postgres_primary_acceptance.py --profile vps_public"
        )
        description = "Bootstrap or repair the local VPS Postgres primary store, verify runtime DB visibility, initialize schema, and produce the populated Postgres primary acceptance artifact."
    elif check_id.startswith("remote_vps_") or check_id.startswith("vps_acceptance_"):
        command = context.get("remote_deploy", "")
        description = "Run the real remote VPS deploy/acceptance flow and import returned artifacts."
        if check_id.startswith("remote_vps_probe"):
            command = "python3 scripts/remote_vps_probe.py --host info --profile local_dev"
            description = "Probe live SSH reachability for the production VPS alias; this must be fresh and passing."
    elif check_id.startswith("webui_remote_acceptance_"):
        command = context.get("webui", "")
        description = "Open the SSH WebUI tunnel and run remote WebUI acceptance against vps_public."
    elif check_id.startswith("expert_lens_"):
        command = (
            "python3 scripts/expert_lens_backlog_bridge.py --repo-root /opt/getinformation/repo --profile vps_public && "
            "python3 scripts/expert_lens_backlog_executor.py --repo-root /opt/getinformation/repo --profile vps_public --ai-mode off && "
            "python3 scripts/ai_provider_readiness.py --profile vps_public && "
            "GETINFO_HOME=/opt/getinformation python3 scripts/run_contract.py --contract contracts/daily-heavy-intelligence.yaml && "
            "python3 scripts/expert_lens_acceptance.py --profile vps_public"
        )
        description = "Continue provider-waiting expert corpus/backlog progress, verify AI readiness, run a live dynamic daily-heavy expert lens pass, then write Expert Lens acceptance."
    if not command:
        return check
    return {
        **check,
        "remediationCommand": command,
        "remediationDescription": description,
        "remediationSource": "atlas_handoff",
    }


def _dimension_status(
    repo: Path,
    dimension: dict[str, Any],
    levels: list[str],
) -> dict[str, Any]:
    gates = dimension.get("phase_gates", {})
    if not isinstance(gates, dict):
        gates = {}
    checks_by_stage: dict[str, list[dict[str, Any]]] = {}
    current = "planned"
    next_gap: dict[str, Any] | None = None
    for level in levels:
        if level == "planned":
            checks_by_stage[level] = [{"id": "goal.dimension_defined", "kind": "config", "status": "pass"}]
            continue
        stage_items = gates.get(level, [])
        if not isinstance(stage_items, list):
            stage_items = []
        stage_checks = _stage_checks(repo, stage_items)
        checks_by_stage[level] = stage_checks
        if _stage_passed(stage_checks):
            current = level
            continue
        if next_gap is None:
            missing = [
                _add_remediation(repo, check)
                for check in stage_checks
                if check.get("status") != "pass"
            ]
            next_gap = {
                "target_status": level,
                "missing_evidence": missing
                or [
                    _add_remediation(
                        repo,
                        {"id": f"{level}.evidence", "status": "missing", "reason": "stage has no evidence checks"},
                    )
                ],
            }
        break
    target = str(dimension.get("target_status", "production_ready"))
    return {
        "id": dimension["id"],
        "label": dimension.get("label", dimension["id"]),
        "priority": dimension.get("priority", "P1"),
        "current_status": current,
        "target_status": target,
        "is_complete": current == target,
        "next_gap": next_gap,
        "checks_by_stage": checks_by_stage,
    }


def _weakest_dimension(dimensions: list[dict[str, Any]], levels: list[str]) -> str | None:
    incomplete = [dimension for dimension in dimensions if not dimension.get("is_complete")]
    if not incomplete:
        return None
    priority_rank = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
    level_rank = {level: index for index, level in enumerate(levels)}
    weakest = min(
        incomplete,
        key=lambda item: (
            level_rank.get(str(item.get("current_status")), 999),
            priority_rank.get(str(item.get("priority")), 9),
            str(item.get("id")),
        ),
    )
    return str(weakest["id"])


def _render_scoreboard(result: dict[str, Any]) -> str:
    lines = [
        f"# {result['goal_id']} Goal Loop Scoreboard",
        "",
        f"- Created: {result['createdAt']}",
        f"- Status: {result['status']}",
        f"- Weakest high-impact dimension: {result['summary']['weakest_high_impact_dimension'] or 'none'}",
        "",
        "| Dimension | Priority | Current | Target | Next Gap |",
        "| --- | --- | --- | --- | --- |",
    ]
    for dimension in result["dimensions"]:
        gap = dimension.get("next_gap") or {}
        next_target = gap.get("target_status", "")
        missing = gap.get("missing_evidence") or []
        missing_ids = ", ".join(str(item.get("id")) for item in missing[:3])
        next_gap = f"{next_target}: {missing_ids}" if next_target else ""
        lines.append(
            "| {label} | {priority} | {current} | {target} | {gap} |".format(
                label=str(dimension["label"]).replace("|", "\\|"),
                priority=dimension.get("priority", ""),
                current=dimension["current_status"],
                target=dimension["target_status"],
                gap=next_gap.replace("|", "\\|"),
            )
        )
    lines.append("")
    return "\n".join(lines)


def _write_latest(path: Path, latest_path: Path) -> None:
    latest_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, latest_path)


def _goal_state_payload(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in payload.items()
        if key not in {"createdAt", "artifact_paths", "snapshot"}
    }


def _parse_goal_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _load_latest_goal_progress(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    return payload if isinstance(payload, dict) else None


def _snapshot_decision(
    result: dict[str, Any],
    *,
    latest_payload: dict[str, Any] | None,
    created_at: str,
    interval_seconds: int,
) -> tuple[bool, str]:
    if latest_payload is None:
        return True, "initial_snapshot"
    if _goal_state_payload(latest_payload) != _goal_state_payload(result):
        return True, "state_changed"
    previous_paths = latest_payload.get("artifact_paths")
    if not isinstance(previous_paths, dict):
        return True, "missing_snapshot_reference"
    for key in ("progress", "scoreboard"):
        raw_path = previous_paths.get(key)
        if not isinstance(raw_path, str) or not Path(raw_path).is_file():
            return True, "missing_snapshot_reference"
    try:
        elapsed_seconds = (
            _parse_goal_timestamp(created_at)
            - _parse_goal_timestamp(str(latest_payload["createdAt"]))
        ).total_seconds()
    except (KeyError, TypeError, ValueError):
        return True, "invalid_previous_timestamp"
    if elapsed_seconds < 0:
        return True, "clock_regression"
    if interval_seconds <= 0 or elapsed_seconds >= interval_seconds:
        return True, "periodic_checkpoint"
    return False, "unchanged_within_interval"


def run_goal_loop_status(
    *,
    repo_root: str | Path,
    config_path: str | Path | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    repo = Path(repo_root).expanduser().resolve()
    config_file = Path(config_path) if config_path else repo / "config" / "goal-loop.yaml"
    if not config_file.is_absolute():
        config_file = repo / config_file
    config = load_data(config_file)
    levels = list(config.get("status_levels") or DEFAULT_STATUS_LEVELS)
    dimensions_config = config.get("dimensions")
    if not isinstance(dimensions_config, list) or not dimensions_config:
        raise ValueError(f"{config_file} must define at least one goal-loop dimension")
    created_at = timestamp or utc_now()
    dimensions = [_dimension_status(repo, item, levels) for item in dimensions_config]
    complete = all(item["is_complete"] for item in dimensions)
    result: dict[str, Any] = {
        "schemaVersion": 1,
        "goal_id": config.get("goal_id", "private_research_os"),
        "status": "complete" if complete else "in_progress",
        "createdAt": created_at,
        "repo": str(repo),
        "configPath": str(config_file),
        "status_levels": levels,
        "summary": {
            "dimension_count": len(dimensions),
            "complete_dimension_count": sum(1 for item in dimensions if item["is_complete"]),
            "weakest_high_impact_dimension": _weakest_dimension(dimensions, levels),
            "known_blockers": _known_blockers(repo),
        },
        "dimensions": dimensions,
    }
    stamp = _artifact_stamp(created_at)
    date = _date_part(created_at)
    goals_root = _goal_artifacts_root(repo)
    artifact_dir = goals_root / date
    progress_path = artifact_dir / f"progress-{stamp}.json"
    scoreboard_path = artifact_dir / f"scoreboard-{stamp}.md"
    latest_progress_path = goals_root / "latest" / "progress.json"
    latest_scoreboard_path = goals_root / "latest" / "scoreboard.md"
    interval_seconds = max(int(config.get("snapshot_interval_seconds", 3600)), 0)
    latest_payload = _load_latest_goal_progress(latest_progress_path)
    write_snapshot, snapshot_reason = _snapshot_decision(
        result,
        latest_payload=latest_payload,
        created_at=created_at,
        interval_seconds=interval_seconds,
    )
    if not write_snapshot and latest_payload is not None:
        previous_paths = latest_payload["artifact_paths"]
        progress_path = Path(previous_paths["progress"])
        scoreboard_path = Path(previous_paths["scoreboard"])
    result["artifact_paths"] = {
        "progress": str(progress_path),
        "scoreboard": str(scoreboard_path),
        "latest_progress": str(latest_progress_path),
        "latest_scoreboard": str(latest_scoreboard_path),
    }
    result["snapshot"] = {
        "written": write_snapshot,
        "reason": snapshot_reason,
        "interval_seconds": interval_seconds,
    }
    scoreboard = _render_scoreboard(result)
    if write_snapshot:
        write_json(progress_path, result)
        scoreboard_path.parent.mkdir(parents=True, exist_ok=True)
        scoreboard_path.write_text(scoreboard, encoding="utf-8")
        _write_latest(progress_path, latest_progress_path)
        _write_latest(scoreboard_path, latest_scoreboard_path)
    else:
        write_json(latest_progress_path, result)
        latest_scoreboard_path.parent.mkdir(parents=True, exist_ok=True)
        latest_scoreboard_path.write_text(scoreboard, encoding="utf-8")
    return result
