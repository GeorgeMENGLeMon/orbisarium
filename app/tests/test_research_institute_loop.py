from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.intelligence.experiment_loop import run_experiment_loop
from getinfo.intelligence.research_institute_loop import run_research_institute_loop
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now


def _conn(tmp_path: Path) -> sqlite3.Connection:
    db = tmp_path / "research-institute.sqlite"
    init_sqlite(db)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    return conn


def _seed_activated_topic(conn: sqlite3.Connection) -> None:
    now = utc_now()
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_world_model_eval', 'World model evaluation as controllable simulation', 'active', 'p0', '{}', ?, ?)
        """,
        (now, now),
    )
    for idx in range(3):
        raw_id = f"raw_world_model_{idx}"
        normalized_id = f"ne_world_model_{idx}"
        conn.execute(
            """
            INSERT INTO raw_events
              (id, source_id, url, title, fetched_at, provenance_json, raw_json)
            VALUES (?, 'src_fixture', ?, ?, ?, '{}', '{}')
            """,
            (
                raw_id,
                f"https://example.com/world-model-evidence-{idx}",
                f"World model evidence {idx}",
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO normalized_events
              (id, raw_event_id, canonical_url, fingerprint, normalized_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                normalized_id,
                raw_id,
                f"https://example.com/world-model-evidence-{idx}",
                f"wm-{idx}",
                json.dumps(
                    {
                        "title": f"World model evidence {idx}",
                        "summary": "A source discusses controllable world models, policy-relevant state prediction, and evaluation beyond visual realism.",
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
            VALUES (?, 'topic_world_model_eval', 'normalized_event', ?, 'src_fixture', ?, ?,
                    'fact', 'public', ?, '{}')
            """,
            (
                f"te_world_model_{idx}",
                normalized_id,
                f"https://example.com/world-model-evidence-{idx}",
                86 - idx,
                now,
            ),
        )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, raw_json, created_at, updated_at)
        VALUES ('doc_world_model', 'ne_world_model_0', 'raw_world_model_0',
                'https://example.com/world-model-evidence-0', 'World model source document',
                'research_page', 'public', 'private_review_required', 'fixture', '{}', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES ('chunk_world_model_0', 'doc_world_model', 0, '[]',
                'World model evaluation needs interventions, action-conditioned rollouts, and falsifiable state consistency metrics.',
                112, 'hash', '{}', ?)
        """,
        (now,),
    )
    conn.execute(
        """
        INSERT INTO information_neurons
          (id, neuron_type, ref_id, title, activation_score, state, input_count,
           output_count, catalyst_count, refractory_score, neuron_json, updated_at)
        VALUES ('neuron_topic_world_model_eval', 'topic', 'topic_world_model_eval',
                'World model evaluation as controllable simulation', 91.5, 'firing',
                3, 1, 2, 0.05, ?, ?)
        """,
        (
            json.dumps({"activation": {"score": 91.5, "state": "firing"}, "synapses": {}}, ensure_ascii=False),
            now,
        ),
    )
    conn.execute(
        """
        INSERT INTO research_hypotheses
          (id, topic_id, title, layer, status, confidence, evidence_ids_json,
           hypothesis_json, created_at, updated_at)
        VALUES ('hyp_world_model_eval', 'topic_world_model_eval',
                'World model progress will be bottlenecked by controllable evaluation, not visual quality',
                'inference', 'candidate', 0.74, ?, ?, ?, ?)
        """,
        (
            json.dumps(["ne_world_model_0", "ne_world_model_1"], ensure_ascii=False),
            json.dumps(
                {
                    "predicted_observation": "Benchmarks that measure action-conditioned state consistency will separate useful world models from visually impressive generators.",
                    "disconfirming_evidence": "If visual-only metrics predict planning and intervention success, the hypothesis weakens.",
                },
                ensure_ascii=False,
            ),
            now,
            now,
        ),
    )
    conn.commit()


def test_research_institute_loop_builds_portfolio_actions_and_experiments(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_activated_topic(conn)

        result = run_research_institute_loop(
            conn,
            run_id="institute_test",
            artifact_dir=tmp_path,
            topic_limit=3,
            min_portfolio_score=35,
        )
        experiments = run_experiment_loop(conn, run_id="institute_test", artifact_dir=tmp_path, limit=5)

        cycle_row = conn.execute("SELECT * FROM research_institute_cycles LIMIT 1").fetchone()
        portfolio_rows = conn.execute("SELECT * FROM hypothesis_portfolio_items").fetchall()
        action_rows = conn.execute("SELECT * FROM research_action_items").fetchall()
        blueprint_rows = conn.execute("SELECT * FROM experiment_blueprints").fetchall()
        forecast_rows = conn.execute("SELECT * FROM forecast_items").fetchall()
        experiment_rows = conn.execute("SELECT * FROM experiment_runs").fetchall()

    assert result["status"] == "pass"
    assert result["portfolio_item_count"] >= 1
    assert result["action_count"] >= 1
    assert result["created_blueprint_count"] >= 1
    assert result["created_forecast_count"] >= 1
    assert Path(result["artifact_path"]).exists()
    assert (tmp_path / "research-institute-cycle.md").exists()
    payload = json.loads(Path(result["artifact_path"]).read_text(encoding="utf-8"))
    assert payload["summary"]["portfolio_item_count"] >= 1
    assert payload["portfolio"][0]["status"] in {"needs_experiment_blueprint", "ready_for_experiment", "ready_for_review"}
    assert cycle_row is not None
    assert cycle_row["status"] == "pass"
    assert len(portfolio_rows) >= 1
    assert len(action_rows) >= 1
    assert any(row["action_type"] == "compile_experiment_blueprint" for row in action_rows)
    assert len(blueprint_rows) >= 1
    assert len(forecast_rows) >= 1
    assert experiments["experiment_count"] >= 1
    assert len(experiment_rows) >= 1
