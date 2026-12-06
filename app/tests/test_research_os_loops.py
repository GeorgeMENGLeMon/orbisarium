from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.collectors.common import ensure_runtime_source, insert_raw_normalized_event
from getinfo.intelligence.daily_heavy import run_daily_heavy_analysis
from getinfo.intelligence.document_grounding import ensure_source_documents
from getinfo.intelligence.experiment_loop import run_experiment_loop
from getinfo.intelligence.exploration_loop import run_exploration_loop
from getinfo.intelligence.information_neurons import build_information_neurons
from getinfo.intelligence.research_expansion import (
    _context_pack,
    _paper_lineage_payload,
    run_research_expansion,
)
from getinfo.intelligence.research_invention import run_research_invention
from getinfo.intelligence.skill_factory import run_skill_factory_loop
from getinfo.intelligence.topics import assign_topics_and_backfill
from getinfo.ranking.candidate_queue import build_candidate_queue
from getinfo.ranking.ranker import score_candidates
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now


def _conn(tmp_path: Path) -> sqlite3.Connection:
    db = tmp_path / "research-os.sqlite"
    init_sqlite(db)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    return conn


def test_research_expansion_context_pack_preserves_chunk_level_provenance() -> None:
    payload = _context_pack(
        {"id": "topic_provenance", "title": "Provenance"},
        {
            "source_documents": [
                {
                    "document_id": "doc_alpha",
                    "normalized_event_id": "norm_alpha",
                    "chunk_id": "chunk_alpha_0",
                    "chunk_index": 0,
                    "title": "Alpha",
                    "source_url": "https://example.com/alpha",
                    "privacy_scope": "public",
                    "text": "Alpha evidence.",
                },
                {
                    "document_id": "doc_beta",
                    "normalized_event_id": "norm_beta",
                    "chunk_id": "chunk_beta_0",
                    "chunk_index": 0,
                    "title": "Beta",
                    "source_url": "https://example.com/beta",
                    "privacy_scope": "private_personalized",
                    "text": "Beta evidence.",
                },
            ]
        },
    )

    chunks = payload["source_document_chunks"]
    assert chunks[0]["chunk_id"] == "chunk_alpha_0"
    assert chunks[0]["evidence_ids"] == ["norm_alpha", "chunk_alpha_0"]
    assert chunks[0]["privacy_scope"] == "public"
    assert chunks[1]["chunk_id"] == "chunk_beta_0"
    assert chunks[1]["evidence_ids"] == ["norm_beta", "chunk_beta_0"]
    assert chunks[1]["privacy_scope"] == "private_personalized"


def test_research_expansion_context_pack_fails_closed_and_preserves_document_diversity() -> None:
    source_documents: list[dict[str, object]] = []
    for document_id in ("doc_alpha", "doc_beta"):
        for chunk_index in range(10):
            source_documents.append(
                {
                    "document_id": document_id,
                    "normalized_event_id": f"norm_{document_id}",
                    "chunk_id": f"{document_id}_chunk_{chunk_index}",
                    "chunk_index": chunk_index,
                    "title": document_id,
                    "source_url": f"https://example.com/{document_id}",
                    "privacy_scope": "" if document_id == "doc_beta" else "public",
                    "text": f"Evidence {document_id} {chunk_index}.",
                }
            )

    payload = _context_pack(
        {"id": "topic_diversity", "title": "Diversity"},
        {"source_documents": source_documents},
    )

    chunks = payload["source_document_chunks"]
    assert len(chunks) == 20
    assert {chunk["document_id"] for chunk in chunks} == {"doc_alpha", "doc_beta"}
    assert {
        chunk["privacy_scope"]
        for chunk in chunks
        if chunk["document_id"] == "doc_beta"
    } == {"restricted"}


