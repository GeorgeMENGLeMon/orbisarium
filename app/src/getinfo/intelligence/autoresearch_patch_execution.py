from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.utils import append_jsonl, utc_now, write_json


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def _loads(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _artifact_root(artifact_dir: Path) -> Path:
    resolved = artifact_dir.resolve()
    for parent in [resolved, *resolved.parents]:
        if parent.name == "runs":
            return parent.parent
    return resolved


def _request_prompt(bundle: dict[str, Any], *, execution_mode: str) -> str:
    prompt = str(bundle.get("codexExecutionPrompt") or "").strip()
    if execution_mode == "proposal_only":
        return (
            prompt
            + "\n\nAdditional execution constraint: proposal-only mode. Do not edit files. "
            "Review the bundle, identify missing context, and produce a patch execution plan with risks and required tests."
        ).strip()
    return prompt


def _build_execution_request(row: dict[str, Any], *, run_id: str, execution_mode: str) -> dict[str, Any]:
    bundle = _loads(row.get("bundle_json"))
    execution_id = f"autoresearch_patch_execution_{_digest(row['id'], execution_mode)}"
    before_after = bundle.get("beforeAfterEval") if isinstance(bundle.get("beforeAfterEval"), dict) else {}
    return {
        "schemaVersion": 1,
        "executionId": execution_id,
        "status": "queued",
        "executionMode": execution_mode,
        "runId": run_id,
        "patchBundleId": row["id"],
        "patchPlanId": row["patch_plan_id"],
        "proposalId": row["proposal_id"],
        "taskId": row["task_id"],
        "domain": row["domain"],
        "metricId": bundle.get("metricId"),
        "candidateBranch": bundle.get("candidateBranch"),
        "allowedEditTargets": bundle.get("allowedEditTargets") or [],
        "acceptanceCommands": bundle.get("acceptanceCommands") or [],
        "beforeAfterEval": before_after,
        "codexExecutionPrompt": _request_prompt(bundle, execution_mode=execution_mode),
        "dispatchPolicy": {
            "proposalFirst": True,
            "humanApprovalRequiredBeforeMerge": True,
            "humanApprovalRequiredBeforeDeployment": True,
            "autonomousProductionMutationAllowed": False,
            "defaultConsumer": "codex_exec_or_human_review",
        },
        "expectedArtifacts": [
            "implementation note",
            "before metric observation",
            "after metric observation",
            "acceptance command results",
            "keep/revert/proposal decision",
        ],
    }


def _markdown(request: dict[str, Any]) -> str:
    def bullets(items: list[Any]) -> str:
        return "\n".join(f"- {item}" for item in items) if items else "- None recorded"

    return "\n\n".join(
        [
            f"# AutoResearch Patch Execution Request: {request['domain']} / {request.get('metricId')}",
            f"Status: `{request['status']}`  \nMode: `{request['executionMode']}`  \nBundle: `{request['patchBundleId']}`  \nCandidate branch: `{request.get('candidateBranch')}`",
            "## Allowed Edit Targets\n\n" + bullets(request.get("allowedEditTargets") or []),
            "## Before / After Eval\n\n"
            + f"- Before: `{request.get('beforeAfterEval', {}).get('beforeCommand')}`\n"
            + f"- After: `{request.get('beforeAfterEval', {}).get('afterCommand')}`\n"
            + f"- Success rule: {request.get('beforeAfterEval', {}).get('successRule')}",
            "## Acceptance Commands\n\n" + bullets(request.get("acceptanceCommands") or []),
            "## Expected Artifacts\n\n" + bullets(request.get("expectedArtifacts") or []),
            "## Dispatch Policy\n\n"
            + "- Proposal-first: true\n"
            + "- Human approval before merge: true\n"
            + "- Human approval before deployment: true\n"
            + "- Autonomous production mutation: false",
            "## Codex Execution Prompt\n\n```text\n" + str(request.get("codexExecutionPrompt") or "").strip() + "\n```",
        ]
    ) + "\n"


def _write_request_artifacts(
    *,
    artifact_dir: Path,
    execution_id: str,
    request: dict[str, Any],
) -> tuple[Path, Path]:
    root = _artifact_root(artifact_dir)
    out_dir = root / "evolution" / "autoresearch-patch-executions"
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{execution_id}.json"
    md_path = out_dir / f"{execution_id}.md"
    write_json(json_path, request)
    md_path.write_text(_markdown(request), encoding="utf-8")
    return json_path, md_path


def _is_safe_relative_target(target: object) -> bool:
    raw = str(target or "").strip()
    if not raw:
        return False
    path = Path(raw)
    if path.is_absolute() or ".." in path.parts:
        return False
    return not any(
        forbidden in raw
        for forbidden in (
            "secrets/",
            "/secrets",
            ".ssh",
            "auth.json",
            ".env",
            "getinformation.env",
            "/etc/",
        )
    )


def _preflight_request(request: dict[str, Any], *, project_root: Path) -> dict[str, Any]:
    blocking: list[str] = []
    warnings: list[str] = []
    allowed_targets = list(request.get("allowedEditTargets") or [])
    acceptance_commands = list(request.get("acceptanceCommands") or [])
    before_after = request.get("beforeAfterEval") if isinstance(request.get("beforeAfterEval"), dict) else {}
    policy = request.get("dispatchPolicy") if isinstance(request.get("dispatchPolicy"), dict) else {}
    prompt = str(request.get("codexExecutionPrompt") or "")

    if not allowed_targets:
        blocking.append("allowedEditTargets is empty")
    unsafe_targets = [target for target in allowed_targets if not _is_safe_relative_target(target)]
    if unsafe_targets:
        blocking.append(f"unsafe allowedEditTargets: {unsafe_targets}")
    missing_targets = [target for target in allowed_targets if _is_safe_relative_target(target) and not (project_root / str(target).rstrip("/")).exists()]
    if missing_targets:
        warnings.append(f"allowed edit targets do not exist yet and may need creation or plan refinement: {missing_targets}")
    if not acceptance_commands:
        blocking.append("acceptanceCommands is empty")
    if not before_after.get("beforeCommand") or not before_after.get("afterCommand"):
        blocking.append("beforeAfterEval must include beforeCommand and afterCommand")
    if not str(request.get("candidateBranch") or "").startswith("autoresearch/"):
        blocking.append("candidateBranch must start with autoresearch/")
    if not prompt.strip():
        blocking.append("codexExecutionPrompt is empty")
    if "Do not modify secrets" not in prompt:
        blocking.append("codexExecutionPrompt missing secret safety rule")
    if policy.get("autonomousProductionMutationAllowed") is not False:
        blocking.append("dispatchPolicy.autonomousProductionMutationAllowed must be false")
    if policy.get("humanApprovalRequiredBeforeMerge") is not True:
        blocking.append("dispatchPolicy.humanApprovalRequiredBeforeMerge must be true")
    return {
        "ready": not blocking,
        "blockingIssues": blocking,
        "warnings": warnings,
        "nextAction": (
            "ready_for_candidate_patch"
            if not blocking
            else "repair_execution_request_before_candidate_patch"
        ),
    }


def _preflight_markdown(payload: dict[str, Any]) -> str:
    def bullets(items: list[Any]) -> str:
        return "\n".join(f"- {item}" for item in items) if items else "- None"

    return "\n\n".join(
        [
            f"# AutoResearch Patch Execution Preflight: {payload['executionId']}",
            f"Status: `{payload['status']}`  \nReady: `{payload['ready']}`  \nDomain: `{payload['domain']}`  \nMetric: `{payload.get('metricId')}`",
            "## Blocking Issues\n\n" + bullets(payload.get("blockingIssues") or []),
            "## Warnings\n\n" + bullets(payload.get("warnings") or []),
            "## Next Action\n\n" + str(payload.get("nextAction") or ""),
        ]
    ) + "\n"


def _write_preflight_artifacts(
    *,
    artifact_dir: Path,
    execution_id: str,
    payload: dict[str, Any],
) -> tuple[Path, Path]:
    root = _artifact_root(artifact_dir)
    out_dir = root / "evolution" / "autoresearch-patch-preflights"
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{execution_id}.json"
    md_path = out_dir / f"{execution_id}.md"
    write_json(json_path, payload)
    md_path.write_text(_preflight_markdown(payload), encoding="utf-8")
    return json_path, md_path


def _candidate_patch_markdown(payload: dict[str, Any]) -> str:
    def bullets(items: list[Any]) -> str:
        return "\n".join(f"- {item}" for item in items) if items else "- None"

    return "\n\n".join(
        [
            f"# Candidate Patch Run: {payload['domain']} / {payload.get('metricId')}",
            f"Status: `{payload['status']}`  \nExecution: `{payload['executionId']}`  \nCandidate branch: `{payload.get('candidateBranch')}`",
            "## Workspace Plan\n\n"
            + f"- Git repo detected: `{payload['workspacePlan']['gitRepoDetected']}`\n"
            + f"- Strategy: `{payload['workspacePlan']['strategy']}`\n"
            + f"- Workspace path: `{payload['workspacePlan']['workspacePath']}`",
            "## Before Metric\n\n"
            + f"- Command: `{payload['beforeMetric']['command']}`\n"
            + f"- Status: `{payload['beforeMetric']['status']}`",
            "## After Metric\n\n"
            + f"- Command: `{payload['afterMetric']['command']}`\n"
            + f"- Status: `{payload['afterMetric']['status']}`",
            "## Acceptance Commands\n\n" + bullets(payload.get("acceptanceCommands") or []),
            "## Allowed Edit Targets\n\n" + bullets(payload.get("allowedEditTargets") or []),
            "## Next Action\n\n" + str(payload.get("nextAction") or ""),
            "## Codex Work Order\n\n```text\n" + str(payload.get("codexWorkOrder") or "").strip() + "\n```",
        ]
    ) + "\n"


def _write_candidate_patch_artifacts(
    *,
    artifact_dir: Path,
    candidate_patch_run_id: str,
    payload: dict[str, Any],
) -> tuple[Path, Path]:
    root = _artifact_root(artifact_dir)
    out_dir = root / "evolution" / "autoresearch-candidate-patch-runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{candidate_patch_run_id}.json"
    md_path = out_dir / f"{candidate_patch_run_id}.md"
    write_json(json_path, payload)
    md_path.write_text(_candidate_patch_markdown(payload), encoding="utf-8")
    return json_path, md_path


def _candidate_evaluation_markdown(payload: dict[str, Any]) -> str:
    return "\n\n".join(
        [
            f"# Candidate Patch Metric Evaluation: {payload['domain']} / {payload.get('metricId')}",
            f"Status: `{payload['status']}`  \nDecision: `{payload['decision']}`  \nCandidate patch run: `{payload['candidatePatchRunId']}`",
            "## Metric Snapshot\n\n"
            + f"- Direction: `{payload.get('direction')}`\n"
            + f"- Baseline: `{payload.get('baselineValue')}`\n"
            + f"- Before: `{payload.get('beforeValue')}`\n"
            + f"- After: `{payload.get('afterValue')}`\n"
            + f"- Delta: `{payload.get('delta')}`",
            "## Rationale\n\n" + str(payload.get("rationale") or ""),
            "## Next Action\n\n" + str(payload.get("nextAction") or ""),
        ]
    ) + "\n"


def _write_candidate_evaluation_artifacts(
    *,
    artifact_dir: Path,
    evaluation_id: str,
    payload: dict[str, Any],
) -> tuple[Path, Path]:
    root = _artifact_root(artifact_dir)
    out_dir = root / "evolution" / "autoresearch-candidate-patch-evaluations"
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{evaluation_id}.json"
    md_path = out_dir / f"{evaluation_id}.md"
    write_json(json_path, payload)
    md_path.write_text(_candidate_evaluation_markdown(payload), encoding="utf-8")
    return json_path, md_path


def _candidate_execution_markdown(payload: dict[str, Any]) -> str:
    return "\n\n".join(
        [
            f"# Candidate Patch Execution Result: {payload['domain']} / {payload.get('metricId')}",
            f"Status: `{payload['status']}`  \nMode: `{payload['executionMode']}`  \nCandidate patch run: `{payload['candidatePatchRunId']}`",
            "## Gate\n\n"
            + f"- Allowed: `{payload['gate']['allowed']}`\n"
            + f"- Reason: {payload['gate']['reason']}",
            "## Workspace\n\n"
            + f"- Strategy: `{payload['workspace'].get('strategy')}`\n"
            + f"- Path: `{payload['workspace'].get('workspacePath')}`",
            "## Commands\n\n"
            + f"- Before metric: `{payload['commands'].get('beforeMetric')}`\n"
            + f"- After metric: `{payload['commands'].get('afterMetric')}`\n"
            + f"- Acceptance: `{len(payload['commands'].get('acceptance') or [])}` command(s)",
            "## Next Action\n\n" + str(payload.get("nextAction") or ""),
        ]
    ) + "\n"


def _write_candidate_execution_artifacts(
    *,
    artifact_dir: Path,
    execution_result_id: str,
    payload: dict[str, Any],
) -> tuple[Path, Path]:
    root = _artifact_root(artifact_dir)
    out_dir = root / "evolution" / "autoresearch-candidate-patch-execution-results"
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{execution_result_id}.json"
    md_path = out_dir / f"{execution_result_id}.md"
    write_json(json_path, payload)
    md_path.write_text(_candidate_execution_markdown(payload), encoding="utf-8")
    return json_path, md_path


def _latest_metric_snapshot(conn: sqlite3.Connection, metric_id: str) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT id, run_id, value, direction, observed_at, evidence_json, raw_json
        FROM autoresearch_metric_observations
        WHERE metric_id = ?
        ORDER BY observed_at DESC, rowid DESC
        LIMIT 1
        """,
        (metric_id,),
    ).fetchone()
    baseline = conn.execute(
        """
        SELECT id, baseline_value, sample_count, updated_at, raw_json
        FROM autoresearch_baselines
        WHERE metric_id = ? AND scope_type = 'global' AND scope_id = 'global'
        LIMIT 1
        """,
        (metric_id,),
    ).fetchone()
    return {
        "observation": {
            "id": row["id"],
            "run_id": row["run_id"],
            "value": float(row["value"]),
            "direction": row["direction"],
            "observed_at": row["observed_at"],
            "evidence": _loads(row["evidence_json"]),
            "raw": _loads(row["raw_json"]),
        }
        if row
        else None,
        "baseline": {
            "id": baseline["id"],
            "value": float(baseline["baseline_value"]),
            "sample_count": int(baseline["sample_count"]),
            "updated_at": baseline["updated_at"],
            "raw": _loads(baseline["raw_json"]),
        }
        if baseline
        else None,
    }


def _extract_after_value(candidate: dict[str, Any]) -> float | None:
    for path in (
        ("_afterMetricObservation", "value"),
        ("afterMetric", "observedValue"),
        ("afterMetric", "value"),
    ):
        current: Any = candidate
        for key in path:
            if not isinstance(current, dict) or key not in current:
                current = None
                break
            current = current[key]
        if current is not None:
            try:
                return float(current)
            except (TypeError, ValueError):
                continue
    return None


def _candidate_execution_gate(
    *,
    candidate: dict[str, Any],
    project_root: Path,
    dry_run: bool,
    allow_execution: bool,
) -> tuple[str, bool, str, str]:
    if dry_run:
        return (
            "deferred_dry_run",
            False,
            "contract dry-run records the execution work order but does not mutate files or run Codex",
            "run_non_dry_candidate_patch_with_explicit_safety_flag",
        )
    if not allow_execution and os.environ.get("GETINFO_AUTORESEARCH_EXECUTE_PATCHES") != "1":
        return (
            "blocked_safety_gate",
            False,
            "candidate patch execution requires allow_execution=true or GETINFO_AUTORESEARCH_EXECUTE_PATCHES=1",
            "approve_candidate_patch_execution_or_keep_as_manual_work_order",
        )
    if str(candidate.get("status") or "") not in {"awaiting_candidate_patch", "prepared", "prepared_dry_run", "candidate_patch_prepared"}:
        return (
            "blocked_wrong_candidate_status",
            False,
            f"candidate status is {candidate.get('status')}",
            "rerun_prepare_and_evaluate_candidate_patch",
        )
    if not _git_repo_detected(project_root):
        return (
            "blocked_no_git_repo",
            False,
            "project root is not a git repository, so an isolated worktree cannot be created safely",
            "run_from_git_checkout_or_external_candidate_workspace",
        )
    if not str(candidate.get("candidateBranch") or "").startswith("autoresearch/"):
        return (
            "blocked_missing_candidate_branch",
            False,
            "candidate branch is missing or does not start with autoresearch/",
            "repair_candidate_patch_run_branch",
        )
    return (
        "ready_for_guarded_codex_candidate_patch",
        True,
        "all deterministic gates passed; guarded Codex worktree execution can be implemented by the next consumer",
        "run_guarded_codex_candidate_patch_executor",
    )


def _decision_from_values(
    *,
    before_value: float | None,
    after_value: float | None,
    direction: str | None,
) -> tuple[str, str, float | None, str, str]:
    if before_value is None:
        return (
            "blocked_missing_before_metric",
            "blocked_missing_before_metric",
            None,
            "Cannot evaluate candidate patch because no before metric observation exists.",
            "run_autoresearch_observe_before_candidate_patch",
        )
    if after_value is None:
        return (
            "awaiting_candidate_patch",
            "needs_after_metric",
            None,
            "Before metric snapshot is locked; candidate patch has not recorded an after metric yet.",
            "execute_candidate_patch_and_record_after_metric",
        )
    if direction == "lower_is_better":
        delta = before_value - after_value
    else:
        delta = after_value - before_value
    if delta > 0:
        return (
            "candidate_improved_metric",
            "keep_proposal",
            round(delta, 6),
            f"Candidate improved metric by {delta:.6f}.",
            "route_to_human_review_for_merge_or_followup_validation",
        )
    if delta < 0:
        return (
            "candidate_degraded_metric",
            "revert_recommended",
            round(delta, 6),
            f"Candidate degraded metric by {abs(delta):.6f}.",
            "revert_or_rework_candidate_patch",
        )
    return (
        "candidate_no_metric_change",
        "needs_review",
        round(delta, 6),
        "Candidate did not change the tracked metric.",
        "review_metric_relevance_or_try_smaller_patch",
    )


def _git_repo_detected(project_root: Path) -> bool:
    git_marker = project_root.resolve() / ".git"
    return git_marker.exists()


def _candidate_workspace_path(project_root: Path, candidate_branch: str, candidate_patch_run_id: str) -> Path:
    safe_branch = str(candidate_branch or "candidate").replace("/", "-")
    parent = project_root.resolve().parent / "worktrees"
    return parent / f"{safe_branch}-{candidate_patch_run_id[-8:]}"


def _build_candidate_patch_payload(
    *,
    row: sqlite3.Row,
    request: dict[str, Any],
    run_id: str,
    project_root: Path,
    dry_run: bool,
) -> dict[str, Any]:
    candidate_patch_run_id = f"autoresearch_candidate_patch_run_{_digest(row['id'], run_id)}"
    branch = str(request.get("candidateBranch") or "")
    workspace_path = _candidate_workspace_path(project_root, branch, candidate_patch_run_id)
    git_detected = _git_repo_detected(project_root)
    before_after = request.get("beforeAfterEval") if isinstance(request.get("beforeAfterEval"), dict) else {}
    status = "prepared_dry_run" if dry_run else "prepared"
    command_status = "deferred_dry_run" if dry_run else "deferred_prepare_only"
    strategy = "git_worktree" if git_detected else "manual_or_external_worktree_required"
    work_order = str(request.get("codexExecutionPrompt") or "").strip()
    work_order += (
        "\n\nCandidate patch run instructions:\n"
        f"- Use candidate branch: {branch}\n"
        f"- Prepare workspace path: {workspace_path}\n"
        "- Run the before metric command before editing.\n"
        "- Apply only the candidate patch described by this execution request.\n"
        "- Run focused acceptance commands and the after metric command.\n"
        "- Record keep/revert/proposal decision and do not merge or deploy without approval.\n"
    )
    return {
        "schemaVersion": 1,
        "candidatePatchRunId": candidate_patch_run_id,
        "status": status,
        "runId": run_id,
        "executionId": row["id"],
        "patchBundleId": row["patch_bundle_id"],
        "patchPlanId": row["patch_plan_id"],
        "proposalId": row["proposal_id"],
        "taskId": row["task_id"],
        "domain": row["domain"],
        "metricId": request.get("metricId"),
        "candidateBranch": branch,
        "workspacePlan": {
            "gitRepoDetected": git_detected,
            "strategy": strategy,
            "workspacePath": str(workspace_path),
            "createCommand": (
                f"git worktree add {workspace_path} -b {branch}"
                if git_detected and branch
                else None
            ),
        },
        "beforeMetric": {
            "command": before_after.get("beforeCommand"),
            "status": command_status,
            "reason": "candidate patch preparation records the baseline command but does not recursively execute contract commands inside the same run",
        },
        "afterMetric": {
            "command": before_after.get("afterCommand"),
            "status": "pending_candidate_patch",
        },
        "acceptanceCommands": request.get("acceptanceCommands") or [],
        "allowedEditTargets": request.get("allowedEditTargets") or [],
        "dryRun": dry_run,
        "nextAction": "execute_candidate_patch_in_isolated_workspace",
        "codexWorkOrder": work_order,
        "safetyPolicy": {
            "proposalFirst": True,
            "noProductionDeployment": True,
            "noSecretAccess": True,
            "humanApprovalRequiredBeforeMerge": True,
        },
    }


def dispatch_autoresearch_patch_executions(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    limit: int = 10,
    execution_mode: str = "proposal_only",
) -> dict[str, Any]:
    """Queue patch bundles as auditable execution requests.

    This is intentionally proposal-first. It gives Codex or a human operator a
    complete work packet, but it does not mutate source files, secrets, providers,
    sources, skills, systemd units, or production deployment.
    """

    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT *
        FROM autoresearch_patch_bundles
        WHERE status IN ('proposal', 'queued_for_execution')
        ORDER BY updated_at DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    now = utc_now()
    requests: list[dict[str, Any]] = []
    for row in rows:
        row_dict = dict(row)
        request = _build_execution_request(row_dict, run_id=run_id, execution_mode=execution_mode)
        request["createdAt"] = now
        json_path, md_path = _write_request_artifacts(
            artifact_dir=artifact_dir,
            execution_id=request["executionId"],
            request=request,
        )
        conn.execute(
            """
            INSERT INTO autoresearch_patch_executions
              (id, patch_bundle_id, patch_plan_id, proposal_id, task_id, run_id, domain,
               status, execution_mode, execution_uri, markdown_uri, result_json,
               created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?)
            ON CONFLICT(patch_bundle_id, execution_mode) DO UPDATE SET
              run_id=excluded.run_id,
              domain=excluded.domain,
              status=excluded.status,
              execution_uri=excluded.execution_uri,
              markdown_uri=excluded.markdown_uri,
              result_json=excluded.result_json,
              updated_at=excluded.updated_at
            """,
            (
                request["executionId"],
                request["patchBundleId"],
                request["patchPlanId"],
                request["proposalId"],
                request["taskId"],
                run_id,
                request["domain"],
                execution_mode,
                str(json_path),
                str(md_path),
                json.dumps(request, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        conn.execute(
            """
            UPDATE autoresearch_patch_bundles
            SET status='queued_for_execution', updated_at=?
            WHERE id=?
            """,
            (now, request["patchBundleId"]),
        )
        note_id = f"promotion_note_{_digest(run_id, request['executionId'])}"
        conn.execute(
            """
            INSERT INTO promotion_notes (id, target_type, target_id, decision, note_md, created_at)
            VALUES (?, 'autoresearch_patch_execution', ?, 'queued', ?, ?)
            ON CONFLICT(id) DO UPDATE SET note_md=excluded.note_md, created_at=excluded.created_at
            """,
            (
                note_id,
                request["executionId"],
                f"## AutoResearch patch execution queued: {request['domain']} / {request.get('metricId')}\n\nRequest: `{md_path}`\n\nMode: `{execution_mode}`\n\nThis is proposal-first and requires human approval before merge or deployment.",
                now,
            ),
        )
        requests.append(
            {
                "execution_id": request["executionId"],
                "patch_bundle_id": request["patchBundleId"],
                "domain": request["domain"],
                "metric_id": request.get("metricId"),
                "execution_mode": execution_mode,
                "execution_uri": str(json_path),
                "markdown_uri": str(md_path),
            }
        )
    conn.commit()
    result = {
        "status": "pass",
        "run_id": run_id,
        "patch_execution_count": len(requests),
        "execution_mode": execution_mode,
        "requests": requests,
    }
    write_json(artifact_dir / "autoresearch-patch-executions.json", result)
    append_jsonl(
        artifact_dir / "autoresearch-patch-executions.jsonl",
        {"event": "autoresearch.patch_executions_queued", **result, "at": now},
    )
    return result


def preflight_autoresearch_patch_executions(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    project_root: Path,
    limit: int = 10,
) -> dict[str, Any]:
    """Validate queued patch execution requests before any candidate patch work starts."""

    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT *
        FROM autoresearch_patch_executions
        WHERE status IN ('queued', 'ready_for_candidate_patch', 'blocked_preflight')
        ORDER BY updated_at DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    now = utc_now()
    inspected: list[dict[str, Any]] = []
    ready_count = 0
    blocked_count = 0
    for row in rows:
        request = _loads(row["result_json"])
        preflight = _preflight_request(request, project_root=project_root)
        status = "ready_for_candidate_patch" if preflight["ready"] else "blocked_preflight"
        if preflight["ready"]:
            ready_count += 1
        else:
            blocked_count += 1
        payload = {
            "schemaVersion": 1,
            "executionId": row["id"],
            "patchBundleId": row["patch_bundle_id"],
            "runId": run_id,
            "domain": row["domain"],
            "metricId": request.get("metricId"),
            "status": status,
            "ready": preflight["ready"],
            "blockingIssues": preflight["blockingIssues"],
            "warnings": preflight["warnings"],
            "nextAction": preflight["nextAction"],
            "candidateBranch": request.get("candidateBranch"),
            "checkedAt": now,
        }
        json_path, md_path = _write_preflight_artifacts(
            artifact_dir=artifact_dir,
            execution_id=row["id"],
            payload=payload,
        )
        result_json = dict(request)
        result_json["_preflight"] = payload
        conn.execute(
            """
            UPDATE autoresearch_patch_executions
            SET status=?, trace_uri=?, result_json=?, updated_at=?
            WHERE id=?
            """,
            (
                status,
                str(json_path),
                json.dumps(result_json, ensure_ascii=False, sort_keys=True),
                now,
                row["id"],
            ),
        )
        note_id = f"promotion_note_{_digest(run_id, row['id'], 'preflight')}"
        conn.execute(
            """
            INSERT INTO promotion_notes (id, target_type, target_id, decision, note_md, created_at)
            VALUES (?, 'autoresearch_patch_preflight', ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET decision=excluded.decision, note_md=excluded.note_md, created_at=excluded.created_at
            """,
            (
                note_id,
                row["id"],
                status,
                f"## AutoResearch patch execution preflight: {row['domain']} / {request.get('metricId')}\n\nPreflight: `{md_path}`\n\nStatus: `{status}`\n\nNext action: {payload['nextAction']}",
                now,
            ),
        )
        inspected.append(
            {
                "execution_id": row["id"],
                "patch_bundle_id": row["patch_bundle_id"],
                "domain": row["domain"],
                "metric_id": request.get("metricId"),
                "status": status,
                "ready": preflight["ready"],
                "preflight_uri": str(json_path),
                "markdown_uri": str(md_path),
            }
        )
        append_jsonl(
            artifact_dir / "autoresearch-patch-preflights.jsonl",
            {"event": "autoresearch.patch_execution_preflight", **inspected[-1], "at": now},
        )
    conn.commit()
    result = {
        "status": "pass",
        "run_id": run_id,
        "inspected_count": len(inspected),
        "ready_count": ready_count,
        "blocked_count": blocked_count,
        "executions": inspected,
    }
    write_json(artifact_dir / "autoresearch-patch-preflights.json", result)
    return result


def prepare_autoresearch_candidate_patches(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    project_root: Path,
    limit: int = 10,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Prepare ready patch execution requests as candidate patch work orders."""

    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT *
        FROM autoresearch_patch_executions
        WHERE status IN ('ready_for_candidate_patch', 'candidate_patch_prepared')
        ORDER BY updated_at DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    now = utc_now()
    prepared: list[dict[str, Any]] = []
    for row in rows:
        request = _loads(row["result_json"])
        candidate = _build_candidate_patch_payload(
            row=row,
            request=request,
            run_id=run_id,
            project_root=project_root,
            dry_run=dry_run,
        )
        candidate["createdAt"] = now
        json_path, md_path = _write_candidate_patch_artifacts(
            artifact_dir=artifact_dir,
            candidate_patch_run_id=candidate["candidatePatchRunId"],
            payload=candidate,
        )
        conn.execute(
            """
            INSERT INTO autoresearch_candidate_patch_runs
              (id, execution_id, patch_bundle_id, patch_plan_id, proposal_id, task_id,
               run_id, domain, status, candidate_branch, workspace_uri, artifact_uri,
               markdown_uri, result_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              status=excluded.status,
              workspace_uri=excluded.workspace_uri,
              artifact_uri=excluded.artifact_uri,
              markdown_uri=excluded.markdown_uri,
              result_json=excluded.result_json,
              updated_at=excluded.updated_at
            """,
            (
                candidate["candidatePatchRunId"],
                candidate["executionId"],
                candidate["patchBundleId"],
                candidate["patchPlanId"],
                candidate["proposalId"],
                candidate["taskId"],
                run_id,
                candidate["domain"],
                candidate["status"],
                candidate["candidateBranch"],
                candidate["workspacePlan"]["workspacePath"],
                str(json_path),
                str(md_path),
                json.dumps(candidate, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        request["_candidatePatchRun"] = {
            "candidatePatchRunId": candidate["candidatePatchRunId"],
            "status": candidate["status"],
            "artifactUri": str(json_path),
            "markdownUri": str(md_path),
            "workspacePath": candidate["workspacePlan"]["workspacePath"],
        }
        conn.execute(
            """
            UPDATE autoresearch_patch_executions
            SET status='candidate_patch_prepared', result_json=?, updated_at=?
            WHERE id=?
            """,
            (json.dumps(request, ensure_ascii=False, sort_keys=True), now, row["id"]),
        )
        note_id = f"promotion_note_{_digest(run_id, candidate['candidatePatchRunId'])}"
        conn.execute(
            """
            INSERT INTO promotion_notes (id, target_type, target_id, decision, note_md, created_at)
            VALUES (?, 'autoresearch_candidate_patch_run', ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET decision=excluded.decision, note_md=excluded.note_md, created_at=excluded.created_at
            """,
            (
                note_id,
                candidate["candidatePatchRunId"],
                candidate["status"],
                f"## AutoResearch candidate patch run prepared: {candidate['domain']} / {candidate.get('metricId')}\n\nWork order: `{md_path}`\n\nStatus: `{candidate['status']}`\n\nNext action: {candidate['nextAction']}",
                now,
            ),
        )
        prepared.append(
            {
                "candidate_patch_run_id": candidate["candidatePatchRunId"],
                "execution_id": candidate["executionId"],
                "domain": candidate["domain"],
                "metric_id": candidate.get("metricId"),
                "status": candidate["status"],
                "artifact_uri": str(json_path),
                "markdown_uri": str(md_path),
            }
        )
        append_jsonl(
            artifact_dir / "autoresearch-candidate-patch-runs.jsonl",
            {"event": "autoresearch.candidate_patch_prepared", **prepared[-1], "at": now},
        )
    conn.commit()
    result = {
        "status": "pass",
        "run_id": run_id,
        "candidate_patch_run_count": len(prepared),
        "prepared": prepared,
    }
    write_json(artifact_dir / "autoresearch-candidate-patch-runs.json", result)
    return result


def evaluate_autoresearch_candidate_patches(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    limit: int = 10,
) -> dict[str, Any]:
    """Lock before metric snapshots and compare after metrics when candidates report them."""

    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT *
        FROM autoresearch_candidate_patch_runs
        WHERE status IN ('prepared', 'prepared_dry_run', 'candidate_patch_prepared', 'candidate_patch_applied', 'awaiting_after_metric')
        ORDER BY updated_at DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    now = utc_now()
    evaluated: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for row in rows:
        candidate = _loads(row["result_json"])
        metric_id = str(candidate.get("metricId") or row["domain"])
        existing = conn.execute(
            """
            SELECT before_value, direction, baseline_value, evaluation_json
            FROM autoresearch_candidate_patch_evaluations
            WHERE candidate_patch_run_id = ?
            """,
            (row["id"],),
        ).fetchone()
        snapshot = _latest_metric_snapshot(conn, metric_id)
        observation = snapshot.get("observation") if isinstance(snapshot, dict) else None
        baseline = snapshot.get("baseline") if isinstance(snapshot, dict) else None
        if existing:
            before_value = float(existing["before_value"]) if existing["before_value"] is not None else None
            direction = existing["direction"]
            baseline_value = float(existing["baseline_value"]) if existing["baseline_value"] is not None else None
        else:
            before_value = float(observation["value"]) if observation else None
            direction = str(observation.get("direction") if observation else "higher_is_better")
            baseline_value = float(baseline["value"]) if baseline else None
        after_value = _extract_after_value(candidate)
        status, decision, delta, rationale, next_action = _decision_from_values(
            before_value=before_value,
            after_value=after_value,
            direction=direction,
        )
        counts[decision] = counts.get(decision, 0) + 1
        evaluation_id = f"autoresearch_candidate_patch_eval_{_digest(row['id'])}"
        payload = {
            "schemaVersion": 1,
            "evaluationId": evaluation_id,
            "candidatePatchRunId": row["id"],
            "executionId": row["execution_id"],
            "runId": run_id,
            "domain": row["domain"],
            "metricId": metric_id,
            "status": status,
            "decision": decision,
            "direction": direction,
            "baselineValue": baseline_value,
            "beforeValue": before_value,
            "afterValue": after_value,
            "delta": delta,
            "rationale": rationale,
            "nextAction": next_action,
            "beforeObservation": observation,
            "baseline": baseline,
            "evaluatedAt": now,
        }
        json_path, md_path = _write_candidate_evaluation_artifacts(
            artifact_dir=artifact_dir,
            evaluation_id=evaluation_id,
            payload=payload,
        )
        conn.execute(
            """
            INSERT INTO autoresearch_candidate_patch_evaluations
              (id, candidate_patch_run_id, execution_id, run_id, domain, metric_id,
               status, direction, baseline_value, before_value, after_value, delta,
               decision, evaluation_uri, markdown_uri, evaluation_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(candidate_patch_run_id) DO UPDATE SET
              run_id=excluded.run_id,
              status=excluded.status,
              direction=excluded.direction,
              baseline_value=excluded.baseline_value,
              after_value=excluded.after_value,
              delta=excluded.delta,
              decision=excluded.decision,
              evaluation_uri=excluded.evaluation_uri,
              markdown_uri=excluded.markdown_uri,
              evaluation_json=excluded.evaluation_json,
              updated_at=excluded.updated_at
            """,
            (
                evaluation_id,
                row["id"],
                row["execution_id"],
                run_id,
                row["domain"],
                metric_id,
                status,
                direction,
                baseline_value,
                before_value,
                after_value,
                delta,
                decision,
                str(json_path),
                str(md_path),
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        conn.execute(
            """
            UPDATE autoresearch_candidate_patch_runs
            SET status=?, result_json=?, updated_at=?
            WHERE id=?
            """,
            (
                status,
                json.dumps({**candidate, "_metricEvaluation": payload}, ensure_ascii=False, sort_keys=True),
                now,
                row["id"],
            ),
        )
        note_id = f"promotion_note_{_digest(run_id, evaluation_id)}"
        conn.execute(
            """
            INSERT INTO promotion_notes (id, target_type, target_id, decision, note_md, created_at)
            VALUES (?, 'autoresearch_candidate_patch_evaluation', ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET decision=excluded.decision, note_md=excluded.note_md, created_at=excluded.created_at
            """,
            (
                note_id,
                evaluation_id,
                decision,
                f"## AutoResearch candidate patch evaluation: {row['domain']} / {metric_id}\n\nEvaluation: `{md_path}`\n\nDecision: `{decision}`\n\nNext action: {next_action}",
                now,
            ),
        )
        evaluated.append(
            {
                "evaluation_id": evaluation_id,
                "candidate_patch_run_id": row["id"],
                "domain": row["domain"],
                "metric_id": metric_id,
                "status": status,
                "decision": decision,
                "evaluation_uri": str(json_path),
                "markdown_uri": str(md_path),
            }
        )
        append_jsonl(
            artifact_dir / "autoresearch-candidate-patch-evaluations.jsonl",
            {"event": "autoresearch.candidate_patch_evaluated", **evaluated[-1], "at": now},
        )
    conn.commit()
    result = {
        "status": "pass",
        "run_id": run_id,
        "candidate_patch_evaluation_count": len(evaluated),
        "decision_counts": counts,
        "evaluations": evaluated,
    }
    write_json(artifact_dir / "autoresearch-candidate-patch-evaluations.json", result)
    return result


def execute_autoresearch_candidate_patches(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    project_root: Path,
    limit: int = 10,
    dry_run: bool = False,
    allow_execution: bool = False,
) -> dict[str, Any]:
    """Consume candidate patch runs through a safety-gated execution ledger.

    V1 deliberately stops before file mutation. It records whether the candidate
    is ready for a future guarded Codex/worktree executor or why it must remain
    deferred/blocked. This keeps daily automation visible and auditable without
    silently editing production code.
    """

    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT *
        FROM autoresearch_candidate_patch_runs
        WHERE status IN ('prepared', 'prepared_dry_run', 'awaiting_candidate_patch', 'candidate_patch_prepared')
        ORDER BY updated_at DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    now = utc_now()
    results: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for row in rows:
        candidate = _loads(row["result_json"])
        status, allowed, reason, next_action = _candidate_execution_gate(
            candidate=candidate,
            project_root=project_root,
            dry_run=dry_run,
            allow_execution=allow_execution,
        )
        counts[status] = counts.get(status, 0) + 1
        result_id = f"autoresearch_candidate_patch_exec_result_{_digest(row['id'], status)}"
        workspace = candidate.get("workspacePlan") if isinstance(candidate.get("workspacePlan"), dict) else {}
        payload = {
            "schemaVersion": 1,
            "executionResultId": result_id,
            "candidatePatchRunId": row["id"],
            "executionId": row["execution_id"],
            "runId": run_id,
            "domain": row["domain"],
            "metricId": candidate.get("metricId"),
            "status": status,
            "executionMode": "guarded_codex_worktree",
            "gate": {
                "allowed": allowed,
                "reason": reason,
                "allowExecutionArgument": allow_execution,
                "envFlagSet": os.environ.get("GETINFO_AUTORESEARCH_EXECUTE_PATCHES") == "1",
            },
            "workspace": workspace,
            "commands": {
                "beforeMetric": (candidate.get("beforeMetric") or {}).get("command") if isinstance(candidate.get("beforeMetric"), dict) else None,
                "afterMetric": (candidate.get("afterMetric") or {}).get("command") if isinstance(candidate.get("afterMetric"), dict) else None,
                "acceptance": candidate.get("acceptanceCommands") or [],
            },
            "codexWorkOrder": candidate.get("codexWorkOrder"),
            "nextAction": next_action,
            "createdAt": now,
        }
        json_path, md_path = _write_candidate_execution_artifacts(
            artifact_dir=artifact_dir,
            execution_result_id=result_id,
            payload=payload,
        )
        conn.execute(
            """
            INSERT INTO autoresearch_candidate_patch_execution_results
              (id, candidate_patch_run_id, execution_id, run_id, domain, status,
               execution_mode, workspace_uri, result_uri, markdown_uri, result_json,
               created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(candidate_patch_run_id, execution_mode) DO UPDATE SET
              run_id=excluded.run_id,
              domain=excluded.domain,
              status=excluded.status,
              workspace_uri=excluded.workspace_uri,
              result_uri=excluded.result_uri,
              markdown_uri=excluded.markdown_uri,
              result_json=excluded.result_json,
              updated_at=excluded.updated_at
            """,
            (
                result_id,
                row["id"],
                row["execution_id"],
                run_id,
                row["domain"],
                status,
                "guarded_codex_worktree",
                str(workspace.get("workspacePath") or ""),
                str(json_path),
                str(md_path),
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        merged_candidate = dict(candidate)
        merged_candidate["_executionResult"] = payload
        conn.execute(
            """
            UPDATE autoresearch_candidate_patch_runs
            SET status=?, result_json=?, updated_at=?
            WHERE id=?
            """,
            (
                status,
                json.dumps(merged_candidate, ensure_ascii=False, sort_keys=True),
                now,
                row["id"],
            ),
        )
        note_id = f"promotion_note_{_digest(run_id, result_id)}"
        conn.execute(
            """
            INSERT INTO promotion_notes (id, target_type, target_id, decision, note_md, created_at)
            VALUES (?, 'autoresearch_candidate_patch_execution_result', ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET decision=excluded.decision, note_md=excluded.note_md, created_at=excluded.created_at
            """,
            (
                note_id,
                result_id,
                status,
                f"## AutoResearch candidate patch execution result: {row['domain']} / {candidate.get('metricId')}\n\nResult: `{md_path}`\n\nStatus: `{status}`\n\nNext action: {next_action}",
                now,
            ),
        )
        results.append(
            {
                "execution_result_id": result_id,
                "candidate_patch_run_id": row["id"],
                "domain": row["domain"],
                "metric_id": candidate.get("metricId"),
                "status": status,
                "result_uri": str(json_path),
                "markdown_uri": str(md_path),
            }
        )
        append_jsonl(
            artifact_dir / "autoresearch-candidate-patch-execution-results.jsonl",
            {"event": "autoresearch.candidate_patch_execution_result", **results[-1], "at": now},
        )
    conn.commit()
    result = {
        "status": "pass",
        "run_id": run_id,
        "candidate_patch_execution_result_count": len(results),
        "status_counts": counts,
        "results": results,
    }
    write_json(artifact_dir / "autoresearch-candidate-patch-execution-results.json", result)
    return result
