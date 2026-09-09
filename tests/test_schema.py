from __future__ import annotations

import sqlite3
from pathlib import Path

from getinfo.storage.sqlite_capsule import init_sqlite


def test_schema_contains_entity_graph_tables(tmp_path: Path) -> None:
    db = tmp_path / "schema.sqlite"
    init_sqlite(db)

    expected = {
        "entities",
        "entity_aliases",
        "entity_channels",
        "entity_edges",
        "event_entities",
        "artifacts",
        "media_assets",
        "personal_feed_snapshots",
        "personal_feed_items",
        "personal_feed_item_details",
        "publications",
        "projects",
        "organizations",
        "labs",
        "candidate_items",
        "signal_scores",
        "user_feedback",
        "research_topics",
        "topic_evidence",
        "topic_timeline",
        "information_neurons",
        "information_synapses",
        "analysis_runs",
        "analysis_rounds",
        "analysis_findings",
        "analysis_artifacts",
        "forecast_items",
        "research_hypotheses",
        "research_ideas",
        "experiment_blueprints",
        "method_patterns",
        "idea_edges",
        "expert_corpus_documents",
        "expert_idea_signatures",
        "exploration_tasks",
        "source_documents",
        "document_blocks",
        "document_chunks",
        "evidence_spans",
        "exploration_runs",
        "experiment_runs",
        "experiment_artifacts",
        "result_evaluations",
        "experiment_decisions",
        "autoresearch_metric_observations",
        "autoresearch_baselines",
        "recommended_autoresearch_tasks",
        "autoresearch_mutation_proposals",
        "autoresearch_patch_plans",
        "autoresearch_patch_bundles",
        "autoresearch_patch_executions",
        "autoresearch_candidate_patch_runs",
        "autoresearch_candidate_patch_evaluations",
        "autoresearch_candidate_patch_execution_results",
        "skill_evaluations",
        "promotion_notes",
    }

    with sqlite3.connect(db) as conn:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()

    actual = {row[0] for row in rows}
    assert expected <= actual
