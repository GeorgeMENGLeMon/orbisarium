from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.intelligence.research_invention import _context_pack, _lane_contract
from getinfo.intelligence.workflow_improvements import propose_workflow_improvements
from getinfo.storage.sqlite_capsule import init_sqlite


def _conn(tmp_path: Path) -> sqlite3.Connection:
    database = init_sqlite(tmp_path / "workflow-improvements.sqlite")
    conn = sqlite3.connect(database)
    conn.row_factory = sqlite3.Row
    return conn


def _seed_method(
    conn: sqlite3.Connection,
    *,
    with_chunk: bool = True,
    comparison: dict[str, object] | None = None,
) -> None:
    now = "2026-08-27T08:00:00Z"
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_agent_workflows', 'Agent workflow methods', 'active', 'p0', '{}', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, source_url, title, source_type, privacy_scope, license_status,
           extraction_method, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, 'research_blog', 'public', 'reference_only',
                'official_html', ?, ?, ?)
        """,
        (
            "doc_external_method",
            "https://lab.example/method",
            "Verifier-guided research loops",
            json.dumps({"author": "Researcher A", "lab": "Lab A"}),
            now,
            now,
        ),
    )
    if with_chunk:
        conn.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text, char_count,
               content_hash, raw_json, created_at)
            VALUES (?, ?, 0, '[]', ?, ?, 'hash-method', '{}', ?)
            """,
            (
                "chunk_external_method",
                "doc_external_method",
                "Separate the implementation agent from an evidence verifier and keep the baseline fixed.",
                88,
                now,
            ),
        )
    pattern = {
        "name": "Independent verifier with fixed baseline",
        "pattern_type": "agent_workflow_improvement",
        "description": "Use an independent verifier to prevent baseline drift in long-running research work.",
        "reusable_in": ["analysis_quality_gate", "report_quality", "agent_orchestration"],
        "source_document_id": "doc_external_method",
        "evidence_chunk_ids": ["chunk_external_method"],
        "researcher": "Researcher A",
        "lab": "Lab A",
        "suggested_change": "Add a separate verifier pass that checks claims against frozen evidence receipts.",
        "expected_benefit": "Reduce unsupported completion claims and evidence drift.",
        "risks": ["More latency", "Verifier may share the same blind spots"],
        "negative_transfer_conditions": ["No stable fixture or evidence receipt exists"],
        "confidence": 0.84,
    }
    if comparison is not None:
        pattern["baseline_treatment"] = comparison
    conn.execute(
        """
        INSERT INTO method_patterns
          (id, name, topic_id, status, pattern_type, reusable_in_json,
           pattern_json, created_at, updated_at)
        VALUES (?, ?, 'topic_agent_workflows', 'candidate', ?, ?, ?, ?, ?)
        """,
        (
            "method_external_verifier",
            pattern["name"],
            pattern["pattern_type"],
            json.dumps(pattern["reusable_in"]),
            json.dumps(pattern),
            now,
            now,
        ),
    )
    conn.commit()


def test_grounded_external_method_creates_human_review_suggestion_without_forcing_experiment(
    tmp_path: Path,
) -> None:
    with _conn(tmp_path) as conn:
        _seed_method(conn)

        result = propose_workflow_improvements(
            conn,
            run_id="workflow-improvement-run",
            artifact_dir=tmp_path / "artifacts",
            env={},
        )
        note = conn.execute(
            "SELECT * FROM promotion_notes WHERE target_type='workflow_improvement'"
        ).fetchone()
        blueprint_count = conn.execute(
            "SELECT COUNT(*) FROM experiment_blueprints WHERE experiment_type='workflow_improvement_validation'"
        ).fetchone()[0]

    assert result["status"] == "pass"
    assert result["formal_proposal_count"] == 1
    assert result["experiment_blueprint_count"] == 0
    assert blueprint_count == 0
    assert note is not None
    assert note["decision"] == "proposed_human_review"
    artifact = json.loads(Path(result["artifact_path"]).read_text(encoding="utf-8"))
    proposal = artifact["proposals"][0]
    assert proposal["requiresHumanApproval"] is True
    assert proposal["autoMutationAllowed"] is False
    assert proposal["source"]["document_id"] == "doc_external_method"
    assert proposal["source"]["chunk_ids"] == ["chunk_external_method"]
    assert proposal["experiment"]["status"] == "suggestion_only"
    assert proposal["provider_readiness"] == {"cpa_chatgpt": False, "deepseek": False}


