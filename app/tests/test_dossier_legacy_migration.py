from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

from getinfo.dossiers.migration import migrate_legacy_state
from getinfo.dossiers.sqlite_repository import SQLiteDossierRepository
from getinfo.storage.sqlite_capsule import init_sqlite


NOW = "2026-07-10T00:00:00+00:00"


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _legacy_database(path: Path) -> sqlite3.Connection:
    database = init_sqlite(path)
    connection = sqlite3.connect(database)
    connection.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, main_window_days, deep_window_days,
           extended_window_days, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "topic_world_models",
            "Interactive World Models",
            "active",
            "p0",
            30,
            90,
            150,
            _json({"thesis": "World models may become an autonomy substrate."}),
            NOW,
            NOW,
        ),
    )
    connection.executemany(
        """
        INSERT INTO topic_evidence
          (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
           layer, privacy_level, observed_at, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                "topic_evidence_event",
                "topic_world_models",
                "normalized_event",
                "event_world_models",
                "source_lab_blog",
                "https://example.org/world-models",
                88.0,
                "fact",
                "public",
                NOW,
                _json({"source": "fixture"}),
            ),
            (
                "topic_evidence_paper",
                "topic_world_models",
                "paper",
                "paper_world_models",
                "source_arxiv",
                "https://arxiv.org/abs/2601.00001",
                0.91,
                "fact",
                "public",
                NOW,
                _json({}),
            ),
        ],
    )
    connection.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "document_world_models",
            "event_world_models",
            "raw_world_models",
            "https://example.org/world-models",
            "Interactive World Models",
            "official_research_blog",
            "public",
            "private_review_required",
            "fixture",
            None,
            "/private/original.md",
            _json({}),
            NOW,
            NOW,
        ),
    )
    connection.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json,
           quality_json, source_event_ids_json, artifact_path, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "analysis_world_models",
            "analysis_run_world_models",
            "daily_heavy_20260710",
            "topic_world_models",
            "pass",
            _json({"research_context": "grounded context"}),
            _json({"status": "pass"}),
            _json(["event_world_models"]),
            "/artifacts/analysis-world-models.json",
            NOW,
            NOW,
        ),
    )
    connection.execute(
        """
        INSERT INTO research_hypotheses
          (id, topic_id, title, layer, status, confidence, evidence_ids_json,
           hypothesis_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "hypothesis_world_models",
            "topic_world_models",
            "Intervention consistency predicts controllability",
            "inference",
            "candidate",
            0.72,
            _json(["topic_evidence_event"]),
            _json(
                {
                    "statement": "Intervention consistency predicts useful control.",
                    "falsification_criteria": "No gain over video prediction baselines.",
                }
            ),
            NOW,
            NOW,
        ),
    )
    connection.execute(
        """
        INSERT INTO forecast_items
          (id, analysis_run_id, topic_id, title, forecast_text,
           trigger_conditions_json, horizon, confidence, status, raw_json,
           created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "forecast_world_models",
            "analysis_run_world_models",
            "topic_world_models",
            "Interactive benchmark emerges",
            "A controllability benchmark will emerge within twelve months.",
            _json(["two labs release interactive datasets"]),
            "12_months",
            0.61,
            "watching",
            _json({"disconfirming_conditions": ["no public evaluation"]}),
            NOW,
            NOW,
        ),
    )
    connection.execute(
        """
        INSERT INTO experiment_blueprints
          (id, topic_id, research_idea_id, tier, experiment_type, title, status,
           dataset, code_plan, compute_estimate, evaluation_metric,
           falsification_criteria, blueprint_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "blueprint_world_models",
            "topic_world_models",
            None,
            "smoke_test",
            "minimal_validation",
            "Intervention consistency smoke test",
            "candidate",
            "small interactive trajectories",
            "evaluate two compact baselines",
            "one local GPU hour",
            "intervention consistency",
            "no measurable gain",
            _json({"success_criteria": ["metric is reproducible"]}),
            NOW,
            NOW,
        ),
    )
    connection.executemany(
        """
        INSERT INTO experiment_runs
          (id, run_id, analysis_artifact_id, topic_id, status, experiment_type,
           title, plan_json, started_at, finished_at, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                "experiment_world_models",
                "experiment_20260710",
                "analysis_world_models",
                "topic_world_models",
                "executed_passed",
                "minimal_validation",
                "Intervention consistency baseline",
                _json({"metric": "intervention_consistency"}),
                NOW,
                NOW,
                _json({"synthetic": False}),
            ),
            (
                "experiment_smoke_only",
                "autoresearch_loop_smoke",
                None,
                "topic_world_models",
                "executed_passed",
                "minimal_validation",
                "Synthetic smoke run",
                _json({}),
                NOW,
                NOW,
                _json({"synthetic": True}),
            ),
        ],
    )
    connection.execute(
        """
        INSERT INTO report_outputs
          (id, run_id, product_id, title, status, markdown_artifact_id,
           html_artifact_id, source_event_ids_json, target_channels_json,
           quality_report_id, created_at, updated_at, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "report_world_models",
            "daily_heavy_20260710",
            "research_brief",
            "World Models Research Brief",
            "rendered",
            "artifact_markdown",
            None,
            _json(["event_world_models"]),
            _json(["private"]),
            "quality_world_models",
            NOW,
            NOW,
            _json({"topic_ids": ["topic_world_models"]}),
        ),
    )
    connection.commit()
    return connection


