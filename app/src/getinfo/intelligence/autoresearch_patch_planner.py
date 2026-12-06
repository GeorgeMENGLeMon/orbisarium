from __future__ import annotations

import hashlib
import json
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


DOMAIN_PATCH_TARGETS: dict[str, dict[str, Any]] = {
    "collector": {
        "files": [
            "src/getinfo/collectors/",
            "src/getinfo/intelligence/document_grounding.py",
            "src/getinfo/ranking/candidate_queue.py",
            "config/sources-registry.yaml",
        ],
        "tests": [
            "tests/test_secondary_collectors.py",
            "tests/test_document_grounding_acceptance.py",
            "tests/test_source_collection_strategy.py",
        ],
        "acceptance_commands": [
            "python3 -m pytest tests/test_secondary_collectors.py tests/test_document_grounding_acceptance.py tests/test_source_collection_strategy.py -q",
            "python3 scripts/run_contract.py --contract contracts/public-source-coverage.yaml --project-root . --dry-run",
        ],
    },
    "report": {
        "files": [
            "src/getinfo/reporting/family.py",
            "src/getinfo/reporting/render.py",
            "config/output-products.yaml",
            "config/analysis-rubrics.yaml",
        ],
        "tests": [
            "tests/test_report_family.py",
            "tests/test_report_promotion_acceptance.py",
            "tests/test_output_products.py",
        ],
        "acceptance_commands": [
            "python3 -m pytest tests/test_report_family.py tests/test_report_promotion_acceptance.py tests/test_output_products.py -q",
            "python3 scripts/run_contract.py --contract contracts/daily-heavy-intelligence.yaml --project-root . --dry-run",
        ],
    },
    "research_invention": {
        "files": [
            "src/getinfo/intelligence/research_invention.py",
            "src/getinfo/intelligence/research_expansion.py",
            "src/getinfo/intelligence/daily_heavy.py",
            "config/analysis-rubrics.yaml",
        ],
        "tests": [
            "tests/test_research_invention_acceptance.py",
            "tests/test_deep_intelligence_pipeline.py",
            "tests/test_research_os_loops.py",
        ],
        "acceptance_commands": [
            "python3 -m pytest tests/test_research_invention_acceptance.py tests/test_deep_intelligence_pipeline.py -q",
            "python3 scripts/run_contract.py --contract contracts/research-institute-cycle.yaml --project-root . --dry-run",
        ],
    },
    "research_action": {
        "files": [
            "src/getinfo/intelligence/research_action_loop.py",
            "config/research-agents.yaml",
            "config/autoresearch-metrics.yaml",
            "contracts/research-institute-cycle.yaml",
            "src/getinfo/webui/server.py",
        ],
        "tests": [
            "tests/test_research_action_loop.py",
            "tests/test_domain_autoresearch.py",
            "tests/test_contract_runner.py",
            "tests/test_webui.py",
        ],
        "acceptance_commands": [
            "python3 -m pytest tests/test_research_action_loop.py tests/test_domain_autoresearch.py tests/test_contract_runner.py tests/test_webui.py -q",
            "python3 scripts/run_contract.py --contract contracts/research-institute-cycle.yaml --project-root . --dry-run",
        ],
    },
    "expert_lens": {
        "files": [
            "src/getinfo/intelligence/expert_lens.py",
            "src/getinfo/intelligence/expert_lens_rag.py",
            "src/getinfo/intelligence/expert_lens_depth_loop.py",
            "src/getinfo/intelligence/expert_lens_depth_runner.py",
            "config/expert-lens-profiles.yaml",
            "config/expert-lens-depth-rubric.yaml",
        ],
        "tests": [
            "tests/test_expert_lens.py",
            "tests/test_expert_lens_rag.py",
            "tests/test_expert_lens_depth_loop.py",
            "tests/test_expert_lens_depth_runner.py",
        ],
        "acceptance_commands": [
            "python3 -m pytest tests/test_expert_lens.py tests/test_expert_lens_rag.py tests/test_expert_lens_depth_loop.py tests/test_expert_lens_depth_runner.py -q",
            "python3 scripts/expert_lens_acceptance.py --help",
        ],
    },
    "skill_factory": {
        "files": [
            "src/getinfo/intelligence/skill_factory.py",
            ".codex/skills/",
            "config/actual-research-methodology-registry.yaml",
        ],
        "tests": [
            "tests/test_skill_factory.py",
            "tests/test_actual_methodology_registry.py",
        ],
        "acceptance_commands": [
            "python3 -m pytest tests/test_skill_factory.py tests/test_actual_methodology_registry.py -q",
            "python3 scripts/run_contract.py --contract contracts/weekly-curator.yaml --project-root . --dry-run",
        ],
    },
    "ops_runtime": {
        "files": [
            "src/getinfo/runtime/",
            "src/getinfo/webui/server.py",
            "scripts/runtime_health_monitor.py",
            "scripts/runtime_repair_proposals.py",
            "scripts/autopilot_readiness.py",
            "systemd/",
            "config/schedules.yaml",
        ],
        "tests": [
            "tests/test_runtime_health_monitor.py",
            "tests/test_runtime_repair_proposals.py",
            "tests/test_autopilot_readiness.py",
            "tests/test_systemd_runtime.py",
            "tests/test_webui.py",
        ],
        "acceptance_commands": [
            "python3 -m pytest tests/test_runtime_health_monitor.py tests/test_runtime_repair_proposals.py tests/test_autopilot_readiness.py tests/test_systemd_runtime.py tests/test_webui.py -q",
            "GETINFO_HOME=/tmp/getinfo-autoresearch-ops GETINFO_RUNTIME_PROFILE=vps_public python3 scripts/autopilot_readiness.py --profile vps_public --repo-root .",
            "GETINFO_HOME=/tmp/getinfo-autoresearch-ops GETINFO_RUNTIME_PROFILE=vps_public python3 scripts/runtime_health_monitor.py --profile vps_public --repo-root . --deployment-only --no-repair-proposals",
        ],
    },
}


