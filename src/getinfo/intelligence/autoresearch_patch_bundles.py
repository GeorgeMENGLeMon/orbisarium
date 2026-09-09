from __future__ import annotations

import hashlib
import json
import re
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


def _slug(text: object, fallback: str = "item") -> str:
    value = str(text or "").strip().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value[:64] or fallback


def _build_execution_prompt(bundle: dict[str, Any]) -> str:
    return f"""You are working in the GetInformation repository.

Implement only this AutoResearch candidate patch bundle.

Bundle id: {bundle["bundleId"]}
Domain: {bundle["domain"]}
Metric to improve: {bundle["metricId"]}
Candidate branch: {bundle["candidateBranch"]}

Objective:
{bundle["objective"]}

Rules:
- Treat this as an isolated proposal branch, not a production hotfix.
- Edit only the allowed targets unless a test proves one small adjacent file is required.
- Do not modify secrets, provider activation, active source promotion, deployment settings, or private browser state.
- Add or update deterministic fixtures before changing behavior.
- Run the before/after evaluation commands and record the observed metric direction.
- If the metric does not improve or any guardrail fails, leave a repair note and do not recommend merge.
- Keep all claims tied to existing artifacts, traces, tests, or database rows.

Required output:
- Code/config/test changes, if any.
- A short implementation note.
- Before/after metric observations.
- Acceptance command results.
- Keep/revert/proposal decision with reasons.
"""


def _build_bundle(plan_row: dict[str, Any]) -> dict[str, Any]:
    plan = _loads(plan_row.get("plan_json"))
    domain = str(plan_row.get("domain") or plan.get("domain") or "unknown")
    metric_id = str(plan.get("metricId") or "metric")
    plan_id = str(plan_row["id"])
    bundle_id = f"autoresearch_patch_bundle_{_digest(plan_id)}"
    short = _digest(plan_id, metric_id, size=8)
    branch = f"autoresearch/{_slug(domain, 'domain')}/{_slug(metric_id, 'metric')}-{short}"
    acceptance_commands = list(plan.get("acceptanceCommands") or ["python3 -m pytest -q"])
    before_after = {
        "metricId": metric_id,
        "baselineId": (plan.get("beforeAfterMetric") or {}).get("baselineId"),
        "observationTable": "autoresearch_metric_observations",
        "baselineTable": "autoresearch_baselines",
        "beforeCommand": "python3 scripts/run_contract.py --contract contracts/autoresearch-daily.yaml --project-root . --dry-run",
        "afterCommand": "python3 scripts/run_contract.py --contract contracts/autoresearch-daily.yaml --project-root . --dry-run",
        "focusedAcceptanceCommands": acceptance_commands,
        "successRule": "metric direction improves versus latest baseline and all focused acceptance commands pass",
    }
    bundle = {
        "schemaVersion": 1,
        "bundleId": bundle_id,
        "status": "proposal",
        "sourcePlanId": plan_id,
        "proposalId": plan_row["proposal_id"],
        "taskId": plan_row["task_id"],
        "runId": plan_row["run_id"],
        "domain": domain,
        "metricId": metric_id,
        "candidateBranch": branch,
        "objective": str(plan.get("objective") or plan.get("title") or ""),
        "allowedEditTargets": list(plan.get("targetFiles") or []),
        "fixtureTargets": list(plan.get("fixtureTargets") or []),
        "patchSteps": list(plan.get("patchSteps") or []),
        "acceptanceCommands": acceptance_commands,
        "beforeAfterEval": before_after,
        "guardrails": [
            "No secrets, auth files, private browser profiles, or API keys may be read into artifacts.",
            "No provider/source/skill activation without a human approval note.",
            "No production deployment or systemd restart from this bundle.",
            "No deletion of source registries, reports, or database rows.",
            "If evidence is insufficient, generate an exploration task instead of inventing a result.",
        ],
        "approval": {
            "humanApprovalRequired": True,
            "safeToAutoMerge": False,
            "safeToAutoDeploy": False,
            "allowedAutomaticAction": "proposal_and_validation_only",
        },
    }
    bundle["codexExecutionPrompt"] = _build_execution_prompt(bundle)
    return bundle