def _seed_documented_research_signal(conn: sqlite3.Connection, tmp_path: Path) -> tuple[str, str]:
    ensure_runtime_source(
        conn,
        source_id="src_world_labs_fixture",
        name="World Labs Fixture",
        source_type="research_page",
        platform="web",
        collector="fixture",
        status="probation",
        tier=1,
        raw={"url": "https://example.com/world-models"},
    )
    raw_id, normalized_id = insert_raw_normalized_event(
        conn,
        source_id="src_world_labs_fixture",
        url="https://example.com/world-models",
        title="A taxonomy of world models for spatial intelligence",
        normalized={
            "title": "A taxonomy of world models for spatial intelligence",
            "summary": "A research article argues that world models should be analyzed as interactive spatial systems, not only video generators.",
            "source_type": "research_page",
            "priority": "p0",
            "commentary_source": False,
            "privacy_level": "public",
            "topic_ids": ["topic_world_models", "topic_spatial_intelligence"],
            "published_at": "2026-06-05T00:00:00Z",
            "fingerprint": "https://example.com/world-models",
        },
        raw_payload={"fixture": True, "kind": "source_document"},
        provenance={"collector": "fixture", "source_id": "src_world_labs_fixture", "source_type": "research_page"},
        canonical_url="https://example.com/world-models",
        event_key="https://example.com/world-models",
    )
    source_md = tmp_path / "world-models-original.md"
    source_md.write_text(
        "\n\n".join(
            [
                "# A taxonomy of world models for spatial intelligence",
                "The article separates static reconstruction, generative video prediction, and interactive world simulation as different research regimes.",
                "The strongest research implication is that a useful world model must expose controllable state, action-conditioned dynamics, and evaluation beyond visual realism.",
                "A minimal reproduction should build a tiny synthetic environment, train a baseline next-state predictor, and evaluate rollout consistency under interventions.",
            ]
        ),
        encoding="utf-8",
    )
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
           size_bytes, created_at, raw_json)
        VALUES ('artifact_world_models_md', 'loop_test', ?, 'source_markdown', ?, NULL,
                'text/markdown', ?, ?, ?)
        """,
        (
            raw_id,
            str(source_md),
            source_md.stat().st_size,
            utc_now(),
            json.dumps({"fixture": True}, ensure_ascii=False),
        ),
    )
    conn.commit()
    return raw_id, normalized_id


def test_paper_lineage_emits_factual_nodes_with_persisted_evidence_ids() -> None:
    payload = _paper_lineage_payload(
        {"id": "topic_autoresearch", "title": "Autoresearch"},
        {
            "publications": [
                {
                    "id": "paper_autoresearch",
                    "title": "Measured Autoresearch Loops",
                    "canonical_url": "https://arxiv.org/abs/2607.00001",
                    "pdf_url": "https://arxiv.org/pdf/2607.00001",
                    "source_route": "arxiv_api",
                    "dossier_evidence_ids": ["evidence_paper"],
                }
            ]
        },
    )

    assert payload["nodes"] == [
        {
            "publication_id": "paper_autoresearch",
            "title": "Measured Autoresearch Loops",
            "url": "https://arxiv.org/abs/2607.00001",
            "node_type": "focal_paper",
            "source_route": "arxiv_api",
            "evidence_ids": ["evidence_paper"],
        }
    ]
    assert payload["edges"] == []


def test_research_os_loop_grounds_analyzes_explores_experiments_and_proposes_skill(tmp_path: Path, monkeypatch) -> None:
    def fake_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
        return [
            {
                "provider": "fixture_provider",
                "title": f"Fixture evidence for {query}",
                "url": f"https://example.com/search/{abs(hash(query)) % 100000}",
                "summary": "Fixture search result with paper, code, lab strategy, and benchmark evidence.",
                "source_type": "paper_index",
                "raw": {
                    "query": query,
                    "identity_verification": {
                        "authority": "operator_verified",
                        "verified": True,
                        "source_family_verified": True,
                    },
                },
                "published_at": "2026-06-06",
                "score_hint": 0.76,
            }
        ]

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            "brave_web": fake_provider,
            "hn_algolia": fake_provider,
            "github_repos": fake_provider,
            "arxiv_api": fake_provider,
            "openalex": fake_provider,
        },
    )

    def fake_exploration_ai(**kwargs):
        if kwargs["agent_id"] == "exploration_critic":
            return {
                "gaps": [],
                "follow_up_queries": [],
                "converged": True,
                "reason": "Governed research-OS fixture evidence is sufficient.",
                "risk_flags": [],
                "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
            }
        evidence = kwargs.get("evidence_pack", {}).get("evidence", [])
        urls = [str(item["url"]) for item in evidence if isinstance(item, dict) and item.get("url")]
        return {
            "title": "Research OS synthesis",
            "summary": "Grounded synthesis for the end-to-end research loop fixture.",
            "hypotheses": [
                {"title": "The evidence supports a bounded experiment.", "evidence_urls": urls[:3], "confidence": 0.7}
            ],
            "contradictions": [],
            "next_exploration_tasks": [],
            "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.run_ai_json_agent", fake_exploration_ai
    )

    def fake_daily_ai(**kwargs):
        payload = {
            **dict(kwargs.get("fallback") or {}),
            "_ai": {
                "status": "pass",
                "provider": "fixture",
                "model": "fixture-high",
            },
            "_quality": {
                "status": "pass",
                "semantic_status": "pass",
                "semantic_score": 0.94,
            },
        }
        if kwargs.get("agent_id") == "synthesis_forecast_agent":
            evidence_pack = kwargs.get("evidence_pack") or {}
            evidence_ids = [
                evidence_id
                for chunk in evidence_pack.get("document_chunks", [])
                for evidence_id in chunk.get("evidence_ids", [])
            ]
            if not evidence_ids:
                evidence_ids = [
                    str(signal.get("normalized_event_id") or "")
                    for signal in evidence_pack.get("signals", [])
                    if str(signal.get("normalized_event_id") or "").strip()
                ]
            payload["forecasts"] = [
                {
                    "forecast_text": (
                        "A second independent world-model implementation will publish "
                        "a comparable controllability result."
                    ),
                    "horizon": "30-90d",
                    "trigger_conditions": [
                        "two independently published result bundles"
                    ],
                    "disconfirming_conditions": [
                        "no gain over the frozen baseline on the same workload"
                    ],
                    "evidence_ids": evidence_ids[:1],
                    "uncertainty": "medium",
                    "confidence": 0.68,
                }
            ]
        return payload

    monkeypatch.setattr(
        "getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent",
        fake_daily_ai,
    )
    with _conn(tmp_path) as conn:
        _seed_documented_research_signal(conn, tmp_path)
        grounding = ensure_source_documents(conn, run_id="loop_test", artifact_dir=tmp_path, max_documents=10)
        build_candidate_queue(conn)
        score_candidates(conn, run_id="loop_test", limit=100)
        assign_topics_and_backfill(conn, run_id="loop_test", artifact_dir=tmp_path)

        expansion = run_research_expansion(conn, run_id="loop_test", artifact_dir=tmp_path, top_clusters=3)
        invention = run_research_invention(conn, run_id="loop_test", artifact_dir=tmp_path, top_clusters=3)
        invention_artifact_path = tmp_path / "research-invention.json"
        neurons = build_information_neurons(conn, run_id="loop_test", artifact_dir=tmp_path, topic_limit=3)
        exploration = run_exploration_loop(conn, run_id="loop_test", artifact_dir=tmp_path, limit=3)
        assign_topics_and_backfill(conn, run_id="loop_test", artifact_dir=tmp_path)
        analysis = run_daily_heavy_analysis(
            conn,
            run_id="loop_test",
            artifact_dir=tmp_path,
            top_clusters=3,
            ai_mode="mock",
        )
        experiments = run_experiment_loop(conn, run_id="loop_test", artifact_dir=tmp_path, limit=5)
        skills = run_skill_factory_loop(conn, run_id="loop_test", artifact_dir=tmp_path)

        artifact_row = conn.execute(
            "SELECT artifact_json, quality_json, status FROM analysis_artifacts LIMIT 1"
        ).fetchone()
        completed_explorations = conn.execute("SELECT COUNT(*) FROM exploration_tasks WHERE status='completed'").fetchone()[0]
        experiment_count = conn.execute("SELECT COUNT(*) FROM experiment_runs").fetchone()[0]
        experiment_plan_row = conn.execute(
            "SELECT plan_json, raw_json FROM experiment_runs ORDER BY started_at, id LIMIT 1"
        ).fetchone()
        evaluation_row = conn.execute("SELECT status, metric_json FROM result_evaluations LIMIT 1").fetchone()
        skill_count = conn.execute("SELECT COUNT(*) FROM skill_candidates").fetchone()[0]
        excavation_round = conn.execute(
            """
            SELECT raw_json
            FROM analysis_rounds
            WHERE lane_id = 'contextual_excavation_gate_agent'
            LIMIT 1
            """
        ).fetchone()
        contextual_tasks = conn.execute(
            """
            SELECT task_type, query, task_json
            FROM exploration_tasks
            WHERE task_type IN (
              'contextual_backfill',
              'author_knowledge_backfill',
              'adjacent_topic_search',
              'cross_source_validation'
            )
            ORDER BY task_type
            """
        ).fetchall()
        neuron_row = conn.execute(
            "SELECT neuron_json, activation_score, state, input_count, output_count, catalyst_count FROM information_neurons WHERE ref_id='topic_world_models'"
        ).fetchone()
        synapse_types = {
            row["synapse_type"]
            for row in conn.execute("SELECT synapse_type FROM information_synapses WHERE to_neuron_id='neuron_topic_world_models' OR from_neuron_id='neuron_topic_world_models'")
        }

    assert grounding["document_count"] == 1
    assert grounding["chunk_count"] >= 1
    assert expansion["exploration_task_count"] >= 1
    assert invention["research_idea_count"] >= 1
    assert invention["experiment_blueprint_count"] >= 2
    assert invention_artifact_path.exists()
    invention_artifact = json.loads(invention_artifact_path.read_text(encoding="utf-8"))
    assert invention_artifact["run_id"] == "loop_test"
    assert invention_artifact["status"] == "pass"
    assert invention_artifact["research_idea_count"] >= 1
    assert invention_artifact["experiment_blueprint_count"] >= 2
    assert neurons["neuron_count"] >= 1
    assert neurons["synapse_count"] >= 3
    assert neuron_row is not None
    neuron_json = json.loads(neuron_row["neuron_json"])
    assert neuron_row["activation_score"] > 0
    assert neuron_row["state"] in {"watching", "activated", "firing"}
    assert neuron_row["input_count"] >= 1
    assert neuron_row["output_count"] >= 1
    assert neuron_row["catalyst_count"] >= 1
    assert {"incoming_evidence", "outgoing_exploration", "catalyst_topic"}.issubset(synapse_types)
    assert neuron_json["metaphor"] == "information_as_neuron"
    assert neuron_json["activation"]["incoming_synapses"] >= 1
    assert neuron_json["branches"]["outgoing_tasks"] >= 1
    assert excavation_round is not None
    excavation_payload = json.loads(excavation_round["raw_json"])
    assert excavation_payload["excavation_value_score"] >= 60
    assert "single_item_information_barrier" in excavation_payload["risks"]
    assert "author_or_lab_prior_knowledge" in excavation_payload["context_requirements"]
    assert "paper_lineage_and_adjacent_work" in excavation_payload["context_requirements"]
    assert {"contextual_backfill", "author_knowledge_backfill", "adjacent_topic_search"}.issubset(
        {row["task_type"] for row in contextual_tasks}
    )
    assert any("not analyze the item in isolation" in json.loads(row["task_json"])["rationale"] for row in contextual_tasks)
    assert exploration["completed"] >= 1
    assert exploration["round_count"] >= 1
    assert exploration["inserted_event_count"] >= 2
    assert completed_explorations >= 1
    assert analysis["analysis_artifact_count"] >= 1
    assert artifact_row is not None
    artifact = json.loads(artifact_row["artifact_json"])
    quality = json.loads(artifact_row["quality_json"])
    assert artifact_row["status"] == "pass"
    assert artifact["research_problem_reframe"]["research_question"]
    assert artifact["invention_hypotheses"]
    assert artifact["experiment_blueprints"]
    assert quality["scores"]["innovation_potential"] >= 0.6
    assert quality["scores"]["experiment_specificity"] >= 0.6
    assert artifact["source_document_context"]["chunk_count"] >= 1
    assert "source_document_grounding" in {node["id"] for node in artifact["question_tree"]}
    assert quality["scores"]["document_grounding"] >= 0.7
    assert experiments["experiment_count"] >= 1
    assert experiment_count >= 1
    assert experiment_plan_row is not None
    compiled_evidence_ids = json.loads(experiment_plan_row["plan_json"])["evidence_ids"]
    assert compiled_evidence_ids
    assert json.loads(experiment_plan_row["raw_json"])["evidence_ids"] == compiled_evidence_ids
    assert evaluation_row is not None
    assert evaluation_row["status"] == "ready"
    assert json.loads(evaluation_row["metric_json"])["readiness_score"] == 1.0
    assert skills["skill_candidate_count"] >= 1
    assert skill_count >= 1