def _domain_targets(domain: str) -> dict[str, Any]:
    return DOMAIN_PATCH_TARGETS.get(
        domain,
        {
            "files": ["src/getinfo/", "config/", "tests/"],
            "tests": ["tests/"],
            "acceptance_commands": ["python3 -m pytest -q"],
        },
    )


def _plan_title(proposal: dict[str, Any]) -> str:
    domain = str(proposal.get("domain") or "domain")
    metric = str(proposal.get("metricId") or proposal.get("metric_id") or "metric")
    mutation = str(proposal.get("mutationType") or proposal.get("mutation_type") or "mutation")
    return f"{domain} AutoResearch patch plan: {metric} via {mutation}"


def _build_patch_plan(proposal_row: dict[str, Any]) -> dict[str, Any]:
    proposal = _loads(proposal_row.get("proposal_json"))
    domain = str(proposal_row.get("domain") or proposal.get("domain") or "unknown")
    targets = _domain_targets(domain)
    metric_id = str(proposal.get("metricId") or proposal.get("metric_id") or "")
    mutation_type = str(proposal_row.get("mutation_type") or proposal.get("mutationType") or "")
    required_acceptance = proposal.get("plan", {}).get("acceptance") if isinstance(proposal.get("plan"), dict) else []
    if not isinstance(required_acceptance, list):
        required_acceptance = []
    patch_steps = [
        "Open the mutation proposal, latest metric observation, and baseline before editing.",
        "Add or update a deterministic fixture that reproduces the weak metric.",
        "Make the smallest domain-specific code/config/rubric change that should improve the metric.",
        "Run the focused acceptance commands and record before/after metric values.",
        "If the metric does not improve or a guardrail fails, revert the candidate change and keep only the repair note.",
    ]
    if domain == "collector":
        patch_steps.insert(2, "Prefer parser/fallback/canonicalization changes over adding noisy broad sources.")
    elif domain == "report":
        patch_steps.insert(2, "Ensure the final report reads from analysis_artifacts and does not render dashboard metadata.")
    elif domain == "research_invention":
        patch_steps.insert(2, "Force hypotheses and blueprints to include falsification, dataset/code plan, and transfer boundaries.")
    elif domain == "research_action":
        patch_steps[2:2] = [
            "Preserve the shared context id and require original document chunks, current research artifacts, and scoped evidence ids in every action packet.",
            "Exercise recursive continuation and queued_next_cycle resume behavior so useful follow-up work is never silently dropped at a round boundary.",
            "Reject fallback, missing-model, out-of-scope evidence, and semantically shallow worker output instead of recording fake completion.",
            "Prefer a coherent portfolio of investigation, method transfer, building, learning, forecasting, and experiments over experiment-only output.",
        ]
    elif domain == "expert_lens":
        patch_steps.insert(2, "Improve corpus retrieval/debate distinctiveness, not persona wording.")
    elif domain == "skill_factory":
        patch_steps.insert(2, "Promote only evaluated reusable workflows; never auto-activate skills.")
    elif domain == "ops_runtime":
        patch_steps.insert(2, "Repair repo-local runtime health/autopilot/WebUI code or systemd templates; never run systemctl or mutate /etc from the patch plan.")
    return {
        "schemaVersion": 1,
        "status": "proposal",
        "title": _plan_title(proposal),
        "proposalId": proposal_row["id"],
        "taskId": proposal_row["task_id"],
        "runId": proposal_row["run_id"],
        "domain": domain,
        "metricId": metric_id,
        "mutationType": mutation_type,
        "riskLevel": str(proposal.get("riskLevel") or "low"),
        "objective": str(proposal.get("objective") or ""),
        "targetFiles": targets["files"],
        "fixtureTargets": targets["tests"],
        "patchSteps": patch_steps,
        "acceptanceCommands": targets["acceptance_commands"],
        "requiredAcceptance": required_acceptance,
        "beforeAfterMetric": {
            "metricId": metric_id,
            "baselineId": proposal.get("task", {}).get("metric", {}).get("baseline_id") if isinstance(proposal.get("task"), dict) else None,
            "minimumDeltaSource": "config/autoresearch-metrics.yaml",
            "recordObservationWith": "autoresearch.observe",
            "compareWith": "autoresearch_baselines and autoresearch_metric_observations",
        },
        "rollbackPlan": [
            "Do not change production secrets or active providers.",
            "Keep the proposal artifact even if the patch is reverted.",
            "If acceptance fails, mark experiment decision as revert_recommended or needs_review.",
        ],
        "humanApproval": {
            "required": True,
            "beforeMerge": True,
            "beforeDeployment": True,
        },
    }