def _target_repository(path: Path) -> tuple[sqlite3.Connection, SQLiteDossierRepository]:
    database = init_sqlite(path)
    connection = sqlite3.connect(database)
    return connection, SQLiteDossierRepository(connection)


def test_legacy_topic_migrates_to_dossier_with_all_provenance_links(
    tmp_path: Path,
) -> None:
    source = _legacy_database(tmp_path / "legacy.sqlite")
    target, repository = _target_repository(tmp_path / "dossiers.sqlite")
    try:
        report = migrate_legacy_state(source, repository, dry_run=False)
        dossier = repository.get_by_legacy_ref(
            "research_topic", "topic_world_models"
        )

        assert dossier is not None
        assert dossier.id == repository.legacy_dossier_id(
            "research_topic", "topic_world_models"
        )
        assert dossier.status.value == "candidate"
        assert report.migrated_dossiers == 1
        assert repository.count_evidence(dossier.id) == 7
        assert repository.count_hypotheses(dossier.id) == 1
        assert repository.count_forecasts(dossier.id) == 1
        assert repository.count_actions(dossier.id) == 1
        assert repository.count_outputs(dossier.id) == 1
        assert report.quarantined == 1
        assert report.failed == 0
        assert report.skipped == 0
        assert len(report.source_sha256) == 64
        assert len(report.target_sha256) == 64
    finally:
        source.close()
        target.close()


def test_legacy_migration_is_idempotent(tmp_path: Path) -> None:
    source = _legacy_database(tmp_path / "legacy.sqlite")
    target, repository = _target_repository(tmp_path / "dossiers.sqlite")
    try:
        first = migrate_legacy_state(source, repository, dry_run=False)
        dossier = repository.get_by_legacy_ref(
            "research_topic", "topic_world_models"
        )
        assert dossier is not None
        first_event_count = len(repository.list_events(dossier.id))

        second = migrate_legacy_state(source, repository, dry_run=False)

        assert first.migrated_dossiers == 1
        assert second.migrated_dossiers == 0
        assert second.existing_dossiers == 1
        assert second.skipped == 0
        assert second.failed == 0
        assert len(repository.list_events(dossier.id)) == first_event_count
        assert repository.count_evidence(dossier.id) == 7
    finally:
        source.close()
        target.close()


def test_dry_run_reports_plan_without_writing_target(tmp_path: Path) -> None:
    source = _legacy_database(tmp_path / "legacy.sqlite")
    target, repository = _target_repository(tmp_path / "dossiers.sqlite")
    try:
        report = migrate_legacy_state(source, repository, dry_run=True)

        assert report.dry_run is True
        assert report.planned_dossiers == 1
        assert report.planned_imports == 10
        assert report.planned_skipped == 0
        assert report.migrated_dossiers == 0
        assert repository.get_by_legacy_ref(
            "research_topic", "topic_world_models"
        ) is None
        assert report.target_counts_before == report.target_counts_after
    finally:
        source.close()
        target.close()


def test_cli_dry_run_does_not_create_requested_target(tmp_path: Path) -> None:
    source_path = tmp_path / "legacy.sqlite"
    source = _legacy_database(source_path)
    source.close()
    target_path = tmp_path / "must-not-be-created.sqlite"
    report_path = tmp_path / "migration-report.json"
    script = Path(__file__).parents[1] / "scripts" / "migrate_legacy_research_state.py"

    completed = subprocess.run(
        [
            sys.executable,
            str(script),
            "--source",
            str(source_path),
            "--target",
            str(target_path),
            "--dry-run",
            "--report",
            str(report_path),
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 0, completed.stderr
    assert target_path.exists() is False
    receipt = json.loads(report_path.read_text(encoding="utf-8"))
    assert receipt["dry_run"] is True
    assert receipt["planned_dossiers"] == 1
    assert receipt["planned_imports"] == 10
    assert receipt["planned_skipped"] == 0
    assert receipt["failed"] == 0
