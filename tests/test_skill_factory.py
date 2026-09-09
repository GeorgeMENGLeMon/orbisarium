from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.intelligence.skill_factory import run_skill_factory_loop
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now


def _conn(tmp_path: Path) -> sqlite3.Connection:
    db = tmp_path / "skill-factory.sqlite"
    init_sqlite(db)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    return conn


def _seed_skill_evidence(conn: sqlite3.Connection) -> None:
    now = utc_now()
    conn.execute(
        """
        INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_skill_factory', 'Skill factory', 'active', 'p0', '{}', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, task_type, status, priority, privacy_scope, query, rationale,
           task_json, created_at, updated_at)
        VALUES ('task_skill_factory_completed', 'topic_skill_factory', 'paper_lineage_search',
                'completed', 'p0', 'public', 'agent artifact recovery',
                'Completed task proves a reusable workflow exists.', '{}', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json, quality_json,
           source_event_ids_json, artifact_path, created_at, updated_at)
        VALUES ('analysis_skill_factory', 'analysis_run_skill_factory', 'seed_skill_factory',
                'topic_skill_factory', 'pass', '{"summary":"deep analysis artifact"}',
                '{"status":"pass"}', '["norm_signal"]', NULL, ?, ?)
        """
        ,
        (now, now),
    )


def _seed_evolution_repair_evidence(conn: sqlite3.Connection) -> None:
    now = utc_now()
    conn.execute(
        """
        INSERT INTO runs (id, contract_id, status, started_at, finished_at, artifact_dir)
        VALUES ('run_failed_daily', 'daily_heavy_intelligence', 'failed', ?, ?, '/tmp/run_failed_daily')
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
        VALUES ('src_brittle_x', 'Brittle X fallback', 'personal_x', 'x', 'probation', 1, NULL, 'x_sources', '{}')
        """,
    )
    conn.execute(
        """
        INSERT INTO source_health
          (source_id, success_count, failure_count, last_status, last_run_id, updated_at)
        VALUES ('src_brittle_x', 1, 4, 'error', 'run_failed_daily', ?)
        """,
        (now,),
    )
    conn.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json, quality_json,
           source_event_ids_json, artifact_path, created_at, updated_at)
        VALUES ('analysis_blocked_docs', 'analysis_run_blocked', 'run_failed_daily',
                'topic_skill_factory', 'blocked',
                '{"blocker":"missing_source_document_chunks"}',
                '{"status":"blocked","blockers":["missing_source_document_chunks"]}',
                '[]', NULL, ?, ?)
        """,
        (now, now),
    )


def test_skill_factory_writes_human_review_promotion_artifacts(tmp_path: Path) -> None:
    artifact_dir = tmp_path / "runtime" / "artifacts" / "runs" / "2026-06-13" / "skill_factory_acceptance"
    artifact_dir.mkdir(parents=True)
    with _conn(tmp_path) as conn:
        _seed_skill_evidence(conn)
        result = run_skill_factory_loop(conn, run_id="skill_factory_acceptance", artifact_dir=artifact_dir)
        candidates = [dict(row) for row in conn.execute("SELECT id, name, status, evidence_json FROM skill_candidates")]
        evaluations = [dict(row) for row in conn.execute("SELECT skill_candidate_id, status, score FROM skill_evaluations")]
        notes = [dict(row) for row in conn.execute("SELECT target_id, decision, note_md FROM promotion_notes")]

    promotion_dir = tmp_path / "runtime" / "artifacts" / "evolution" / "skill-promotions"
    artifacts = sorted(promotion_dir.glob("*.json"))

    assert result["status"] == "pass"
    assert result["skill_candidate_count"] >= 1
    assert candidates
    assert evaluations
    assert notes
    assert artifacts
    proposal = json.loads(artifacts[0].read_text(encoding="utf-8"))
    assert proposal["status"] == "proposal"
    assert proposal["targetType"] == "skill_candidate"
    assert proposal["requiresHumanApproval"] is True
    assert proposal["activationAllowed"] is False
    assert proposal["skillCandidateId"] in {row["id"] for row in candidates}
    assert proposal["evaluation"]["status"] in {"probation_ready", "needs_more_evidence"}
    assert proposal["evidence"]["run_id"] == "skill_factory_acceptance"


def test_skill_factory_writes_repair_and_evolution_proposals_without_mutating_production(tmp_path: Path) -> None:
    artifact_dir = tmp_path / "runtime" / "artifacts" / "runs" / "2026-06-13" / "skill_factory_evolution"
    artifact_dir.mkdir(parents=True)
    with _conn(tmp_path) as conn:
        _seed_skill_evidence(conn)
        _seed_evolution_repair_evidence(conn)
        result = run_skill_factory_loop(conn, run_id="skill_factory_evolution", artifact_dir=artifact_dir)
        notes = [dict(row) for row in conn.execute("SELECT target_type, target_id, decision, note_md FROM promotion_notes")]
        source_status = conn.execute("SELECT status FROM sources WHERE id='src_brittle_x'").fetchone()[0]

    evolution_root = tmp_path / "runtime" / "artifacts" / "evolution"
    failed_run_proposals = sorted((evolution_root / "failed-run-repairs").glob("*.json"))
    source_proposals = sorted((evolution_root / "source-repairs").glob("*.json"))
    analysis_proposals = sorted((evolution_root / "analysis-repairs").glob("*.json"))

    assert result["failed_run_repair_proposal_count"] == 1
    assert result["source_repair_proposal_count"] == 1
    assert result["analysis_repair_proposal_count"] == 1
    assert result["evolution_proposal_count"] == 3
    assert failed_run_proposals
    assert source_proposals
    assert analysis_proposals
    for path in [failed_run_proposals[0], source_proposals[0], analysis_proposals[0]]:
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["status"] == "proposal"
        assert payload["requiresHumanApproval"] is True
        assert payload["activationAllowed"] is False
        assert "modify_secrets" in payload["forbiddenActions"] or "invent_missing_sources" in payload["forbiddenActions"]
    assert {note["target_type"] for note in notes} >= {"failed_run_repair", "source_repair", "analysis_repair"}
    assert source_status == "probation"


def test_skill_factory_does_not_write_empty_promotion_artifact_without_evidence(tmp_path: Path) -> None:
    artifact_dir = tmp_path / "runtime" / "artifacts" / "runs" / "2026-06-13" / "skill_factory_empty"
    artifact_dir.mkdir(parents=True)
    with _conn(tmp_path) as conn:
        result = run_skill_factory_loop(conn, run_id="skill_factory_empty", artifact_dir=artifact_dir)

    promotion_dir = tmp_path / "runtime" / "artifacts" / "evolution" / "skill-promotions"
    assert result["skill_candidate_count"] == 0
    assert not list(promotion_dir.glob("*.json"))


def test_weekly_curator_contract_runs_deterministic_evolution_before_codex_review() -> None:
    contract = json.loads(Path("contracts/weekly-curator.yaml").read_text(encoding="utf-8"))
    steps = contract["steps"]
    step_types = [step["type"] for step in steps]

    assert contract["preflight"]["require_codex_auth"] is False
    assert "skill_factory.mine" in step_types
    assert step_types.index("skill_factory.mine") < step_types.index("codex.exec")
    codex_step = next(step for step in steps if step["type"] == "codex.exec")
    assert "Do not mutate files" in codex_step["prompt"]
    assert "secrets" in codex_step["prompt"]
