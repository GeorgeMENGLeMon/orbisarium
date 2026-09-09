from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.intelligence.exploration_policy import (
    load_exploration_depth_policy,
    resolve_exploration_depth_budget,
)
from getinfo.intelligence.information_neurons import build_information_neurons
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now, write_json


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _check(status: bool, check_id: str, **payload: Any) -> dict[str, Any]:
    return {"id": check_id, "status": "pass" if status else "fail", **payload}


def _seed_narrow_high_signal_topic(conn: sqlite3.Connection, *, now: str) -> None:
    conn.execute(
        """
        INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
        VALUES ('src_acceptance_single_commentary_channel', 'Acceptance Single Commentary Channel',
                'personal_x', 'x', 'candidate', 2, NULL, 'fixture', '{}')
        """
    )
    conn.execute(
        """
        INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_acceptance_autoresearch_method', 'Autoresearch methodology', 'active', 'p0', '{}', ?, ?)
        """,
        (now, now),
    )
    for idx in range(10):
        normalized_id = f"norm_acceptance_autoresearch_{idx}"
        conn.execute(
            """
            INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                normalized_id,
                f"raw_acceptance_autoresearch_{idx}",
                f"https://x.example.com/autoresearch/{idx}",
                f"https://x.example.com/autoresearch/{idx}",
                json.dumps(
                    {
                        "title": f"Autoresearch signal {idx}",
                        "summary": "Commentary-only signal that should trigger broader source discovery.",
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO topic_evidence
              (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
               layer, privacy_level, observed_at, raw_json)
            VALUES (?, 'topic_acceptance_autoresearch_method', 'normalized_event', ?,
                    'src_acceptance_single_commentary_channel', ?, 94, 'commentary', 'public', ?, '{}')
            """,
            (
                f"te_acceptance_autoresearch_{idx}",
                normalized_id,
                f"https://x.example.com/autoresearch/{idx}",
                now,
            ),
        )
    conn.commit()


def run_information_neuron_activation_acceptance(
    *,
    repo_root: str | Path,
    profile_name: str | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    repo = Path(repo_root).expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, repo_root=repo)
    created_at = timestamp or utc_now()
    stamp = _artifact_stamp(created_at)
    deployment_dir = profile.paths["home"] / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True, exist_ok=True)
    db_path = deployment_dir / f"information-neuron-activation-{stamp}.sqlite"
    init_sqlite(db_path)
    artifact_run_dir = profile.paths["artifacts"] / created_at[:10] / f"information_neuron_activation_{stamp}"
    artifact_run_dir.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _seed_narrow_high_signal_topic(conn, now=created_at)
        neuron_result = build_information_neurons(
            conn,
            run_id=f"information_neuron_activation_{stamp}",
            artifact_dir=artifact_run_dir,
            topic_limit=5,
        )
        task = conn.execute(
            """
            SELECT *
            FROM exploration_tasks
            WHERE topic_id = 'topic_acceptance_autoresearch_method'
              AND task_type = 'source_universe_gap_expansion'
            LIMIT 1
            """
        ).fetchone()
        synapse = conn.execute(
            """
            SELECT *
            FROM information_synapses
            WHERE synapse_type = 'source_coverage_gap_expansion'
            LIMIT 1
            """
        ).fetchone()
        neuron = conn.execute(
            """
            SELECT neuron_json
            FROM information_neurons
            WHERE ref_id = 'topic_acceptance_autoresearch_method'
            LIMIT 1
            """
        ).fetchone()

    task_payload = json.loads(task["task_json"]) if task is not None else {}
    neuron_payload = json.loads(neuron["neuron_json"]) if neuron is not None else {}
    coverage = neuron_payload.get("source_coverage") if isinstance(neuron_payload.get("source_coverage"), dict) else {}
    spec = task_payload.get("research_task_spec") if isinstance(task_payload.get("research_task_spec"), dict) else {}
    policy = load_exploration_depth_policy(repo / "config" / "exploration-depth-policy.yaml")
    budget = (
        resolve_exploration_depth_budget(
            dict(task),
            policy=policy,
            default_max_rounds=3,
            default_max_results_per_provider=4,
        )
        if task is not None
        else {}
    )
    checks = [
        _check(neuron_result.get("status") == "pass", "neuron_build_passed", result=neuron_result),
        _check(task is not None, "source_gap_task_generated"),
        _check(synapse is not None, "source_gap_synapse_generated"),
        _check("too_few_distinct_sources" in coverage.get("gaps", []), "source_gap_detected", coverage=coverage),
        _check("official_or_primary_source" in spec.get("evidence_expectations", []), "primary_evidence_required"),
        _check("opportunity_watch" in spec.get("output_routes", []), "opportunity_route_present"),
        _check(int(budget.get("max_rounds") or 0) >= 6, "deep_search_budget_rounds", budget=budget),
        _check(int(budget.get("min_distinct_sources") or 0) >= 6, "deep_search_distinct_sources", budget=budget),
    ]
    status = "pass" if all(check["status"] == "pass" for check in checks) else "fail"
    result = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "dbPath": str(db_path),
        "runArtifactDir": str(artifact_run_dir),
        "checks": checks,
        "summary": {
            "generatedTaskCount": int(neuron_result.get("generated_task_count") or 0),
            "sourceGapTaskGenerated": task is not None,
            "sourceGapSynapseGenerated": synapse is not None,
            "coverageGaps": coverage.get("gaps", []),
            "maxRounds": int(budget.get("max_rounds") or 0),
            "minDistinctSources": int(budget.get("min_distinct_sources") or 0),
        },
    }
    artifact_path = deployment_dir / f"information-neuron-activation-{stamp}.json"
    result["artifactPath"] = str(artifact_path)
    write_json(artifact_path, result)
    return result