def _markdown(bundle: dict[str, Any]) -> str:
    def bullets(items: list[Any]) -> str:
        return "\n".join(f"- {item}" for item in items) if items else "- None recorded"

    return "\n\n".join(
        [
            f"# AutoResearch Patch Bundle: {bundle['domain']} / {bundle['metricId']}",
            f"Status: `{bundle['status']}`  \nCandidate branch: `{bundle['candidateBranch']}`  \nPlan: `{bundle['sourcePlanId']}`",
            "## Objective\n\n" + (bundle.get("objective") or "No objective recorded."),
            "## Allowed Edit Targets\n\n" + bullets(bundle.get("allowedEditTargets") or []),
            "## Fixture Targets\n\n" + bullets(bundle.get("fixtureTargets") or []),
            "## Patch Steps\n\n" + bullets(bundle.get("patchSteps") or []),
            "## Before / After Eval\n\n"
            + f"- Before: `{bundle['beforeAfterEval']['beforeCommand']}`\n"
            + f"- After: `{bundle['beforeAfterEval']['afterCommand']}`\n"
            + f"- Success rule: {bundle['beforeAfterEval']['successRule']}",
            "## Acceptance Commands\n\n" + bullets(bundle.get("acceptanceCommands") or []),
            "## Guardrails\n\n" + bullets(bundle.get("guardrails") or []),
            "## Codex Execution Prompt\n\n```text\n" + bundle["codexExecutionPrompt"].strip() + "\n```",
            "## Approval\n\nHuman approval is required before merge or deployment.",
        ]
    ) + "\n"


def _write_bundle_artifacts(*, artifact_dir: Path, bundle_id: str, bundle: dict[str, Any]) -> tuple[Path, Path]:
    root = _artifact_root(artifact_dir)
    out_dir = root / "evolution" / "autoresearch-patch-bundles"
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{bundle_id}.json"
    md_path = out_dir / f"{bundle_id}.md"
    write_json(json_path, bundle)
    md_path.write_text(_markdown(bundle), encoding="utf-8")
    return json_path, md_path


def bundle_autoresearch_patches(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    limit: int = 10,
) -> dict[str, Any]:
    """Package patch plans into isolated candidate work bundles for future Codex execution."""

    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT *
        FROM autoresearch_patch_plans
        WHERE status IN ('proposal', 'bundle_created')
        ORDER BY updated_at DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    now = utc_now()
    bundles: list[dict[str, Any]] = []
    for row in rows:
        plan_row = dict(row)
        bundle = _build_bundle(plan_row)
        bundle["createdAt"] = now
        json_path, md_path = _write_bundle_artifacts(
            artifact_dir=artifact_dir,
            bundle_id=bundle["bundleId"],
            bundle=bundle,
        )
        conn.execute(
            """
            INSERT INTO autoresearch_patch_bundles
              (id, patch_plan_id, proposal_id, task_id, run_id, domain, status,
               bundle_uri, markdown_uri, bundle_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 'proposal', ?, ?, ?, ?, ?)
            ON CONFLICT(patch_plan_id) DO UPDATE SET
              run_id=excluded.run_id,
              domain=excluded.domain,
              status=excluded.status,
              bundle_uri=excluded.bundle_uri,
              markdown_uri=excluded.markdown_uri,
              bundle_json=excluded.bundle_json,
              updated_at=excluded.updated_at
            """,
            (
                bundle["bundleId"],
                bundle["sourcePlanId"],
                bundle["proposalId"],
                bundle["taskId"],
                run_id,
                bundle["domain"],
                str(json_path),
                str(md_path),
                json.dumps(bundle, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        conn.execute(
            """
            UPDATE autoresearch_patch_plans
            SET status = 'bundle_created', updated_at = ?
            WHERE id = ?
            """,
            (now, bundle["sourcePlanId"]),
        )
        note_id = f"promotion_note_{_digest(run_id, bundle['bundleId'])}"
        conn.execute(
            """
            INSERT INTO promotion_notes (id, target_type, target_id, decision, note_md, created_at)
            VALUES (?, 'autoresearch_patch_bundle', ?, 'proposal', ?, ?)
            ON CONFLICT(id) DO UPDATE SET note_md=excluded.note_md, created_at=excluded.created_at
            """,
            (
                note_id,
                bundle["bundleId"],
                f"## AutoResearch patch bundle: {bundle['domain']} / {bundle['metricId']}\n\nBundle: `{md_path}`\n\nCandidate branch: `{bundle['candidateBranch']}`\n\nHuman approval is required before merge or deployment.",
                now,
            ),
        )
        bundles.append(
            {
                "bundle_id": bundle["bundleId"],
                "patch_plan_id": bundle["sourcePlanId"],
                "proposal_id": bundle["proposalId"],
                "domain": bundle["domain"],
                "metric_id": bundle["metricId"],
                "candidate_branch": bundle["candidateBranch"],
                "bundle_uri": str(json_path),
                "markdown_uri": str(md_path),
            }
        )
    conn.commit()
    result = {
        "status": "pass",
        "run_id": run_id,
        "patch_bundle_count": len(bundles),
        "bundles": bundles,
    }
    write_json(artifact_dir / "autoresearch-patch-bundles.json", result)
    append_jsonl(
        artifact_dir / "autoresearch-patch-bundles.jsonl",
        {"event": "autoresearch.patch_bundles_created", **result, "at": now},
    )
    return result
