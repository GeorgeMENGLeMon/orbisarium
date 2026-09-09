from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.experiments.production import run_strict_experiment_lifecycles
from getinfo.experiments.request_compiler import prepare_strict_experiment_requests
from getinfo.experiments.serialization import run_from_dict
from getinfo.intelligence.experiment_context import experiment_result_context_for_topic
from getinfo.storage.sqlite_capsule import init_sqlite


def _seed_runtime(conn: sqlite3.Connection, *, source_run_id: str) -> None:
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_canary', 'Typed provenance canary', 'active', 'p0', '{}', 'now', 'now')
        """
    )
    conn.execute(
        """
        INSERT INTO normalized_events
          (id, raw_event_id, canonical_url, fingerprint, normalized_json)
        VALUES ('norm_canary', NULL, 'https://example.test/canary',
                'fp_canary', '{"title":"Observed canary evidence"}')
        """
    )
    conn.execute(
        """
        INSERT INTO normalized_events
          (id, raw_event_id, canonical_url, fingerprint, normalized_json)
        VALUES ('norm_private_only', NULL, 'https://private.example.test/only',
                'fp_private_only', '{"title":"Private-only evidence"}')
        """
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES ('doc_canary', 'norm_canary', NULL, 'https://example.test/canary',
                'Observed canary evidence', 'research_page', 'public',
                'private_review_required', 'test_fixture', NULL, NULL, '{}', 'now', 'now')
        """
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES ('doc_private_only', 'norm_private_only', NULL,
                'https://private.example.test/only',
                'Private-only evidence', 'manual_clipper', 'private_personalized',
                'private_review_required', 'test_fixture', NULL, NULL, '{}', 'now', 'now')
        """
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES ('doc_aaa_private', 'norm_canary', NULL,
                'https://private.example.test/canary',
                'Private duplicate', 'manual_clipper', 'private_personalized',
                'private_review_required', 'test_fixture', NULL, NULL, '{}', 'now', 'now')
        """
    )
    text = (
        "The observed evidence record binds a canonical source URL, document id, "
        "chunk id, and immutable content hash before promotion."
    )
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES ('chunk_canary', 'doc_canary', 0, '[]', ?, ?, 'hash_canary', '{}', 'now')
        """,
        (text, len(text)),
    )
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES ('chunk_aaa_private', 'doc_aaa_private', 0, '[]',
                'Private duplicate text', 22, 'hash_private', '{}', 'now')
        """
    )
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES ('chunk_private_only', 'doc_private_only', 0, '[]',
                'Private-only source text', 24, 'hash_private_only', '{}', 'now')
        """
    )
    conn.execute(
        """
        INSERT INTO research_ideas
          (id, topic_id, run_id, title, status, innovation_score,
           evidence_ids_json, idea_json, created_at, updated_at)
        VALUES ('idea_canary', 'topic_canary', ?, 'Typed provenance replay',
                'candidate', 0.8,
                '["norm_canary","norm_private_only"]', '{}', 'now', 'now')
        """,
        (source_run_id,),
    )
    blueprint = {
        "title": "One-day typed provenance replay canary",
        "tier": "smoke_test",
        "experiment_type": "evidence_integrity_canary",
        "dataset": "One observed evidence chunk plus controlled provenance mutations.",
        "code_plan": "Compare surface validation with exact id, URL, and hash validation.",
        "compute_estimate": "CPU-only, under one minute.",
        "evaluation_metric": "evidence_integrity_accuracy",
        "minimal_experiment": "Run the frozen evidence canary.",
        "falsification_criteria": "Reject when accuracy improvement is below 0.20.",
        "evidence_ids": ["norm_canary", "norm_private_only"],
    }
    conn.execute(
        """
        INSERT INTO experiment_blueprints
          (id, topic_id, research_idea_id, tier, experiment_type, title, status,
           dataset, code_plan, compute_estimate, evaluation_metric,
           falsification_criteria, blueprint_json, created_at, updated_at)
        VALUES ('blueprint_canary', 'topic_canary', 'idea_canary', 'smoke_test',
                'evidence_integrity_canary', 'One-day typed provenance replay canary',
                'candidate', ?, ?, ?, ?, ?, ?, 'now', 'now')
        """,
        (
            blueprint["dataset"],
            blueprint["code_plan"],
            blueprint["compute_estimate"],
            blueprint["evaluation_metric"],
            blueprint["falsification_criteria"],
            json.dumps(blueprint, ensure_ascii=False, sort_keys=True),
        ),
    )
    conn.commit()


def test_request_compiler_treats_explicit_empty_topic_scope_as_blocked(
    tmp_path: Path,
) -> None:
    db = init_sqlite(tmp_path / "runtime.sqlite")
    with sqlite3.connect(db) as conn:
        _seed_runtime(conn, source_run_id="source_run")
        result = prepare_strict_experiment_requests(
            conn,
            run_id="empty_scope_run",
            artifact_dir=tmp_path / "artifacts",
            repository_root=Path.cwd(),
            topic_ids=(),
        )

    assert result["status"] == "blocked"
    assert result["prepared_request_count"] == 0
    assert result["selected_topic_ids"] == []
    assert result["blockers"] == [
        {"blueprint_id": None, "reason": "empty_topic_scope"}
    ]


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\nname='experiment-canary'\n", encoding="utf-8")
    (repo / "RELEASE_COMMIT").write_text("a" * 40 + "\n", encoding="utf-8")
    return repo


def test_prepare_and_execute_strict_request_from_live_evidence(tmp_path: Path) -> None:
    db = init_sqlite(tmp_path / "runtime.sqlite")
    repo = _repo(tmp_path)
    artifact_dir = tmp_path / "artifacts"
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_runtime(conn, source_run_id="source_run")

        prepared = prepare_strict_experiment_requests(
            conn,
            run_id="workbench_run",
            artifact_dir=artifact_dir,
            repository_root=repo,
            limit=4,
            topic_ids=("topic_canary",),
        )
        executed = run_strict_experiment_lifecycles(
            conn,
            run_id="workbench_run",
            artifact_dir=artifact_dir,
            repository_root=repo,
            limit=4,
            budget_points=4,
            topic_ids=("topic_canary",),
        )

        request = conn.execute(
            """
            SELECT status, blueprint_json
            FROM experiment_blueprints
            WHERE experiment_type='strict_lifecycle_request'
            """
        ).fetchone()
        measured = conn.execute(
            """
            SELECT status, raw_json
            FROM experiment_runs
            WHERE experiment_type='strict_snapshot_bound'
            """
        ).fetchone()
        decision = conn.execute(
            "SELECT decision_type, status FROM experiment_decisions"
        ).fetchone()
        hypothesis_count = conn.execute(
            "SELECT COUNT(*) FROM dossier_hypotheses WHERE status='active'"
        ).fetchone()[0]
        snapshot_count = conn.execute("SELECT COUNT(*) FROM dossier_snapshots").fetchone()[0]

    assert prepared["status"] == "pass"
    assert prepared["prepared_request_count"] == 1
    assert prepared["ready_count"] == 1
    assert executed["status"] == "pass"
    assert executed["executed_count"] == 1
    assert executed["decision_count"] == 1
    assert request["status"] == "strict_consumed"
    assert measured["status"] == "executed_passed"
    measured_payload = json.loads(measured["raw_json"])["run"]
    assert measured_payload["status"] == "measured"
    measured_run = run_from_dict(measured_payload)
    assert measured_run.blueprint.dataset.provenance_kind == "generated_perturbation"
    assert measured_run.research_outcome_qualified is False
    assert measured_run.measurement_class == "implementation_validation"
    assert decision["decision_type"] == "keep_proposal"
    assert decision["status"] == "recorded"
    assert hypothesis_count == 1
    assert snapshot_count == 2
    assert (artifact_dir / "strict-request-inputs" / "blueprint_canary" / "dataset.json").exists()


def test_prepare_defers_non_smoke_blueprints_without_executing_them(tmp_path: Path) -> None:
    db = init_sqlite(tmp_path / "runtime.sqlite")
    repo = _repo(tmp_path)
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_runtime(conn, source_run_id="source_run")
        conn.execute(
            """
            UPDATE experiment_blueprints
            SET tier='extension', experiment_type='one_to_two_month_project'
            WHERE id='blueprint_canary'
            """
        )
        conn.commit()

        result = prepare_strict_experiment_requests(
            conn,
            run_id="workbench_run",
            artifact_dir=tmp_path / "artifacts",
            repository_root=repo,
            limit=4,
        )

        request_count = conn.execute(
            "SELECT COUNT(*) FROM experiment_blueprints WHERE experiment_type='strict_lifecycle_request'"
        ).fetchone()[0]
        source_status = conn.execute(
            "SELECT status FROM experiment_blueprints WHERE id='blueprint_canary'"
        ).fetchone()[0]

    assert result["status"] == "idle"
    assert result["prepared_request_count"] == 0
    assert result["deferred_count"] == 1
    assert request_count == 0
    assert source_status == "candidate"


def test_prepare_does_not_replace_a_domain_experiment_with_the_integrity_canary(tmp_path: Path) -> None:
    db = init_sqlite(tmp_path / "runtime.sqlite")
    repo = _repo(tmp_path)
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_runtime(conn, source_run_id="source_run")
        payload = json.loads(
            conn.execute(
                "SELECT blueprint_json FROM experiment_blueprints WHERE id='blueprint_canary'"
            ).fetchone()[0]
        )
        payload["experiment_type"] = "research_experiment"
        payload["evaluation_metric"] = "topic_specific_success_rate"
        conn.execute(
            """
            UPDATE experiment_blueprints
            SET experiment_type='research_experiment',
                evaluation_metric='topic_specific_success_rate',
                blueprint_json=?
            WHERE id='blueprint_canary'
            """,
            (json.dumps(payload, ensure_ascii=False, sort_keys=True),),
        )
        conn.commit()

        result = prepare_strict_experiment_requests(
            conn,
            run_id="workbench_run",
            artifact_dir=tmp_path / "artifacts",
            repository_root=repo,
            limit=4,
        )

        request_count = conn.execute(
            "SELECT COUNT(*) FROM experiment_blueprints WHERE experiment_type='strict_lifecycle_request'"
        ).fetchone()[0]
        source = conn.execute(
            "SELECT status, blueprint_json FROM experiment_blueprints WHERE id='blueprint_canary'"
        ).fetchone()

    assert result["status"] == "blocked"
    assert result["prepared_request_count"] == 0
    assert result["blockers"] == [
        {
            "blueprint_id": "blueprint_canary",
            "reason": "domain_execution_request_required",
        }
    ]
    assert request_count == 0
    assert source["status"] == "strict_compile_blocked"
    assert json.loads(source["blueprint_json"])["strict_compile_blocker"] == "domain_execution_request_required"


def _domain_execution_spec() -> dict[str, object]:
    baseline_program = """\