def test_complete_low_risk_comparison_compiles_optional_blueprint_but_does_not_execute(
    tmp_path: Path,
) -> None:
    comparison = {
        "baseline": "Current single-agent evidence review",
        "treatment": "Independent verifier using the same evidence pack",
        "dataset": "tests/fixtures/evidence-review-cases.jsonl",
        "metric": "unsupported_claim_rate and useful_detail_retention",
        "stopping_rule": "Evaluate exactly 30 fixed cases",
        "falsification_criteria": "Reject when unsupported_claim_rate does not improve by at least 20%",
        "estimated_cost": "under 2 USD and 30 minutes",
        "risk": "low",
        "reversible": True,
    }
    with _conn(tmp_path) as conn:
        _seed_method(conn, comparison=comparison)

        result = propose_workflow_improvements(
            conn,
            run_id="workflow-experiment-run",
            artifact_dir=tmp_path / "artifacts",
            env={"CPA_API_KEY": "configured", "DEEPSEEK_API_KEY": "configured"},
        )
        blueprint = conn.execute(
            "SELECT * FROM experiment_blueprints WHERE experiment_type='workflow_improvement_validation'"
        ).fetchone()

    assert result["formal_proposal_count"] == 1
    assert result["experiment_blueprint_count"] == 1
    assert blueprint is not None
    assert blueprint["status"] == "candidate_human_approval"
    assert blueprint["dataset"] == comparison["dataset"]
    assert blueprint["evaluation_metric"] == comparison["metric"]
    assert blueprint["falsification_criteria"] == comparison["falsification_criteria"]
    payload = json.loads(blueprint["blueprint_json"])
    assert payload["execution_allowed"] is False
    assert payload["provider_readiness"] == {"cpa_chatgpt": True, "deepseek": True}


def test_method_without_real_chunk_is_blocked_from_formal_suggestion(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_method(conn, with_chunk=False)

        result = propose_workflow_improvements(
            conn,
            run_id="workflow-blocked-run",
            artifact_dir=tmp_path / "artifacts",
            env={},
        )
        note_count = conn.execute(
            "SELECT COUNT(*) FROM promotion_notes WHERE target_type='workflow_improvement'"
        ).fetchone()[0]

    assert result["status"] == "blocked_missing_evidence"
    assert result["formal_proposal_count"] == 0
    assert result["blocked_count"] == 1
    assert note_count == 0
    artifact = json.loads(Path(result["artifact_path"]).read_text(encoding="utf-8"))
    assert artifact["blocked"][0]["reason"] == "missing_grounded_document_chunks"


def test_method_transfer_agent_contract_requires_provenance_and_safe_transfer_fields() -> None:
    contract = _lane_contract("method_transfer_agent")
    pattern = contract["method_patterns"][0]

    assert pattern["source_document_id"] == "exact document id from the pack"
    assert pattern["evidence_chunk_ids"] == ["exact chunk id from the pack"]
    assert "suggested_change" in pattern
    assert "expected_benefit" in pattern
    assert "negative_transfer_conditions" in pattern
    assert "baseline_treatment" in pattern

    packed = _context_pack(
        {"id": "topic", "title": "Topic"},
        {
            "documents": [
                {
                    "document_id": "doc_1",
                    "chunk_id": "chunk_1",
                    "title": "Method",
                    "source_url": "https://example.com/method",
                    "chunk_index": 0,
                    "text": "method evidence",
                }
            ]
        },
        {},
    )
    assert packed["source_document_chunks"][0]["chunk_id"] == "chunk_1"
