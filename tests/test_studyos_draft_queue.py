from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.studyos.draft_queue import (
    export_dossiers_to_studyos,
    export_reports_to_studyos,
    studyos_export_summary,
)


def _insert_report_candidate(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    report_id: str,
    source_path: Path,
) -> None:
    artifact_id = f"artifact_{report_id}"
    if source_path.is_file():
        payload = source_path.read_bytes()
        content_sha256 = hashlib.sha256(payload).hexdigest()
        size_bytes = len(payload)
    else:
        content_sha256 = hashlib.sha256(b"missing report artifact").hexdigest()
        size_bytes = 23
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256,
           media_type, size_bytes, created_at, raw_json)
        VALUES (?, ?, NULL, 'markdown_report', ?, ?, 'text/markdown', ?,
                '2026-06-15T00:00:00Z', '{}')
        """,
        (artifact_id, run_id, str(source_path), content_sha256, size_bytes),
    )
    conn.execute(
        """
        INSERT INTO report_outputs
          (id, run_id, product_id, title, status, markdown_artifact_id,
           html_artifact_id, source_event_ids_json, target_channels_json,
           quality_report_id, created_at, updated_at, raw_json)
        VALUES (?, ?, ?, ?, 'rendered', ?, NULL, '[]', '["studyos_export"]',
                NULL, '2026-06-15T00:00:00Z', '2026-06-15T00:00:00Z', '{}')
        """,
        (
            report_id,
            run_id,
            f"product_{report_id}",
            f"Report {report_id}",
            artifact_id,
        ),
    )


def _insert_dossier_candidate(
    conn: sqlite3.Connection,
    *,
    dossier_id: str,
    run_id: str,
    valid_hash: bool,
    semantic_content: bool = True,
) -> None:
    analysis_run_id = f"analysis_{dossier_id}"
    evidence_id = f"evidence_{dossier_id}"
    snapshot = {
        "dossier": {
            "id": dossier_id,
            "slug": dossier_id,
            "title": f"Dossier {dossier_id}",
            "thesis": "Test thesis.",
            "version": 1,
            "primary_topic_id": f"topic_{dossier_id}",
            "raw": {
                "source_analysis_run_id": analysis_run_id,
                "sync_run_id": run_id,
            },
        },
        "evidence": (
            [
                {
                    "evidence_id": evidence_id,
                    "source_document_id": f"document_{dossier_id}",
                    "document_chunk_id": f"chunk_{dossier_id}",
                    "raw": {
                        "source_url": f"https://example.org/{dossier_id}",
                    },
                }
            ]
            if semantic_content
            else []
        ),
        "questions": (
            [
                {
                    "question_text": "What mechanism would make the result transfer?",
                    "evidence_ids": [evidence_id],
                }
            ]
            if semantic_content
            else []
        ),
        "hypotheses": (
            [
                {
                    "title": "Held-out transfer hypothesis",
                    "statement": "The measured mechanism transfers to a held-out task.",
                    "falsification_criteria": "Reject on no held-out improvement.",
                    "evidence_ids": [evidence_id],
                }
            ]
            if semantic_content
            else []
        ),
        "forecasts": [],
        "actions": (
            [
                {
                    "action_type": "experiment",
                    "status": "ready",
                    "objective": "Run the smallest held-out transfer experiment.",
                    "target_ref_type": "experiment_blueprint",
                    "target_ref_id": f"blueprint_{dossier_id}",
                    "success_criteria": [
                        "Measure held-out transfer accuracy.",
                        "Falsify if the candidate does not exceed the frozen baseline.",
                    ],
                    "raw": {
                        "source_analysis_run_id": analysis_run_id,
                        "dataset": "held-out transfer fixture",
                        "code_plan": "Run baseline and candidate with fixed seeds.",
                        "evaluation_metric": "held-out transfer accuracy",
                        "falsification_criteria": "No improvement over the frozen baseline.",
                    },
                }
            ]
            if semantic_content
            else []
        ),
    }
    canonical = json.dumps(
        snapshot,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    snapshot_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    conn.execute(
        """
        INSERT INTO analysis_runs
          (id, run_id, contract_id, status, selected_topics_json, started_at,
           finished_at, raw_json)
        VALUES (?, ?, 'daily-heavy-intelligence', 'completed', ?,
                '2026-07-26T00:00:00Z', '2026-07-26T00:10:00Z', '{}')
        """,
        (
            analysis_run_id,
            run_id,
            json.dumps([f"topic_{dossier_id}"]),
        ),
    )
    conn.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json,
           quality_json, source_event_ids_json, artifact_path, created_at,
           updated_at)
        VALUES (?, ?, ?, ?, 'accepted', '{}',
                '{"status":"pass","blockers":[]}', '[]', NULL,
                '2026-07-26T00:05:00Z', '2026-07-26T00:05:00Z')
        """,
        (
            f"artifact_{dossier_id}",
            analysis_run_id,
            run_id,
            f"topic_{dossier_id}",
        ),
    )
    conn.execute(
        """
        INSERT INTO research_dossiers
          (id, slug, title, thesis, status, maturity, priority, privacy_scope,
           primary_topic_id, version, created_at, updated_at, raw_json)
        VALUES (?, ?, ?, 'Test thesis.', 'active', 'grounded', 'p1', 'private',
                ?, 1, '2026-07-26T00:00:00Z', '2026-07-26T00:00:00Z', ?)
        """,
        (
            dossier_id,
            dossier_id,
            f"Dossier {dossier_id}",
            f"topic_{dossier_id}",
            json.dumps(
                {
                    "source_analysis_run_id": analysis_run_id,
                    "sync_run_id": run_id,
                }
            ),
        ),
    )
    conn.execute(
        """
        INSERT INTO dossier_snapshots
          (id, dossier_id, dossier_version, event_sequence_no, snapshot_json,
           content_sha256, created_at)
        VALUES (?, ?, 1, 0, ?, ?, '2026-07-26T00:00:00Z')
        """,
        (
            f"snapshot_{dossier_id}",
            dossier_id,
            canonical,
            snapshot_hash if valid_hash else "invalid_hash",
        ),
    )