def _markdown(plan: dict[str, Any]) -> str:
    def bullets(items: list[Any]) -> str:
        return "\n".join(f"- {item}" for item in items) if items else "- None recorded"

    return "\n\n".join(
        [
            f"# {plan['title']}",
            f"Status: `{plan['status']}`  \nDomain: `{plan['domain']}`  \nMetric: `{plan['metricId']}`  \nMutation: `{plan['mutationType']}`",
            "## Objective\n\n" + (plan.get("objective") or "No objective recorded."),
            "## Target Files\n\n" + bullets(plan.get("targetFiles") or []),
            "## Fixture / Test Targets\n\n" + bullets(plan.get("fixtureTargets") or []),
            "## Patch Steps\n\n" + bullets(plan.get("patchSteps") or []),
            "## Acceptance Commands\n\n" + bullets(plan.get("acceptanceCommands") or []),
            "## Required Acceptance\n\n" + bullets(plan.get("requiredAcceptance") or []),
            "## Rollback Plan\n\n" + bullets(plan.get("rollbackPlan") or []),
            "## Approval\n\nHuman approval is required before merge or deployment.",
        ]
    ) + "\n"


def _write_plan_artifacts(*, artifact_dir: Path, plan_id: str, plan: dict[str, Any]) -> tuple[Path, Path]:
    root = _artifact_root(artifact_dir)
    out_dir = root / "evolution" / "autoresearch-patch-plans"
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{plan_id}.json"
    md_path = out_dir / f"{plan_id}.md"
    write_json(json_path, plan)
    md_path.write_text(_markdown(plan), encoding="utf-8")
    return json_path, md_path


def plan_autoresearch_patches(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    limit: int = 10,
) -> dict[str, Any]:
    """Convert mutation proposals into actionable patch plans with tests and rollback gates."""

    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT *
        FROM autoresearch_mutation_proposals
        WHERE status IN ('proposal', 'patch_plan_created')
        ORDER BY updated_at DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    now = utc_now()
    plans: list[dict[str, Any]] = []
    for row in rows:
        proposal = dict(row)
        plan_id = f"autoresearch_patch_plan_{_digest(proposal['id'])}"
        plan = _build_patch_plan(proposal)
        plan["planId"] = plan_id
        plan["createdAt"] = now
        json_path, md_path = _write_plan_artifacts(artifact_dir=artifact_dir, plan_id=plan_id, plan=plan)
        conn.execute(
            """
            INSERT INTO autoresearch_patch_plans
              (id, proposal_id, task_id, run_id, domain, status, plan_uri,
               markdown_uri, plan_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'proposal', ?, ?, ?, ?, ?)
            ON CONFLICT(proposal_id) DO UPDATE SET
              run_id=excluded.run_id,
              domain=excluded.domain,
              status=excluded.status,
              plan_uri=excluded.plan_uri,
              markdown_uri=excluded.markdown_uri,
              plan_json=excluded.plan_json,
              updated_at=excluded.updated_at
            """,
            (
                plan_id,
                proposal["id"],
                proposal["task_id"],
                run_id,
                proposal["domain"],
                str(json_path),
                str(md_path),
                json.dumps(plan, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        conn.execute(
            """
            UPDATE autoresearch_mutation_proposals
            SET status = 'patch_plan_created', updated_at = ?
            WHERE id = ?
            """,
            (now, proposal["id"]),
        )
        note_id = f"promotion_note_{_digest(run_id, plan_id)}"
        conn.execute(
            """
            INSERT INTO promotion_notes (id, target_type, target_id, decision, note_md, created_at)
            VALUES (?, 'autoresearch_patch_plan', ?, 'proposal', ?, ?)
            ON CONFLICT(id) DO UPDATE SET note_md=excluded.note_md, created_at=excluded.created_at
            """,
            (
                note_id,
                plan_id,
                f"## {plan['title']}\n\nPlan: `{md_path}`\n\nMetric: `{plan['metricId']}`\n\nHuman approval is required before merge or deployment.",
                now,
            ),
        )
        plans.append(
            {
                "plan_id": plan_id,
                "proposal_id": proposal["id"],
                "domain": proposal["domain"],
                "metric_id": plan["metricId"],
                "plan_uri": str(json_path),
                "markdown_uri": str(md_path),
            }
        )
    conn.commit()
    result = {
        "status": "pass",
        "run_id": run_id,
        "patch_plan_count": len(plans),
        "plans": plans,
    }
    write_json(artifact_dir / "autoresearch-patch-plans.json", result)
    append_jsonl(artifact_dir / "autoresearch-patch-plans.jsonl", {"event": "autoresearch.patch_plans_created", **result, "at": now})
    return result