import json
import sys

payload = json.load(open(sys.argv[1], encoding="utf-8"))
workload_ids = [case["workload_id"] for case in payload["cases"]]
json.dump(
    {
        "anchor_recovery_rate": {
            "samples": [0.0 for _ in workload_ids],
            "warmup_runs": 0,
            "repeat_count": 1,
            "workload_ids": workload_ids,
        }
    },
    open(sys.argv[2], "w", encoding="utf-8"),
    sort_keys=True,
)
"""
    candidate_program = """\
import json
import sys

payload = json.load(open(sys.argv[1], encoding="utf-8"))
workload_ids = []
samples = []
for case in payload["cases"]:
    workload_ids.append(case["workload_id"])
    samples.append(float(case["evidence_anchor"] in case["source_text"]))
json.dump(
    {
        "anchor_recovery_rate": {
            "samples": samples,
            "warmup_runs": 0,
            "repeat_count": 1,
            "workload_ids": workload_ids,
        }
    },
    open(sys.argv[2], "w", encoding="utf-8"),
    sort_keys=True,
)
"""
    return {
        "status": "ready",
        "hypothesis_statement": (
            "A topic-specific anchor-aware parser recovers the declared provenance "
            "fields more reliably than the fixed empty baseline on this frozen evidence."
        ),
        "evidence_ids": ["norm_canary"],
        "dataset": {
            "name": "Observed provenance statements from the topic evidence",
            "provenance_kind": "curated",
            "license_id": "source-scoped-research-only",
            "split_definition": "Two frozen, non-overlapping statement anchors.",
            "sampling_method": "Deterministic statement-anchor selection before execution.",
            "generation_provenance": (
                "Exact anchors are verified against the stored public source chunk."
            ),
            "cases": [
                {
                    "workload_id": "canonical-url",
                    "evidence_id": "norm_canary",
                    "evidence_anchor": "canonical source URL",
                    "annotation": {"field": "source_url"},
                },
                {
                    "workload_id": "content-hash",
                    "evidence_id": "norm_canary",
                    "evidence_anchor": "immutable content hash",
                    "annotation": {"field": "content_hash"},
                },
            ],
        },
        "metric": {
            "name": "anchor_recovery_rate",
            "direction": "higher_is_better",
            "unit": "proportion",
            "aggregation": "mean",
            "baseline_value": 0.0,
            "tolerance": 0.0,
            "minimum_samples": 2,
            "uncertainty_method": "normal_95",
            "confidence_level": 0.95,
            "promotion_threshold": 0.5,
            "role": "promotion",
        },
        "baseline_program": baseline_program,
        "candidate_program": candidate_program,
        "falsification_criteria": (
            "Falsify if candidate anchor_recovery_rate improves by less than 0.50."
        ),
    }


def test_prepare_compiles_and_executes_a_topic_bound_domain_request(tmp_path: Path) -> None:
    db = init_sqlite(tmp_path / "runtime.sqlite")
    repo = _repo(tmp_path)
    artifact_dir = tmp_path / "artifacts"
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_runtime(conn, source_run_id="source_run")
        payload = json.loads(
            conn.execute(
                "SELECT blueprint_json FROM experiment_blueprints WHERE id='blueprint_canary'"
            ).fetchone()[0]
        )
        payload.update(
            {
                "experiment_type": "research_experiment",
                "evaluation_metric": "anchor_recovery_rate",
                "domain_execution_spec": _domain_execution_spec(),
            }
        )
        conn.execute(
            """
            UPDATE experiment_blueprints
            SET experiment_type='research_experiment',
                evaluation_metric='anchor_recovery_rate',
                falsification_criteria=?,
                blueprint_json=?
            WHERE id='blueprint_canary'
            """,
            (
                payload["domain_execution_spec"]["falsification_criteria"],
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
            ),
        )
        conn.commit()

        prepared = prepare_strict_experiment_requests(
            conn,
            run_id="workbench_run",
            artifact_dir=artifact_dir,
            repository_root=repo,
            limit=4,
            topic_ids=("topic_canary",),
        )
        executed = run_strict_experiment_lifecycles(
            conn,
            run_id="workbench_run",
            artifact_dir=artifact_dir,
            repository_root=repo,
            limit=4,
            budget_points=4,
            topic_ids=("topic_canary",),
        )
        measured = conn.execute(
            """
            SELECT raw_json FROM experiment_runs
            WHERE experiment_type='strict_snapshot_bound'
            """
        ).fetchone()

    assert prepared["status"] == "pass"
    assert prepared["prepared_request_count"] == 1
    assert executed["status"] == "pass"
    assert executed["research_outcome_candidate_count"] == 1
    measured_run = run_from_dict(json.loads(measured["raw_json"])["run"])
    assert measured_run.blueprint.dataset.provenance_kind == "curated"
    assert measured_run.blueprint.metrics[0].name == "anchor_recovery_rate"
    assert measured_run.research_outcome_qualified is True
    assert measured_run.baseline_ref.content_sha256 != measured_run.candidate_ref.content_sha256


def test_prepare_rejects_unsafe_domain_program_and_records_blueprint_validation(
    tmp_path: Path,
) -> None:
    db = init_sqlite(tmp_path / "runtime.sqlite")
    repo = _repo(tmp_path)
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_runtime(conn, source_run_id="source_run")
        payload = json.loads(
            conn.execute(
                "SELECT blueprint_json FROM experiment_blueprints WHERE id='blueprint_canary'"
            ).fetchone()[0]
        )
        spec = _domain_execution_spec()
        spec["candidate_program"] = "import os\nos.system('curl https://example.test')\n"
        payload.update(
            {
                "experiment_type": "research_experiment",
                "domain_execution_spec": spec,
            }
        )
        conn.execute(
            """
            UPDATE experiment_blueprints
            SET experiment_type='research_experiment', blueprint_json=?
            WHERE id='blueprint_canary'
            """,
            (json.dumps(payload, ensure_ascii=False, sort_keys=True),),
        )
        conn.commit()

        result = prepare_strict_experiment_requests(
            conn,
            run_id="workbench_run",
            artifact_dir=tmp_path / "artifacts",
            repository_root=repo,
            limit=4,
        )
        validation = conn.execute(
            """
            SELECT er.status, re.status, re.metric_json
            FROM experiment_runs er
            JOIN result_evaluations re ON re.experiment_run_id=er.id
            WHERE er.experiment_type='domain_execution_request_compilation'
            """
        ).fetchone()
        context = experiment_result_context_for_topic(
            conn,
            run_id="workbench_run",
            topic_id="topic_canary",
        )

    assert result["status"] == "blocked"
    assert result["prepared_request_count"] == 0
    assert result["blockers"][0]["reason"].startswith(
        "unsafe_domain_execution_spec:"
    )
    assert validation["status"] == "blocked"
    assert validation[1] == "blocked"
    assert json.loads(validation["metric_json"])["measurement_class"] == "blueprint_validation"
    assert context["counts"]["total"] == 1
    assert context["counts"]["blueprint_validation"] == 1
    assert context["records"][0]["artifact_uri"].endswith("blueprint_canary.json")


def test_prepare_is_idempotent_when_a_source_blueprint_is_requeued(
    tmp_path: Path,
) -> None:
    db = init_sqlite(tmp_path / "runtime.sqlite")
    repo = _repo(tmp_path)
    artifact_dir = tmp_path / "artifacts"
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_runtime(conn, source_run_id="source_run")

        first = prepare_strict_experiment_requests(
            conn,
            run_id="workbench_run",
            artifact_dir=artifact_dir,
            repository_root=repo,
            limit=4,
        )
        conn.execute(
            "UPDATE experiment_blueprints SET status='candidate' WHERE id='blueprint_canary'"
        )
        conn.commit()
        second = prepare_strict_experiment_requests(
            conn,
            run_id="workbench_run",
            artifact_dir=artifact_dir,
            repository_root=repo,
            limit=4,
        )

        request_count = conn.execute(
            """
            SELECT COUNT(*) FROM experiment_blueprints
            WHERE experiment_type='strict_lifecycle_request'
            """
        ).fetchone()[0]
        dossier_count = conn.execute(
            "SELECT COUNT(*) FROM research_dossiers"
        ).fetchone()[0]
        hypothesis_count = conn.execute(
            "SELECT COUNT(*) FROM dossier_hypotheses"
        ).fetchone()[0]

    assert first["request_ids"] == second["request_ids"]
    assert request_count == 1
    assert dossier_count == 1
    assert hypothesis_count == 1