def test_export_reports_to_studyos_writes_private_draft_and_queue_row(tmp_path: Path) -> None:
    db_path = init_sqlite(tmp_path / "run.sqlite")
    report_dir = tmp_path / "reports"
    report_dir.mkdir()
    report_path = report_dir / "daily.md"
    report_path.write_text("# Daily\n\nA private research brief.\n", encoding="utf-8")
    report_payload = report_path.read_bytes()
    report_sha256 = hashlib.sha256(report_payload).hexdigest()
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir()
    draft_root = tmp_path / "StudyOS" / "_Inbox" / "GetInformation"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO artifacts
              (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type, size_bytes, created_at, raw_json)
            VALUES ('artifact_md', 'run_1', NULL, 'markdown_report', ?, ?,
                    'text/markdown', ?, '2026-06-15T00:00:00Z', '{}')
            """,
            (str(report_path), report_sha256, len(report_payload)),
        )
        conn.execute(
            """
            INSERT INTO report_outputs
              (id, run_id, product_id, title, status, markdown_artifact_id, html_artifact_id,
               source_event_ids_json, target_channels_json, quality_report_id, created_at, updated_at, raw_json)
            VALUES ('report_1', 'run_1', 'ai_daily_brief_obsidian_private', 'Private Daily', 'rendered',
                    'artifact_md', NULL, ?, ?, NULL, '2026-06-15T00:00:00Z', '2026-06-15T00:00:00Z', ?)
            """,
            (
                json.dumps(["norm_1"]),
                json.dumps(["studyos_export", "webui"]),
                json.dumps({"file_name": "daily.md"}),
            ),
        )
        result = export_reports_to_studyos(
            conn,
            run_id="run_1",
            artifact_dir=artifact_dir,
            draft_root=draft_root,
        )
        assert result["status"] == "pass"
        assert result["exported_count"] == 1
        assert result["output_file_count"] == 1
        assert len(result["output_files"]) == 1
        exported_path = Path(result["exported"][0]["target_path"])
        text = exported_path.read_text(encoding="utf-8")
        assert "source: getinformation" in text
        assert "source_run_id: run_1" in text
        assert "privacy_scope: private" in text
        assert "# Daily" in text
        row = conn.execute("SELECT status, target_path FROM studyos_exports WHERE report_output_id='report_1'").fetchone()
        assert tuple(row) == ("exported", str(exported_path))
        summary = studyos_export_summary(db_path)
        assert summary["counts"]["exported"] == 1
        assert summary["items"][0]["productId"] == "ai_daily_brief_obsidian_private"


def test_export_reports_blocks_when_all_candidates_are_skipped(tmp_path: Path) -> None:
    db_path = init_sqlite(tmp_path / "run.sqlite")
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir()
    with sqlite3.connect(db_path) as conn:
        _insert_report_candidate(
            conn,
            run_id="run_blocked",
            report_id="report_missing",
            source_path=tmp_path / "missing.md",
        )

        result = export_reports_to_studyos(
            conn,
            run_id="run_blocked",
            artifact_dir=artifact_dir,
            draft_root=tmp_path / "drafts",
        )

    assert result["status"] == "blocked"
    assert result["exported_count"] == 0
    assert result["skipped_count"] == 1


@pytest.mark.parametrize(
    ("tampered_content", "expected_reason"),
    (
        ("# Cut\n", "artifact_size_mismatch"),
        ("# Daily tampered payload\n", "artifact_hash_mismatch"),
    ),
)
def test_export_reports_rejects_truncated_or_tampered_markdown(
    tmp_path: Path,
    tampered_content: str,
    expected_reason: str,
) -> None:
    db_path = init_sqlite(tmp_path / "run.sqlite")
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir()
    source_path = tmp_path / "report.md"
    original = "# Daily verified payload\n"
    source_path.write_text(original, encoding="utf-8")
    if expected_reason == "artifact_hash_mismatch":
        assert len(tampered_content.encode("utf-8")) == len(original.encode("utf-8"))
    with sqlite3.connect(db_path) as conn:
        _insert_report_candidate(
            conn,
            run_id="run_integrity",
            report_id="report_integrity",
            source_path=source_path,
        )
        source_path.write_text(tampered_content, encoding="utf-8")

        result = export_reports_to_studyos(
            conn,
            run_id="run_integrity",
            artifact_dir=artifact_dir,
            draft_root=tmp_path / "drafts",
        )

        assert conn.execute("SELECT COUNT(*) FROM studyos_exports").fetchone()[0] == 0

    assert result["status"] == "blocked"
    assert result["exported_count"] == 0
    assert result["skipped"][0]["reason"] == expected_reason


def test_export_reports_is_partial_when_only_some_candidates_export(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "run.sqlite")
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir()
    available_path = tmp_path / "available.md"
    available_path.write_text("# Available\n", encoding="utf-8")
    with sqlite3.connect(db_path) as conn:
        _insert_report_candidate(
            conn,
            run_id="run_partial",
            report_id="report_available",
            source_path=available_path,
        )
        _insert_report_candidate(
            conn,
            run_id="run_partial",
            report_id="report_missing",
            source_path=tmp_path / "missing.md",
        )

        result = export_reports_to_studyos(
            conn,
            run_id="run_partial",
            artifact_dir=artifact_dir,
            draft_root=tmp_path / "drafts",
        )

    assert result["status"] == "partial"
    assert result["exported_count"] == 1
    assert result["skipped_count"] == 1


def test_export_reports_dry_run_keeps_success_status_without_writing(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "run.sqlite")
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir()
    source_path = tmp_path / "available.md"
    source_path.write_text("# Available\n", encoding="utf-8")
    draft_root = tmp_path / "drafts"
    with sqlite3.connect(db_path) as conn:
        _insert_report_candidate(
            conn,
            run_id="run_dry",
            report_id="report_available",
            source_path=source_path,
        )

        result = export_reports_to_studyos(
            conn,
            run_id="run_dry",
            artifact_dir=artifact_dir,
            draft_root=draft_root,
            dry_run=True,
        )
        export_rows = conn.execute("SELECT COUNT(*) FROM studyos_exports").fetchone()[0]

    assert result["status"] == "pass"
    assert result["exported_count"] == 1
    assert result["skipped_count"] == 0
    assert result["exported"][0]["status"] == "dry_run"
    assert not draft_root.exists()
    assert export_rows == 0


def test_export_dossier_snapshot_writes_readable_versioned_research_note(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "run.sqlite")
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir()
    draft_root = tmp_path / "StudyOS" / "_Inbox" / "GetInformation"
    snapshot = {
        "dossier": {
            "id": "dossier_world_model",
            "slug": "world-model-program",
            "title": "World Model Research Program",
            "thesis": "Interactive prediction needs intervention-aware evaluation.",
            "status": "experimenting",
            "maturity": "grounded",
            "priority": "p0",
            "privacy_scope": "private",
            "primary_topic_id": "topic_world_model",
            "version": 3,
            "created_at": "2026-07-26T00:00:00Z",
            "updated_at": "2026-07-26T02:00:00Z",
            "raw": {
                "source_analysis_run_id": "analysis_world_model",
                "sync_run_id": "run_world_model",
            },
        },
        "evidence": [
            {
                "id": "dossier_evidence_world_model",
                "dossier_id": "dossier_world_model",
                "evidence_id": "evidence_world_model",
                "evidence_type": "document",
                "ref_type": "source_document",
                "ref_id": "document_world_model",
                "source_document_id": "document_world_model",
                "document_chunk_id": "chunk_world_model",
                "relation_type": "supports",
                "claim_type": "fact",
                "confidence": 0.94,
                "privacy_scope": "public",
                "position": 0,
                "added_at": "2026-07-26T00:10:00Z",
                "raw": {
                    "title": "Intervention-aware World Models",
                    "source_url": "https://example.org/world-model-paper",
                },
            }
        ],
        "questions": [
            {
                "id": "question_world_model",
                "question_text": "Which intervention metric predicts transfer?",
                "status": "open",
                "priority": "p0",
                "depth": 0,
                "answer_summary": None,
                "evidence_ids": ["evidence_world_model"],
            }
        ],
        "claims": [],
        "hypotheses": [
            {
                "id": "hypothesis_world_model",
                "title": "Intervention metric predicts transfer",
                "statement": "Intervention consistency predicts downstream transfer.",
                "status": "testing",
                "confidence": 0.68,
                "falsification_criteria": "No correlation on a held-out environment.",
                "evidence_ids": ["evidence_world_model"],
            }
        ],
        "forecasts": [
            {
                "id": "forecast_world_model",
                "title": "Evaluation adoption",
                "forecast_text": "Two labs adopt intervention-aware evaluation.",
                "horizon": "90d",
                "status": "watching",
                "confidence": 0.57,
                "trigger_conditions": ["independent benchmark release"],
                "disconfirming_conditions": ["no reproducible gain"],
                "evidence_ids": ["evidence_world_model"],
            }
        ],
        "actions": [
            {
                "id": "action_world_model",
                "action_type": "experiment",
                "status": "running",
                "priority": "p0",
                "objective": "Run a fixed-seed intervention benchmark.",
                "target_ref_type": "experiment_blueprint",
                "target_ref_id": "blueprint_world_model",
                "success_criteria": ["metric receipt exists"],
                "raw": {
                    "source_analysis_run_id": "analysis_world_model",
                    "dataset": "held-out intervention benchmark",
                    "code_plan": "Run frozen baseline and candidate with fixed seeds.",
                    "evaluation_metric": "intervention consistency",
                    "falsification_criteria": "No held-out correlation or gain.",
                },
            }
        ],
        "events": [],
    }
    canonical = json.dumps(
        snapshot,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    snapshot_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO analysis_runs
              (id, run_id, contract_id, status, selected_topics_json, started_at,
               finished_at, raw_json)
            VALUES
              ('analysis_world_model', 'run_world_model',
               'daily-heavy-intelligence', 'completed', '["topic_world_model"]',
               '2026-07-26T00:00:00Z', '2026-07-26T01:00:00Z', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO analysis_artifacts
              (id, analysis_run_id, run_id, topic_id, status, artifact_json,
               quality_json, source_event_ids_json, artifact_path, created_at,
               updated_at)
            VALUES
              ('analysis_artifact_world_model', 'analysis_world_model',
               'run_world_model', 'topic_world_model', 'accepted', '{}',
               '{"status":"pass","blockers":[]}', '[]', NULL,
               '2026-07-26T00:30:00Z', '2026-07-26T00:30:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO research_dossiers
              (id, slug, title, thesis, status, maturity, priority, privacy_scope,
               primary_topic_id, version, created_at, updated_at, raw_json)
            VALUES
              ('dossier_world_model', 'world-model-program',
               'World Model Research Program',
               'Interactive prediction needs intervention-aware evaluation.',
               'experimenting', 'grounded', 'p0', 'private',
               'topic_world_model', 3,
               '2026-07-26T00:00:00Z', '2026-07-26T02:00:00Z', ?)
            """,
            (
                json.dumps(
                    {
                        "source_analysis_run_id": "analysis_world_model",
                        "sync_run_id": "run_world_model",
                    }
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO dossier_snapshots
              (id, dossier_id, dossier_version, event_sequence_no, snapshot_json,
               content_sha256, created_at)
            VALUES
              ('snapshot_world_model', 'dossier_world_model', 3, 0, ?, ?,
               '2026-07-26T02:00:00Z')
            """,
            (canonical, snapshot_hash),
        )
        conn.execute(
            """
            INSERT INTO paper_atlases
              (id, dossier_id, focal_paper_id, privacy_scope, created_at)
            VALUES
              ('atlas_world_model', 'dossier_world_model', 'paper_world_model',
               'private', '2026-07-26T01:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO paper_atlas_versions
              (id, atlas_id, version, schema_version, payload_json, payload_sha256,
               created_at)
            VALUES
              ('atlas_version_world_model', 'atlas_world_model', 2, 2, '{}', ?,
               '2026-07-26T01:30:00Z')
            """,
            (hashlib.sha256(b"{}").hexdigest(),),
        )
        conn.execute(
            """
            INSERT INTO experiment_runs
              (id, run_id, analysis_artifact_id, topic_id, status, experiment_type,
               title, plan_json, started_at, finished_at, raw_json)
            VALUES
              ('experiment_world_model', 'run_world_model', NULL,
               'topic_world_model', 'executed_passed', 'smoke_test',
               'Intervention consistency smoke test', '{}',
               '2026-07-26T01:00:00Z', '2026-07-26T01:05:00Z', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO result_evaluations
              (id, experiment_run_id, status, metric_json, finding, raw_json,
               created_at)
            VALUES
              ('evaluation_world_model', 'experiment_world_model', 'passed',
               '{"baseline":0.61,"candidate":0.76}',
               'Candidate improved intervention consistency.', '{}',
               '2026-07-26T01:06:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO experiment_decisions
              (id, experiment_run_id, topic_id, decision_type, status, metric_json,
               rationale, proposal_uri, raw_json, created_at, updated_at)
            VALUES
              ('decision_world_model', 'experiment_world_model',
               'topic_world_model', 'keep_proposal', 'proposal',
               '{"baseline":0.61,"candidate":0.76}',
               'Keep as a research proposal.', NULL, '{}',
               '2026-07-26T01:07:00Z', '2026-07-26T01:07:00Z')
            """
        )
        result = export_dossiers_to_studyos(
            conn,
            run_id="run_world_model",
            artifact_dir=artifact_dir,
            draft_root=draft_root,
        )
        repeated = export_dossiers_to_studyos(
            conn,
            run_id="run_world_model",
            artifact_dir=artifact_dir,
            draft_root=draft_root,
        )

        assert result["status"] == "pass"
        assert result["exported_count"] == 1
        assert result["output_file_count"] == 3
        assert len(result["output_files"]) == 3
        assert repeated["exported"][0]["report_output_id"] == result["exported"][0][
            "report_output_id"
        ]
        markdown_path = Path(result["exported"][0]["target_path"])
        html_path = Path(result["exported"][0]["html_path"])
        markdown = markdown_path.read_text(encoding="utf-8")
        rendered_html = html_path.read_text(encoding="utf-8")
        assert "dossier_id: dossier_world_model" in markdown
        assert f"snapshot_sha256: {snapshot_hash}" in markdown
        assert "# World Model Research Program" in markdown
        assert "## Evidence Ledger" in markdown
        assert "https://example.org/world-model-paper" in markdown
        assert "## Paper Atlas" in markdown
        assert "atlas_world_model" in markdown
        assert "## Experiment Ledger" in markdown
        assert "keep_proposal" in markdown
        assert "<section" in rendered_html
        assert "<pre>" not in rendered_html
        assert (
            rendered_html.count(
                "Interactive prediction needs intervention-aware evaluation."
            )
            == 1
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM report_outputs WHERE product_id='dossier_research_note'"
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM studyos_exports WHERE product_id='dossier_research_note'"
            ).fetchone()[0]
            == 1
        )


def test_export_dossiers_blocks_when_all_candidates_are_skipped(tmp_path: Path) -> None:
    db_path = init_sqlite(tmp_path / "run.sqlite")
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir()
    with sqlite3.connect(db_path) as conn:
        _insert_dossier_candidate(
            conn,
            dossier_id="dossier_invalid",
            run_id="run_blocked",
            valid_hash=False,
        )

        result = export_dossiers_to_studyos(
            conn,
            run_id="run_blocked",
            artifact_dir=artifact_dir,
            draft_root=tmp_path / "drafts",
        )

    assert result["status"] == "blocked"
    assert result["exported_count"] == 0
    assert result["skipped_count"] == 1


def test_export_dossiers_rejects_hash_valid_semantic_shell(tmp_path: Path) -> None:
    db_path = init_sqlite(tmp_path / "run.sqlite")
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir()
    with sqlite3.connect(db_path) as conn:
        _insert_dossier_candidate(
            conn,
            dossier_id="dossier_shell",
            run_id="run_shell",
            valid_hash=True,
            semantic_content=False,
        )

        result = export_dossiers_to_studyos(
            conn,
            run_id="run_shell",
            artifact_dir=artifact_dir,
            draft_root=tmp_path / "drafts",
        )

        assert conn.execute(
            "SELECT COUNT(*) FROM studyos_exports WHERE product_id='dossier_research_note'"
        ).fetchone()[0] == 0

    assert result["status"] == "blocked"
    assert result["exported_count"] == 0
    assert result["skipped_count"] == 1
    assert result["skipped"][0]["reason"] == "dossier_semantic_quality_gate_failed"
    assert set(result["skipped"][0]["blockers"]) >= {
        "missing_traceable_source_evidence",
        "missing_evidence_bound_research_question",
        "missing_evidence_bound_falsifiable_hypothesis",
        "missing_falsifiable_experiment_or_closed_research_action",
    }


def test_export_dossiers_rejects_analysis_binding_from_another_run(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "run.sqlite")
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir()
    with sqlite3.connect(db_path) as conn:
        _insert_dossier_candidate(
            conn,
            dossier_id="dossier_stale",
            run_id="run_previous",
            valid_hash=True,
        )

        result = export_dossiers_to_studyos(
            conn,
            run_id="run_current",
            artifact_dir=artifact_dir,
            draft_root=tmp_path / "drafts",
        )

    assert result["status"] == "blocked"
    assert result["exported_count"] == 0
    assert result["skipped"][0]["reason"] == "analysis_run_not_current"
    assert result["skipped"][0]["analysis_run_id"] == "analysis_dossier_stale"


def test_export_dossiers_is_partial_when_only_some_candidates_export(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "run.sqlite")
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir()
    with sqlite3.connect(db_path) as conn:
        _insert_dossier_candidate(
            conn,
            dossier_id="dossier_valid",
            run_id="run_partial",
            valid_hash=True,
        )
        _insert_dossier_candidate(
            conn,
            dossier_id="dossier_invalid",
            run_id="run_partial",
            valid_hash=False,
        )

        result = export_dossiers_to_studyos(
            conn,
            run_id="run_partial",
            artifact_dir=artifact_dir,
            draft_root=tmp_path / "drafts",
        )

    assert result["status"] == "partial"
    assert result["exported_count"] == 1
    assert result["skipped_count"] == 1


def test_export_dossiers_dry_run_keeps_success_status_without_writing(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "run.sqlite")
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir()
    draft_root = tmp_path / "drafts"
    with sqlite3.connect(db_path) as conn:
        _insert_dossier_candidate(
            conn,
            dossier_id="dossier_dry",
            run_id="run_dry",
            valid_hash=True,
        )

        result = export_dossiers_to_studyos(
            conn,
            run_id="run_dry",
            artifact_dir=artifact_dir,
            draft_root=draft_root,
            dry_run=True,
        )
        report_rows = conn.execute(
            "SELECT COUNT(*) FROM report_outputs"
        ).fetchone()[0]
        export_rows = conn.execute("SELECT COUNT(*) FROM studyos_exports").fetchone()[0]

    assert result["status"] == "pass"
    assert result["exported_count"] == 1
    assert result["skipped_count"] == 0
    assert result["exported"][0]["status"] == "dry_run"
    assert not draft_root.exists()
    assert not (artifact_dir / "dossiers").exists()
    assert report_rows == 0
    assert export_rows == 0
